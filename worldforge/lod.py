"""Display-only detail controller. Exact indexed feature paths remain untouched."""
from math import ceil, floor, hypot
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsItem, QGraphicsPathItem
from shapely import STRtree, clip_by_rect, simplify, union_all
from shapely.geometry import GeometryCollection, MultiPolygon, box, Point
from .political_geometry import PoliticalGeometry
from .political_view import geometry_path, border_pen
from collections import OrderedDict

# Process-only exact coast paths; file content SHA is verified by COW before reuse.
_COW_COAST_PATHS=OrderedDict()
_LOD_SIMPLIFY_MIN_ELEMENTS = 800
_BORDER_TILE_MIN_ELEMENTS = 2000
_BORDER_TILE_DEGREES = 10


def _line_parts(geom):
    if geom.is_empty:
        return ()
    gt = geom.geom_type
    if gt in {'LineString', 'LinearRing'}:
        return (geom,)
    if hasattr(geom, 'geoms'):
        out = []
        for g in geom.geoms:
            out.extend(_line_parts(g))
        return tuple(out)
    return ()


def _build_country_display_paths(shape, exact_path):
    """为大型国家填充生成过滤微岛的 LOD0/LOD1 屏幕显示路径；item.path() 始终保留精确路径供导出。"""
    if exact_path.elementCount() < _LOD_SIMPLIFY_MIN_ELEMENTS:
        return {}
    parts = shape.components
    lod0_parts = [p for p in parts if p.area >= 0.02] or list(parts)
    lod1_parts = [p for p in parts if p.area >= 0.002] or list(parts)
    p0 = geometry_path(simplify(MultiPolygon(lod0_parts), 0.10, preserve_topology=False))
    p1 = geometry_path(simplify(MultiPolygon(lod1_parts), 0.02, preserve_topology=False))
    return {0: p0 if not p0.isEmpty() else exact_path, 1: p1 if not p1.isEmpty() else exact_path}


def _build_border_lod0_path(shape, exact_path):
    """为大型国家国界生成过滤微岛的 LOD0 屏幕路径，大幅减少世界全览描边开销。"""
    if exact_path.elementCount() < _LOD_SIMPLIFY_MIN_ELEMENTS:
        return None
    parts = [p for p in shape.components if p.area >= 0.02] or list(shape.components)
    lines = [simplify(p.boundary, 0.10, preserve_topology=False) for p in parts]
    p0 = geometry_path(GeometryCollection(lines))
    return p0 if not p0.isEmpty() else exact_path


class OnDemandBorderIndex:
    """大型国家国界 10° 按需空间裁切缓存；线几何 clip_by_rect 无人工边框，避免近景重画千里之外国界。"""
    def __init__(self, shape):
        minx, miny, maxx, maxy = shape.geometry.bounds
        self.country_rect = QRectF(minx - 0.5, -maxy - 0.5, (maxx - minx) + 1.0, (maxy - miny) + 1.0)
        parts_l1 = [p for p in shape.components if p.area >= 0.002] or list(shape.components)
        self.lines_exact = _line_parts(shape.boundary)
        self.bounds_exact = tuple(g.bounds for g in self.lines_exact)
        self.index_exact = STRtree(self.lines_exact) if self.lines_exact else None
        self.lines_l1 = tuple(l for p in parts_l1 for l in _line_parts(p.boundary))
        self.bounds_l1 = tuple(g.bounds for g in self.lines_l1)
        self.index_l1 = STRtree(self.lines_l1) if self.lines_l1 else None
        self.cache = OrderedDict()

    def get_tile(self, level, gx, gy):
        key = (level, gx, gy)
        cached = self.cache.get(key)
        if cached is not None:
            self.cache.move_to_end(key)
            return cached
        idx = self.index_l1 if level == 1 else self.index_exact
        lines = self.lines_l1 if level == 1 else self.lines_exact
        bounds = self.bounds_l1 if level == 1 else self.bounds_exact
        if idx is None:
            self.cache[key] = None
            return None
        x = gx * _BORDER_TILE_DEGREES
        y = gy * _BORDER_TILE_DEGREES
        # 少量 padding（0.25°）确保格边界处拐角连接不断裂，线裁切本身不产生人工矩形边。
        xmin, ymin, xmax, ymax = x - 0.25, y - 0.25, x + _BORDER_TILE_DEGREES + 0.25, min(90.0, y + _BORDER_TILE_DEGREES + 0.25)
        cands = idx.query(box(xmin, ymin, xmax, ymax), predicate='intersects')
        if not len(cands):
            result = None
        else:
            pieces = []
            for raw_i in cands:
                i = int(raw_i)
                g = lines[i]
                bx0, by0, bx1, by1 = bounds[i]
                if bx0 >= xmin and bx1 <= xmax and by0 >= ymin and by1 <= ymax:
                    clipped = g
                else:
                    clipped = clip_by_rect(g, xmin, ymin, xmax, ymax)
                if clipped.is_empty:
                    continue
                if level == 1:
                    clipped = simplify(clipped, 0.02, preserve_topology=False)
                if not clipped.is_empty:
                    pieces.append(clipped)
            if not pieces:
                result = None
            else:
                path = geometry_path(GeometryCollection(pieces))
                result = path if not path.isEmpty() else None
        self.cache[key] = result
        while len(self.cache) > 128:
            self.cache.popitem(last=False)
        return result


class BorderLODItem(QGraphicsPathItem):
    """国家边界专用屏幕绘制项：LOD0 轻量路径，LOD1/2 大国按视口 15° 格按需裁线，导出仍用 self.path()。"""
    def __init__(self, view):
        super().__init__()
        self.view = view
        self.lod0_path = None
        self.lod1_path = None
        self.tile_index = None
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemUsesExtendedStyleOption)

    def paint(self, painter, option, widget=None):
        lod = getattr(self.view, 'lod', None)
        level = lod.level if lod is not None else 2
        if level == 0 and self.lod0_path is not None:
            painter.setPen(self.pen())
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(self.lod0_path)
            return
        if self.tile_index is not None and level in (1, 2):
            exposed = option.exposedRect
            if not exposed.intersects(self.tile_index.country_rect):
                return
            gx0 = max(-18, floor(exposed.left() / _BORDER_TILE_DEGREES))
            gx1 = min(17, ceil(exposed.right() / _BORDER_TILE_DEGREES) - 1)
            gy0 = max(-9, floor(-exposed.bottom() / _BORDER_TILE_DEGREES))
            gy1 = min(8, ceil(-exposed.top() / _BORDER_TILE_DEGREES) - 1)
            painter.setPen(self.pen())
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for gx in range(gx0, gx1 + 1):
                for gy in range(gy0, gy1 + 1):
                    tile_path = self.tile_index.get_tile(level, gx, gy)
                    if tile_path is not None:
                        painter.drawPath(tile_path)
            return
        if level == 1 and self.lod1_path is not None:
            painter.setPen(self.pen())
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(self.lod1_path)
            return
        super().paint(painter, option, widget)


def _feature_items_path(items):
    """复用已有 FeatureItem 精确路径作为单元边界，避免重复 Shapely 构图。"""
    if len(items) == 1:
        return items[0].path()
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.OddEvenFill)
    for item in items:
        path.addPath(item.path())
    return path


class DetailPolicy:
    up = (4.0, 12.0)  # zoom relative to full-world fit; independent of viewport/DPI
    down = (3.2, 9.6)

    def __init__(self):
        self.level = 0
        self.manual = None

    def update(self, scale):
        if self.manual is not None:
            self.level = self.manual
        else:
            while self.level < 2 and scale >= self.up[self.level]: self.level += 1
            while self.level > 0 and scale < self.down[self.level-1]: self.level -= 1
        return self.level


class LODPathItem(QGraphicsPathItem):
    """屏幕绘制按 LOD 级别选择轻量路径；item.path() 始终保留精确路径供导出。"""
    def __init__(self, view):
        super().__init__()
        self.view = view
        self.display_paths = {}

    def paint(self, painter, option, widget=None):
        if self.display_paths:
            lod = getattr(self.view, 'lod', None)
            if lod is not None:
                alt = self.display_paths.get(lod.level)
                if alt is not None:
                    painter.setPen(self.pen())
                    painter.setBrush(self.brush())
                    painter.drawPath(alt)
                    return
        super().paint(painter, option, widget)


class FeatureItem(QGraphicsPathItem):
    def __init__(self, path, view, fid):
        super().__init__(path)
        self.view, self.fid = view, fid

    def paint(self, painter, option, widget=None):
        lod = getattr(self.view, 'lod', None)
        if self.data(1)=='ADM1' and self.fid in self.view._stroke_preview_ids:
            painter.save()
            painter.setPen(lod.highlight_pen)
            painter.setBrush(QColor('#aaffdf92'))
            painter.drawPath(self.path())
            painter.restore()
            return
        if lod and lod.active():
            if self.data(1) != 'ADM1': return
            selected = self.fid in self.view.selected_ids
            preview = self.fid in getattr(self.view, '_stroke_preview_ids', ())
            if not preview and self.view.region_mode and self.fid in lod.grouped and selected: return
            if not selected and not preview and lod.level != 2: return
            super().paint(painter, option, widget)
            return
        super().paint(painter, option, widget)


class RegionItem(QGraphicsPathItem):
    def __init__(self, path, view):
        super().__init__(path)
        self.view = view

    def paint(self, painter, option, widget=None):
        if getattr(self.view, 'lod', None) and self.view.lod.active(): return
        super().paint(painter, option, widget)


class DetailController:
    def __init__(self, view):
        self.view = view
        from .visual_cluster_view import VisualClusterOverlay
        self.aggregation=VisualClusterOverlay(self)
        from .coast_render import CoastOverlay
        self.coast_render = CoastOverlay(self)
        self.enabled = True
        self.policy = DetailPolicy()
        self.items = {}
        self.region_cache = {}
        self.country_cache = {}
        self.border_cache = {}
        self.boundary_paths = {}
        self._boundary = None
        self.grouped = set()
        self._signature = None
        self._coast_key = None
        self.coast_cache = {}
        self._fine_key = None
        self._selection = None
        self.rebuilds = 0
        self._opacity_key = None
        self._visible_source_ids = set()
        self._hit_items = []
        self._pen_selection = set()
        self._cow_units_pending = None
        self._deferred_sync = False
        self.fine_pen = QPen(QColor('#76504a42'),.42)
        self.fine_pen.setCosmetic(True)
        self.highlight_pen = QPen(QColor('#e6bc68'),1.5)
        self.highlight_pen.setCosmetic(True)
        self.unit_pen = QPen(QColor('#625950'),.9)
        self.unit_pen.setCosmetic(True)
        self.border_line_pen = border_pen()
        self.no_pen = QPen(Qt.PenStyle.NoPen)
        self._visibility_signature = None

    def reset(self):
        """Release references to the removed dataset before a new layer loads."""
        for item in self.items.values(): self.view.scene().removeItem(item)
        self.items.clear()
        self.aggregation.clear()
        self.coast_render.clear()
        self.region_cache.clear()
        self.country_cache.clear()
        self.border_cache.clear()
        self.boundary_paths.clear()
        self.coast_cache.clear()
        if hasattr(self,'_unit_paths'):self._unit_paths.clear()
        self.grouped.clear()
        self._hit_items = []
        if hasattr(self, 'hit_index'): del self.hit_index
        self._boundary = self._coast_key = self._fine_key = None
        self._signature = self._selection = self._opacity_key = None
        self._visibility_signature = None
        self._cow_units_pending = None
        self._pen_selection.clear()
        self._visible_source_ids.clear()
        for layer in self.view.layers.values():
            for items in layer.items.values():
                for item in items:
                    item.setOpacity(1)
                    item.setVisible(layer.visible)

    @property
    def level(self): return self.policy.level

    def active(self):
        layer = self.view.layers.get('ADM1')
        return bool((self.enabled or self.view.display_mode=='faction') and layer and layer.ready and layer.visible and self.view.political.project)

    def item(self, key, z):
        if key not in self.items:
            from .coast_render import CoastItem
            if key == 'coast':
                item = CoastItem()
                item.view = self.view
            elif key.startswith('border:'):
                item = BorderLODItem(self.view)
            elif key.startswith('country:'):
                item = LODPathItem(self.view)
            else:
                item = QGraphicsPathItem()
            item.setData(1, 'LOD')
            item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            item.setAcceptHoverEvents(False)
            item.setZValue(z)
            self.view.scene().addItem(item)
            self.items[key] = item
        return self.items[key]

    def effective_scale(self):
        transform=self.view.viewportTransform()
        rect=self.view.sceneRect();viewport=self.view.viewport()
        home=min(max(1,viewport.width()-4)/max(1,rect.width()),
                 max(1,viewport.height()-4)/max(1,rect.height()))
        return hypot(transform.m11(),transform.m12())/max(home,1e-9)

    def scale_changed(self, *, defer_sync=False):
        previous = self.level
        self.policy.update(self.effective_scale())
        if previous != self.level:
            if defer_sync:
                self._deferred_sync = True
            else:
                self._deferred_sync = False
                self.sync()
        self.view.context.sync()
        if hasattr(self.view, 'lod_changed'):
            self.view.lod_changed.emit(self.level)

    def _ensure_cow_units(self):
        """大数据集的 COW 单元边界图元延迟到进入 LOD2 或导出时再构建，加快打开存档速度。"""
        pending = self._cow_units_pending
        if pending is None:
            return
        layer, unit_ids = pending
        if self.view.layers.get('ADM1') is not layer:
            self._cow_units_pending = None
            return
        self._cow_units_pending = None
        if not hasattr(self, '_unit_paths'):
            self._unit_paths = {}
        for fid in set(self._unit_paths) - set(layer.features):
            self._unit_paths.pop(fid)
        for stale in [key for key in self.items if key.startswith('unit:') and key[5:] not in unit_ids]:
            self.view.scene().removeItem(self.items.pop(stale))
        unit_pen = self.unit_pen
        for fid in sorted(unit_ids):
            feature = layer.features[fid]
            key = 'unit:' + fid
            fresh = key not in self.items
            item = self.item(key, 13)
            if fresh or item.data(7) is not feature:
                cached = self._unit_paths.get(fid)
                if cached is not None and cached[0] is feature:
                    unit_path = cached[1]
                elif fid in layer.items and layer.items[fid]:
                    unit_path = _feature_items_path(layer.items[fid])
                    self._unit_paths[fid] = (feature, unit_path)
                else:
                    unit_path = geometry_path(self.view.political.engine.feature_geometry(fid).boundary)
                    self._unit_paths[fid] = (feature, unit_path)
                item.setPath(unit_path)
                item.setData(7, feature)
                item.setPen(unit_pen)
                item.setBrush(Qt.BrushStyle.NoBrush)
        self._visibility_signature = None

    def sync(self):
        previous=self.level
        self.policy.update(self.effective_scale())
        if previous!=self.level:self.view.lod_changed.emit(self.level)
        if not self.active():
            self._visibility_signature = None
            if self._opacity_key is not None:
                for layer in self.view.layers.values():
                    for items in layer.items.values():
                        for item in items:
                            item.setOpacity(1)
                            item.setVisible(layer.visible)
                self._opacity_key = None
                self._visible_source_ids.clear()
            for item in self.items.values():
                if item.isVisible():
                    item.setVisible(False)
            self.view.context.sync()
            return
        view = self.view
        layer = view.layers['ADM1']
        project = view.political.project
        engine = view.political.engine
        engine.sync(project)
        if project.custom_features is not None and project.cow is None:self.aggregation.clear()
        if self.level==1 and (project.custom_features is None or project.cow is not None):
            self.aggregation.ensure(tuple(layer.features.values()),project)
        faction_mode = view.display_mode=='faction'
        signature = (id(layer.features), tuple(sorted(project.ownership.items())),
                     tuple(sorted((cid,project.map_color(cid,faction_mode),
                                   c.faction_id if faction_mode else None)
                                  for cid,c in project.countries.items())),
                     tuple(sorted((key,r.member_feature_ids) for key,r in project.regions.items())),faction_mode)
        tile_engine = getattr(view, 'tile_engine', None)
        tiles_active = bool(tile_engine is not None and tile_engine.active())
        if signature != self._signature:
            prev_sig = self._signature
            self.rebuilds += 1
            self._signature = signature
            dirty_countries_rect = QRectF()
            local = getattr(self,'local_features',None) is layer.features
            self.local_features = None
            full_tile_dirty = prev_sig is None or (not local and prev_sig[0] != signature[0])
            self.grouped = {fid for r in project.regions.values() for fid in r.member_feature_ids}
            path = QPainterPath()
            for key, region in project.regions.items():
                members = frozenset(region.member_feature_ids)
                previous = self.region_cache.get(key)
                cachekey = (members,tuple(id(layer.features[fid]) for fid in sorted(members)))
                if previous is None or previous[0] != cachekey:
                    shared = view.region_overlay.cache.get(key)
                    region_path = (shared[1] if view.region_overlay.features is layer.features
                            and shared is not None and shared[0] == members else
                            geometry_path(union_all([engine.feature_geometry(fid) for fid in sorted(members)])))
                    if previous is not None:
                        dirty_countries_rect |= previous[1].boundingRect()
                    dirty_countries_rect |= region_path.boundingRect()
                    previous = (cachekey, region_path)
                    self.region_cache[key] = previous
                path.addPath(previous[1])
            for key in set(self.region_cache)-set(project.regions):
                dirty_countries_rect |= self.region_cache.pop(key)[1].boundingRect()
            if project.custom_features is None:
                self._cow_units_pending = None
                for stale in [key for key in self.items if key.startswith('unit:')]:
                    view.scene().removeItem(self.items.pop(stale))
            if project.custom_features is not None:
                # User polygons are the historical regional units. Explicit
                # Regions replace their internal member lines at LOD1.
                if not hasattr(self,'_unit_paths'):self._unit_paths={}
                for fid in set(self._unit_paths)-set(layer.features):self._unit_paths.pop(fid)
                unit_ids=set(layer.features)-self.grouped
                cow_units=project.cow is not None
                if cow_units:
                    self._cow_units_pending = (layer, unit_ids)
                    # 瓦片模式下直接通过 STRtree 绘制单元边界；非瓦片大地图推迟到进入 LOD2。
                    if len(unit_ids) <= 200 or (self.level == 2 and not tiles_active):
                        self._ensure_cow_units()
                else:
                    self._cow_units_pending = None
                    for stale in [key for key in self.items if key.startswith('unit:')]:
                        view.scene().removeItem(self.items.pop(stale))
                    for fid in sorted(unit_ids):
                        feature=layer.features[fid];cached=self._unit_paths.get(fid)
                        if cached is None or cached[0] is not feature:
                            cached=(feature,geometry_path(engine.feature_geometry(fid).boundary));self._unit_paths[fid]=cached
                        path.addPath(cached[1])
            self.item('regions',13).setPath(path)
            self.items['regions'].setPen(self.unit_pen)
            self.items['regions'].setBrush(Qt.BrushStyle.NoBrush)
            for key in [k for k in self.items if k.startswith('country:') and k.split(':')[1] not in engine.countries]:
                removed_item = self.items.pop(key)
                if not full_tile_dirty:
                    dirty_countries_rect = dirty_countries_rect.united(removed_item.boundingRect())
                view.scene().removeItem(removed_item)
            borders = dict(engine.countries)
            if faction_mode:
                view.political.blocs.sync(engine.countries, project)
                borders.update((s.country_id,s) for s in view.political.blocs.shapes.values())
            for cid in self.border_cache.keys()-borders.keys():
                del self.border_cache[cid]
            for key in [k for k in self.items if k.startswith('border:') and k[7:] not in borders]:
                removed_item = self.items.pop(key)
                if not full_tile_dirty:
                    dirty_countries_rect = dirty_countries_rect.united(removed_item.boundingRect())
                view.scene().removeItem(removed_item)
            # Equal RGB values do not imply the same border identity.
            old_groups = {cid: fid for cid, _, fid in prev_sig[2]} if prev_sig and faction_mode else {}
            for cid, shape in engine.countries.items():
                if faction_mode and not full_tile_dirty and old_groups.get(cid) != project.countries[cid].faction_id:
                    x0, y0, x1, y1 = shape.geometry.bounds
                    dirty_countries_rect |= QRectF(x0, -y1, x1-x0, y1-y0)
                key = (id(shape),shape.members)
                previous = self.country_cache.get(cid)
                item_key = 'country:' + cid
                if previous is None or previous[0] != key:
                    if not full_tile_dirty and previous is not None:
                        dirty_countries_rect = dirty_countries_rect.united(previous[1].boundingRect())
                    exact_p = geometry_path(shape.geometry)
                    disp_p = _build_country_display_paths(shape, exact_p)
                    self.country_cache[cid] = (key, exact_p, disp_p)
                    if not full_tile_dirty:
                        dirty_countries_rect = dirty_countries_rect.united(exact_p.boundingRect())
                    for stale in [k for k in self.items if k.startswith('country:'+cid+':')]:
                        view.scene().removeItem(self.items.pop(stale))
                    changed_geom = True
                else:
                    _, exact_p, disp_p = previous
                    changed_geom = False
                brush = QColor(project.map_color(cid,faction_mode))
                fresh = item_key not in self.items
                item = self.item(item_key, 11)
                if fresh or changed_geom:
                    item.setPath(exact_p)
                    item.display_paths = disp_p
                    item.setPen(self.no_pen)
                if fresh or item.brush().color() != brush:
                    item.setBrush(brush)
                    if not full_tile_dirty:
                        dirty_countries_rect = dirty_countries_rect.united(exact_p.boundingRect())
            for cid,shape in borders.items():
                key = (id(shape), shape.members)
                outer = cid.startswith('bloc-')
                internal = faction_mode and not outer and project.countries[cid].faction_id
                width = 2.6 if outer else (.75 if internal else 1.6)
                # 按国家增量维护国界图元：大国按 10° 格按需裁线，LOD0 过滤微岛。
                b_prev = self.border_cache.get(cid)
                b_key = 'border:' + cid
                if b_prev is None or b_prev[0] != key or b_key not in self.items:
                    b_exact = geometry_path(shape.boundary)
                    b_lod0 = _build_border_lod0_path(shape, b_exact)
                    if b_exact.elementCount() >= _BORDER_TILE_MIN_ELEMENTS:
                        b_lod1 = None
                        b_index = OnDemandBorderIndex(shape)
                    elif b_exact.elementCount() >= _LOD_SIMPLIFY_MIN_ELEMENTS:
                        b_lod1 = geometry_path(simplify(shape.boundary, 0.02, preserve_topology=False))
                        if b_lod1.isEmpty():
                            b_lod1 = b_exact
                        b_index = None
                    else:
                        b_lod1 = None
                        b_index = None
                    self.border_cache[cid] = (key, b_exact, b_lod0, b_lod1, b_index)
                    if outer and not full_tile_dirty:
                        dirty_countries_rect |= b_exact.boundingRect()
                        if b_prev:
                            dirty_countries_rect |= b_prev[1].boundingRect()
                    b_item = self.item(b_key, 15 if outer else 14)
                    b_item.setPath(b_exact)
                    b_item.lod0_path = b_lod0
                    b_item.lod1_path = b_lod1
                    b_item.tile_index = b_index
                    b_item.setBrush(Qt.BrushStyle.NoBrush)
                b_item = self.items[b_key]
                if b_item.pen().widthF()!=width or b_item.pen().color()!=self.border_line_pen.color():
                    pen = QPen(self.border_line_pen)
                    pen.setWidthF(width)
                    b_item.setPen(pen)
                    if not full_tile_dirty:
                        dirty_countries_rect |= b_item.path().boundingRect()
            if tile_engine is not None:
                if full_tile_dirty:
                    tile_engine.invalidate_all()
                elif not dirty_countries_rect.isEmpty():
                    tile_engine.invalidate_rect(dirty_countries_rect.adjusted(-1.0, -1.0, 1.0, 1.0))
                if tiles_active:
                    view.viewport().update()
        if self.level == 2 and self._cow_units_pending is not None and not tiles_active:
            self._ensure_cow_units()
        for cid in set(self.country_cache)-set(engine.countries): self.country_cache.pop(cid)
        base = view.layers.get('ADM0')
        if self.view.context.custom_active or not base or not base.visible or not base.features: base = layer
        cow=getattr(project,'cow',None)
        if cow is not None and all(fid in cow.by_id or f.properties.get('base_feature_id') in cow.by_id for fid,f in layer.features.items()):
            # Validated cuts preserve base coverage. Reuse its exact coast across cuts.
            from types import SimpleNamespace
            base=SimpleNamespace(features=cow.by_id)
        if self._coast_key is not base.features:
            land = None
            self._coast_key = base.features
            cached = self.coast_cache.get(id(base.features))
            cowkey=(cow.path,cow.reference.sha256) if cow is not None and base.features is cow.by_id else None
            if cached is None and cowkey in _COW_COAST_PATHS:
                cached=(base.features,_COW_COAST_PATHS[cowkey]);_COW_COAST_PATHS.move_to_end(cowkey)
            if cached is None:
                from . import land_cache
                land=land_cache.load(cow) if cowkey is not None else None
                if land is None:
                    land_engine = PoliticalGeometry(base.features)
                    if cowkey is not None:
                        land_engine.feature_cache.update((fid,g) for fid,g in cow.shape_by_id.items() if g.is_valid)
                    land = union_all([land_engine.feature_geometry(fid) for fid in base.features])
                    if cowkey is not None:land_cache.store(cow,land)
                cached = (base.features,geometry_path(land))
                if cowkey is not None:
                    _COW_COAST_PATHS[cowkey]=cached[1]
                    while len(_COW_COAST_PATHS)>2:_COW_COAST_PATHS.popitem(last=False)
                if len(self.coast_cache) >= 4: self.coast_cache.pop(next(iter(self.coast_cache)))
                self.coast_cache[id(base.features)] = cached
            item = self.item('coast',1)
            item.setPath(cached[1])
            item.setBrush(QColor(view.theme.land))
            pen = QPen(QColor('#101b29'),1.6); pen.setCosmetic(True)
            item.setPen(pen)
            # COW cuts preserve verified source coverage; ownership/Region changes
            # therefore do not invalidate this exact, display-only coast cache.
            tilekey = ('cow', cow.reference.sha256) if cowkey else ('land', id(cached[1]))
            self.coast_render.ensure(tilekey, land, cow if cowkey else base.features, cached[1])
        if self._fine_key is not layer.features:
            self._fine_key = layer.features
            view.ensure_hit_index(layer)
            self._hit_items = layer.hit_items
            self.hit_index = layer.hit_index
            # Source items provide viewport-cullable exact fine drawing at LOD2.
            self.item('fine',12).setPath(QPainterPath())
            self.items['fine'].setBrush(Qt.BrushStyle.NoBrush)
        selection = (view.region_mode, frozenset(view.selected_ids), tuple(project.regions))
        if selection != self._selection or signature != getattr(self,'_selection_signature',None):
            self._selection, self._selection_signature = selection, signature
            path = QPainterPath()
            if view.region_mode:
                for key, region in project.regions.items():
                    if set(region.member_feature_ids) & view.selected_ids: path.addPath(self.region_cache[key][1])
            item = self.item('selected',21)
            item.setPath(path)
            item.setPen(self.highlight_pen); item.setBrush(QColor('#e6bc68'))
        self.visibility()

    def feature_at(self, point):
        candidates = set()
        for item in self.view.query_items(self.view.layers['ADM1'],Point(point.x(),point.y())):
            if item.path().contains(item.mapFromScene(point)):
                candidates.add(item.data(0))
        return self.view.layers['ADM1'].features[min(candidates)] if candidates else None

    def source_items_in_rect(self, source, scale):
        """Reuse the exact hit index for export; preserve source drawing order."""
        margin = 2 / scale  # include cosmetic stroke and antialiasing at the edge
        rect = source.adjusted(-margin, -margin, margin, margin)
        groups = {}
        for item in sorted(self.view.query_items(self.view.layers['ADM1'],box(rect.left(), rect.top(), rect.right(), rect.bottom())),key=lambda i:i.data(3) or 0):
            groups.setdefault(item.data(0), []).append(item)
        return groups.items()

    def visibility(self):
        self.view.context.sync()
        active = self.active()
        layer = self.view.layers.get('ADM1')
        preview_ids = getattr(self.view, '_stroke_preview_ids', frozenset())
        signature = (active, self.level, self.rebuilds, len(self.items), id(layer),
                     self.view.region_mode, frozenset(self.view.selected_ids),
                     frozenset(preview_ids), self.view.display_mode,
                     self.aggregation.applied == (self.aggregation.request[0] if self.aggregation.request else None))
        if signature == self._visibility_signature: return
        self._visibility_signature = signature
        agg_ready = self.aggregation.applied is not None and bool(self.aggregation.has_items)
        for key, item in self.items.items():
            if not active:
                want = False
            elif key == 'regions':
                want = self.level >= 1
            elif key.startswith('unit:'):
                want = self.level == 2
            elif key.startswith('aggregate:'):
                want = self.level == 1 and agg_ready
            elif key in {'fine', 'fine_land'}:
                want = self.level == 2
            elif key.startswith('country:'):
                want = self.level != 2
            elif key.startswith('border:'):
                want = True
            else:
                want = True
            if item.isVisible() != want:
                item.setVisible(want)
        if active:
            layer = self.view.layers['ADM1']
            tile_engine = getattr(self.view, 'tile_engine', None)
            tiles_active = bool(tile_engine is not None and tile_engine.active())
            opacity_key = (id(layer.features), self.level == 2, tiles_active, id(self.view.layers.get('ADM0')), self.view.display_mode)
            if tiles_active:
                # 瓦片引擎激活时，屏幕渲染不走 QGraphicsScene 的 8500+ 源图元，全部保持隐藏以免拖慢 scene 查询
                visible_ids = set()
            elif self.level == 2:
                visible_ids = set(layer.items)
            else:
                visible_ids = (self.view.selected_ids - (self.grouped if self.view.region_mode else set())) | set(preview_ids)
            context_changed = opacity_key != self._opacity_key
            if context_changed:
                self._opacity_key = opacity_key
                for layer_id, source in self.view.layers.items():
                    if layer_id == 'ADM1':
                        for fid, items in source.items.items():
                            want = fid in visible_ids
                            want_op = 1 if want else 0
                            for item in items:
                                if item.opacity() != want_op:
                                    item.setOpacity(want_op)
                                if item.isVisible() != want:
                                    item.setVisible(want)
                    else:
                        for items in source.items.values():
                            for item in items:
                                if item.opacity() != 0:
                                    item.setOpacity(0)
                                if item.isVisible():
                                    item.setVisible(False)
            else:
                for fid in visible_ids ^ self._visible_source_ids:
                    want = fid in visible_ids
                    want_op = 1 if want else 0
                    for item in layer.items.get(fid, ()):
                        if item.opacity() != want_op:
                            item.setOpacity(want_op)
                        if item.isVisible() != want:
                            item.setVisible(want)
            if self.level == 2 and not tiles_active:
                changed = set(layer.items) if context_changed else self.grouped | (self._pen_selection ^ self.view.selected_ids)
                for fid in changed:
                    pen = self.highlight_pen if fid in self.view.selected_ids and not (self.view.region_mode and fid in self.grouped) else self.fine_pen
                    for item in layer.items.get(fid, ()):
                        if item.pen() != pen:
                            item.setPen(pen)
            self._pen_selection = set(self.view.selected_ids)
            self._visible_source_ids = set(visible_ids)
            if self.view.political.border_item.isVisible():
                self.view.political.border_item.setVisible(False)
            for item in self.view.political.fill_items.values():
                if item.isVisible():
                    item.setVisible(False)
        # Qt invalidates each changed item's bounds; do not force a full repaint.

    def paint(self, painter, *, above=False, countries=False, source=None):
        if above and self.level == 2 and self._cow_units_pending is not None:
            self._ensure_cow_units()
            self.visibility()
        keys = ['regions'] + sorted(k for k in self.items if k.startswith(('unit:','aggregate:'))) + sorted(k for k in self.items if k.startswith('border:')) if above else sorted(k for k in self.items if k.startswith('country:')) if countries else ['coast']
        for key in keys:
            item = self.items.get(key)
            if item is not None and item.isVisible() and (source is None or source.intersects(item.boundingRect())):
                pen = item.pen()
                # Export draws the exact, unsimplified world path in one pass.
                # A one-pixel cosmetic outline avoids Qt tessellating every
                # vertex of the full coastline into a wide stroke polygon.
                if key == 'coast' and item.path().elementCount() >= 100000:
                    pen.setWidthF(1.0)
                painter.setPen(pen)
                painter.setBrush(item.brush())
                painter.drawPath(item.path())
