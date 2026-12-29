"""2D 多级光栅瓦片金字塔渲染引擎。

设计原则：
- 仅负责屏幕加速显示；不修改源几何、鼠标命中索引（STRtree）、业务状态或 PNG 导出。
- 静态底图（海洋、海岸、国家填充、国界、行政区/地区/视觉聚合边界）按 512x512 物理像素分块缓存。
- 动态覆盖层（选区高亮、画笔即时预览、国名位图标签、手绘红线/切割预览、参考图）每帧直接以极轻开销叠画在瓦片之上。
- 帧预算渐进补片 + 父/子级即时降级兜底，减少拖拽、缩放及跨 LOD 切换时的同步绘制。
"""
from collections import OrderedDict
from math import ceil, floor, log2
from time import perf_counter

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QStyleOptionGraphicsItem
from shapely.geometry import box

TILE_SIZE = 512
MIN_ZOOM_LEVEL = 0
MAX_ZOOM_LEVEL = 8
DEFAULT_CACHE_BYTES = 192 * 1024 * 1024
MIN_FEATURES_FOR_TILING = 200
_BUILTIN_LAYER_TAGS = frozenset({
    'STATIC_GEOGRAPHY', 'ADM0', 'ADM1', 'LOD', 'POLITICAL', 'REGION', 'REFERENCE', 'READ_ONLY_CONTEXT',
})


def tile_degrees(z: int) -> float:
    return 180.0 / (1 << z)


def tile_grid_size(z: int) -> tuple[int, int]:
    rows = 1 << z
    return rows * 2, rows


def tile_scene_rect(z: int, tx: int, ty: int) -> QRectF:
    deg = tile_degrees(z)
    return QRectF(-180.0 + tx * deg, -90.0 + ty * deg, deg, deg)


def choose_zoom_level(px_per_deg: float) -> int:
    if px_per_deg <= 0:
        return MIN_ZOOM_LEVEL
    base_density = TILE_SIZE / 180.0  # z=0 时的像素/度（约 2.844）
    ratio = px_per_deg / base_density
    if ratio <= 1.0:
        return MIN_ZOOM_LEVEL
    z = ceil(log2(ratio) - 0.15)
    return max(MIN_ZOOM_LEVEL, min(MAX_ZOOM_LEVEL, z))


def fitted_zoom(density, width_deg, height_deg, budget, bytes_per_tile):
    """Stable worst-case footprint, independent of sub-tile camera offsets."""
    z = choose_zoom_level(density)
    while z > MIN_ZOOM_LEVEL:
        deg = tile_degrees(z)
        cols, rows = tile_grid_size(z)
        nx = min(cols, 1+ceil(width_deg/deg))
        ny = min(rows, 1+ceil(height_deg/deg))
        if nx * ny * bytes_per_tile <= budget:
            break
        z -= 1
    return z


def political_bytes(pm):
    return (pm.width() * pm.height() * 4 + getattr(pm, 'outline_bytes', 0)
            + getattr(pm, 'edge_bytes', 0))


def attach_outlines(pm, image):
    # Keep the two political passes in the same LRU entry/fallback. Empty sea
    # tiles need no second bitmap. Cropping avoids paying for unused margins.
    import numpy as np
    pixels = np.frombuffer(image.constBits(), dtype=np.uint32).reshape(TILE_SIZE, TILE_SIZE)
    rows = np.flatnonzero(pixels.any(axis=1))
    if not rows.size:
        return
    cols = np.flatnonzero(pixels.any(axis=0))
    x, y = int(cols[0]), int(rows[0])
    width, height = int(cols[-1])-x+1, int(rows[-1])-y+1
    pm.outlines = (QRectF(x,y,width,height), QPixmap.fromImage(image.copy(x,y,width,height)))
    pm.outline_bytes = width * height * 4


class MapTileEngine:
    """面向 MapView 的按需多级瓦片金字塔渲染器。"""

    def __init__(self, view):
        self.view = view
        from .border_shade import BorderShade
        self.shade = BorderShade(self)
        self.enabled = True
        self.min_features = MIN_FEATURES_FOR_TILING
        self.max_bytes = DEFAULT_CACHE_BYTES
        self.version = 1
        # cache: key=(version, lod_level, display_mode, region_mode, below_reference, z, tx, ty) -> QPixmap
        self.cache: OrderedDict[tuple, QPixmap] = OrderedDict()
        # fallback_by_coord: (z, tx, ty) -> (key, QPixmap)，用于在编辑失效/切 LOD 期间瞬时兜底防白屏
        self._coord_fallback: dict[tuple[int, int, int], tuple[tuple, QPixmap]] = {}
        # _stale_fallback: 局部切帧失效时的预算受控临时兜底（严格计入 bytes_used，新瓦片写入或 trim 时立即释放）
        self._stale_fallback: OrderedDict[tuple[int, int, int], tuple[tuple, QPixmap]] = OrderedDict()
        self.bytes_used = 0
        self._pending_keys: list[tuple] = []
        self._pending_set: set[tuple] = set()
        self._warmed_version = 0
        self._pump_timer = QTimer(view)
        self._pump_timer.setSingleShot(True)
        self._pump_timer.setInterval(1)
        self._pump_timer.timeout.connect(self._pump_pending)
        self.stats = {
            'hits': 0,
            'misses': 0,
            'removed': 0,
            'renders': 0,
            'fallbacks': 0,
            'invalidations': 0,
            'rect_invalidations': 0,
            'paint_calls': 0,
        }

    def _has_visible_context(self) -> bool:
        ctx = getattr(self.view, 'context', None)
        if ctx is None or not ctx.items:
            return False
        for key in ctx.items:
            if ctx.visibility.get(key, False) and (ctx.custom_active if key == 'modern' else not ctx.custom_active):
                return True
        return False

    def _has_visible_below_reference(self) -> bool:
        refs = getattr(self.view, 'references', None)
        if refs is None or not refs.layers:
            return False
        for layer in refs.layers:
            if layer.stack == 'below':
                it = refs.items.get(layer.layer_id)
                if it is not None and it.isVisible():
                    return True
        return False

    def active(self) -> bool:
        """大地图且无双层历史上下文叠加时启用瓦片引擎。"""
        if not self.enabled:
            return False
        layer = self.view.layers.get('ADM1')
        if layer is None or not layer.ready or not layer.visible:
            return False
        if len(layer.features) < self.min_features:
            return False
        if self.view.political.project is None:
            return False
        if self._has_visible_context():
            return False
        return True

    def clear(self):
        self.shade.index = None
        self.shade.visible.clear()
        self.shade.deferred.clear()
        self.shade._grid = None
        self.shade.cancel()
        self._pump_timer.stop()
        self.cache.clear()
        self._coord_fallback.clear()
        self._stale_fallback.clear()
        self._pending_keys.clear()
        self._pending_set.clear()
        self.bytes_used = 0
        self.version += 1

    def invalidate_all(self, *, keep_fallback: bool = True):
        """数据或全局显示变更后递增版本；默认保留旧瓦片作为几毫秒过渡兜底防止闪烁。"""
        self.shade.cancel()
        self._pump_timer.stop()
        self.version += 1
        self._pending_keys.clear()
        self._pending_set.clear()
        self.stats['invalidations'] += 1
        if not keep_fallback:
            self.cache.clear()
            self._coord_fallback.clear()
            self._stale_fallback.clear()
            self.bytes_used = 0

    def invalidate_rects(self, scene_rects, *, keep_fallback: bool = False):
        """按多个离散脏矩形精准作废相交瓦片，避免跨大洲变动合并成一个巨框导致全屏重绘。"""
        rects = [r for r in scene_rects if r is not None and not r.isEmpty()]
        if not rects:
            return
        self.stats['rect_invalidations'] += 1
        def changed(key):
            rect = tile_scene_rect(*key[5:])
            # Neighbouring masks sample a halo across a tile edge.
            if getattr(self.cache.get(key), 'edge_radius', None):
                margin = rect.width()*42/TILE_SIZE
                rect = rect.adjusted(-margin,-margin,margin,margin)
            return any(rect.intersects(r) for r in rects)
        self._discard_matching(changed, keep_fallback=keep_fallback)

    def invalidate_rect(self, scene_rect: QRectF, *, keep_fallback: bool = False):
        """局部编辑（涂色/小范围修改）后，仅作废与脏区域相交的瓦片。"""
        if scene_rect is None or scene_rect.isEmpty():
            return
        self.invalidate_rects((scene_rect,), keep_fallback=keep_fallback)

    def invalidate_aggregation(self):
        """Only LOD1 embeds visual clusters. Keep other levels hot."""
        self._discard_matching(lambda key: key[1] == 1)

    def _discard_matching(self, matches, *, keep_fallback: bool = False):
        to_remove = [key for key in self.cache if matches(key)]
        self.stats['removed'] += len(to_remove)
        for key in to_remove:
            pm = self.cache.pop(key)
            coord = key[5:]
            fallback = self._coord_fallback.get(coord)
            if fallback and fallback[0] == key:
                del self._coord_fallback[coord]
            if keep_fallback:
                old_stale = self._stale_fallback.pop(coord, None)
                if old_stale is not None:
                    self.bytes_used -= political_bytes(old_stale[1])
                self._stale_fallback[coord] = (key, pm)
            else:
                self.bytes_used -= political_bytes(pm)
        if not keep_fallback and self._stale_fallback:
            for coord in [c for c, (k, _) in self._stale_fallback.items() if matches(k)]:
                _, spm = self._stale_fallback.pop(coord)
                self.bytes_used -= political_bytes(spm)
        if self._pending_keys:
            self._pending_keys = [k for k in self._pending_keys if not matches(k)]
            self._pending_set = set(self._pending_keys)
            if not self._pending_keys:
                self._pump_timer.stop()

    def _put_tile(self, key: tuple, pixmap: QPixmap):
        old = self.cache.pop(key, None)
        if old is not None:
            self.bytes_used -= political_bytes(old)
        z, tx, ty = key[5], key[6], key[7]
        stale = self._stale_fallback.pop((z, tx, ty), None)
        if stale is not None:
            self.bytes_used -= political_bytes(stale[1])
        self.cache[key] = pixmap
        self.bytes_used += political_bytes(pixmap)
        self._coord_fallback[(z, tx, ty)] = (key, pixmap)
        self.trim()

    @property
    def total_bytes(self):
        hydro = getattr(self.view, 'hydro', None)
        terrain = getattr(self.view, 'terrain', None)
        ocean = getattr(self.view, 'ocean', None)
        return (self.bytes_used + (hydro.tiles.bytes_used if hydro else 0)
                + (terrain.tiles.bytes_used if terrain else 0)
                + (ocean.tiles.bytes_used if ocean else 0))

    def trim(self):
        hydro = getattr(self.view, 'hydro', None)
        if hydro:
            hydro.tiles.trim()
        for name in ('ocean', 'terrain'):
            layer = getattr(self.view, name, None)
            if layer and layer.tiles.cache:
                over = self.total_bytes - self.max_bytes
                if over > 0 and not layer.intersects_view():
                    layer.tiles.trim(layer.tiles.bytes_used - over)
                else:
                    layer.tiles.trim()
        while self.total_bytes > self.max_bytes and (self._stale_fallback or self.cache):
            if self._stale_fallback:
                _, (_, spm) = self._stale_fallback.popitem(last=False)
                self.bytes_used -= political_bytes(spm)
                continue
            evicted_key = next(iter(self.cache))
            if evicted_key in self.shade.visible:
                # Cold entries first, then optional masks. Never evict a visible
                # political tile just to fit its tint and create a refill loop.
                cold = next((k for k in self.cache if k not in self.shade.visible), None)
                if cold is not None:
                    evicted_key = cold
                elif self.shade.reclaim():
                    continue
            evicted_pm = self.cache.pop(evicted_key)
            self.bytes_used -= political_bytes(evicted_pm)
            coord = (evicted_key[5], evicted_key[6], evicted_key[7])
            fb = self._coord_fallback.get(coord)
            if fb is not None and fb[0] == evicted_key:
                self._coord_fallback.pop(coord, None)

    def _state_prefix(self) -> tuple:
        lod = self.view.lod
        lod_level = lod.level if lod.active() else -1
        below_reference = self._has_visible_below_reference()
        return (self.version, lod_level, self.view.display_mode, self.view.region_mode, below_reference)

    def _find_fallback(self, prefix: tuple, z: int, tx: int, ty: int):
        """查找可用兜底瓦片：优先同状态父级，其次旧版本同坐标或父级，避免任何白屏。"""
        # 1. 同状态向上查找父级（最多 4 级，最后兜底 z=1/z=0）
        cur_tx, cur_ty = tx, ty
        for pz in range(z - 1, MIN_ZOOM_LEVEL - 1, -1):
            cur_tx //= 2
            cur_ty //= 2
            pkey = (*prefix, pz, cur_tx, cur_ty)
            pm = self.cache.get(pkey)
            if pm is not None:
                return pm, tile_scene_rect(pz, cur_tx, cur_ty)
        # 2. 任意版本/LOD 的同坐标瓦片（用于切 LOD 或刚编辑完的瞬时过渡）
        fb = self._coord_fallback.get((z, tx, ty)) or self._stale_fallback.get((z, tx, ty))
        if fb is not None and fb[0][2:5] == prefix[2:5]:
            return fb[1], tile_scene_rect(z, tx, ty)
        # 3. 任意版本/LOD 的父级瓦片
        cur_tx, cur_ty = tx, ty
        for pz in range(z - 1, MIN_ZOOM_LEVEL - 1, -1):
            cur_tx //= 2
            cur_ty //= 2
            fb = self._coord_fallback.get((pz, cur_tx, cur_ty)) or self._stale_fallback.get((pz, cur_tx, cur_ty))
            if fb is not None and fb[0][2:5] == prefix[2:5]:
                return fb[1], tile_scene_rect(pz, cur_tx, cur_ty)
        return None, None

    def _render_tile(self, key: tuple) -> QPixmap:
        _, lod_level, display_mode, region_mode, _, z, tx, ty = key
        rect = tile_scene_rect(z, tx, ty)
        scale = TILE_SIZE / rect.width()
        margin = 3.0 / scale
        query_rect = rect.adjusted(-margin, -margin, margin, margin)

        pm = QPixmap(TILE_SIZE, TILE_SIZE)
        # Only cache land here. The viewport already supplies the sea colour.
        # Ocean toggles and intensity then share all political fallback tiles.
        pm.fill(Qt.GlobalColor.transparent)
        lines = QImage(TILE_SIZE, TILE_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
        lines.fill(0)
        outline = QPainter(lines)
        painter = QPainter(pm)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setTransform(QTransform(scale, 0.0, 0.0, scale, -rect.left() * scale, -rect.top() * scale))
            outline.setRenderHint(QPainter.RenderHint.Antialiasing)
            outline.setTransform(painter.transform())
            outline.setBrush(Qt.BrushStyle.NoBrush)
            option = QStyleOptionGraphicsItem()
            option.exposedRect = query_rect

            view = self.view
            lod = view.lod
            lod_active = lod_level >= 0 and lod.active()

            if lod_active:
                self._paint_lod_tile(painter, outline, option, query_rect, lod_level)
            else:
                self._paint_non_lod_tile(painter, outline, query_rect, display_mode, region_mode)
        finally:
            painter.end()
            outline.end()
        attach_outlines(pm, lines)

        self.stats['renders'] += 1
        return pm

    def _paint_lod_tile(self, painter: QPainter, outline: QPainter, option: QStyleOptionGraphicsItem, query_rect: QRectF, lod_level: int):
        view = self.view
        lod = view.lod
        # 1. 海岸/陆地底图（复用 CoastItem 的 LOD0 简化路径与 10° 按需空间索引）
        coast = lod.items.get('coast')
        if coast is not None:
            saved_level = lod.policy.level
            lod.policy.level = lod_level
            try:
                coast.paint(painter, option, None)
            finally:
                lod.policy.level = saved_level

        # 2. 填充层：LOD0/LOD1 画合并后的国家填充；LOD2 用 STRtree 只画相交的精细行政区
        if lod_level == 2:
            layer = view.layers.get('ADM1')
            if layer is not None and layer.visible and layer.ready:
                qbox = box(query_rect.left(), query_rect.top(), query_rect.right(), query_rect.bottom())
                items = sorted(view.query_items(layer, qbox), key=lambda i: i.data(3) or 0)
                painter.setPen(Qt.PenStyle.NoPen)
                outline.setPen(lod.fine_pen)
                last_fid = None
                for item in items:
                    if not query_rect.intersects(item.boundingRect()):
                        continue
                    fid = item.data(0)
                    if fid != last_fid:
                        color = view.feature_fill(layer.style,layer.features[fid])
                        painter.setBrush(QColor(color))
                        last_fid = fid
                    path = item.path()
                    painter.drawPath(path)
                    outline.drawPath(path)
                # COW 工作区未分组地块的单元边界线，直接复用刚查出的相交地块，无需遍历 4600 个 unit 图元
                project = view.political.project
                if project is not None and project.custom_features is not None and project.cow is not None:
                    grouped = lod.grouped
                    outline.setPen(lod.unit_pen)
                    for item in items:
                        if item.data(0) not in grouped and query_rect.intersects(item.boundingRect()):
                            outline.drawPath(item.path())
        else:
            saved_level = lod.policy.level
            lod.policy.level = lod_level
            try:
                for key, item in lod.items.items():
                    if not key.startswith('country:'):
                        continue
                    if query_rect.intersects(item.boundingRect()):
                        item.paint(painter, option, None)
            finally:
                lod.policy.level = saved_level

        # 3. 地区边界与 LOD1 视觉聚合边界
        if lod_level >= 1:
            regions_item = lod.items.get('regions')
            if regions_item is not None and not regions_item.path().isEmpty() and query_rect.intersects(regions_item.boundingRect()):
                outline.setPen(regions_item.pen())
                outline.setBrush(Qt.BrushStyle.NoBrush)
                outline.drawPath(regions_item.path())
        if lod_level == 1 and lod.aggregation.applied is not None and lod.aggregation.has_items:
            outline.setPen(lod.unit_pen)
            outline.setBrush(Qt.BrushStyle.NoBrush)
            for key, item in lod.items.items():
                if key.startswith('aggregate:') and query_rect.intersects(item.boundingRect()):
                    outline.drawPath(item.path())

        # 4. 国家政治边界（复用 BorderLODItem 的微岛过滤与 10° 按需裁线）
        saved_level = lod.policy.level
        lod.policy.level = lod_level
        try:
            for key, item in lod.items.items():
                if not key.startswith('border:'):
                    continue
                if query_rect.intersects(item.boundingRect()):
                    item.paint(outline, option, None)
        finally:
            lod.policy.level = saved_level

    def _paint_non_lod_tile(self, painter: QPainter, outline: QPainter, query_rect: QRectF, display_mode: str, region_mode: bool):
        view = self.view
        political = view.political_appearance()
        for layer_id in ('ADM0', 'ADM1'):
            layer = view.layers.get(layer_id)
            if layer is None or not layer.visible or not layer.ready:
                continue
            pen = QPen(Qt.PenStyle.NoPen) if political else QPen(QColor(view.theme.fine), 0.55 if layer_id == 'ADM1' else 0.7)
            pen.setCosmetic(True)
            if layer_id == 'ADM1':
                qbox = box(query_rect.left(), query_rect.top(), query_rect.right(), query_rect.bottom())
                items = sorted(view.query_items(layer, qbox), key=lambda i: i.data(3) or 0)
                for item in items:
                    if not query_rect.intersects(item.boundingRect()):
                        continue
                    fid = item.data(0)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(view.feature_fill(layer.style,layer.features[fid])))
                    path = item.path()
                    painter.drawPath(path)
                    if not political and not (region_mode and fid in view.region_overlay.members):
                        outline.setPen(pen)
                        outline.drawPath(path)
            else:
                painter.setPen(pen)
                for fid, items in layer.items.items():
                    color = view.theme.land if political else view.feature_fill(layer.style,layer.features[fid])
                    painter.setBrush(QColor(color))
                    for item in items:
                        if query_rect.intersects(item.boundingRect()):
                            painter.drawPath(item.path())
        overlay = view.political
        if political and overlay.active():
            painter.setPen(Qt.PenStyle.NoPen)
            for cid, path in overlay.paths.items():
                if query_rect.intersects(path.boundingRect()):
                    painter.setBrush(QColor(overlay.project.map_color(cid,view.display_mode=='faction')))
                    painter.drawPath(path)
            if not overlay.border_item.path().isEmpty():
                outline.setPen(overlay.border_item.pen())
                outline.drawPath(overlay.border_item.path())
        if region_mode:
            view.region_overlay.paint(outline)

    def _enqueue_missing(self, keys: list[tuple]):
        added = False
        for k in keys:
            if k not in self._pending_set:
                self._pending_set.add(k)
                self._pending_keys.append(k)
                added = True
        if added and not self._pump_timer.isActive():
            self._pump_timer.start(48 if self.view._render_interacting else 1)

    def resume_detail(self):
        # During motion use resident parents. Do not charge the next input
        # event for a burst of fine coast tiles. Resume promptly on release.
        if self._pending_keys:
            self._pump_timer.start(1)

    def warm_root_tiles(self):
        """在空闲时预热 z=1 的 8 块世界瓦片，确保任何角落都有高清父级兜底。"""
        if not self.active() or self._warmed_version == self.version:
            return
        self._warmed_version = self.version
        prefix = (self.version, 0 if self.view.lod.active() else -1,
                  self.view.display_mode, self.view.region_mode, self._has_visible_below_reference())
        cols, rows = tile_grid_size(1)
        missing = []
        for tx in range(cols):
            for ty in range(rows):
                k = (*prefix, 1, tx, ty)
                if k not in self.cache:
                    missing.append(k)
        if missing:
            self._enqueue_missing(missing)

    def _screen_zoom(self):
        # Reserve room for both political passes even during a layer toggle.
        viewport = self.view.viewport()
        scale = max(1e-9, abs(self.view.viewportTransform().m11()))
        budget = self.max_bytes - self.view.hydro.tiles.budget
        for layer in (self.view.terrain, self.view.ocean):
            if layer.intersects_view():
                budget -= layer.tiles.budget
        # The optional border tint must never lower political resolution.
        # Cropped masks yield to visible fills and outlines in trim().
        return fitted_zoom(scale * viewport.devicePixelRatioF(), viewport.width()/scale,
                           viewport.height()/scale, budget, 2*TILE_SIZE**2*4)

    def _pump_pending(self):
        """按 10ms 帧预算渐进补齐视口高清瓦片，补完立即局部刷新，不阻塞用户输入。"""
        if not self.active() or not self._pending_keys:
            self._pending_keys.clear()
            self._pending_set.clear()
            return
        prefix = self._state_prefix()
        # Drop obsolete queued work after rapid zoom and display changes.
        zoom = self._screen_zoom()
        deadline = perf_counter() + 0.010
        updated_current = False
        while self._pending_keys and perf_counter() < deadline:
            key = self._pending_keys.pop(0)
            self._pending_set.discard(key)
            if key[0] != self.version or key[2:5] != prefix[2:5]:
                continue
            if key[5] != 1 and (key[1] != prefix[1] or key[5] != zoom):
                continue
            if key in self.cache:
                continue
            pm = self._render_tile(key)
            self._put_tile(key, pm)
            if key[:5] == prefix:
                updated_current = True
        if updated_current:
            self.view.viewport().update()
        if self._pending_keys:
            self._pump_timer.start(48 if self.view._render_interacting else 1)

    def _paint_dynamic_overlays(self, painter: QPainter, transform: QTransform, visible_scene: QRectF):
        """把所有高频交互覆盖层（参考图、画笔预览、选中高亮、国名位图、手绘红线）实时叠在瓦片上。"""
        view = self.view
        # 1. above 参考图
        refs = getattr(view, 'references', None)
        if refs is not None and refs.layers:
            painter.save()
            painter.setTransform(transform)
            refs.paint(painter, 'above')
            painter.restore()

        # 2. 画笔/橡皮擦即时预览（0 延迟反馈，不失效瓦片）
        preview_ids = getattr(view, '_stroke_preview_ids', None)
        layer = view.layers.get('ADM1')
        if preview_ids and layer is not None and layer.visible:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setTransform(transform)
            pen = QPen(view.lod.highlight_pen)
            pen.setWidthF(1.0)
            painter.setPen(pen)
            painter.setBrush(QColor('#aaffdf92'))
            dirty = painter.clipBoundingRect().adjusted(-.2,-.2,.2,.2)
            for fid in preview_ids:
                items = layer.items.get(fid)
                if not items:
                    continue
                for item in items:
                    if dirty.intersects(item.boundingRect()):
                        painter.drawPath(item.path())
            painter.restore()

        # 3. 选区高亮（地块与 Region）
        if view.selected_ids and layer is not None and layer.visible:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setTransform(transform)
            painter.setBrush(QColor('#e6bc68'))
            painter.setPen(view.lod.highlight_pen)
            grouped = view.lod.grouped if view.region_mode and view.lod.active() else ()
            for fid in view.selected_ids:
                if fid in preview_ids or fid in grouped:
                    continue
                for item in layer.items.get(fid, ()):
                    if visible_scene.intersects(item.boundingRect()):
                        painter.drawPath(item.path())
            if view.region_mode and view.lod.active():
                sel_item = view.lod.items.get('selected')
                if sel_item is not None and not sel_item.path().isEmpty() and visible_scene.intersects(sel_item.boundingRect()):
                    painter.drawPath(sel_item.path())
            painter.restore()

        # 4. 国名标签：fixed 模式直接按地理变换绘制分级位图缓存的固定国名；其余模式沿用屏幕 DPI 位图缓存
        if view.political.label_band() == 'fixed':
            fixed_items = view.political.fixed_label_items
            if fixed_items:
                option = QStyleOptionGraphicsItem()
                interacting = bool(getattr(view, '_render_interacting', False))
                for item in fixed_items.values():
                    if not item.isVisible():
                        continue
                    if not visible_scene.intersects(item.sceneBoundingRect()):
                        continue
                    item.setData(3, interacting)
                    painter.save()
                    painter.setTransform(item.sceneTransform() * transform)
                    item.paint(painter, option, None)
                    painter.restore()
        else:
            labels = view.political.label_items
            if labels:
                option = QStyleOptionGraphicsItem()
                for item in labels.values():
                    if not item.isVisible():
                        continue
                    pos = transform.map(item.pos())
                    painter.save()
                    painter.translate(pos)
                    item.paint(painter, option, None)
                    painter.restore()

        # 5. 其他高 Z 临时工具覆盖层（手绘切割红线、橙色预览、提取预览等）
        # 必须使用 IntersectsItemBoundingRect，避免 Qt 对 41 万点海岸路径做精确 shape 相交（否则耗时 ~190ms）！
        extras = []
        for item in view.scene().items(visible_scene, Qt.ItemSelectionMode.IntersectsItemBoundingRect):
            if not item.isVisible():
                continue
            tag = item.data(1)
            if tag in _BUILTIN_LAYER_TAGS:
                continue
            extras.append(item)
        if extras:
            extras.sort(key=lambda i: i.zValue())
            option = QStyleOptionGraphicsItem()
            for item in extras:
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                if item.flags() & item.GraphicsItemFlag.ItemIgnoresTransformations:
                    pos = transform.map(item.pos())
                    painter.translate(pos)
                else:
                    painter.setTransform(item.sceneTransform() * transform)
                item.paint(painter, option, None)
                painter.restore()

    def paint(self, event) -> bool:
        """若瓦片引擎处于激活态则接管视口绘制并返回 True，否则返回 False 交回 QGraphicsView。"""
        if not self.active():
            return False
        self.stats['paint_calls'] += 1
        view = self.view
        viewport = view.viewport()
        transform = view.viewportTransform()
        z = self._screen_zoom()
        cols, rows = tile_grid_size(z)
        deg = tile_degrees(z)
        prefix = self._state_prefix()
        below_reference = prefix[4]

        visible_scene = view.mapToScene(viewport.rect()).boundingRect()
        tx0 = max(0, floor((visible_scene.left() + 180.0) / deg))
        tx1 = min(cols - 1, ceil((visible_scene.right() + 180.0) / deg) - 1)
        ty0 = max(0, floor((visible_scene.top() + 90.0) / deg))
        ty1 = min(rows - 1, ceil((visible_scene.bottom() + 90.0) / deg) - 1)

        painter = QPainter(viewport)
        try:
            dirty = event.region()
            painter.setClipRegion(dirty)
            partial = not dirty.boundingRect().contains(viewport.rect())
            painter.fillRect(viewport.rect(), view.backgroundBrush())

            # Bathymetry is behind both reference stacks and all land.
            if view.ocean.active or below_reference:
                painter.save()
                painter.setTransform(transform)
                if view.ocean.active:
                    view.ocean.tiles.paint(painter, visible_scene)
                if below_reference:
                    view.references.paint(painter, 'below')
                painter.restore()

            # 交互态（拖动/滚轮）只要有父/子级兜底瓦片就直接贴图（2~4ms），新瓦片交由空闲微任务补齐；
            # 静止态给 12ms 预算当场补齐屏幕中央高清瓦片。
            interacting = bool(getattr(view, '_render_interacting', False))
            deadline = perf_counter() + (0.0 if interacting else 0.012)
            missing_for_later = []

            painter.save()
            painter.setTransform(transform)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

            # 按距视口中心从近到远排序，优先渲染屏幕正中央瓦片
            cx, cy = visible_scene.center().x(), visible_scene.center().y()
            coords = [(tx, ty) for tx in range(tx0, tx1 + 1) for ty in range(ty0, ty1 + 1)]
            coords.sort(key=lambda c: (-180.0 + (c[0] + 0.5) * deg - cx) ** 2 + (-90.0 + (c[1] + 0.5) * deg - cy) ** 2)

            self.shade.set_view(prefix, z, tx0, tx1, ty0, ty1, coords)
            src_full = QRectF(0.0, 0.0, TILE_SIZE, TILE_SIZE)
            outlines = []
            shadows = []
            shade = self.shade if self.shade.active and visible_scene.intersects(self.shade.extent) else None

            def draw_fill(target, pm, src, key, core, fallback=False):
                painter.drawPixmap(target, pm, src)
                if shade is not None:
                    if not fallback:
                        shade.request(key,pm,core)
                    if getattr(pm,'edge_shadow',None):
                        shadows.append((core,pm,src))
                layer = getattr(pm, 'outlines', None)
                if layer is None:
                    return
                bounds, lines = layer
                part = bounds.intersected(src)
                if part.isEmpty():
                    return
                ratio = target.width() / src.width()
                dest = QRectF(target.x()+(part.x()-src.x())*ratio,
                              target.y()+(part.y()-src.y())*ratio,
                              part.width()*ratio,part.height()*ratio)
                outlines.append((dest,lines,part.translated(-bounds.x(),-bounds.y())))

            # 0.35 逻辑像素重叠，消除非整数缩放下相邻瓦片的亚像素抗锯齿微缝
            overlap = 0.35 / max(1e-6, abs(transform.m11()))
            for tx, ty in coords:
                key = (*prefix, z, tx, ty)
                t_rect = tile_scene_rect(z, tx, ty)
                draw_rect = t_rect.adjusted(-overlap, -overlap, overlap, overlap)
                if partial and not dirty.intersects(transform.mapRect(draw_rect).toAlignedRect()):
                    continue
                pm = self.cache.get(key)
                if pm is not None:
                    self.cache.move_to_end(key)
                    self.stats['hits'] += 1
                    draw_fill(draw_rect, pm, src_full, key, t_rect)
                    continue
                self.stats['misses'] += 1
                if perf_counter() < deadline:
                    pm = self._render_tile(key)
                    self._put_tile(key, pm)
                    draw_fill(draw_rect, pm, src_full, key, t_rect)
                    continue
                # 超出帧预算：立刻用父/子级兜底贴图，绝不阻塞主线程！
                fb_pm, fb_rect = self._find_fallback(prefix, z, tx, ty)
                if fb_pm is not None and fb_rect is not None:
                    self.stats['fallbacks'] += 1
                    # 从父瓦片中裁出当前子瓦片对应的精确子区域
                    rx0 = (t_rect.left() - fb_rect.left()) / fb_rect.width() * TILE_SIZE
                    ry0 = (t_rect.top() - fb_rect.top()) / fb_rect.height() * TILE_SIZE
                    rw = t_rect.width() / fb_rect.width() * TILE_SIZE
                    rh = t_rect.height() / fb_rect.height() * TILE_SIZE
                    draw_fill(draw_rect, fb_pm, QRectF(rx0, ry0, rw, rh), key, t_rect, True)
                else:
                    # 连兜底都没有（极罕见的冷启动首帧），强制渲染避免露白
                    pm = self._render_tile(key)
                    self._put_tile(key, pm)
                    draw_fill(draw_rect, pm, src_full, key, t_rect)
                    continue
                missing_for_later.append(key)

            # Draw after all overlapping fills, once per non-overlapping core.
            for core,pm,src in shadows:
                shade.draw(painter,core,pm,src)
            # Hydrography can change without invalidating either political pass.
            if view.terrain.active:
                view.terrain.tiles.paint(painter, visible_scene)
            view.hydro.tiles.paint(painter, visible_scene)
            for dest, lines, part in outlines:
                painter.drawPixmap(dest, lines, part)
            painter.restore()

            # 绘制所有高频动态覆盖层
            self._paint_dynamic_overlays(painter, transform, visible_scene)
        finally:
            painter.end()

        if missing_for_later:
            self._enqueue_missing(missing_for_later)
        elif self._warmed_version != self.version:
            self.warm_root_tiles()
        return True
