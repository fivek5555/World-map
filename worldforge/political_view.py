"""Political overlay and shared on-screen/export label placement."""
from collections import OrderedDict
from dataclasses import dataclass
from math import atan2, cos, degrees, log2, radians, sin, sqrt, hypot, ceil
from unicodedata import combining

import numpy as np

from PySide6.QtCore import QPointF,QRectF,Qt,QTimer
from PySide6.QtGui import QColor,QFont,QFontMetricsF,QPainter,QPainterPath,QPen,QPixmap,QTransform
from PySide6.QtWidgets import QGraphicsItem,QGraphicsPathItem
from shapely import clip_by_rect, prepare, simplify, STRtree
from shapely.geometry import box, Point

from .political_geometry import PoliticalGeometry, polygon_parts
from shapely.ops import polylabel
from .country_labels import CountryLabelPolicy
from .label_geometry import analyze_component
from .cache import BoundedCache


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
    pen=QPen(QColor('#302b2b'),1.6)
    pen.setCosmetic(True)
    pen.setJoinStyle(Qt.PenJoinStyle.BevelJoin)
    return pen


def label_pen():
    pen=QPen(QColor('#17212d'),2.2)
    pen.setJoinStyle(Qt.PenJoinStyle.BevelJoin)
    pen.setCosmetic(True)
    return pen


FIXED_CANONICAL_PX = 64.0


@dataclass(frozen=True)
class FixedGeoLabel:
    """锚定在地理坐标系（Scene Units = 经纬度）的 HOI4 风格国名。"""
    country_id: str
    path: QPainterPath  # 原点在 anchor，坐标单位为地理度
    anchor: QPointF
    geo_height: float
    layout_kind: str = 'axis'


def _fixed_label_alpha(px_h: float, *, for_export: bool = False) -> tuple[float, float]:
    """计算地理固定国名在当前屏幕字高下的 (总透明度 alpha, 近景淡出系数 fade_out)。"""
    min_px = 4.5 if for_export else 5.0
    if px_h < min_px:
        return 0.0, 1.0
    fade_in = min(1.0, (px_h - min_px) / 3.5)
    if for_export:
        fade_out = 1.0 if px_h <= 180.0 else max(0.72, 1.0 - (px_h - 180.0) / 360.0 * 0.28)
        base_alpha = 0.96
    else:
        if px_h <= 96.0:
            fade_out = 1.0
        elif px_h <= 220.0:
            fade_out = 1.0 - (px_h - 96.0) / 124.0 * 0.74
        else:
            fade_out = max(0.16, 0.26 - (px_h - 220.0) / 260.0 * 0.10)
        base_alpha = 0.94
    return max(0.0, min(1.0, base_alpha * fade_in * fade_out)), fade_out


def paint_fixed_label(painter, path: QPainterPath, geo_height: float, scale: float, *, for_export: bool = False):
    """按当前缩放比例矢量绘制地理坐标固定国名（用于高清 PNG 导出与无缓存回退）。"""
    if path.isEmpty() or scale <= 0.0:
        return
    px_h = geo_height * scale
    alpha, fade_out = _fixed_label_alpha(px_h, for_export=for_export)
    if alpha <= 0.02:
        return

    stroke_w = max(1.0, min(3.6, px_h * 0.115))
    stroke_color = QColor('#17212d')
    stroke_color.setAlphaF(min(1.0, alpha * (0.45 + 0.50 * fade_out)))
    pen = QPen(stroke_color, stroke_w)
    pen.setCosmetic(True)
    pen.setJoinStyle(Qt.PenJoinStyle.BevelJoin)

    fill_color = QColor('#ece6da')
    fill_color.setAlphaF(alpha)

    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(path)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(fill_color)
    painter.drawPath(path)


class FixedGeoLabelItem(QGraphicsPathItem):
    """直接位于地图地理坐标系的国名图元：采用分级量化 Mipmap 位图缓存实现极速绘制与均匀透明淡化。"""
    MAX_CACHE_DIM = 1024

    def __init__(self, label: FixedGeoLabel):
        super().__init__(label.path)
        self.geo_height = label.geo_height
        self.layout_kind = label.layout_kind
        self._cache_bucket = None
        self._cache_pixmap = None
        self._cache_local_rect = QRectF()
        self.setPos(label.anchor)

    def update_label(self, label: FixedGeoLabel):
        self.geo_height = label.geo_height
        self.layout_kind = label.layout_kind
        self._cache_bucket = None
        self._cache_pixmap = None
        self.setPath(label.path)
        self.setPos(label.anchor)

    def _ensure_mipmap(self, px_h: float, dpr: float, interacting: bool):
        bucket = round(log2(max(1.0, px_h * dpr)) * 2.0)
        if self._cache_pixmap is not None:
            if self._cache_bucket == bucket:
                return True
            if interacting and self._cache_bucket is not None and abs(self._cache_bucket - bucket) <= 2:
                return True
        path = self.path()
        geo_bounds = path.boundingRect()
        if geo_bounds.isEmpty():
            return False
        bucket_phys_h = 2.0 ** (bucket / 2.0)
        render_scale = bucket_phys_h / max(1e-6, self.geo_height)
        raw_w = geo_bounds.width() * render_scale
        raw_h = geo_bounds.height() * render_scale
        max_dim = max(raw_w, raw_h)
        if max_dim > self.MAX_CACHE_DIM:
            render_scale *= self.MAX_CACHE_DIM / max_dim
            raw_w = geo_bounds.width() * render_scale
            raw_h = geo_bounds.height() * render_scale
        logical_px_h = (self.geo_height * render_scale) / max(1.0, dpr)
        stroke_phys = max(1.1, min(3.6, logical_px_h * 0.115)) * max(1.0, dpr)
        pad = ceil(stroke_phys) + 2
        pw = max(1, ceil(raw_w) + pad * 2)
        ph = max(1, ceil(raw_h) + pad * 2)
        if pw > self.MAX_CACHE_DIM + 32 or ph > self.MAX_CACHE_DIM + 32:
            return False

        pm = QPixmap(pw, ph)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setTransform(QTransform(
                render_scale, 0.0, 0.0, render_scale,
                pad - geo_bounds.left() * render_scale,
                pad - geo_bounds.top() * render_scale,
            ))
            pen = QPen(QColor('#17212d'), stroke_phys)
            pen.setCosmetic(True)
            pen.setJoinStyle(Qt.PenJoinStyle.BevelJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor('#ece6da'))
            p.drawPath(path)
        finally:
            p.end()

        pad_geo = pad / render_scale
        self._cache_pixmap = pm
        self._cache_bucket = bucket
        self._cache_local_rect = QRectF(
            geo_bounds.left() - pad_geo,
            geo_bounds.top() - pad_geo,
            pw / render_scale,
            ph / render_scale,
        )
        return True

    def paint(self, painter, option, widget=None):
        t = painter.worldTransform()
        scale = hypot(t.m11(), t.m12())
        if scale <= 0.0:
            return
        px_h = self.geo_height * scale
        alpha, _ = _fixed_label_alpha(px_h, for_export=False)
        if alpha <= 0.02:
            return
        dev = painter.device()
        dpr = max(1.0, float(dev.devicePixelRatioF())) if dev is not None and hasattr(dev, 'devicePixelRatioF') else 1.0
        interacting = bool(self.data(3))
        if self._ensure_mipmap(px_h, dpr, interacting) and self._cache_pixmap is not None:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.setOpacity(painter.opacity() * alpha)
            src = QRectF(0.0, 0.0, self._cache_pixmap.width(), self._cache_pixmap.height())
            painter.drawPixmap(self._cache_local_rect, self._cache_pixmap, src)
            painter.restore()
            return
        paint_fixed_label(painter, self.path(), self.geo_height, scale, for_export=False)


class CountryLabelItem(QGraphicsPathItem):
    """Paint the halo behind the glyph fill, so narrow CJK strokes stay legible."""
    def __init__(self, path=None):
        super().__init__(path) if path is not None else super().__init__()
        self._cache_pixmap = None
        self._cache_origin = QPointF()
        self._cache_dpr = 0.0

    def setPath(self, path):
        self._cache_pixmap = None
        super().setPath(path)

    def paint(self,painter,option,widget=None):
        path = self.path()
        if path.isEmpty():
            return
        dev = painter.device()
        dpr = max(1.0, float(dev.devicePixelRatioF())) if dev is not None and hasattr(dev, 'devicePixelRatioF') else 1.0
        if self._cache_pixmap is None or abs(self._cache_dpr - dpr) > 1e-3:
            bounds = path.boundingRect().adjusted(-4, -4, 4, 4)
            pw = ceil(bounds.width() * dpr)
            ph = ceil(bounds.height() * dpr)
            if 0 < pw <= 2048 and 0 < ph <= 2048:
                pm = QPixmap(pw, ph)
                pm.fill(Qt.GlobalColor.transparent)
                pm.setDevicePixelRatio(dpr)
                p = QPainter(pm)
                p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                p.translate(-bounds.topLeft())
                p.setPen(label_pen())
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(path)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor('#ece6da'))
                p.drawPath(path)
                p.end()
                self._cache_pixmap = pm
                self._cache_origin = bounds.topLeft()
                self._cache_dpr = dpr
            else:
                painter.setPen(label_pen())
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(path)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor('#ece6da'))
                painter.drawPath(path)
                return
        painter.drawPixmap(self._cache_origin, self._cache_pixmap)


@dataclass
class LabelPlacement:
    country_id: str
    path: QPainterPath
    anchor: QPointF
    pixel_center: QPointF
    pixel_box: QRectF
    font_size: int
    layout_kind: str = 'flat'
    glyph_centers: tuple = ()
    glyph_angles: tuple = ()


class PoliticalOverlay:
    def __init__(self,view):
        self.view=view
        self.project=None
        self._label_pending=False
        self.label_policy=CountryLabelPolicy()
        self.label_timer=QTimer(view)
        self.label_timer.setSingleShot(True)
        self.label_timer.setInterval(80)
        self.label_timer.timeout.connect(self._flush_labels)
        self._foreign_key=None
        self.foreign_tree=None
        self._label_signature=None
        self._legacy_dirty=False
        self.engine=PoliticalGeometry({})
        self.fill_items={}
        self.label_items={}
        self.fixed_label_items={}
        self.fixed_geo_cache={}
        self.fixed_computations=0
        self.paths={}
        self.text_paths=BoundedCache(256)
        self.layout_cache=OrderedDict()
        self.component_metrics={}
        self.territory_routes={}
        self.route_analyses=0
        self.glyph_paths=BoundedCache(512)
        self.word_paths=BoundedCache(128)
        self.layout_computations=0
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
        self.label_timer.stop()
        mode=self.label_policy.mode
        self.label_policy=CountryLabelPolicy()
        self.label_policy.set_mode(mode)
        self._foreign_key=None
        self.foreign_tree=None
        for item in (*self.fill_items.values(),*self.label_items.values(),*self.fixed_label_items.values()):
            self.view.scene().removeItem(item)
        self.fill_items.clear()
        self.label_items.clear()
        self.fixed_label_items.clear()
        self.fixed_geo_cache.clear()
        self.paths.clear()
        self.layout_cache.clear()
        self.component_metrics.clear()
        self.territory_routes.clear()
        self.text_paths.clear()
        self.glyph_paths.clear()
        self.word_paths.clear()
        self.engine=PoliticalGeometry(features)
        self._label_signature=None
        self._legacy_dirty=False
        self.project=None
        self.border_item.setPath(QPainterPath())
        self.border_item.setVisible(False)

    def active(self):
        layer=self.view.layers.get('ADM1')
        return bool((self.view.display_mode=='political' or getattr(self.view, 'lod', None) and self.view.lod.enabled) and layer and layer.visible and layer.ready and self.project is not None)

    def _sync_legacy_items(self, changed=None):
        """仅在非 LOD 模式下按需同步旧版国家填充与国界图元，避免与 DetailController 重复构建。"""
        if changed is None:
            changed = set(self.engine.countries)
        for cid in set(self.fill_items)-set(self.engine.countries):
            self.view.scene().removeItem(self.fill_items.pop(cid))
            self.paths.pop(cid,None)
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
        if changed or self._legacy_dirty:
            self.border_item.setPath(geometry_path(self.engine.boundary))
        self._legacy_dirty=False

    def sync(self):
        if self.project is None: return
        changed=self.engine.sync(self.project)
        if changed:
            self.layout_cache.clear()
            for cid in changed:
                self.component_metrics.pop(cid,None)
                self.fixed_geo_cache.pop(cid,None)
            for key in [key for key in self.territory_routes if key[0] in changed]:
                self.territory_routes.pop(key)
        for cid in set(self.label_items)-set(self.engine.countries):
            label=self.label_items.pop(cid,None)
            if label: self.view.scene().removeItem(label)
        for cid in set(self.fixed_label_items)-set(self.engine.countries):
            item=self.fixed_label_items.pop(cid,None)
            if item: self.view.scene().removeItem(item)
            self.fixed_geo_cache.pop(cid,None)
        detail=getattr(self.view, 'lod', None)
        if detail and detail.active() and len(self.engine.features) > 200:
            if changed:
                self._legacy_dirty=True
        else:
            self._sync_legacy_items(None if self._legacy_dirty else changed)
        self.set_visibility()

    def set_visibility(self):
        detail=getattr(self.view, 'lod', None)
        active=self.active() and not (detail and detail.active())
        if active and self._legacy_dirty and self.project is not None:
            self._sync_legacy_items(None)
        if self.border_item.isVisible() != active:
            self.border_item.setVisible(active)
        for item in self.fill_items.values():
            if item.isVisible() != active:
                item.setVisible(active)
        self.update_labels()
        if getattr(self.view, "lod", None): self.view.lod.visibility()

    def text_path(self,name,size,compact=False):
        key=(name,size,compact)
        if key not in self.text_paths:
            font=QFont('Microsoft YaHei UI')
            font.setPixelSize(size)
            font.setBold(True)
            font.setLetterSpacing(QFont.SpacingType.PercentageSpacing,104 if size>=18 else 100)
            path=QPainterPath()
            # Compact world annotations retain the full name, including CJK.
            lines=[name]
            if compact and len(name)>4:
                cut=len(name)-2 if len(name)<=8 and name.endswith(('帝国','王国','联邦')) else ceil(len(name)/2)
                lines=[name[:cut],name[cut:]]
            for index,line in enumerate(lines):
                glyphs=QPainterPath()
                glyphs.addText(0,index*size*1.25,font,line)
                path.addPath(QTransform.fromTranslate(-glyphs.boundingRect().center().x(),0).map(glyphs))
            center=path.boundingRect().center()
            self.text_paths[key]=QTransform.fromTranslate(-center.x(),-center.y()).map(path)
        return self.text_paths[key]

    def _glyphs(self,name):
        result=[]
        for character in name:
            if result and (combining(character) or character == '\ufe0f' or result[-1].endswith('\u200d')):
                result[-1]+=character
            else:
                result.append(character)
        return result

    def _glyph_path(self,character,size):
        key=(character,size)
        if key not in self.glyph_paths:
            font=QFont('Microsoft YaHei UI')
            font.setPixelSize(size)
            font.setBold(True)
            path=QPainterPath()
            path.addText(0,0,font,character)
            bounds=path.boundingRect()
            path=QTransform.fromTranslate(-bounds.center().x(),-bounds.center().y()).map(path)
            advance=QFontMetricsF(font).horizontalAdvance(character)
            self.glyph_paths[key]=(path,max(advance,size*.32))
        return self.glyph_paths[key]

    def _straight_word_placement(self,shape,index,component,name,route,source,scale,viewport,occupied,visible_area):
        tangent=route.point(0)[1]
        rotation=max(-25,min(25,tangent))
        max_size=min(44,max(16,int(sqrt(visible_area)*scale*.32)))
        anchors=[shape.anchor(index)]
        for along in (0,route.span*.08,-route.span*.08):
            point,_=route.point(along)
            anchors.append(Point(point))
        for size in range(max_size,15,-2):
            key=(name,size)
            path=self.word_paths.get(key)
            if path is None:
                font=QFont('Microsoft YaHei UI')
                font.setPixelSize(size)
                font.setBold(True)
                font.setLetterSpacing(QFont.SpacingType.PercentageSpacing,125)
                path=QPainterPath()
                path.addText(0,0,font,name)
                center=path.boundingRect().center()
                path=QTransform.fromTranslate(-center.x(),-center.y()).map(path)
                self.word_paths[key]=path
            rotated=QTransform().rotate(rotation).map(path)
            bounds=rotated.boundingRect().adjusted(-2,-2,2,2)
            for point in anchors:
                anchor=QPointF(point.x,-point.y)
                pixel=QPointF((anchor.x()-source.left())*scale,(anchor.y()-source.top())*scale)
                pixel_box=bounds.translated(pixel)
                if not viewport.contains(pixel_box): continue
                if any(pixel_box.intersects(other) for other in occupied): continue
                footprint=box(point.x+bounds.left()/scale,point.y-bounds.bottom()/scale,
                              point.x+bounds.right()/scale,point.y-bounds.top()/scale)
                if not component.covers(footprint): continue
                # The whole rotated word has one conservative land footprint.
                # These centers are useful for validation; the path is rendered
                # as one object to preserve shaping of Latin and CJK text.
                length=bounds.width()/scale
                centers=tuple((point.x+route.axis[0]*length*(i/(len(name)-1)-.5),
                               point.y+route.axis[1]*length*(i/(len(name)-1)-.5))
                              for i in range(len(name)))
                return LabelPlacement(shape.country_id,rotated,anchor,pixel,pixel_box,size,
                                      'axis',centers,(rotation,)*len(name))
        return None

    def _strategic_placement(self,shape,index,component,name,source,scale,viewport,occupied,visible_area):
        if len(name)<2: return None
        prepare(component)
        key=(shape.country_id,index)
        cached=self.territory_routes.get(key)
        if cached is None or cached[0] is not shape:
            cached=(shape,analyze_component(component))
            self.territory_routes[key]=cached
            self.route_analyses+=1
        route=cached[1]
        if route is None: return None
        glyphs=self._glyphs(name)
        if len(glyphs)<2: return None
        max_size=min(56,max(12,int(sqrt(visible_area)*scale*.32)))
        available=route.span*scale*.76
        # 先按字号外框宽度估算上限，避免把明显放不下的超大字号送进多层循环。
        budget=[0]
        max_attempts=260

        def try_size(size):
            metrics=[self._glyph_path(character,size) for character in glyphs]
            advances=[advance for _,advance in metrics]
            base=sum(advances)
            if base>available: return None
            # Prefer a gentle bend when the center route supports one. For a
            # straight fallback, try wider spacing first so names can span a
            # long, continuous mainland without increasing glyph rotation.
            for curved in (True,False) if route.curved else (False,):
                spacings=(.55,.22) if curved else (.95,.45,.18)
                for spacing in spacings:
                    gap=min(size*spacing,max(size*.08,(available-base)/(len(glyphs)-1)))
                    length=base+gap*(len(glyphs)-1)
                    if length>available+1: continue
                    for side_shift in (0.0,-route.span*.035,route.span*.035):
                        for along_shift in (0.0,route.span*.08,-route.span*.08):
                            if budget[0]>=max_attempts: return None
                            budget[0]+=1
                            path=QPainterPath()
                            offset=-length/2
                            centers=[]
                            angles=[]
                            valid=True
                            anchor_geo,_=route.point(along_shift,curve=curved,shift=side_shift)
                            anchor=QPointF(anchor_geo[0],-anchor_geo[1])
                            pixel=QPointF((anchor.x()-source.left())*scale,(anchor.y()-source.top())*scale)
                            for glyph,advance in metrics:
                                along=along_shift+(offset+advance/2)/scale
                                (x,y),tangent=route.point(along,curve=curved,shift=side_shift)
                                rotation=max(-25,min(25,tangent))
                                if curved and abs(tangent)>31:
                                    valid=False; break
                                dx,dy=(x-anchor_geo[0])*scale,-(y-anchor_geo[1])*scale
                                drawn=QTransform().translate(dx,dy).rotate(rotation).map(glyph)
                                bounds=drawn.boundingRect().adjusted(-1.5,-1.5,1.5,1.5)
                                scene=bounds.translated(pixel)
                                if not viewport.contains(scene): valid=False; break
                                if not component.covers(box(x+bounds.left()/scale,
                                                            y-bounds.bottom()/scale,
                                                            x+bounds.right()/scale,
                                                            y-bounds.top()/scale)):
                                    valid=False; break
                                path.addPath(drawn)
                                centers.append((x,y))
                                angles.append(rotation)
                                offset+=advance+gap
                            if not valid or curved and (max(angles)-min(angles)>30 or
                                                         any(abs(a-b)>15 for a,b in zip(angles,angles[1:]))):
                                continue
                            pixel_box=path.boundingRect().adjusted(-2,-2,2,2).translated(pixel)
                            if any(pixel_box.intersects(other) for other in occupied): continue
                            if not curved and size<24:
                                whole=self._straight_word_placement(shape,index,component,name,route,
                                    source,scale,viewport,occupied,visible_area)
                                if whole is not None and whole.font_size>=size+6:
                                    return whole
                            return LabelPlacement(shape.country_id,path,anchor,pixel,pixel_box,size,
                                                  'curve' if curved else 'axis',tuple(centers),tuple(angles))
            return None

        # 粗步进（-4）快速找到可放下的最大字号区间，命中后再向上微调 +2。
        sizes=list(range(max_size,11,-4))
        if sizes and sizes[-1]>12: sizes.append(12)
        for size in sizes:
            if budget[0]>=max_attempts: break
            hit=try_size(size)
            if hit is not None:
                if size+2<=max_size:
                    better=try_size(size+2)
                    if better is not None: return better
                return hit
        return self._straight_word_placement(shape,index,component,name,route,
                    source,scale,viewport,occupied,visible_area)

    def layout_labels(self,source,scale,width,height,*,band=None):
        """Place one name per country, preferring its best visible land component.

        World-scale compact names may extend over neutral space; they never
        cover another owned country. Continental names stay inside the land.
        Cache scene/export layouts separately by their exact viewport. Ownership
        changes replace CountryShape objects; renames invalidate the key without
        rebuilding geometry. Text and original component anchors are also cached.
        """
        if self.project is None or scale<=0: return []
        band=band or ('world' if scale<6.5 else 'strategy')
        if band=='close': return []
        country_key=tuple((cid,id(shape)) for cid,shape in sorted(self.engine.countries.items()))
        if country_key!=self._foreign_key:
            self._foreign_key=country_key
            self.foreign_ids=[cid for cid,_ in country_key]
            self.foreign_tree=STRtree([self.engine.countries[cid].geometry for cid in self.foreign_ids])
        key=(band,source.x(),source.y(),source.width(),source.height(),scale,width,height,
             tuple((cid,id(shape),self.project.countries[cid].name)
                   for cid,shape in sorted(self.engine.countries.items())))
        if key in self.layout_cache:
            self.layout_cache.move_to_end(key)
            return self.layout_cache[key]
        self.layout_computations+=1
        viewport=QRectF(0,0,width,height)
        geographic_view=box(source.left(),-source.bottom(),source.right(),-source.top())
        occupied=[]
        placements=[]
        visible=[]
        for cid in set(self.component_metrics)-set(self.engine.countries): self.component_metrics.pop(cid)
        for key in [key for key in self.territory_routes if key[0] not in self.engine.countries]:
            self.territory_routes.pop(key)
        for shape in self.engine.countries.values():
            metrics=self.component_metrics.get(shape.country_id)
            if metrics is None or metrics[0] is not shape:
                # 预缓存组件包围盒、面积及仅用于出屏面积估算的轻量简化几何，避免每次缩放对几万顶点做 clip_by_rect。
                entries=[]
                for component in shape.components:
                    clip_geom=(simplify(component,0.03,preserve_topology=False)
                               if len(component.exterior.coords)>600 else component)
                    entries.append((component.bounds,component.area,clip_geom))
                metrics=(shape,tuple(entries))
                self.component_metrics[shape.country_id]=metrics
            components=[]
            for index,component in enumerate(shape.components):
                (left,bottom,right,top),whole_area,clip_geom=metrics[1][index]
                bounds=QRectF(left,-top,right-left,top-bottom)
                if not bounds.intersects(source): continue
                if whole_area*scale*scale<12: continue
                # Fast rectangular clipping is only a label-placement aid. Use
                # exact intersection if it produces an invalid polygon; country
                # fills, boundaries and hit geometry always remain original.
                if source.contains(bounds):
                    components.append((whole_area,index,component,(component,)))
                    continue
                clipped=clip_by_rect(clip_geom,*geographic_view.bounds)
                if clipped.is_empty: continue
                parts=polygon_parts(clipped)
                if not parts:
                    clipped=component.intersection(geographic_view)
                    parts=polygon_parts(clipped)
                if parts: components.append((sum(p.area for p in parts),index,component,parts))
            if components:
                components.sort(key=lambda entry:(-entry[0],entry[1]))
                visible.append((sum(entry[0] for entry in components),shape,components))
        visible.sort(key=lambda entry:(-entry[0],entry[1].country_id))
        for area,shape,components in visible:
            name=self.project.countries[shape.country_id].name
            placed=False
            minimum=self.text_path(name,10,compact=True).boundingRect().adjusted(-2,-2,2,2)
            for visible_area,index,component,parts in components:
                left,bottom,right,top=component.bounds
                if band!='world' and (min((right-left)*scale,width)<minimum.width() or min((top-bottom)*scale,height)<minimum.height()): continue
                if band=='strategy':
                    strategic=self._strategic_placement(shape,index,component,name,source,scale,viewport,occupied,visible_area)
                    if strategic is not None:
                        occupied.append(strategic.pixel_box.adjusted(-3,-3,3,3))
                        placements.append(strategic)
                        placed=True
                        break
                point=shape.anchor(index)
                def candidates():
                    if geographic_view.covers(point): yield point
                    # If the main anchor is off-screen, label visible land,
                    # never a centroid in the ocean.
                    for part in sorted(parts,key=lambda p:(-p.area,p.bounds)):
                        if part is component: continue
                        span=min(part.bounds[2]-part.bounds[0],part.bounds[3]-part.bounds[1])
                        if span*scale<minimum.height(): continue
                        yield polylabel(part,tolerance=max(span/40,0.001))
                desired=(min(14,max(10,int(sqrt(visible_area)*scale*0.22))) if band=='world'
                         else min(56,max(12,int(sqrt(visible_area)*scale*0.32))))
                for point in candidates():
                    anchor=QPointF(point.x,-point.y)
                    pixel=QPointF((anchor.x()-source.left())*scale,(anchor.y()-source.top())*scale)
                    variants=[(size,False,False) for size in range(desired,9,-1)]
                    variants.extend([(11,True,band=='world'),(10,True,band=='world')])
                    for size,compact,annotation in variants:
                        path=self.text_path(name,size,compact)
                        rect=path.boundingRect().adjusted(-2,-2,2,2)
                        pixel_box=rect.translated(pixel)
                        if not viewport.contains(pixel_box): continue
                        if any(pixel_box.intersects(other) for other in occupied): continue
                        half_width=rect.width()/scale/2
                        half_height=rect.height()/scale/2
                        footprint=box(point.x-half_width,point.y-half_height,
                                      point.x+half_width,point.y+half_height)
                        if annotation:
                            # At world scale a readable long name cannot fit in
                            # a small country. Allow its compact annotation over
                            # neutral space, but never another owned territory.
                            if any(self.foreign_ids[int(i)]!=shape.country_id
                                   for i in self.foreign_tree.query(footprint,predicate='intersects')): continue
                        elif not component.covers(footprint): continue
                        occupied.append(pixel_box.adjusted(-3,-3,3,3))
                        placements.append(LabelPlacement(shape.country_id,path,anchor,pixel,pixel_box,size))
                        placed=True
                        break
                    if placed: break
                if placed: break
        self.layout_cache[key]=tuple(placements)
        if len(self.layout_cache)>16: self.layout_cache.popitem(last=False)
        return self.layout_cache[key]

    def _make_smooth_sampler(self, route):
        """将截面中点拟合为绝无 S 型折线的光滑直线/二次微弧采样器。"""
        stations = route.stations
        u, v = route.axis
        cx, cy = route.center
        alongs = np.array([s[0] for s in stations], dtype=np.float64)
        offs = np.array([s[1] for s in stations], dtype=np.float64)
        mid = float((alongs[0] + alongs[-1]) * 0.5)
        half = max(1e-6, float((alongs[-1] - alongs[0]) * 0.5))
        t = (alongs - mid) / half
        # 拟合光滑二次弧 off(t) = c2*t^2 + c1*t + c0 与一阶笔直基线 l1*t + l0
        c0 = float(np.mean(offs))
        l1, l0 = (0.0, c0)
        if len(t) >= 2 and np.ptp(t) > 1e-6:
            l1, l0 = [float(x) for x in np.polyfit(t, offs, 1)]
        c2, c1, q0 = 0.0, l1, l0
        if len(t) >= 3 and np.ptp(t) > 1e-6:
            c2, c1, q0 = [float(x) for x in np.polyfit(t, offs, 2)]

        # 严格限制拱高与斜率，保证“横跨笔直展开，最多略有自然弧度”，彻底杜绝上下跳跃与 S 弯
        raw_bend = abs(c2) / max(1e-6, route.span)
        max_sag = route.span * 0.028
        damped_c2 = max(-max_sag, min(max_sag, c2 * 0.50))
        # 对直线基线：若主轴本身接近水平（<= 14°），温和收平斜率避免被局部半岛带歪
        axis_deg = degrees(atan2(-v, u))
        max_slope = route.span * 0.03
        straight_c1 = max(-max_slope, min(max_slope, l1 * 0.35))
        arc_c1 = max(-max_slope, min(max_slope, c1 * 0.45))

        # 只有真正明显呈弓形的领土且曲率显著时，才优先使用轻微单弧；宽阔横跨领土优先笔直展开
        prefer_curve = raw_bend >= 0.032 and abs(damped_c2) >= route.span * 0.010

        def sample(along, *, curved=False, shift=0.0, flatten=False):
            u_norm = (along - mid) / half
            if flatten:
                # 近水平笔直基线（用于大横跨国家避免被东/西局部南北突出带成歪斜线）
                base_off = l0
                slope = 0.0
                # 绕中心把轴向温和拉平至最多 ±5°
                if abs(axis_deg) <= 16.0:
                    flat_rad = radians(max(-5.0, min(5.0, -axis_deg * 0.30)))
                    fu, fv = cos(flat_rad), sin(flat_rad)
                    px = cx + fu * along - fv * (base_off + shift)
                    py = cy + fv * along + fu * (base_off + shift)
                    return (px, py), degrees(atan2(-fv, fu))
            if curved:
                # 钳位归一化参数防止边缘外推过弯
                uc = max(-1.15, min(1.15, u_norm))
                base_off = damped_c2 * uc * uc + arc_c1 * uc + q0
                slope = (2.0 * damped_c2 * uc + arc_c1) / half
            else:
                base_off = straight_c1 * max(-1.15, min(1.15, u_norm)) + l0
                slope = straight_c1 / half
            px = cx + u * along - v * (base_off + shift)
            py = cy + v * along + u * (base_off + shift)
            angle = degrees(atan2(-v - u * slope, u - v * slope))
            return (px, py), angle

        return sample, prefer_curve, abs(axis_deg)

    def _build_fixed_geo_label(self, shape, name):
        """基于国家完整主领土生成焊死在地理坐标上的 HOI4 风格大跨度国名。"""
        component = shape.components[0]
        # 仅用于显示排版包含校验的轻量简化多边形，避免对数万海岸顶点反复 covers 拖慢冷构建
        check_geom = component
        if len(component.exterior.coords) > 400:
            simplified = simplify(component, 0.025, preserve_topology=False)
            if simplified.geom_type == 'MultiPolygon' and simplified.geoms:
                simplified = max(simplified.geoms, key=lambda g: g.area)
            if simplified.geom_type == 'Polygon' and not simplified.is_empty and simplified.is_valid:
                check_geom = simplified
        prepare(check_geom)
        key = (shape.country_id, 0)
        cached = self.territory_routes.get(key)
        if cached is None or cached[0] is not shape:
            cached = (shape, analyze_component(check_geom))
            self.territory_routes[key] = cached
            self.route_analyses += 1
        route = cached[1]
        glyphs = self._glyphs(name)
        canonical = int(FIXED_CANONICAL_PX)
        # 大国适度克制字高，保留四周领土呼吸感；小国保持饱满清晰
        area_h = sqrt(max(component.area, 1e-6)) * 0.24
        span_h = route.span * 0.19 if route is not None else area_h
        max_geo_h = max(0.06, min(span_h, area_h))

        # 1. 首选：沿光滑笔直主轴或单弧展开（横跨大国优先笔直，弓形国优先轻缓单弧，绝无 S 弯抖动）
        if route is not None and len(glyphs) >= 2:
            sample, prefer_curve, axis_abs_deg = self._make_smooth_sampler(route)
            metrics = [self._glyph_path(ch, canonical) for ch in glyphs]
            advances = [adv / FIXED_CANONICAL_PX for _, adv in metrics]
            base_ratio = sum(advances)
            avail_span = route.span * 0.78
            short_name = len(glyphs) <= 2
            min_gap_ratio = 0.22 if axis_abs_deg > 42.0 else (0.14 if axis_abs_deg > 30.0 else 0.06)
            # 横跨且倾角较小的领土先尝试拉平笔直基线，再试原主轴笔直，再试温和单弧
            if prefer_curve:
                modes = ((True, False), (False, False))
            elif axis_abs_deg <= 16.0 and route.span >= 12.0:
                modes = ((False, True), (False, False), (True, False))
            else:
                modes = ((False, False), (True, False))
            factors = (1.0, 0.84, 0.70, 0.58, 0.47, 0.37, 0.28)
            attempts = 0
            max_attempts = 180
            for factor in factors:
                if attempts >= max_attempts:
                    break
                geo_h = max_geo_h * factor
                if geo_h < 0.03:
                    break
                base_w = base_ratio * geo_h
                if base_w > avail_span:
                    continue
                scale_to_geo = geo_h / FIXED_CANONICAL_PX
                for curved, flatten in modes:
                    if attempts >= max_attempts:
                        break
                    if short_name:
                        spacings = (0.45, 0.22) if curved else (0.55, 0.26, 0.12)
                    else:
                        spacings = (0.55, 0.24) if curved else (0.85, 0.45, 0.20)
                    for spacing in spacings:
                        max_gap = (avail_span - base_w) / (len(glyphs) - 1)
                        gap = min(geo_h * spacing, max(geo_h * min_gap_ratio, max_gap))
                        total_len = base_w + gap * (len(glyphs) - 1)
                        if total_len > avail_span * 1.02:
                            continue
                        for side_shift in (0.0, -route.span * 0.035, route.span * 0.035):
                            for along_shift in (0.0, route.span * 0.06, -route.span * 0.06):
                                if attempts >= max_attempts:
                                    break
                                attempts += 1
                                anchor_geo, _ = sample(along_shift, curved=curved, shift=side_shift, flatten=flatten)
                                anchor = QPointF(anchor_geo[0], -anchor_geo[1])
                                path = QPainterPath()
                                offset = -total_len / 2.0
                                angles = []
                                valid = True
                                for (glyph, _), adv_ratio in zip(metrics, advances):
                                    adv_geo = adv_ratio * geo_h
                                    along = along_shift + offset + adv_geo / 2.0
                                    (gx, gy), tangent = sample(along, curved=curved, shift=side_shift, flatten=flatten)
                                    if curved and abs(tangent) > 44.0:
                                        valid = False
                                        break
                                    rot = max(-42.0, min(42.0, tangent))
                                    # 陡斜轴上字身倾角被钳位时，略微拉宽推进步长避免相邻汉字错叠
                                    tilt_diff = abs(tangent - rot)
                                    step_extra = adv_geo * 0.28 * sin(radians(min(45.0, tilt_diff))) if tilt_diff > 5.0 else 0.0
                                    t_glyph = QTransform()
                                    t_glyph.translate(gx - anchor_geo[0], -(gy - anchor_geo[1]))
                                    t_glyph.rotate(rot)
                                    t_glyph.scale(scale_to_geo, scale_to_geo)
                                    drawn = t_glyph.map(glyph)
                                    b = drawn.boundingRect()
                                    mx = b.width() * 0.08
                                    my = b.height() * 0.08
                                    footprint = box(
                                        anchor_geo[0] + b.left() + mx,
                                        anchor_geo[1] - b.bottom() + my,
                                        anchor_geo[0] + b.right() - mx,
                                        anchor_geo[1] - b.top() - my,
                                    )
                                    if not check_geom.covers(footprint):
                                        valid = False
                                        break
                                    path.addPath(drawn)
                                    angles.append(rot)
                                    offset += adv_geo + gap + step_extra
                                if not valid:
                                    continue
                                if curved and (max(angles) - min(angles) > 18.0
                                               or any(abs(a - b) > 8.0 for a, b in zip(angles, angles[1:]))):
                                    continue
                                return FixedGeoLabel(shape.country_id, path, anchor, geo_h,
                                                     'curve' if curved else 'axis')

        # 2. 次选：整词沿主轴旋转放置在最大内切圆中心或骨架中心
        anchor_pt = shape.anchor(0)
        word_path = self.text_path(name, canonical, compact=False)
        word_rot = 0.0
        if route is not None:
            word_rot = max(-36.0, min(36.0, route.point(0)[1]))
        rot_word = QTransform().rotate(word_rot).map(word_path)
        for pt in ([anchor_pt] + ([Point(route.point(0)[0])] if route is not None else [])):
            for factor in (0.95, 0.78, 0.62, 0.48, 0.36, 0.25):
                geo_h = max_geo_h * factor
                if geo_h < 0.03:
                    break
                scaled = QTransform.fromScale(geo_h / FIXED_CANONICAL_PX, geo_h / FIXED_CANONICAL_PX).map(rot_word)
                b = scaled.boundingRect()
                mx, my = b.width() * 0.08, b.height() * 0.08
                footprint = box(pt.x + b.left() + mx, pt.y - b.bottom() + my,
                                pt.x + b.right() - mx, pt.y - b.top() - my)
                if check_geom.covers(footprint):
                    return FixedGeoLabel(shape.country_id, scaled, QPointF(pt.x, -pt.y), geo_h, 'axis')

        # 3. 保底兜底：紧凑单/双行水平居中锚定在最大内切圆中心，确保小国或异形国不丢国名
        compact_path = self.text_path(name, canonical, compact=len(name) > 4)
        cb = compact_path.boundingRect()
        left, bottom, right, top = component.bounds
        fit_w = max(0.05, (right - left) * 0.72)
        fit_h = max(0.04, (top - bottom) * 0.55)
        w_ratio = max(1e-3, cb.width() / FIXED_CANONICAL_PX)
        h_ratio = max(1e-3, cb.height() / FIXED_CANONICAL_PX)
        geo_h = max(0.04, min(max_geo_h * 0.75, fit_w / w_ratio, fit_h / h_ratio))
        scaled = QTransform.fromScale(geo_h / FIXED_CANONICAL_PX, geo_h / FIXED_CANONICAL_PX).map(compact_path)
        return FixedGeoLabel(shape.country_id, scaled, QPointF(anchor_pt.x, -anchor_pt.y), geo_h, 'compact')

    def fixed_labels(self):
        """获取当前所有国家的地理固定国名（增量缓存，平移/缩放时零重算）。"""
        if self.project is None:
            return ()
        for cid in set(self.fixed_geo_cache) - set(self.engine.countries):
            self.fixed_geo_cache.pop(cid, None)
        results = []
        for cid, shape in sorted(self.engine.countries.items()):
            country = self.project.countries.get(cid)
            if country is None or not country.name:
                continue
            name = country.name
            cached = self.fixed_geo_cache.get(cid)
            if cached is None or cached[0] is not shape or cached[1] != name:
                label = self._build_fixed_geo_label(shape, name)
                self.fixed_geo_cache[cid] = (shape, name, label)
                self.fixed_computations += 1
            else:
                label = cached[2]
            results.append(label)
        return tuple(results)

    def _hide_all_labels(self):
        for item in self.label_items.values():
            if item.isVisible():
                item.setVisible(False)
        for item in self.fixed_label_items.values():
            if item.isVisible():
                item.setVisible(False)

    def labels_visible(self):
        layer=self.view.layers.get('ADM1')
        transform=self.view.viewportTransform()
        self.label_policy.update(hypot(transform.m11(),transform.m12()))
        return bool(layer and layer.ready and layer.visible and self.project is not None
                    and self.label_policy.visible_band() is not None)

    def set_label_mode(self,mode):
        self.label_policy.set_mode(mode)
        self._label_signature=None
        self.update_labels()
        tile_engine=getattr(self.view,'tile_engine',None)
        if tile_engine is not None and tile_engine.active():
            self.view.viewport().update()

    def update_labels(self, *, defer=False):
        if getattr(self.view, '_wheel_updating', False): return
        if self.label_policy.mode == 'fixed':
            # HOI4 固定国名完全绑定在地理坐标，平移/缩放不触发任何重排或定时刷新。
            if not self.labels_visible():
                self.label_timer.stop()
                self._label_signature = None
                self._hide_all_labels()
                return
            self._flush_labels()
            return
        if defer and getattr(self.view, '_render_interacting', False):
            # Keep existing passive labels anchored to their territory while the
            # camera moves. Reflow once at rest, not every 80ms during slow frames.
            self.label_timer.stop()
            self._label_pending = True
            return
        if not self.labels_visible():
            self.label_timer.stop()
            self._label_signature=None
            self._hide_all_labels()
            return
        if defer:
            self.label_timer.start()
        else:
            self.label_timer.stop()
            self._flush_labels()

    def _flush_labels(self):
        self._label_pending = False
        if not self.labels_visible():
            self._label_signature = None
            self._hide_all_labels()
            return
        band=self.label_policy.visible_band()
        if band == 'fixed':
            # 签名仅依赖国家集合、名称与版图，彻底与相机位置/缩放/视口大小解耦。
            signature = ('fixed',
                         tuple((cid, id(shape), self.project.countries[cid].name)
                               for cid, shape in sorted(self.engine.countries.items())
                               if cid in self.project.countries),
                         self.engine.union_count)
            if signature == self._label_signature:
                return
            self._label_signature = signature
            for item in self.label_items.values():
                if item.isVisible():
                    item.setVisible(False)
            active_ids = set()
            for label in self.fixed_labels():
                active_ids.add(label.country_id)
                item = self.fixed_label_items.get(label.country_id)
                if item is None:
                    item = FixedGeoLabelItem(label)
                    self.view.scene().addItem(item)
                    self._passive(item, 40)
                    self.fixed_label_items[label.country_id] = item
                else:
                    item.update_label(label)
                item.setData(0, label.country_id)
                item.setData(2, label.geo_height)
                item.setVisible(True)
            for cid, item in self.fixed_label_items.items():
                if cid not in active_ids and item.isVisible():
                    item.setVisible(False)
            tile_engine=getattr(self.view,'tile_engine',None)
            if tile_engine is not None and tile_engine.active():
                self.view.viewport().update()
            return

        for item in self.fixed_label_items.values():
            if item.isVisible():
                item.setVisible(False)
        signature = (band,tuple(self.view.transform().__getattribute__(f'm{i}{j}')() for i in range(1,4) for j in range(1,4)),
                     self.view.horizontalScrollBar().value(),self.view.verticalScrollBar().value(),
                     self.view.viewport().width(),self.view.viewport().height(),
                     tuple((cid,c.name) for cid,c in self.project.countries.items()),
                     self.engine.union_count)
        if signature == self._label_signature: return
        self._label_signature = signature
        source=self.view.mapToScene(self.view.viewport().rect()).boundingRect()
        scale=self.view.transform().m11()
        placements=self.layout_labels(source,scale,self.view.viewport().width(),self.view.viewport().height(),band=band)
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
        tile_engine=getattr(self.view,'tile_engine',None)
        if tile_engine is not None and tile_engine.active():
            self.view.viewport().update()
