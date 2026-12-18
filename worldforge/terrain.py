"""Optional global relief overlay. No terrain pixels enter political tiles."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from functools import lru_cache
import sqlite3

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QImage, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider, QWidget, QWidgetAction

from .static_tiles import StaticTiles, BLEED, TILE_BYTES, grid
from .terrain_data import EXTENT, INDEX, MAX_Z, VERSION, connect, read_tile
from .tile_engine import TILE_SIZE, choose_zoom_level, tile_scene_rect


def _load(keys):
    # A worker owns its own read-only connection. No GUI objects or shared
    # painter state cross threads. A batch never holds more than two QImages.
    images = []
    with closing(connect()) as db:
        for key in keys:
            image = read_tile(db, *key[-3:])
            if image is not None:
                # Normalize channel order here, not in the GUI pixmap upload.
                image = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            images.append((key, image))
    return images


@lru_cache(maxsize=16)
def _warm_keys(z, xs, ys):
    """A small fallback set plus neighbours, ordered by prefetch priority."""
    # Never wrap the camera at the dateline. Only source pixels wrap.
    if not xs or not ys:
        return ()
    cx, cy = (xs.start+xs.stop-1)/2, (ys.start+ys.stop-1)/2
    roots = [(0,0,0), (0,1,0)] if z else []
    roots.sort(key=lambda k: abs(k[1] + .5 - (cx+.5)/(1 << z)))
    parents = []
    if z > 1:
        parents = [(z-1,x,y) for x in range(xs[0]//2, xs[-1]//2+1)
                   for y in range(ys[0]//2, ys[-1]//2+1)]
        parents.sort(key=lambda k: abs(2*k[1]+.5-cx) + abs(2*k[2]+.5-cy))
    edges = [(z,x,round(cy)) for x in (xs.start-1,xs.stop) if 0 <= x < 2 << z]
    edges += [(z,round(cx),y) for y in (ys.start-1,ys.stop) if 0 <= y < 1 << z]
    return tuple((VERSION,0,*xyz) for xyz in roots + parents[:4] + edges)


class TerrainTiles(StaticTiles):
    cache_only_during_motion = True
    scene_z = 11.25
    extent = EXTENT
    max_zoom = MAX_Z

    def __init__(self, view, source):
        self.worker = None
        self.batch = None
        self.visible = None
        super().__init__(view, source)
        self.item.hide()

    @property
    def budget(self):
        return min(28 * 1024**2, self.view.tile_engine.max_bytes // 6)

    @property
    def opacity(self):
        return self.source.strength / 100.

    def cancel(self):
        super().cancel()
        if self.batch is not None:
            self.batch.cancel()
            self.batch = None

    def close(self):
        self.clear()
        if self.worker is not None:
            self.worker.shutdown(wait=False, cancel_futures=True)
            self.worker = None

    def pause(self):
        # Leave at most one in-flight batch in the worker. After release,
        # recheck it against the new viewport before touching any QPixmap.
        self.timer.stop()
        self.pending.clear()

    def _schedule(self, missing, z, xs, ys):
        # The static pass already touched every visible hit. Delay speculative
        # work until all detail is present. Reserve its space first and touch
        # resident parents too, so warming a neighbour cannot evict a parent.
        self.visible = z, xs, ys
        delay = 12
        if not missing:
            slots = self.budget // TILE_BYTES - len(xs)*len(ys)
            if slots > 0:
                for key in _warm_keys(z, xs, ys)[:slots]:
                    if key in self.cache:
                        self.cache.move_to_end(key)
                    else:
                        missing.append(key)
                missing.reverse()
                delay = 80
        if not missing:
            if self.pending or self.batch is not None:
                self.cancel()
            return
        self.pending = missing
        if not self.timer.isActive() or (delay == 12 and self.timer.remainingTime() > 16):
            self.timer.start(delay)

    def _publish(self, images):
        dirty = QRegion()
        entries = []
        transform = self.view.viewportTransform()
        for key, image in images:
            if key not in self.pending:
                continue
            self.pending.remove(key)
            entries.append((key, QPixmap.fromImage(image) if image is not None else None))
            z, xs, ys = self.visible
            if key[2] == z and key[3] in xs and key[4] in ys:
                rect = transform.mapRect(tile_scene_rect(*key[-3:])).toAlignedRect()
                dirty |= rect.adjusted(-2,-2,2,2)
        if entries:
            self._store_batch(entries)
        if not dirty.isEmpty():
            self.view.viewport().update(dirty)

    def _pump(self):
        if not self.source.active or not self.view.isVisible():
            self.cancel()
            return
        if self.view._render_interacting:
            self.pause()
            return
        if self.batch is not None:
            if not self.batch.done():
                self.timer.start(12)
                return
            finished, self.batch = self.batch, None
            try:
                images = finished.result()
            except (sqlite3.Error, OSError, ValueError) as exc:
                self.source.disable(exc)
                return
            self._publish(images)
        if self.pending:
            if self.worker is None:
                self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='terrain')
            self.batch = self.worker.submit(_load, self.pending[-2:])
            # One bounded upload and one combined damage region per tick.
            self.timer.start(16)


class Terrain:
    def __init__(self, view):
        self.view = view
        self.enabled = False
        self.strength = 20
        self.action = None
        self.tiles = TerrainTiles(view, self)

    @property
    def active(self):
        return self.enabled and self.strength > 0

    def intersects_view(self):
        if not self.active:
            return False
        transform = self.view.viewportTransform()
        viewport = QRectF(self.view.viewport().rect())
        return transform.mapRect(EXTENT).intersects(viewport)

    def style(self):
        # Intensity is a paint property. All slider positions share one LRU.
        return VERSION if self.active else None

    @staticmethod
    def level(span):
        # Unlike water, the only detail selector is the pyramid zoom.
        return 0

    def add_actions(self, menu):
        self.action = menu.addAction('显示地形阴影')
        self.action.setCheckable(True)
        self.action.setToolTip('全球陆地阴影 · Natural Earth 晕渲地形')
        self.action.toggled.connect(self.toggle)
        control = QWidgetAction(menu)
        row = QWidget(menu)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(16, 5, 12, 6)
        caption = QLabel('地形阴影强度', row)
        slider = QSlider(Qt.Orientation.Horizontal, row)
        slider.setAccessibleName(caption.text())
        slider.setRange(0, 40)
        slider.setValue(self.strength)
        slider.setMinimumWidth(116)
        slider.setPageStep(5)
        self.value = QLabel(f'{self.strength}%', row)
        self.value.setMinimumWidth(38)
        layout.addWidget(caption)
        layout.addWidget(slider)
        layout.addWidget(self.value)
        slider.valueChanged.connect(self.set_strength)
        control.setDefaultWidget(row)
        menu.addAction(control)

    def toggle(self, checked):
        if checked and not INDEX.is_file():
            self.disable('缺少全球地形缓存')
            return
        self.enabled = checked
        if not checked:
            self.close()
        self._refresh()

    def set_strength(self, value):
        self.strength = max(0, min(40, int(value)))
        if self.action is not None:
            self.value.setText(f'{self.strength}%')
        if self.enabled:
            self._refresh()

    def _refresh(self):
        if not self.active:
            self.tiles.cancel()
        self.tiles.item.setVisible(self.active)
        self.view.pan_cache.end()
        self.view.pan_cache.end_overlay(update=False)
        self.view.pan_cache.end_zoom(update=False)
        self.view.viewport().update()

    def close(self):
        self.tiles.close()

    def disable(self, error):
        if self.action is not None:
            self.action.blockSignals(True)
            self.action.setChecked(False)
            self.action.blockSignals(False)
        self.toggle(False)
        host = self.view.window()
        if hasattr(host, 'statusBar'):
            host.statusBar().showMessage(
                f'地形阴影已关闭（{error}）。请运行 scripts/download_data.py --terrain 并重启。')

    def export(self, painter, source, width):
        if not self.active or not source.intersects(EXTENT):
            return
        # Stream from disk, independent of transient parent tiles and the GUI LRU.
        z = min(MAX_Z, choose_zoom_level(width/source.width()))
        xs, ys = grid(source.intersected(EXTENT), z)
        core = QRectF(BLEED, BLEED, TILE_SIZE, TILE_SIZE)
        painter.save()
        try:
            painter.setClipRect(EXTENT, Qt.ClipOperation.IntersectClip)
            painter.setOpacity(painter.opacity()*self.tiles.opacity)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            with closing(connect()) as db:
                for x in xs:
                    for y in ys:
                        image = read_tile(db, z, x, y)
                        if image is not None:
                            painter.drawImage(tile_scene_rect(z,x,y), image, core)
        except (sqlite3.Error, OSError, ValueError) as exc:
            raise ValueError('地形导出失败，请重新准备全球地形数据或关闭地形阴影') from exc
        finally:
            painter.restore()
