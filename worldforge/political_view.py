"""Political overlay and shared on-screen/export label placement."""
from dataclasses import dataclass
from math import sqrt

from PySide6.QtCore import QPointF,QRectF,Qt
from PySide6.QtGui import QColor,QFont,QPainterPath,QPen,QTransform
from PySide6.QtWidgets import QGraphicsItem,QGraphicsPathItem
from shapely.geometry import box

from .political_geometry import PoliticalGeometry


def geometry_path(geometry):
    path=QPainterPath()
    path.setFillRule(Qt.FillRule.OddEvenFill)
    def line(coords,closed=False):
        coords=list(coords)
        if not coords: return
        path.moveTo(coords[0][0],-coords[0][1])
        for x,y in coords[1:]: path.lineTo(x,-y)
        if closed or coords[0]==coords[-1]: path.closeSubpath()
    def visit(geom):
        if geom.is_empty: return
        if geom.geom_type=='Polygon':
            line(geom.exterior.coords,True)
            for ring in geom.interiors: line(ring.coords,True)
        elif geom.geom_type in {'LineString','LinearRing'}:
            line(geom.coords)
        elif hasattr(geom,'geoms'):
            for child in geom.geoms: visit(child)
    visit(geometry)
    return path


def border_pen():
    pen=QPen(QColor('#31434a'),1.6)
    pen.setCosmetic(True)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def label_pen():
    pen=QPen(QColor('#fffdf2'),3)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    pen.setCosmetic(True)
    return pen


class CountryLabelItem(QGraphicsPathItem):
    """Paint the halo behind the glyph fill, so narrow CJK strokes stay legible."""
    def paint(self,painter,option,widget=None):
        painter.setPen(label_pen())
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(self.path())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#1c2c35'))
        painter.drawPath(self.path())


@dataclass
class LabelPlacement:
    country_id: str
    path: QPainterPath
    anchor: QPointF
    pixel_center: QPointF
    pixel_box: QRectF
    font_size: int


class PoliticalOverlay:
    def __init__(self,view):
        self.view=view
        self.project=None
        self.engine=PoliticalGeometry({})
        self.fill_items={}
        self.label_items={}
        self.paths={}
        self.text_paths={}
        self.border_item=self.view.scene().addPath(QPainterPath(),border_pen())
        self._passive(self.border_item,13)
        self.border_item.setVisible(False)

    def _passive(self,item,z):
        item.setData(1,'POLITICAL')
        item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        item.setAcceptHoverEvents(False)
        item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable,False)
        item.setZValue(z)

    def reset(self,features):
        for item in (*self.fill_items.values(),*self.label_items.values()):
            self.view.scene().removeItem(item)
        self.fill_items.clear()
        self.label_items.clear()
        self.paths.clear()
        self.engine=PoliticalGeometry(features)
        self.project=None
        self.border_item.setPath(QPainterPath())
        self.border_item.setVisible(False)

    def active(self):
        layer=self.view.layers.get('ADM1')
        return bool(self.view.display_mode=='political' and layer and layer.visible and layer.ready and self.project is not None)

    def sync(self):
        if self.project is None: return
        changed=self.engine.sync(self.project)
        for cid in set(self.fill_items)-set(self.engine.countries):
            self.view.scene().removeItem(self.fill_items.pop(cid))
            self.paths.pop(cid,None)
            label=self.label_items.pop(cid,None)
            if label: self.view.scene().removeItem(label)
        for cid,shape in self.engine.countries.items():
            if cid in changed or cid not in self.paths:
                self.paths[cid]=geometry_path(shape.geometry)
            item=self.fill_items.get(cid)
            if item is None:
                item=self.view.scene().addPath(self.paths[cid],QPen(Qt.PenStyle.NoPen))
                self._passive(item,11)
                self.fill_items[cid]=item
            elif cid in changed:
                item.setPath(self.paths[cid])
            item.setBrush(QColor(self.project.countries[cid].color))
        if changed:
            self.border_item.setPath(geometry_path(self.engine.boundary))
        self.set_visibility()

    def set_visibility(self):
        active=self.active()
        self.border_item.setVisible(active)
        for item in self.fill_items.values(): item.setVisible(active)
        if not active:
            for item in self.label_items.values(): item.setVisible(False)
        else:
            self.update_labels()

    def text_path(self,name,size):
        key=(name,size)
        if key not in self.text_paths:
            font=QFont('Microsoft YaHei UI')
            font.setPixelSize(size)
            font.setBold(True)
            path=QPainterPath()
            path.addText(0,0,font,name)
            center=path.boundingRect().center()
            self.text_paths[key]=QTransform.fromTranslate(-center.x(),-center.y()).map(path)
        return self.text_paths[key]

    def layout_labels(self,source,scale,width,height):
        if self.project is None or scale<=0: return []
        viewport=QRectF(0,0,width,height)
        occupied=[]
        placements=[]
        shapes=sorted(self.engine.countries.values(),key=lambda shape:(-shape.geometry.area,shape.country_id))
        for shape in shapes:
            name=self.project.countries[shape.country_id].name
            placed=False
            for index,component in enumerate(shape.components):
                left,bottom,right,top=component.bounds
                bounds=QRectF(left,-top,right-left,top-bottom)
                if not bounds.intersects(source): continue
                minimum=self.text_path(name,9).boundingRect().adjusted(-2,-2,2,2)
                if bounds.width()*scale<minimum.width() or bounds.height()*scale<minimum.height(): continue
                point=shape.anchor(index)
                anchor=QPointF(point.x,-point.y)
                pixel=QPointF((anchor.x()-source.left())*scale,(anchor.y()-source.top())*scale)
                desired=min(26,max(9,int(sqrt(component.area)*scale*0.22)))
                for size in range(desired,8,-1):
                    path=self.text_path(name,size)
                    rect=path.boundingRect().adjusted(-2,-2,2,2)
                    pixel_box=rect.translated(pixel)
                    if not viewport.contains(pixel_box): continue
                    if any(pixel_box.intersects(other) for other in occupied): continue
                    half_width=rect.width()/scale/2
                    half_height=rect.height()/scale/2
                    if not component.covers(box(point.x-half_width,point.y-half_height,
                                                point.x+half_width,point.y+half_height)):
                        continue
                    occupied.append(pixel_box.adjusted(-3,-3,3,3))
                    placements.append(LabelPlacement(shape.country_id,path,anchor,pixel,pixel_box,size))
                    placed=True
                    break
                if placed: break
        return placements

    def update_labels(self):
        if not self.active(): return
        source=self.view.mapToScene(self.view.viewport().rect()).boundingRect()
        scale=self.view.transform().m11()
        placements=self.layout_labels(source,scale,self.view.viewport().width(),self.view.viewport().height())
        for item in self.label_items.values(): item.setVisible(False)
        for placement in placements:
            item=self.label_items.get(placement.country_id)
            if item is None:
                item=CountryLabelItem(placement.path)
                item.setPen(label_pen())
                self.view.scene().addItem(item)
                self._passive(item,40)
                item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations,True)
                self.label_items[placement.country_id]=item
            item.setPath(placement.path)
            item.setPos(placement.anchor)
            item.setData(0,placement.country_id)
            item.setData(2,placement.font_size)
            item.setVisible(True)
