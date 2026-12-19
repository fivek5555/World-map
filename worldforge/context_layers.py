"""Passive geography references sharing the view's LOD policy and exact source data."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import QGraphicsPathItem
from shapely import union_all

from .political_geometry import PoliticalGeometry
from .political_view import geometry_path, border_pen


class ContextLayers:
    def __init__(self, view):
        self.view = view
        self.custom_active = False
        self.items = {}
        self.signatures = {}
        self.visibility = {'modern': True, 'historical': True}
        self.sources = {}
        self.engines = {}
        self.details = {}
        self.grouped = {}
        self.region_cache = {}
        self._visible_signature = None
        self.geometry_builds = 0
        self.region_builds = 0
        self.political_builds = 0
        self.visibility_updates = 0

    @property
    def level(self):
        # Even when the active editing layer is hidden, passive layers use the
        # same policy; they never create a second threshold/hysteresis controller.
        return self.view.lod.level if self.view.lod.enabled else 2

    def _detail_item(self, key, name, path, *, fill=None, pen=None):
        detail = self.details.setdefault(key, {})
        if name not in detail:
            item = QGraphicsPathItem()
            item.setData(1, 'READ_ONLY_CONTEXT')
            item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            item.setAcceptHoverEvents(False)
            self.view.scene().addItem(item)
            detail[name] = item
        item = detail[name]
        item.setPath(path)
        item.setBrush(QColor(fill) if fill else Qt.BrushStyle.NoBrush)
        item.setPen(pen if pen is not None else QPen(Qt.PenStyle.NoPen))
        item.setZValue((-14 if key == 'modern' else 17) if fill else (-5 if key == 'modern' else 18))
        return item

    def set_geometry(self, key, features, style):
        project = getattr(getattr(style, 'editor', None), 'project', None)
        colors = tuple((f.feature_id, self.view.feature_fill(style,f)) for f in features)
        owners = tuple(sorted(project.ownership.items())) if project else ()
        palette = tuple(sorted((cid,c.color) for cid,c in project.countries.items())) if project else ()
        regions = tuple(sorted((rid,tuple(r.member_feature_ids)) for rid,r in project.regions.items())) if project else ()
        signature = (id(features), colors, owners, palette, regions)
        if self.signatures.get(key) == signature:
            return
        from .map_view import polygon_path
        old = self.signatures.get(key)
        geometry_changed = old is None or self.sources.get(key) is not features
        if geometry_changed:
            self.geometry_builds += 1
            for item in self.items.pop(key, []): self.view.scene().removeItem(item)
            for item in self.details.pop(key, {}).values(): self.view.scene().removeItem(item)
            self.region_cache[key] = {}
            self.sources[key] = features
            self.engines[key] = PoliticalGeometry({f.feature_id:f for f in features})
            items = []
            for feature in features:
                for polygon in feature.polygons:
                    path = polygon_path(polygon)
                    for outline in (False, True):
                        item = QGraphicsPathItem(path)
                        item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                        item.setAcceptHoverEvents(False)
                        item.setData(1, 'READ_ONLY_CONTEXT')
                        item.setData(0, feature.feature_id)
                        pen = QPen(QColor(self.view.theme.fine), .55)
                        pen.setCosmetic(True)
                        item.setPen(pen if outline else QPen(Qt.PenStyle.NoPen))
                        item.setBrush(Qt.BrushStyle.NoBrush if outline else QColor(self.view.feature_fill(style,feature)))
                        item.setZValue((-5 if outline else -14) if key == 'modern' else (18 if outline else 17))
                        self.view.scene().addItem(item)
                        items.append(item)
            self.items[key] = items
            engine = self.engines[key]
            # Reuse the existing low-detail global land source for the modern
            # reference, dissolving ALL ADM0 borders. It supplies coastline only,
            # never the fictional political boundary (which uses ownership).
            base = self.view.layers.get('ADM0')
            coast_engine = PoliticalGeometry(base.features) if key == 'modern' and base and base.features else engine
            land = union_all([coast_engine.feature_geometry(fid) for fid in coast_engine.features])
            self._detail_item(key, 'land', geometry_path(land), fill=self.view.theme.land)
            pen = QPen(QColor('#101b29'), .6); pen.setCosmetic(True)
            self._detail_item(key, 'coast', geometry_path(land.boundary if not land.is_empty else land), pen=pen)
        elif old[1] != colors:
            colors_by_id = dict(colors)
            for index, item in enumerate(self.items[key]):
                if not index % 2:
                    color = QColor(colors_by_id[item.data(0)])
                    if item.brush().color() != color: item.setBrush(color)
        engine = self.engines[key]
        if project:
            changed = engine.sync(project)
            if geometry_changed or changed or old[3] != palette:
                self.political_builds += 1
                for name in [n for n in self.details[key] if n.startswith('country:')]:
                    self.view.scene().removeItem(self.details[key].pop(name))
                for cid, shape in engine.countries.items():
                    self._detail_item(key,'country:'+cid,geometry_path(shape.geometry), fill=project.countries[cid].color)
                self._detail_item(key,'political',geometry_path(engine.boundary),pen=self.view.lod.border_line_pen)
        if geometry_changed or old[4] != regions:
            self.region_builds += 1
            cache = self.region_cache[key]
            grouped = set()
            parts = []
            for rid, members in regions:
                grouped.update(members)
                previous = cache.get(rid)
                if previous is None or previous[0] != members:
                    previous = (members,union_all([engine.feature_geometry(fid) for fid in members]))
                    cache[rid] = previous
                parts.append(previous[1].boundary)
            for rid in set(cache)-{rid for rid,_ in regions}: cache.pop(rid)
            self.grouped[key] = grouped
            pen = QPen(QColor(self.view.theme.region), .9); pen.setCosmetic(True)
            self._detail_item(key,'regions',geometry_path(union_all(parts)),pen=pen)
        self.signatures[key] = signature
        self._visible_signature = None
        self.sync()

    def sync(self):
        signature = (self.custom_active,self.level,tuple(sorted(self.visibility.items())),
                     self.geometry_builds,self.region_builds,self.political_builds)
        if signature == self._visible_signature: return
        self._visible_signature = signature
        self.visibility_updates += 1
        for key, items in self.items.items():
            visible = self.visibility[key] and (self.custom_active if key == 'modern' else not self.custom_active)
            for index, item in enumerate(items):
                outline = bool(index % 2)
                show = self.level == 2 or (key == 'historical' and outline and self.level == 1
                                          and item.data(0) not in self.grouped[key])
                want = visible and show
                if item.isVisible() != want:
                    item.setVisible(want)
            for name, item in self.details[key].items():
                show = (self.level < 2 if name in {'land','coast'} or name.startswith('country:')
                        else self.level >= 1 if name == 'regions' else True)
                want = visible and show
                if item.isVisible() != want:
                    item.setVisible(want)

    def paint(self, painter, key, *, outlines=None, source=None):
        # Exactly the same cached paths and visibility as native scene display.
        candidates = self.items.get(key, ())
        if outlines is not None:
            candidates = [item for i,item in enumerate(candidates) if bool(i % 2) == outlines]
        details = [item for item in self.details.get(key, {}).values()
                   if outlines is None or (item.brush().style() == Qt.BrushStyle.NoBrush) == outlines]
        for item in sorted([*candidates,*details],key=lambda i:i.zValue()):
            if not item.isVisible(): continue
            if source is not None and not source.intersects(item.boundingRect()): continue
            painter.setPen(item.pen()); painter.setBrush(item.brush()); painter.drawPath(item.path())
