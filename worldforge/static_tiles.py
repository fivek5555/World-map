"""Transparent, camera-driven tiles for project-independent geography."""
from collections import OrderedDict
from math import ceil, floor
from time import perf_counter

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QPainter, QPixmap, QTransform
from PySide6.QtWidgets import QGraphicsItem

from .tile_engine import MAX_ZOOM_LEVEL, TILE_SIZE, fitted_zoom, tile_degrees, tile_grid_size, tile_scene_rect

BLEED = 2
SIDE = TILE_SIZE + 2 * BLEED
TILE_BYTES = SIDE * SIDE * 4


class SceneTiles(QGraphicsItem):
    """A single passive pass for small maps and historical scene rendering."""
    def __init__(self, tiles):
        super().__init__()
        self.tiles = tiles
        self.setData(1, 'STATIC_GEOGRAPHY')
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setZValue(tiles.scene_z)

    def boundingRect(self):
        return self.tiles.extent or QRectF(-180, -90, 360, 180)

    def paint(self, painter, option, widget=None):
        view = self.tiles.view
        self.tiles.paint(painter, view.mapToScene(view.viewport().rect()).boundingRect())


def grid(rect, z):
    deg = tile_degrees(z)
    cols, rows = tile_grid_size(z)
    xs = range(max(0, floor((rect.left()+180)/deg)), min(cols, ceil((rect.right()+180)/deg)))
    ys = range(max(0, floor((rect.top()+90)/deg)), min(rows, ceil((rect.bottom()+90)/deg)))
    return xs, ys


class StaticTiles:
    """The source owns data + cartography, this class only owns raster tiles.

    All QPixmap work runs in short GUI-thread timer slices. Requests represent
    one current viewport, never an accumulating backlog of old camera states.
    """
    cache_only_during_motion = False
    scene_z = 11.5
    extent = None
    max_zoom = MAX_ZOOM_LEVEL
    opacity = 1.

    def __init__(self, view, source):
        self.view = view
        self.source = source
        self.cache = OrderedDict()
        self.bytes_used = 0
        self.pending = []
        self.timer = QTimer(view)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._pump)
        self.item = SceneTiles(self)
        view.scene().addItem(self.item)

    @property
    def budget(self):
        return min(48 * 1024**2, self.view.tile_engine.max_bytes // 4)

    def cancel(self):
        self.timer.stop()
        self.pending.clear()

    def clear(self):
        self.cancel()
        self.cache.clear()
        self.bytes_used = 0

    def trim(self, limit=None):
        limit = self.budget if limit is None else max(0, min(limit, self.budget))
        while self.cache and (self.bytes_used > limit or len(self.cache) > 384):
            _, pm = self.cache.popitem(last=False)
            if pm is not None:
                self.bytes_used -= TILE_BYTES

    def _render(self, key):
        style, level, z, x, y = key
        rect = tile_scene_rect(z, x, y)
        scale = TILE_SIZE / rect.width()
        margin = BLEED / scale
        pm = QPixmap(SIDE, SIDE)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        try:
            painter.setTransform(QTransform(scale, 0, 0, scale,
                                           BLEED-rect.left()*scale, BLEED-rect.top()*scale))
            painted = self.source.draw(painter, rect.adjusted(-margin,-margin,margin,margin),
                                       style, level)
        finally:
            painter.end()
        self._store(key, pm if painted else None)

    def _store(self, key, pm):
        self._store_batch(((key, pm),))

    def _store_batch(self, entries):
        # A cached empty tile is a hit too, e.g. on the open ocean.
        for key, pm in entries:
            if key not in self.cache:
                self.cache[key] = pm
                if pm is not None:
                    self.bytes_used += TILE_BYTES
        # The engine trims each static layer and the combined LRU in one pass.
        self.view.tile_engine.trim()

    def _pump(self):
        if not self.pending or not self.view.isVisible():
            self.cancel()
            return
        moving = self.view._render_interacting
        deadline = perf_counter() + (.0015 if moving else .004)
        dirty = QRectF()
        while self.pending:
            key = self.pending.pop()
            if key in self.cache:
                continue
            try:
                self._render(key)
            except self.source.data_errors as exc:
                self.cancel()
                self.source.disable(exc)
                return
            dirty = dirty.united(tile_scene_rect(*key[-3:]))
            if perf_counter() >= deadline:
                break
        if not dirty.isEmpty():
            rect = self.view.viewportTransform().mapRect(dirty).toAlignedRect()
            self.view.viewport().update(rect.adjusted(-2,-2,2,2))
        if self.pending:
            self.timer.start(32 if moving else 5)

    def paint(self, painter, visible):
        style = self.source.style()
        if not style or self.budget < TILE_BYTES:
            return
        level = self.source.level(visible.width())
        if self.extent is not None:
            visible = visible.intersected(self.extent)
            if visible.isEmpty():
                self.cancel()
                return
        scale = abs(self.view.viewportTransform().m11()) * self.view.viewport().devicePixelRatioF()
        # Keep a whole viewport resident. Density never changes feature rank.
        z = min(self.max_zoom, fitted_zoom(scale,visible.width(),visible.height(),
                                           self.budget,TILE_BYTES))
        xs, ys = grid(visible,z)
        cache_only = self.cache_only_during_motion and self.view._render_interacting
        missing = []
        painter.save()
        try:
            if self.extent is not None:
                painter.setClipRect(self.extent, Qt.ClipOperation.IntersectClip)
            painter.setOpacity(painter.opacity()*self.opacity)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            for x in xs:
                for y in ys:
                    key = style,level,z,x,y
                    target = tile_scene_rect(z,x,y)
                    if key not in self.cache:
                        if not cache_only:
                            missing.append(key)
                        key = self._parent(style,level,z,x,y)
                        if key is None:
                            continue
                    pm = self.cache[key]
                    if not cache_only:
                        self.cache.move_to_end(key)
                    if pm is not None:
                        shift = z-key[2]
                        side = TILE_SIZE / (1 << shift)
                        src = QRectF(BLEED+(x % (1<<shift))*side, BLEED+(y % (1<<shift))*side,
                                     side,side)
                        painter.drawPixmap(target,pm,src)
        finally:
            painter.restore()
        if cache_only:
            return
        center = visible.center()
        missing.sort(key=lambda k:(tile_scene_rect(*k[-3:]).center()-center).manhattanLength(),
                     reverse=True)
        self._schedule(missing, z, xs, ys)

    def _schedule(self, missing, z, xs, ys):
        self.pending = missing
        if missing and not self.timer.isActive():
            self.timer.start(1)

    def _parent(self,style,level,z,x,y):
        for shift in range(z+1):
            for band in range(level,-1,-1):
                key = style,band,z-shift,x>>shift,y>>shift
                if key in self.cache:
                    return key
        return None
