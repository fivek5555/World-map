"""Derived region unions. Original feature paths remain the indexed hit layer."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPen
from shapely import union_all
from .lod import RegionItem
from .political_view import geometry_path


class RegionOverlay:
    def __init__(self, view):
        self.view = view
        self.items = {}
        self.cache = {}
        self.features = None
        self.members = {}

    def reset(self):
        for item in self.items.values():
            self.view.scene().removeItem(item)
        self.items.clear()
        self.cache.clear()
        self.members.clear()
        self.features = None
        self.engine = None

    def sync(self):
        view = self.view
        layer = view.layers.get('ADM1')
        project = view.political.project
        active = view.region_mode and layer and layer.ready and layer.visible and project
        previous = set(self.members)
        if not active:
            if not view.lod.active(): self._restore_pens(layer, previous)
            if view.display_mode == 'political' and not view.lod.enabled and previous:
                view.political.border_item.setPath(geometry_path(view.political.engine.boundary))
            for item in self.items.values(): item.setVisible(False)
            self.members = {}
            return
        if self.features is not layer.features:
            self.cache.clear()
            self.features = layer.features
            self.engine = view.political.engine
        self.members = {fid: frozenset(r.member_feature_ids) for r in project.regions.values() for fid in r.member_feature_ids}
        for key in set(self.items)-set(project.regions):
            view.scene().removeItem(self.items.pop(key))
            self.cache.pop(key, None)
        for key, region in project.regions.items():
            members = frozenset(region.member_feature_ids)
            if key not in self.cache or self.cache[key][0] != members:
                geometry = union_all([self.engine.feature_geometry(fid) for fid in sorted(members)])
                self.cache[key] = (members, geometry_path(geometry), geometry)
            if key not in self.items:
                item = RegionItem(self.cache[key][1], view)
                view.scene().addItem(item)
                item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                item.setAcceptHoverEvents(False)
                item.setData(1, 'REGION')
                self.items[key] = item
            item = self.items[key]
            item.setPath(self.cache[key][1])
            selected = bool(members & view.selected_ids)
            owners = {project.ownership.get(fid) for fid in members}
            owner = next(iter(owners)) if len(owners) == 1 else None
            color = project.map_color(owner,self.view.display_mode=='faction') if owner else (self.view.theme.land if len(owners) == 1 else '#b9bec6')
            pen = QPen(QColor('#e6bc68' if selected else self.view.theme.fine), 1.5 if selected else .7)
            pen.setCosmetic(True)
            item.setPen(pen)
            item.setBrush(QColor('#e6bc68' if selected else color))
            item.setZValue(21 if selected else 12)
            item.setVisible(True)
        if not view.lod.active(): self._restore_pens(layer, previous-set(self.members))
        if view.display_mode == 'political' and not view.lod.enabled:
            geometry = union_all([self.cache[key][2] for key in project.regions])
            view.political.border_item.setPath(geometry_path(view.political.engine.boundary.difference(geometry)))
        if not view.lod.active():
            for fid in self.members:
                for item in layer.items[fid]: item.setPen(QPen(Qt.PenStyle.NoPen))

    def _restore_pens(self, layer, ids):
        if layer:
            for fid in ids:
                for item in layer.items.get(fid, ()):
                    selected = fid in self.view.selected_ids
                    pen = QPen(QColor('#e6bc68' if selected else self.view.theme.fine), 1.5 if selected else .55)
                    pen.setCosmetic(True)
                    if self.view.display_mode == 'political' and not selected:
                        pen = QPen(Qt.PenStyle.NoPen)
                    item.setPen(pen)

    def paint(self, painter):
        # Export never includes selection highlights.
        project = self.view.political.project
        for key, item in self.items.items():
            if not item.isVisible(): continue
            members = project.regions[key].member_feature_ids
            owners = {project.ownership.get(fid) for fid in members}
            owner = next(iter(owners)) if len(owners) == 1 else None
            painter.setBrush(QColor(project.map_color(owner,self.view.display_mode=='faction') if owner else self.view.theme.land if len(owners) == 1 else '#b9bec6'))
            pen = QPen(QColor(self.view.theme.fine), .7)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawPath(item.path())
