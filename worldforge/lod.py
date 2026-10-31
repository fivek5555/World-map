"""Display-only detail controller. Exact indexed feature paths remain untouched."""
from math import hypot
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsPathItem
from shapely import union_all, prepare
from shapely.geometry import box, Point
from .political_geometry import PoliticalGeometry
from .political_view import geometry_path, border_pen
from collections import OrderedDict

# Process-only exact coast paths; file content SHA is verified by COW before reuse.
_COW_COAST_PATHS=OrderedDict()


class DetailPolicy:
    up = (4.0, 12.0)  # logical pixels per scene degree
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


class FeatureItem(QGraphicsPathItem):
    def __init__(self, path, view, fid):
        super().__init__(path)
        self.view, self.fid = view, fid

    def paint(self, painter, option, widget=None):
        lod = getattr(self.view, 'lod', None)
        if lod and lod.active():
            if self.data(1) != 'ADM1': return
            selected = self.fid in self.view.selected_ids
            if self.view.region_mode and self.fid in lod.grouped and selected: return
            if not selected and lod.level != 2: return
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
        self.enabled = True
        self.policy = DetailPolicy()
        self.items = {}
        self.region_cache = {}
        self.country_cache = {}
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
        self._hit_items = []
        self._pen_selection = set()
        self.fine_pen = QPen(QColor('#52675e'),.55)
        self.fine_pen.setCosmetic(True)
        self.highlight_pen = QPen(QColor('#b45309'),1.5)
        self.highlight_pen.setCosmetic(True)
        self._visibility_signature = None

    def reset(self):
        """Release references to the removed dataset before a new layer loads."""
        for item in self.items.values(): self.view.scene().removeItem(item)
        self.items.clear()
        self.region_cache.clear()
        self.country_cache.clear()
        self.boundary_paths.clear()
        self.coast_cache.clear()
        if hasattr(self,'_unit_paths'):self._unit_paths.clear()
        self.grouped.clear()
        self._hit_items = []
        if hasattr(self, 'hit_index'): del self.hit_index
        self._boundary = self._coast_key = self._fine_key = None
        self._signature = self._selection = self._opacity_key = None
        self._visibility_signature = None
        self._pen_selection.clear()
        for layer in self.view.layers.values():
            for items in layer.items.values():
                for item in items: item.setOpacity(1)

    @property
    def level(self): return self.policy.level

    def active(self):
        layer = self.view.layers.get('ADM1')
        return bool(self.enabled and layer and layer.ready and layer.visible and self.view.political.project)

    def item(self, key, z):
        if key not in self.items:
            item = QGraphicsPathItem()
            item.setData(1, 'LOD')
            item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            item.setAcceptHoverEvents(False)
            item.setZValue(z)
            self.view.scene().addItem(item)
            self.items[key] = item
        return self.items[key]

    def scale_changed(self):
        transform = self.view.viewportTransform()
        previous = self.level
        self.policy.update(hypot(transform.m11(), transform.m12()))
        if previous != self.level:
            self.sync()
        self.view.context.sync()
        if hasattr(self.view, 'lod_changed'):
            self.view.lod_changed.emit(self.level)

    def sync(self):
        if not self.active():
            self._visibility_signature = None
            if self._opacity_key is not None:
                for layer in self.view.layers.values():
                    for items in layer.items.values():
                        for item in items: item.setOpacity(1)
                self._opacity_key = None
            for item in self.items.values(): item.setVisible(False)
            self.view.context.sync()
            return
        view = self.view
        layer = view.layers['ADM1']
        project = view.political.project
        engine = view.political.engine
        engine.sync(project)
        signature = (id(layer.features), tuple(sorted(project.ownership.items())),
                     tuple(sorted((cid,c.color) for cid,c in project.countries.items())),
                     tuple(sorted((key,r.member_feature_ids) for key,r in project.regions.items())))
        if signature != self._signature:
            self.rebuilds += 1
            self._signature = signature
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
                    previous = (cachekey, region_path)
                    self.region_cache[key] = previous
                path.addPath(previous[1])
            for key in set(self.region_cache)-set(project.regions): self.region_cache.pop(key)
            if project.custom_features is not None:
                # User polygons are the historical regional units. Explicit
                # Regions replace their internal member lines at LOD1.
                if not hasattr(self,'_unit_paths'):self._unit_paths={}
                for fid in set(self._unit_paths)-set(layer.features):self._unit_paths.pop(fid)
                for fid in sorted(set(layer.features)-self.grouped):
                    feature=layer.features[fid];cached=self._unit_paths.get(fid)
                    if cached is None or cached[0] is not feature:
                        cached=(feature,geometry_path(engine.feature_geometry(fid).boundary));self._unit_paths[fid]=cached
                    path.addPath(cached[1])
            self.item('regions',13).setPath(path)
            pen = QPen(QColor('#657882'),.9); pen.setCosmetic(True)
            self.items['regions'].setPen(pen)
            self.items['regions'].setBrush(Qt.BrushStyle.NoBrush)
            for key in [k for k in self.items if k.startswith('country:') and k.split(':')[1] not in engine.countries]:
                view.scene().removeItem(self.items.pop(key))
            for cid, shape in engine.countries.items():
                key = (id(shape),shape.members)
                previous = self.country_cache.get(cid)
                if previous is None or previous[0] != key:
                    paths = [geometry_path(component) for component in shape.components]
                    self.country_cache[cid] = (key,paths)
                    for stale in [k for k in self.items if k.startswith('country:'+cid+':')]:
                        view.scene().removeItem(self.items.pop(stale))
                else: paths = previous[1]
                for index, path in enumerate(paths):
                    item = self.item('country:'+cid+':'+str(index),11)
                    item.setPath(path)
                    item.setPen(QPen(Qt.PenStyle.NoPen))
                    item.setBrush(QColor(project.countries[cid].color))
            if self._boundary is not engine.boundary:
                self._boundary = engine.boundary
                self.boundary_paths.clear()
                for stale in [k for k in self.items if k.startswith('border:')]:
                    view.scene().removeItem(self.items.pop(stale))
                # Clip true line geometry only; no tile edges or altered country fills.
                for level, tolerance in enumerate((.02,.005,0)):
                    boundary = engine.boundary.simplify(tolerance,preserve_topology=True) if tolerance else engine.boundary
                    prepare(boundary)
                    step = 30 if level < 2 else 10
                    for x in range(-180,180,step):
                        for y in range(-90,90,step):
                            tile = box(x,y,x+step,y+step)
                            if not boundary.intersects(tile): continue
                            piece = boundary.intersection(tile)
                            if not piece.is_empty:
                                name = f'border:{level}:{x}:{y}'
                                item = self.item(name,14)
                                item.setPath(geometry_path(piece))
                                item.setPen(border_pen())
                                item.setBrush(Qt.BrushStyle.NoBrush)
        for cid in set(self.country_cache)-set(engine.countries): self.country_cache.pop(cid)
        base = view.layers.get('ADM0')
        if self.view.context.custom_active or not base or not base.visible or not base.features: base = layer
        cow=getattr(project,'cow',None)
        if cow is not None and all(fid in cow.by_id or f.properties.get('base_feature_id') in cow.by_id for fid,f in layer.features.items()):
            # Validated cuts preserve base coverage. Reuse its exact coast across cuts.
            from types import SimpleNamespace
            base=SimpleNamespace(features=cow.by_id)
        if self._coast_key is not base.features:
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
            item.setBrush(QColor('#c9d4b4'))
            pen = QPen(QColor('#71877c'),.6); pen.setCosmetic(True)
            item.setPen(pen)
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
            pen = QPen(QColor('#b45309'),1.5); pen.setCosmetic(True)
            item.setPen(pen); item.setBrush(QColor('#f4bc58'))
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
        signature = (active, self.level, self.rebuilds, len(self.items), id(layer),
                     self.view.region_mode, frozenset(self.view.selected_ids), self.view.display_mode)
        if signature == self._visibility_signature: return
        self._visibility_signature = signature
        for key,item in self.items.items():
            item.setVisible(active and (key not in {'regions','fine','fine_land'} and (not key.startswith('border:') or key.startswith(f'border:{self.level}:')) or
                active and key == 'regions' and self.level >= 1 or active and key in {'fine','fine_land'} and self.level == 2))
        if active:
            layer = self.view.layers['ADM1']
            opacity_key = (id(layer.features), self.level == 2, id(self.view.layers.get('ADM0')), self.view.display_mode)
            visible_ids = set(layer.items) if self.level == 2 else self.view.selected_ids - (self.grouped if self.view.region_mode else set())
            context_changed = opacity_key != self._opacity_key
            if context_changed:
                self._opacity_key = opacity_key
                for layer_id, source in self.view.layers.items():
                    for fid, items in source.items.items():
                        for item in items: item.setOpacity(1 if layer_id == 'ADM1' and fid in visible_ids else 0)
            else:
                for fid in visible_ids ^ self._visible_source_ids:
                    for item in layer.items.get(fid, ()): item.setOpacity(1 if fid in visible_ids else 0)
            if self.level == 2:
                changed = set(layer.items) if context_changed else self.grouped | (self._pen_selection ^ self.view.selected_ids)
                for fid in changed:
                    pen = self.highlight_pen if fid in self.view.selected_ids and not (self.view.region_mode and fid in self.grouped) else self.fine_pen
                    for item in layer.items.get(fid, ()): item.setPen(pen)
            self._pen_selection = set(self.view.selected_ids)
            self._visible_source_ids = set(visible_ids)
            for key,item in self.items.items():
                if key.startswith('country:'): item.setVisible(self.level != 2)
            self.view.political.border_item.setVisible(False)
            for item in self.view.political.fill_items.values(): item.setVisible(False)
        # Qt invalidates each changed item's bounds; do not force a full repaint.

    def paint(self, painter, *, above=False, countries=False, source=None):
        keys = ['regions'] + sorted(k for k in self.items if k.startswith('border:')) if above else sorted(k for k in self.items if k.startswith('country:')) if countries else ['coast']
        for key in keys:
            item = self.items.get(key)
            if item is not None and item.isVisible() and (source is None or source.intersects(item.boundingRect())):
                painter.setPen(item.pen()); painter.setBrush(item.brush()); painter.drawPath(item.path())
