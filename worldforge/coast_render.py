"""Exact, clipped coast drawing; artificial tile edges are never stroked.

Tiles only change the work submitted to QPainter, not geography or hit testing.
The padded paths are clipped to an adjoining, non-antialiased rectangular painter
clip. Thus no separately antialiased artificial fill edge creates a white seam.
"""
from collections import OrderedDict
from threading import Event
from time import perf_counter

from PySide6.QtCore import QThread, Signal, QRectF, Qt
from PySide6.QtGui import QPainterPath
from PySide6.QtWidgets import QGraphicsPathItem, QGraphicsItem
from shapely import STRtree, clip_by_rect, simplify, union_all
from shapely.geometry import MultiPolygon, box

from .political_geometry import polygon_parts
from .political_view import geometry_path

_CACHE = OrderedDict()
LIMIT_BYTES = 64*1024*1024
TILE_DEGREES = 10
SIMPLIFY_MIN_ELEMENTS = 15000


def _polygons_to_path(polys):
    """直接将互不相交的多边形列表写入单个 QPainterPath，避免冗余 union_all。"""
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.OddEvenFill)
    move_to = path.moveTo
    line_to = path.lineTo
    close_sub = path.closeSubpath
    for poly in polys:
        coords = list(poly.exterior.coords)
        if coords:
            move_to(coords[0][0], -coords[0][1])
            for cx, cy in coords[1:]:
                line_to(cx, -cy)
            close_sub()
        for ring in poly.interiors:
            coords = list(ring.coords)
            if coords:
                move_to(coords[0][0], -coords[0][1])
                for cx, cy in coords[1:]:
                    line_to(cx, -cy)
                close_sub()
    return path


class OnDemandCoastIndex:
    """按视口按需裁切并 LRU 缓存 10° 海岸分块，避免后台全图预切争抢 GIL。"""
    def __init__(self, land):
        parts = tuple(land.geoms) if land.geom_type == 'MultiPolygon' else (land,)
        self.parts = parts
        self.bounds = tuple(p.bounds for p in parts)
        self.index = STRtree(parts)
        self.tiles = OrderedDict()
        self.bytes_estimate = 0

    def get_tile(self, level, gx, gy):
        key = (level, gx, gy)
        cached = self.tiles.get(key)
        if cached is not None:
            self.tiles.move_to_end(key)
            return cached
        x = gx * TILE_DEGREES
        y = gy * TILE_DEGREES
        xmin, ymin, xmax, ymax = x - 1, y - 1, x + TILE_DEGREES + 1, min(90, y + TILE_DEGREES + 1)
        pad = box(xmin, ymin, xmax, ymax)
        candidates = self.index.query(pad, predicate='intersects')
        if not len(candidates):
            result = None
        else:
            polys = []
            for raw_i in candidates:
                i = int(raw_i)
                g = self.parts[i]
                bx0, by0, bx1, by1 = self.bounds[i]
                if bx0 >= xmin and bx1 <= xmax and by0 >= ymin and by1 <= ymax:
                    polys.append(g)
                    continue
                piece = clip_by_rect(g, xmin, ymin, xmax, ymax)
                if not piece.is_valid:
                    piece = g.intersection(pad)
                polys.extend(polygon_parts(piece))
            if level == 1:
                simplified = []
                for p in polys:
                    if p.area < 0.002:
                        continue
                    sp = simplify(p, 0.025, preserve_topology=False)
                    simplified.extend(polygon_parts(sp))
                polys = simplified
            if not polys:
                result = None
            else:
                fill = _polygons_to_path(polys)
                if fill.isEmpty():
                    result = None
                else:
                    rect = QRectF(x, -min(90, y + TILE_DEGREES), TILE_DEGREES, min(TILE_DEGREES, 90 - y))
                    result = (rect, fill)
                    self.bytes_estimate += fill.elementCount() * 24
        self.tiles[key] = result
        while self.bytes_estimate > LIMIT_BYTES and len(self.tiles) > 16:
            _, evicted = self.tiles.popitem(last=False)
            if evicted is not None:
                self.bytes_estimate -= evicted[1].elementCount() * 24
        return result


def build_lod0_path(land, cancelled=lambda: False):
    """为世界全览（LOD0）极速构建简化海岸路径（约 0.1~0.2s）。"""
    if cancelled():
        raise InterruptedError()
    parts = tuple(land.geoms) if land.geom_type == 'MultiPolygon' else (land,)
    if not parts:
        return None
    lod0_parts = [p for p in parts if p.area >= 0.02]
    if not lod0_parts:
        lod0_parts = list(parts)
    if cancelled():
        raise InterruptedError()
    lod0_geom = simplify(MultiPolygon(lod0_parts), 0.12, preserve_topology=False)
    return geometry_path(lod0_geom)


def _clip_tiles(land, cancelled=lambda: False, *, with_lod1=False):
    start = perf_counter()
    parts = tuple(land.geoms) if land.geom_type == 'MultiPolygon' else (land,)
    bounds = tuple(p.bounds for p in parts)
    index = STRtree(parts)
    tiles = []; lod1_tiles = []; size = 0
    for x in range(-180, 180, TILE_DEGREES):
        for y in range(-90, 90, TILE_DEGREES):
            if cancelled(): raise InterruptedError()
            # Padding is outside the clip; it preserves original curve joins and
            # antialiasing, rather than drawing the introduced rectangle edge.
            xmin, ymin, xmax, ymax = x - 1, y - 1, x + TILE_DEGREES + 1, min(90, y + TILE_DEGREES + 1)
            pad = box(xmin, ymin, xmax, ymax)
            candidates = index.query(pad, predicate='intersects')
            if not len(candidates): continue
            polys = []
            for raw_i in candidates:
                i = int(raw_i)
                g = parts[i]
                bx0, by0, bx1, by1 = bounds[i]
                # 完全落入当前带 padding 格子内的岛屿直接跳过几何裁切。
                if bx0 >= xmin and bx1 <= xmax and by0 >= ymin and by1 <= ymax:
                    polys.append(g)
                    continue
                piece = clip_by_rect(g, xmin, ymin, xmax, ymax)
                if not piece.is_valid:
                    piece = g.intersection(pad)
                polys.extend(polygon_parts(piece))
            if not polys: continue
            fill = _polygons_to_path(polys)
            if fill.isEmpty(): continue
            size += fill.elementCount()*24
            if size > LIMIT_BYTES: raise ValueError('精确海岸分块超过64MiB，保留原始绘制')
            rect = QRectF(x, -min(90, y+TILE_DEGREES), TILE_DEGREES, min(TILE_DEGREES, 90-y))
            tiles.append((rect, fill))
            if with_lod1:
                lod1_polys = []
                for p in polys:
                    if p.area < 0.0005:
                        continue
                    sp = simplify(p, 0.015, preserve_topology=False)
                    lod1_polys.extend(polygon_parts(sp))
                if lod1_polys:
                    l1_fill = _polygons_to_path(lod1_polys)
                    if not l1_fill.isEmpty():
                        lod1_tiles.append((rect, l1_fill))
    metrics = {'seconds': perf_counter()-start, 'tiles': len(tiles), 'path_bytes_estimate': size}
    if with_lod1:
        return tuple(tiles), tuple(lod1_tiles), metrics
    return tuple(tiles), metrics


def build_tiles(land, cancelled=lambda: False):
    return _clip_tiles(land, cancelled, with_lod1=False)


class CoastWorker(QThread):
    preview_ready = Signal(object)
    ready = Signal(object)
    failed = Signal(str)

    def __init__(self, land, source, parent, *, build_lods=False, preview=None):
        super().__init__(parent)
        self.preview = preview
        self.land = land; self.source = source; self.build_lods = build_lods; self.cancelled = Event()

    def run(self):
        try:
            start = perf_counter()
            land = self.land
            if land is None:
                if isinstance(self.source, dict):
                    # A previously visited ordinary dataset may retain its path
                    # after its tiled entry was evicted. Rebuild from that exact
                    # immutable source in this worker, never from guessed files.
                    from .political_geometry import PoliticalGeometry
                    engine = PoliticalGeometry(self.source)
                    shapes = []
                    for fid in self.source:
                        if self.cancelled.is_set(): raise InterruptedError()
                        shapes.append(engine.feature_geometry(fid))
                    land = union_all(shapes)
                else:
                    from .land_cache import load
                    land = load(self.source)
            if land is None: raise ValueError('精确海岸缓存不可用，保留原始绘制')
            if self.build_lods:
                # 仅构建极速 LOD0 路径（~0.15s）与空间索引，LOD1/LOD2 按视口懒裁切，避免长时间占用 GIL。
                lod0_path = self.preview if self.preview is not None else build_lod0_path(land, self.cancelled.is_set)
                if self.cancelled.is_set(): raise InterruptedError()
                tile_index = OnDemandCoastIndex(land)
                metrics = {
                    'seconds': perf_counter() - start,
                    'tiles': 0,
                    'path_bytes_estimate': (lod0_path.elementCount() * 24) if lod0_path is not None else 0,
                    'mode': 'on_demand',
                }
                if not self.cancelled.is_set():
                    self.ready.emit((None, metrics, lod0_path, tile_index))
            else:
                tiles, metrics = _clip_tiles(land, self.cancelled.is_set, with_lod1=False)
                if not self.cancelled.is_set():
                    self.ready.emit((tiles, metrics, None, None))
        except InterruptedError: pass
        except Exception as exc: self.failed.emit(str(exc))


class CoastItem(QGraphicsPathItem):
    def __init__(self):
        super().__init__()
        self.tiles = None
        self.lod0_path = None
        self.tile_index = None
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemUsesExtendedStyleOption)

    def boundingRect(self):
        # Cosmetic coast outlines are measured in pixels. Building a stroked
        # world polygon for Qt scene indexing is both expensive and inaccurate.
        return self.path().controlPointRect().adjusted(-1,-1,1,1)

    def shape(self):
        # Coast is passive. Land selection uses MapView's exact ADM1 index.
        return self.path()

    def _paint_tiles(self, painter, option, tiles):
        pen, brush = self.pen(), self.brush()
        exposed = option.exposedRect
        for rect, fill in tiles:
            if not exposed.intersects(rect):
                continue
            painter.save()
            painter.setClipRect(rect, Qt.ClipOperation.IntersectClip)
            # One fill+stroke call matches Qt's original edge compositing. The
            # artificial polygon edges are >=1 degree OUTSIDE this clip.
            painter.setPen(pen)
            painter.setBrush(brush)
            painter.drawPath(fill)
            painter.restore()

    def _paint_on_demand(self, painter, option, level):
        from math import floor, ceil
        exposed = option.exposedRect
        gx0 = max(-18, floor(exposed.left() / TILE_DEGREES))
        gx1 = min(17, ceil(exposed.right() / TILE_DEGREES) - 1)
        # 场景 y = -lat，故 lat_min = -exposed.bottom(), lat_max = -exposed.top()
        gy0 = max(-9, floor(-exposed.bottom() / TILE_DEGREES))
        gy1 = min(8, ceil(-exposed.top() / TILE_DEGREES) - 1)
        pen, brush = self.pen(), self.brush()
        for gx in range(gx0, gx1 + 1):
            for gy in range(gy0, gy1 + 1):
                entry = self.tile_index.get_tile(level, gx, gy)
                if entry is None:
                    continue
                rect, fill = entry
                if not exposed.intersects(rect):
                    continue
                painter.save()
                painter.setClipRect(rect, Qt.ClipOperation.IntersectClip)
                painter.setPen(pen)
                painter.setBrush(brush)
                painter.drawPath(fill)
                painter.restore()

    def paint(self, painter, option, widget=None):
        scale = abs(painter.worldTransform().m11())
        view = getattr(self, 'view', None)
        lod_level = view.lod.level if view is not None and getattr(view, 'lod', None) is not None else None
        # 仅用于大数据集屏幕显示；PNG 导出走 lod.paint() 直接读取 self.path()（原始精确路径）。
        # A freshly opened project can inherit a close zoom. Until the
        # spatial index arrives, avoid stroking the entire coast per tile.
        warming = self.tile_index is None and self.tiles is None
        if (lod_level == 0 or warming) and self.lod0_path is not None:
            pen = self.pen()
            if warming:
                pen.setWidthF(min(pen.widthF(), .9))
            painter.setPen(pen)
            painter.setBrush(self.brush())
            painter.drawPath(self.lod0_path)
            return
        if self.tile_index is not None and scale >= 1:
            self._paint_on_demand(painter, option, 1 if lod_level == 1 else 2)
            return
        if self.tiles is None or scale < 1:
            # A freshly promoted ordinary project may have a prepared exact
            # path but no Shapely land object available for a coarse preview.
            # Keep the cold fallback on Qt's cosmetic hairline rasterizer.
            if warming and self.path().elementCount() >= 100000:
                pen = self.pen()
                pen.setWidthF(min(pen.widthF(), .9))
                painter.setPen(pen)
                painter.setBrush(self.brush())
                painter.drawPath(self.path())
                return
            return super().paint(painter, option, widget)
        self._paint_tiles(painter, option, self.tiles)


class CoastOverlay:
    def __init__(self, lod):
        self.lod = lod; self.worker = None; self.request = None; self.applied = None
        self.metrics = {}; self.disposed = False; self.error = None

    def ensure(self, key, land, source, anchor):
        if self.disposed or key == self.request: return
        self.request = key
        self.anchor = anchor  # Keep identity keys alive until their cache is evicted.
        item = self.lod.items.get('coast')
        if item:
            item.tiles = None
            item.lod0_path = None
            item.tile_index = None
        if self.worker:
            self.worker.cancelled.set()
        use_lods = bool(anchor is not None and anchor.elementCount() >= SIMPLIFY_MIN_ELEMENTS)
        self.pending = (key, land, source, use_lods)
        if self.worker is None: self.start()

    def start(self):
        key, land, source, use_lods = self.pending
        if key in _CACHE:
            _CACHE.move_to_end(key); self.publish(key, _CACHE[key][0]); return
        # Cold project switch: avoid replaying the exact 400k-point coast in
        # every root tile while the spatial index is still being built.
        preview = None
        item = self.lod.items.get('coast')
        if (item is not None and use_lods and land is not None
                and key[0] == 'cow' and self.lod.view.tile_engine.active()):
            preview = build_lod0_path(land)
            if preview is not None and not preview.isEmpty():
                item.lod0_path = QPainterPath(preview)
        worker = CoastWorker(land, source, self.lod.view, build_lods=use_lods, preview=preview)
        self.worker = worker
        window = self.lod.view.window()
        if hasattr(window, 'statusBar'):
            window.statusBar().showMessage('正在后台准备显示缓存；完成前保留原始矢量绘制…')
        def on_ready(result):
            if not worker.cancelled.is_set() and not self.disposed:
                self.publish(key, result)
        def failed(message):
            self.error = message
            if not self.disposed and hasattr(window, 'statusBar'):
                window.statusBar().showMessage('显示缓存未启用，已保留原始绘制：'+message, 8000)
        def finished():
            if self.worker is worker:
                self.worker = None
            for sig, slot in getattr(worker, '_connections', ()):
                try: sig.disconnect(slot)
                except (RuntimeError, TypeError): pass
            worker._connections = ()
            worker.deleteLater()
            if not self.disposed and self.request is not None and (worker.cancelled.is_set() or self.request != key): self.start()
        worker._connections = ((worker.ready, on_ready), (worker.failed, failed), (worker.finished, finished))
        worker.ready.connect(on_ready)
        worker.failed.connect(failed)
        worker.finished.connect(finished); worker.start()

    def publish(self, key, result):
        if self.disposed or key != self.request: return
        tiles, metrics = result[0], result[1]
        lod0_path = result[2] if len(result) > 2 else None
        tile_index = result[3] if len(result) > 3 else None
        _CACHE[key] = (result, self.anchor); _CACHE.move_to_end(key)
        while len(_CACHE)>2 or sum(v[0][1]['path_bytes_estimate'] for v in _CACHE.values())>LIMIT_BYTES:
            _CACHE.popitem(last=False)
        self.metrics = dict(metrics); self.applied = key
        item = self.lod.items.get('coast')
        if item:
            item.tiles = tiles
            item.lod0_path = lod0_path
            item.tile_index = tile_index
            item.update()
        tile_engine = getattr(self.lod.view, 'tile_engine', None)
        if tile_engine is not None and tile_engine.active():
            tile_engine.invalidate_all()
            self.lod.view.viewport().update()
        window = self.lod.view.window()
        if hasattr(window, 'statusBar'):
            window.statusBar().showMessage('地图显示缓存已就绪', 4000)

    def clear(self):
        self.request = self.applied = None
        if self.worker: self.worker.cancelled.set()

    def stop(self):
        self.disposed = True
        self.request = None
        worker = self.worker
        if worker is not None:
            worker.cancelled.set()
            for sig, slot in getattr(worker, '_connections', ()):
                try: sig.disconnect(slot)
                except (RuntimeError, TypeError): pass
            worker._connections = ()
            worker.wait()
            if self.worker is worker:
                self.worker = None
            worker.deleteLater()
