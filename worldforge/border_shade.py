"""Global political and faction border shading. No geometry or project data is edited."""
from contextlib import closing
from math import ceil
import sqlite3

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QGraphicsItem, QHBoxLayout, QLabel, QSlider, QWidget, QWidgetAction

from . import hydro_data
from .tile_engine import TILE_SIZE, tile_scene_rect

WORLD = QRectF(-180, -90, 360, 180)
DEMO_RECT = QRectF(-6, -57, 39, 21)
DEFAULT_STRENGTH = 10


def _identity(project, cid, faction):
    # Unaligned countries share a palette colour, never an identity.
    fid = project.display_country(cid).faction_id if faction else None
    return ('faction', fid) if fid else ('country', cid)


class BorderIndex:
    """Query only intersecting countries. Reuse the editor's immutable polygons."""
    def __init__(self, engine):
        from shapely import STRtree
        self.engine = engine
        self.revision = engine.revision
        self.cids = []
        parts = []
        for cid, shape in engine.countries.items():
            parts.extend(shape.components)
            self.cids.extend([cid] * len(shape.components))
        self.tree = STRtree(parts)

    def query(self, expanded):
        from shapely import box
        for dx in (0, -360, 360):
            area = expanded.translated(-dx, 0).intersected(WORLD)
            if area.isEmpty():
                continue
            bounds = box(area.left(), -area.bottom(), area.right(), -area.top())
            for cid in sorted({self.cids[i] for i in self.tree.query(bounds)}):
                yield cid, dx


def _ownership(view, rect, pixels, scale, pad, level):
    """Exact owners for contacts and water, current LOD for visible coverage."""
    import numpy as np

    size = pixels + 2*pad
    expanded = rect.adjusted(-pad/scale, -pad/scale, pad/scale, pad/scale)
    shade = view.tile_engine.shade
    engine = view.political.engine
    if (shade.index is None or shade.index.engine is not engine
            or shade.index.revision != engine.revision):
        shade.index = BorderIndex(engine)
    project = view.political.project
    faction = view.display_mode == 'faction'
    groups = {}
    codes = [0]
    paths = []
    for cid, dx in shade.index.query(expanded):
        if view.lod.active():
            _, path, display = view.lod.country_cache[cid]
            drawn = display.get(level, path)
        else:
            path = drawn = view.political.paths[cid]
        group = _identity(project, cid, faction)
        codes.append(groups.setdefault(group, len(groups)+1))
        paths.append((path, drawn, engine.countries[cid], dx))
    if len(groups) < 2 or not hydro_data.INDEX.is_file():
        return None

    def transform(dx):
        return QTransform(scale, 0, 0, scale, pad+(dx-rect.left())*scale, pad-rect.top()*scale)

    def raster(which):
        image = QImage(size, size, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.black)
        with QPainter(image) as painter:
            for n, entry in enumerate(paths, 1):
                painter.setTransform(transform(entry[3]))
                painter.fillPath(entry[which], QColor.fromRgb(0xff000000 | n))
        return image

    ids = raster(0)
    try:
        with closing(sqlite3.connect(hydro_data.INDEX.as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
            with QPainter(ids) as painter:
                for dx in {entry[3] for entry in paths}:
                    painter.setTransform(transform(dx))
                    for _, lake in hydro_data.query(db, expanded.translated(-dx, 0), 'lakes', 4, exact=True):
                        painter.fillPath(lake, Qt.GlobalColor.black)
    except (sqlite3.Error, ValueError):
        return None
    def labels(image):
        return np.frombuffer(image.constBits(), np.uint32).reshape(size, size) & 0xffffff
    exact = labels(ids)
    excluded = None
    if any(path is not drawn for path, drawn, _, _ in paths):
        excluded = labels(raster(1)) != exact
    owners = np.asarray(codes, np.uint32)[exact]
    return owners, excluded, _contacts(exact, owners, paths, expanded, scale)


def _contacts(ids, owners, paths, expanded, scale):
    """Pixel neighbours across a subpixel strait are not a shared land border."""
    import numpy as np
    from shapely import line_merge
    from shapely.affinity import translate
    from shapely.ops import clip_by_rect
    from .political_view import geometry_path

    edge = np.zeros(ids.shape, bool)
    pairs = set()
    for a, b in ((np.s_[:-1,:],np.s_[1:,:]), (np.s_[:,:-1],np.s_[:,1:])):
        contact = (owners[a] != owners[b]) & (owners[a] != 0) & (owners[b] != 0)
        edge[a] |= contact
        edge[b] |= contact
        left, right = ids[a][contact], ids[b][contact]
        pairs.update(zip(np.minimum(left,right).tolist(), np.maximum(left,right).tolist()))
    if not pairs:
        return None

    # Clip lines (never polygons) in the padded tile so clipping cannot
    # introduce a fictitious border. Require positive shared length.
    lines = {}
    def local(n):
        if n not in lines:
            _, _, shape, dx = paths[n-1]
            line = clip_by_rect(shape.boundary, expanded.left()-dx, -expanded.bottom(),
                                expanded.right()-dx, -expanded.top())
            lines[n] = translate(line, xoff=dx) if dx else line
        return lines[n]

    side = ids.shape[0]
    proof = QImage(side, side, QImage.Format.Format_Grayscale8)
    proof.fill(0)
    with QPainter(proof) as painter:
        painter.setTransform(QTransform(scale, 0, 0, scale,
                                        -expanded.left()*scale, -expanded.top()*scale))
        pen = QPen(Qt.GlobalColor.white)
        pen.setWidthF(2.5/scale)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        for n, m in pairs:
            common = local(n).intersection(local(m))
            if common.length:
                painter.drawPath(geometry_path(line_merge(common)))
    verified = np.frombuffer(proof.constBits(), np.uint8).reshape(side, proof.bytesPerLine())[:, :side]
    edge &= verified != 0
    return edge if edge.any() else None


def _coverage(ids, radius, edge):
    """Bound the original smooth falloff by the local inradius."""
    import cv2
    import numpy as np

    if edge is None:
        return None

    alpha = np.zeros(ids.shape, np.uint8)
    reach = ceil(radius)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*reach+1,)*2)
    # Work only inside the padded bounds of each country's contact pixels.
    # A neighbour's edge can never seed a shadow in an unrelated country.
    ys,xs = np.nonzero(edge)
    owners = ids[ys,xs]
    for code in np.unique(owners):
        subset = owners == code
        x,y = xs[subset],ys[subset]
        margin = 3*reach+2
        area = np.s_[max(0,y.min()-margin):y.max()+margin+1,
                     max(0,x.min()-margin):x.max()+margin+1]
        inside = ids[area] == code
        seed = inside & edge[area]
        distance = cv2.distanceTransform((~seed).view(np.uint8),cv2.DIST_L2,5)
        inset = cv2.distanceTransform(inside.view(np.uint8),cv2.DIST_L2,5)
        # Cap width and opacity on narrow strips. Protect medial pixels of
        # tiny enclaves instead of letting the two opposing shadows stack.
        room = cv2.dilate(inset,kernel)
        width = np.clip((room-1)*.8,1.,radius)
        t = np.clip(1.-distance/width,0.,1.)
        t *= t*(3.-2.*t)
        t *= np.clip((room-1)/radius,0.,1.)
        t *= np.clip(room-inset,0.,1.)
        alpha[area][inside] = np.rint(255*t[inside]).astype(np.uint8)
    return alpha


def mask(view, rect, radius, level=None):
    """Create one 512 px core. A halo avoids cuts at neighbouring tile edges."""
    import numpy as np

    if not rect.intersects(WORLD):
        return None
    scale = TILE_SIZE/rect.width()
    pad = 3*ceil(radius)+3
    owners = _ownership(view,rect,TILE_SIZE,scale,pad,level)
    if owners is None:
        return None
    ids, excluded, edge = owners
    a = _coverage(ids, radius, edge)
    if a is None:
        return None
    if excluded is not None:
        a[excluded] = 0
    a = a[pad:-pad,pad:-pad]
    ys,xs = np.nonzero(a)
    if not xs.size:
        return None
    left,top = int(xs.min()),int(ys.min())
    alpha = a[top:ys.max()+1,left:xs.max()+1]
    # Premultiplied black preserves hue when blended with the country's fill.
    height,width = alpha.shape
    image = QImage(width,height,QImage.Format.Format_ARGB32_Premultiplied)
    np.frombuffer(image.bits(),np.uint32).reshape(height,width)[:] = alpha.astype(np.uint32)<<24
    return QRectF(left,top,width,height), image


class SceneShade(QGraphicsItem):
    """A single passive item for small or historical projects without tiled fills."""
    def __init__(self, shade):
        super().__init__()
        self.shade = shade
        self.setData(1, 'STATIC_GEOGRAPHY')
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setZValue(11.1)
        shade.view.scene().addItem(self)

    def boundingRect(self):
        return WORLD

    def paint(self, painter, option, widget=None):
        shade = self.shade
        engine = shade.engine
        if not shade.active or engine.active():
            return
        from .static_tiles import grid
        view = shade.view
        zoom = engine._screen_zoom()
        xs, ys = grid(view.mapToScene(view.viewport().rect()).boundingRect(), zoom)
        prefix = shade.scene_prefix()
        coords = [(x,y) for x in xs for y in ys]
        shade.set_view(prefix, zoom, xs.start, xs.stop, ys.start, ys.stop, coords)
        source = QRectF(0, 0, TILE_SIZE, TILE_SIZE)
        for x, y in coords:
            key = (*prefix, zoom, x, y)
            rect = tile_scene_rect(zoom, x, y)
            pm = engine.cache.get(key)
            if pm is None:
                if view._render_interacting:
                    continue
                # Null pixmaps carry only the cropped mask. They are never
                # registered as political fallbacks or charged for a fill.
                pm = engine.cache[key] = QPixmap()
            engine.cache.move_to_end(key)
            shade.request(key, pm, rect)
            shade.draw(painter, rect, pm, source)


class BorderShade:
    """Attach cropped masks to resident political tiles, never a second LRU."""
    extent = WORLD

    def __init__(self, engine):
        self.engine = engine
        self.index = None
        self.view = engine.view
        self.enabled = False
        self.strength = DEFAULT_STRENGTH
        self.pending = {}
        self.visible = set()
        self.deferred = set()
        self._grid = None
        self.timer = QTimer(self.view)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._pump)
        self.scene_item = SceneShade(self)

    def scene_prefix(self):
        return (*self.engine._state_prefix()[:4], 'scene')

    @property
    def active(self):
        return (self.enabled and self.strength and
                self.view.display_mode in ('automatic','political','faction') and
                self.view.political.active())

    def cancel(self):
        self.timer.stop()
        self.pending.clear()

    def set_view(self, prefix, zoom, x0, x1, y0, y1, coords):
        # Track the working set only when the tile grid changes, including
        # after switch-off when resident masks can still occupy the LRU.
        grid = (prefix, zoom, x0, x1, y0, y1)
        if grid != self._grid:
            self._grid = grid
            self.visible = {(*prefix, zoom, x, y) for x, y in coords}
            self.deferred.clear()
            for key in tuple(self.pending):
                if key not in self.visible:
                    self.pending.pop(key)
            # Empty scene tiles have no pixel charge. Bound metadata as well.
            if prefix[4] == 'scene':
                for key, pm in list(self.engine.cache.items()):
                    if key[4] == 'scene' and key not in self.visible and not getattr(pm, 'edge_bytes', 0):
                        del self.engine.cache[key]

    def reclaim(self):
        """Under pressure, release a tint without dropping either political pass."""
        for key, pm in self.engine.cache.items():
            if getattr(pm, 'edge_bytes', 0):
                self.engine.bytes_used -= pm.edge_bytes
                pm.edge_shadow = pm.edge_radius = None
                pm.edge_bytes = 0
                self.deferred.add(key)
                self.pending.pop(key, None)
                rect = self.view.viewportTransform().mapRect(tile_scene_rect(*key[5:]))
                self.view.viewport().update(rect.toAlignedRect().adjusted(-1,-1,1,1))
                return True
        return False

    def add_actions(self, menu):
        action = menu.addAction('显示国界内缘阴影')
        self.action = action
        action.setCheckable(True)
        action.setToolTip('不同国家间的陆地国界 · 阵营地图省略同阵营内部阴影 · 行政区地图不显示')
        row = QWidget(menu)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(16, 4, 12, 6)
        slider = QSlider(Qt.Orientation.Horizontal,row)
        self.slider = slider
        slider.setRange(0,20)
        slider.setValue(self.strength)
        slider.setPageStep(1)
        slider.setMinimumWidth(116)
        slider.setAccessibleName('国界阴影强度')
        value = QLabel(f'{self.strength}%',row)
        value.setMinimumWidth(34)
        layout.addWidget(QLabel('国界阴影强度',row))
        layout.addWidget(slider)
        layout.addWidget(value)
        control = QWidgetAction(menu)
        control.setDefaultWidget(row)
        menu.addAction(control)

        def refresh():
            self.enabled = action.isChecked()
            self.strength = slider.value()
            value.setText(f'{self.strength}%')
            if not self.active:
                self.cancel()
            self.view.pan_cache.end()
            self.view.pan_cache.end_zoom(update=False)
            self.view.pan_cache.end_overlay(update=False)
            self.view.viewport().update()
        slider.valueChanged.connect(refresh)
        action.toggled.connect(refresh)

    def request(self, key, pm, rect):
        if self.view._render_interacting or getattr(self.view, '_timeline_playing', False):
            return
        if key in self.deferred:
            if self.engine.total_bytes + TILE_SIZE**2*4 > self.engine.max_bytes:
                return
            self.deferred.remove(key)
        # Match the logical screen width after zoom settles, independent of DPI.
        scale = max(.001,abs(self.view.viewportTransform().m11()))
        radius = min(13.,max(2.,round(4.8*TILE_SIZE/(rect.width()*scale)*2)/2))
        if getattr(pm,'edge_radius',None) != radius:
            self.pending[key] = radius
            if not self.timer.isActive():
                self.timer.start(12)

    def _pump(self):
        if self.view._render_interacting or getattr(self.view, '_timeline_playing', False) or not self.active:
            self.cancel()
            return
        # Give the current LOD priority over masks, including after fallback.
        if self.engine._pending_keys:
            self.timer.start(12)
            return
        prefix = self.engine._state_prefix() if self.engine.active() else self.scene_prefix()
        zoom = self.engine._screen_zoom()
        transform = self.view.viewportTransform()
        while self.pending:
            key,radius = self.pending.popitem()
            pm = self.engine.cache.get(key)
            if pm is None or key[:5]!=prefix or key[5]!=zoom:
                continue
            rect = tile_scene_rect(*key[5:])
            dirty = transform.mapRect(rect).toAlignedRect().adjusted(-1,-1,1,1)
            if not self.view.viewport().rect().intersects(dirty):
                continue
            result = mask(self.view,rect,radius,key[1])
            self.engine.bytes_used -= getattr(pm,'edge_bytes',0)
            pm.edge_radius = radius
            pm.edge_bytes = 0
            pm.edge_shadow = None
            if result is not None:
                area,image = result
                pm.edge_shadow = area,QPixmap.fromImage(image)
                pm.edge_bytes = image.sizeInBytes()
                self.engine.bytes_used += pm.edge_bytes
            self.engine.trim()
            if self.pending:
                self.view.viewport().update(dirty)
            break
        if self.pending:
            self.timer.start(12)
        else:
            # One settled pass with the same clip as the untinted view.
            # At fractional DPI Qt samples transformed images slightly
            # differently in small dirty rectangles (including distant labels).
            self.view.viewport().update()

    def draw(self, painter, target, pm, src):
        shadow = getattr(pm,'edge_shadow',None)
        if shadow is None:
            return
        area,pixmap = shadow
        part = area.intersected(src)
        if part.isEmpty():
            return
        ratio = target.width()/src.width()
        dest = QRectF(target.x()+(part.x()-src.x())*ratio,
                      target.y()+(part.y()-src.y())*ratio,
                      part.width()*ratio,part.height()*ratio)
        painter.save()
        painter.setOpacity(self.strength/100.)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing,False)
        painter.drawPixmap(dest,pixmap,part.translated(-area.x(),-area.y()))
        painter.restore()

    def export(self, painter, source, scale, band=None):
        if not self.active or not WORLD.intersects(source):
            return
        # Use the same core and radius as the screen, at output pixel density.
        clip = source.intersected(WORLD)
        size = TILE_SIZE/scale
        painter.save()
        try:
            painter.setClipRect(clip, Qt.ClipOperation.IntersectClip)
            painter.setOpacity(self.strength/100.)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing,False)
            for y in range(ceil(clip.height()/size)):
                if band is not None and not band.intersects(QRectF(clip.left(),clip.top()+y*size,clip.width(),size)):
                    continue
                for x in range(ceil(clip.width()/size)):
                    left,top = clip.left()+x*size,clip.top()+y*size
                    result = mask(self.view,QRectF(left,top,size,size),4.8)
                    if result is not None:
                        area,image = result
                        painter.drawImage(QRectF(left+area.x()/scale,top+area.y()/scale,
                                                 area.width()/scale,area.height()/scale),image)
        finally:
            painter.restore()


def open_demo(window):
    from pathlib import Path
    path = Path(__file__).resolve().parents[1]/'work/demo/KR-1949-Eurasia-Europe-demo.worldforge.json'
    if not path.is_file():
        window.statusBar().showMessage('未找到演示副本，可手动打开存档并开启国界内缘阴影。')
        return
    if not window.open_unified(path, False):
        return
    # Protect the comparison source. Ordinary Save should ask for a new path.
    window._protected_paths.add(path.resolve())
    window._protected_paths.add(path.with_name('KR-1949-Eurasia.worldforge.json').resolve())
    window.project_path = window._file_token = None
    window._refresh_title()
    window.display_selector.setCurrentIndex(window.display_selector.findData('political'))
    window.lod_selector.setCurrentIndex(0)  # Same automatic detail as a normal project.
    view = window.map_view
    view.fitInView(DEMO_RECT, Qt.AspectRatioMode.KeepAspectRatio)
    view._zoom = view.lod.effective_scale()
    view.lod.sync()
    view.political.update_labels()
    view.tile_engine.shade.action.setChecked(True)
    window.statusBar().showMessage('欧洲视角 · 图层 → 政治边界 → 显示国界内缘阴影 · 原始关闭 / 轻度 6% / 中度 12%')
