"""Independent map layers, indexed hit testing, selection and navigation."""
from dataclasses import dataclass, field
from math import ceil
from time import perf_counter

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QWheelEvent
from PySide6.QtWidgets import QApplication, QGraphicsPathItem, QGraphicsScene, QGraphicsView

from shapely import STRtree
from shapely.geometry import box, Point

from .models import FeatureStyle, MapFeature, Polygon
from .projection import project
from .political_geometry import PoliticalGeometryError
from .political_view import PoliticalOverlay
from .reference_view import ReferenceOverlay
from .context_layers import ContextLayers
from .region_view import RegionOverlay
from .lod import DetailController, FeatureItem

WORLD_RECT = QRectF(-180, -90, 360, 180)


class BaseStyle:
    def fill_color(self, feature: MapFeature) -> str:
        return "#b4c6a2" if feature.admin_level == 0 else "#c9d4b4"


def polygon_path(polygon: Polygon) -> QPainterPath:
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.OddEvenFill)
    for ring in polygon:
        path.moveTo(QPointF(*project(*ring[0])))
        for point in ring[1:]:
            path.lineTo(QPointF(*project(*point)))
        path.closeSubpath()
    return path


@dataclass
class MapLayer:
    features: dict[str, MapFeature]
    style: FeatureStyle
    visible: bool = True
    items: dict[str, list[QGraphicsPathItem]] = field(default_factory=dict)
    ready: bool = False
    hit_items: tuple = ()
    hit_index: object = None
    delta_items: tuple = ()
    delta_index: object = None
    hit_dirty: int = 0


class MapView(QGraphicsView):
    selection_changed = Signal(object)
    feature_clicked = Signal(object)
    pointer_moved = Signal(object)
    stroke_started = Signal(str)
    stroke_feature = Signal(object)
    stroke_ended = Signal()
    stroke_cancelled = Signal()
    layer_progress = Signal(str, int, int)
    layer_loaded = Signal(str)
    display_error = Signal(str)
    display_mode_changed = Signal(str)
    lod_changed = Signal(int)

    def __init__(self, features: tuple[MapFeature, ...], style: FeatureStyle | None = None, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setMouseTracking(True)
        self.scene().setItemIndexMethod(QGraphicsScene.ItemIndexMethod.BspTreeIndex)
        self.setSceneRect(WORLD_RECT.adjusted(-12, -8, 12, 8))
        self.setBackgroundBrush(QColor("#c3dce7"))
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self._zoom = 1.0
        self._initial_fit = False
        self._press_position = None
        self._dragged = False
        self.selected_id: str | None = None
        self.selected_ids: set[str] = set()
        self.tool = "browse"
        self._painting = False
        self._stroke_seen: set[str] = set()
        self._stroke_position = None
        self._pan_position = None
        self._pan_button = None
        self._space_down = False
        self.layers: dict[str, MapLayer] = {}
        self.feature_items: dict[str, list[QGraphicsPathItem]] = {}
        self.display_mode = "automatic"
        self.region_mode = False
        self.region_overlay = RegionOverlay(self)
        self.political = PoliticalOverlay(self)
        self.references = ReferenceOverlay(self)
        self.context = ContextLayers(self)
        self.lod = DetailController(self)
        self.set_features(features, style or BaseStyle())

    def edit_members(self, feature_id):
        project = self.political.project
        if self.region_mode and project:
            for region in project.regions.values():
                if feature_id in region.member_feature_ids:
                    return set(region.member_feature_ids)
        return {feature_id}

    def set_region_mode(self, enabled):
        self.finish_stroke()
        self.region_mode = bool(enabled)
        self.cancel_selection()
        self.set_display_mode(self.display_mode)

    def sync_regions(self):
        try:
            self.region_overlay.sync()
        except (ValueError, KeyError, RuntimeError) as exc:
            self.region_mode = False
            self.region_overlay.sync()
            self.display_error.emit('地区合并失败，已退出地区模式：'+str(exc))
        if hasattr(self, 'lod'):
            self.lod.sync()

    def set_features(self, features: tuple[MapFeature, ...], style: FeatureStyle):
        """Compatibility entry point: replace ADM0 only, retain other layers."""
        self.add_layer("ADM0", features, style)

    def remove_layer(self, layer_id: str):
        if layer_id == "ADM1":
            self.cancel_stroke()
            self.lod.reset()
            self.region_overlay.reset()
            self.political.reset({})
        layer = self.layers.pop(layer_id, None)
        if layer is None:
            return
        if self.selected_id in layer.features:
            self.select_feature(None)
        for feature_id, items in layer.items.items():
            for item in items:
                self.scene().removeItem(item)
            self.feature_items.pop(feature_id, None)

    def add_layer(self, layer_id: str, features: tuple[MapFeature, ...],
                  style: FeatureStyle | None = None, *, incremental: bool = False, visible: bool = True):
        if len({f.feature_id for f in features}) != len(features):
            raise ValueError("Duplicate feature IDs within layer")
        other_ids = {fid for key, value in self.layers.items() if key != layer_id for fid in value.features}
        if any(f.feature_id in other_ids for f in features):
            raise ValueError("Feature IDs must be unique across layers")
        previous=self.layers.get(layer_id)
        if layer_id=='ADM1' and previous and previous.ready and not incremental:
            updated={f.feature_id:f for f in features}
            changed={fid for fid in previous.features.keys()|updated.keys() if previous.features.get(fid) is not updated.get(fid)}
            new_style=style or BaseStyle()
            editor_changed=getattr(previous.style,'editor',None) is not getattr(new_style,'editor',None)
            previous.style=new_style;previous.visible=visible
            for fid in changed:
                for item in previous.items.pop(fid,[]):self.scene().removeItem(item)
                self.feature_items.pop(fid,None)
            previous.features=updated
            for fid in changed & updated.keys():self._add_feature(layer_id,previous,updated[fid])
            self.selected_ids.intersection_update(updated)
            if self.selected_id not in updated:self.selected_id=next(iter(self.selected_ids),None)
            if changed:
                previous.hit_dirty+=len(changed)
                if previous.hit_index is None or previous.hit_dirty>128 or getattr(self.political.project,'cow',None) is None:
                    previous.hit_index=None;previous.hit_items=();previous.delta_items=();previous.delta_index=None;previous.hit_dirty=0
                else:
                    extra=[item for item in previous.delta_items if item in previous.items.get(item.data(0),())]
                    extra.extend(item for fid in changed & updated.keys() for item in previous.items[fid])
                    previous.delta_items=tuple(extra)
                    rects=[item.path().boundingRect() for item in extra]
                    previous.delta_index=STRtree([box(r.left(),r.top(),r.right(),r.bottom()) for r in rects]) if rects else None
                self.political.engine.update_features(updated,changed)
                self.lod._fine_key=None
                for rid,r in getattr(self.political.project,'regions',{}).items():
                    if changed.intersection(r.member_feature_ids):self.region_overlay.cache.pop(rid,None)
            else:self.political.engine.features=updated
            self.region_overlay.features=updated;self.region_overlay.engine=self.political.engine
            if editor_changed:self.refresh_features(layer_id,set(updated)-changed)
            return
        self.remove_layer(layer_id)
        layer = MapLayer({f.feature_id: f for f in features}, style or BaseStyle(), visible)
        self.layers[layer_id] = layer
        if layer_id == "ADM1":
            self.political.reset(layer.features)
        iterator = iter(features)
        completed = 0

        def batch():
            nonlocal completed
            if self.layers.get(layer_id) is not layer:
                return  # a replaced/removed layer cancels its scheduled batches
            deadline = perf_counter() + 0.012
            while True:
                feature = next(iterator, None)
                if feature is None:
                    layer.ready = True
                    self.layer_progress.emit(layer_id, completed, len(features))
                    self.layer_loaded.emit(layer_id)
                    return
                self._add_feature(layer_id, layer, feature)
                completed += 1
                if incremental and perf_counter() >= deadline:
                    self.layer_progress.emit(layer_id, completed, len(features))
                    QTimer.singleShot(0, batch)
                    return
        if incremental:
            QTimer.singleShot(0, batch)
        else:
            batch()

    def _add_feature(self, layer_id: str, layer: MapLayer, feature: MapFeature):
        pen = QPen(QColor("#52675e"), 0.55 if layer_id == "ADM1" else 0.7)
        pen.setCosmetic(True)
        if self.display_mode == "political":
            pen = QPen(Qt.PenStyle.NoPen)
        items = []
        for polygon in feature.polygons:
            color = "#c9d4b4" if self.display_mode == "political" and layer_id == "ADM0" else layer.style.fill_color(feature)
            item = FeatureItem(polygon_path(polygon), self, feature.feature_id)
            item.setPen(pen)
            item.setBrush(QColor(color))
            self.scene().addItem(item)
            item.setData(0, feature.feature_id)
            item.setData(1, layer_id)
            item.setZValue(10 if layer_id == "ADM1" else 0)
            self._draw_sequence=getattr(self,'_draw_sequence',0)+1
            item.setData(3,self._draw_sequence)
            item.setVisible(layer.visible)
            # Let the view retain full control of left-button drag versus click.
            item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            item.setToolTip(f"{feature.name} | {feature.country_name} | {feature.feature_id}")
            items.append(item)
        layer.items[feature.feature_id] = items
        self.feature_items[feature.feature_id] = items

    def set_layer_visible(self, layer_id: str, visible: bool):
        if layer_id == "ADM1" and not visible:
            self.cancel_stroke()
        layer = self.layers.get(layer_id)
        if layer is None:
            return
        layer.visible = visible
        for items in layer.items.values():
            for item in items:
                item.setVisible(visible)
        if not visible and self.selected_id in layer.features:
            self.select_feature(None)
        self.sync_politics()
        self.political.set_visibility()
        self.sync_regions()

    def feature_at(self, position: QPointF) -> MapFeature | None:
        layer = self.layers.get("ADM1")
        if not layer or not layer.visible or not layer.ready:
            return None
        self.ensure_hit_index(layer)
        candidates = set()
        for item in self.query_items(layer,Point(position.x(), position.y())):
            # Exact geographic fill only: ignore pen width, opacity, paint LOD and
            # passive items. OddEven paths preserve holes and multipart pieces.
            if item.path().contains(item.mapFromScene(position)):
                candidates.add(item.data(0))
        return layer.features[min(candidates)] if candidates else None

    def query_items(self,layer,shape):
        self.ensure_hit_index(layer)
        for tree,items in ((layer.hit_index,layer.hit_items),(layer.delta_index,layer.delta_items)):
            if tree is None:continue
            for index in tree.query(shape):
                item=items[int(index)]
                if item in layer.items.get(item.data(0),()):yield item

    def ensure_hit_index(self, layer=None):
        layer = layer or self.layers.get('ADM1')
        if layer is not None and layer.ready and layer.hit_index is None:
            layer.hit_items = tuple(item for items in layer.items.values() for item in items)
            rects = [item.path().boundingRect() for item in layer.hit_items]
            layer.hit_index = STRtree([box(r.left(), r.top(), r.right(), r.bottom()) for r in rects])

    def select_feature(self, feature_id: str | None):
        self.set_selection(self.edit_members(feature_id) if feature_id else set(), feature_id)

    def toggle_feature(self, feature_id: str):
        ids = self.selected_ids ^ self.edit_members(feature_id)
        self.set_selection(ids, feature_id if feature_id in ids else None)

    def set_selection(self, feature_ids, primary=None):
        layer = self.layers.get("ADM1")
        ids = set(feature_ids)
        if self.region_mode:
            ids = set().union(*(self.edit_members(fid) for fid in ids)) if ids else set()
        if ids and (not layer or not layer.visible or not layer.ready or not ids.issubset(layer.items)):
            return
        primary = primary if primary in ids else (min(ids) if ids else None)
        old_ids = self.selected_ids
        if old_ids == ids and self.selected_id == primary:
            return
        self.selected_ids = ids
        self.selected_id = primary
        for fid in old_ids ^ ids:
            if not layer or fid not in layer.items:
                continue
            selected = fid in ids
            color = "#f4bc58" if selected else layer.style.fill_color(layer.features[fid])
            pen = QPen(QColor("#b45309" if selected else "#52675e"), 1.5 if selected else 0.55)
            pen.setCosmetic(True)
            if not selected and self.display_mode == "political":
                pen = QPen(Qt.PenStyle.NoPen)
            for item in layer.items[fid]:
                item.setBrush(QColor(color))
                item.setPen(pen)
                item.setZValue(20 if selected else 10)
        self.sync_regions()
        self.selection_changed.emit(layer.features[primary] if primary else None)

    def refresh_layer_style(self, layer_id: str, style: FeatureStyle):
        """Future territory coloring can supply a style without changing geometry."""
        layer = self.layers[layer_id]
        layer.style = style
        for fid, items in layer.items.items():
            if fid not in self.selected_ids:
                for item in items:
                    item.setBrush(QColor(style.fill_color(layer.features[fid])))

    def refresh_features(self, layer_id: str, feature_ids):
        """Repaint affected territories in place, retaining selection and paths."""
        layer = self.layers.get(layer_id)
        if layer is None:
            return
        for fid in feature_ids:
            if fid in layer.items and fid not in self.selected_ids:
                color = QColor(layer.style.fill_color(layer.features[fid]))
                for item in layer.items[fid]:
                    item.setBrush(color)

    def set_political_project(self, project):
        self.political.project = project
        self.sync_politics()
        self.sync_regions()

    def sync_politics(self):
        layer = self.layers.get("ADM1")
        if layer and layer.ready:
            try:
                self.political.sync()
            except PoliticalGeometryError as exc:
                self.display_mode = "administrative"
                self.set_display_mode("administrative")
                self.display_error.emit(str(exc))

    def political_appearance(self):
        """Display preference only; never changes the active editing unit/tool."""
        return self.display_mode == "political" or (self.display_mode == "automatic"
                and self.lod.active() and self.lod.level == 0)

    def set_display_mode(self, mode):
        if mode not in {"automatic", "administrative", "political"}:
            raise ValueError("Unknown map display mode")
        # A display change commits an in-flight gesture instead of losing it.
        self.finish_stroke()
        self.display_mode = mode
        for layer_id, layer in self.layers.items():
            for fid, items in layer.items.items():
                selected = layer_id == "ADM1" and fid in self.selected_ids
                pen = QPen(QColor("#b45309" if selected else "#52675e"),
                           1.5 if selected else (0.55 if layer_id == "ADM1" else 0.7))
                pen.setCosmetic(True)
                if mode == "political" and not selected:
                    pen = QPen(Qt.PenStyle.NoPen)
                for item in items:
                    item.setPen(pen)
                    if layer_id == "ADM0":
                        item.setBrush(QColor("#c9d4b4" if mode == "political" else layer.style.fill_color(layer.features[fid])))
        self.lod._opacity_key = None
        self.lod._visibility_signature = None
        self.sync_politics()
        self.political.set_visibility()
        self.sync_regions()
        self.lod.scale_changed()
        self.display_mode_changed.emit(self.display_mode)
        return self.display_mode == mode

    def render_map_image(self, width=2400, scope="viewport"):
        from .map_export import render_map
        if scope not in {"viewport", "world"}:
            raise ValueError("导出范围必须为当前视口或全世界")
        source = WORLD_RECT if scope == "world" else self.mapToScene(self.viewport().rect()).boundingRect()
        return render_map(self, source, width)

    def export_png(self, path, width=2400, scope="viewport", *, overwrite=False):
        from .map_export import save_png
        from pathlib import Path
        if Path(path).resolve() in self.references.source_paths:
            raise ValueError('不能覆盖原始参考图片，请选择其他导出路径')
        image = self.render_map_image(width, scope)
        save_png(image, path, overwrite=overwrite)
        return image.size()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "political"):
            self.lod.scale_changed()
            self.political.update_labels()

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        if hasattr(self, "political"):
            self.lod.scale_changed()
            self.political.update_labels(defer=True)

    def scale(self, sx, sy):
        super().scale(sx, sy)
        if hasattr(self, "political"):
            self.lod.scale_changed()
            self.political.update_labels()

    def fitInView(self, *args):
        super().fitInView(*args)
        if hasattr(self, "lod"):
            self.lod.scale_changed()
            self.political.update_labels()

    def set_tool(self, tool):
        if tool not in {"browse", "brush", "select", "erase"}:
            raise ValueError("Unknown map tool")
        self.cancel_stroke()
        self._press_position = None
        self.tool = tool
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag if tool == "browse" else QGraphicsView.DragMode.NoDrag)

    def cancel_stroke(self):
        if self._painting:
            self._painting = False
            self._stroke_position = None
            self._stroke_seen.clear()
            self._press_position = None
            self.stroke_cancelled.emit()

    def finish_stroke(self):
        if self._painting:
            self._painting = False
            self._stroke_position = None
            self._stroke_seen.clear()
            self._press_position = None
            self.stroke_ended.emit()

    def cancel_selection(self):
        self.cancel_stroke()
        self.select_feature(None)

    def _trace_stroke(self, position):
        before = self._stroke_position if self._stroke_position is not None else position
        delta = position - before
        steps = max(1, ceil(max(abs(delta.x()), abs(delta.y())) / 2))
        for index in range(1, steps + 1):
            point = before + delta * (index / steps)
            if not self.viewport().rect().contains(point.toPoint()):
                continue
            feature = self.feature_at(self.mapToScene(point.toPoint()))
            if feature and feature.feature_id not in self._stroke_seen:
                self._stroke_seen.add(feature.feature_id)
                self.select_feature(feature.feature_id)
                self.stroke_feature.emit(feature)
        self._stroke_position = position

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton or (event.button() == Qt.MouseButton.LeftButton and self._space_down):
            self.cancel_stroke()
            self._press_position = None
            self._pan_position = event.position().toPoint()
            self._pan_button = event.button()
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_position = event.position().toPoint()
            self._dragged = False
            if self.tool in {"brush", "erase"}:
                self._painting = True
                self._stroke_seen.clear()
                self._stroke_position = event.position()
                self.stroke_started.emit(self.tool)
                if not self._painting:
                    event.accept()
                    return
                self._trace_stroke(event.position())
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        self.pointer_moved.emit(self.mapToScene(event.position().toPoint()))
        if self._pan_position is not None:
            position = event.position().toPoint()
            delta = position - self._pan_position
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            self._pan_position = position
            event.accept()
            return
        if self._painting:
            self._trace_stroke(event.position())
            event.accept()
            return
        if self._press_position is not None:
            if (event.position().toPoint() - self._press_position).manhattanLength() >= QApplication.startDragDistance():
                self._dragged = True
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._pan_position is not None and event.button() == self._pan_button:
            self._pan_position = self._pan_button = None
            event.accept()
            return
        if self._painting and event.button() == Qt.MouseButton.LeftButton:
            self._trace_stroke(event.position())
            self.finish_stroke()
            event.accept()
            return
        click = (event.button() == Qt.MouseButton.LeftButton and self._press_position is not None
                 and not self._dragged and (event.position().toPoint() - self._press_position).manhattanLength()
                 < QApplication.startDragDistance())
        self._press_position = None
        super().mouseReleaseEvent(event)
        if click:
            feature = self.feature_at(self.mapToScene(event.position().toPoint()))
            modifiers = event.modifiers()
            extending = modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
            if extending and feature:
                if modifiers & Qt.KeyboardModifier.ControlModifier:
                    self.toggle_feature(feature.feature_id)
                else:
                    self.set_selection(self.selected_ids | self.edit_members(feature.feature_id), feature.feature_id)
            elif not extending:
                self.select_feature(feature.feature_id if feature else None)
            # Modified clicks only change selection, never invoke region painting.
            if feature and not extending:
                self.feature_clicked.emit(feature)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.cancel_stroke()
            self.select_feature(None)
            event.accept()
        elif event.key() == Qt.Key.Key_Space:
            self._space_down = True
            event.accept()
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Space:
            self._space_down = False
            event.accept()
        else:
            super().keyReleaseEvent(event)

    def focusOutEvent(self, event):
        self.cancel_stroke()
        self._space_down = False
        self._pan_position = self._pan_button = self._press_position = None
        super().focusOutEvent(event)

    def fit_world(self):
        self.cancel_stroke()
        self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
        self._zoom = 1.0
        self.political.update_labels()
        self.lod.scale_changed()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._initial_fit:
            self.fit_world()
            self._initial_fit = True

    def wheelEvent(self, event: QWheelEvent):
        self.cancel_stroke()
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if not delta:
            event.ignore()
            return
        self._wheel_updating = True
        target = max(0.5, min(40.0, self._zoom * 1.2 ** (max(-1200, min(1200, delta)) / 120)))
        position = event.position().toPoint()
        before = self.mapToScene(position)
        self.scale(target / self._zoom, target / self._zoom)
        after = self.mapToScene(position)
        offset = after - before
        self.translate(offset.x(), offset.y())
        self._zoom = target
        self._wheel_updating = False
        self.political.update_labels(defer=True)
        self.lod.scale_changed()
        event.accept()
