"""Political overlay and shared on-screen/export label placement."""
from collections import OrderedDict
from dataclasses import dataclass, replace
from functools import cached_property
from math import log2, sqrt, hypot, ceil
from unicodedata import combining

from PySide6.QtCore import QPointF,QRect,QRectF,Qt,QTimer
from PySide6.QtGui import QColor,QFont,QFontMetricsF,QImage,QPainter,QPainterPath,QPen,QPixmap,QTransform
from PySide6.QtWidgets import QGraphicsItem,QGraphicsPathItem
from shapely import clip_by_rect, prepare, simplify, STRtree
from shapely.geometry import box, Point

from .political_geometry import PoliticalGeometry, polygon_parts
from shapely.ops import polylabel
from .country_labels import CountryLabelPolicy
from .label_geometry import analyze_component
from .label_territory import land_groups, spine, lettering
from .cache import BoundedCache
from .faction_map import FactionGeometry, label_weight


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


def map_font(size):
    font = QFont()
    font.setFamilies(['Source Han Sans SC', 'Source Han Sans CN', 'Noto Sans SC',
                      'Noto Sans CJK SC', 'Microsoft YaHei UI', 'Microsoft YaHei'])
    font.setWeight(QFont.Weight.Medium)
    font.setPixelSize(size)
    return font


def _outline_width(height):
    return max(.8, min(2., height*.066))


def _new_text_path():
    # CJK strokes can overlap. Keep this separate from geographic ring parity.
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    return path


def label_pen(width=1.2):
    color = QColor('#17212d')
    color.setAlphaF(.68)
    pen = QPen(color, width)
    pen.setJoinStyle(Qt.PenJoinStyle.BevelJoin)
    pen.setCosmetic(True)
    return pen


def paint_text_ink(painter, path, width=1.2):
    """Cover internal stroke edges with solid ink before fading the whole label."""
    painter.strokePath(path, label_pen(width))
    painter.fillPath(path, QColor('#ece6da'))


FIXED_CANONICAL_PX = 64.0


@dataclass(frozen=True)
class FixedGeoLabel:
    """锚定在地理坐标系（Scene Units = 经纬度）的 HOI4 风格国名。"""
    country_id: str
    path: QPainterPath  # 原点在 anchor，坐标单位为地理度
    anchor: QPointF
    geo_height: float
    layout_kind: str = 'axis'
    fade_at: float = 18.
    glyph_boxes: tuple = ()  # local, after glyph rotation, before camera transform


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
    """Composite at target resolution for PNG and the uncached screen fallback."""
    if path.isEmpty() or scale <= 0.0:
        return
    px_h = geo_height * scale
    alpha, _ = _fixed_label_alpha(px_h, for_export=for_export)
    if alpha <= .02 or painter.opacity() == 0:
        return

    # Rasterize the original curves at output resolution. Applying opacity to
    # pen and brush separately would expose internal edges at stroke crossings.
    device = painter.device()
    dpr = device.devicePixelRatioF()
    transform = painter.deviceTransform()
    width = _outline_width(px_h) * dpr
    pad = ceil(width) + 2
    bounds = transform.mapRect(path.boundingRect()).toAlignedRect()
    bounds = bounds.adjusted(-pad,-pad,pad,pad).intersected(QRect(0,0,device.width(),device.height()))
    if bounds.isEmpty():
        return

    painter.save()
    try:
        painter.resetTransform()
        painter.scale(1/dpr, 1/dpr)
        painter.setOpacity(painter.opacity()*alpha)
        # Bound temporary memory for close-up, high-resolution exports.
        rows = max(1, (2 * 1024 * 1024) // bounds.width())
        for y in range(bounds.top(), bounds.bottom()+1, rows):
            height = min(rows, bounds.bottom()+1-y)
            layer = QImage(bounds.width(), height, QImage.Format.Format_ARGB32_Premultiplied)
            if layer.isNull():
                raise ValueError('无法分配地图文字图层')
            layer.fill(Qt.GlobalColor.transparent)
            ink = QPainter(layer)
            try:
                ink.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                ink.setTransform(transform * QTransform.fromTranslate(-bounds.left(), -y))
                paint_text_ink(ink, path, width)
            finally:
                ink.end()
            painter.drawImage(bounds.left(), y, layer)
    finally:
        painter.restore()


class FixedGeoLabelItem(QGraphicsPathItem):
    """直接位于地图地理坐标系的国名图元：采用分级量化 Mipmap 位图缓存实现极速绘制与均匀透明淡化。"""
    MAX_CACHE_DIM = 1024

    def __init__(self, label: FixedGeoLabel):
        super().__init__(label.path)
        self.geo_height = label.geo_height
        self.layout_kind = label.layout_kind
        self.fade_at = label.fade_at
        self._cache_bucket = None
        self._cache_pixmap = None
        self._cache_local_rect = QRectF()
        self.setPos(label.anchor)

    def update_label(self, label: FixedGeoLabel):
        self.geo_height = label.geo_height
        self.layout_kind = label.layout_kind
        self.fade_at = label.fade_at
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
        stroke_phys = _outline_width(logical_px_h) * max(1.0, dpr)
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
            paint_text_ink(p, path, stroke_phys)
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
        weight = label_weight(self.layout_kind, scale, self.fade_at)
        alpha, _ = _fixed_label_alpha(px_h, for_export=False)
        alpha *= weight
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
        painter.save()
        painter.setOpacity(painter.opacity()*weight)
        paint_fixed_label(painter, self.path(), self.geo_height, scale, for_export=False)
        painter.restore()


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
                paint_text_ink(p, path)
                p.end()
                self._cache_pixmap = pm
                self._cache_origin = bounds.topLeft()
                self._cache_dpr = dpr
            else:
                paint_text_ink(painter, path)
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

    @cached_property
    def ink_boxes(self):
        # Some viewport layouts shape a word at once. Ignore gaps between
        # its ink contours, and keep the bounds with the cached placement.
        return tuple(poly.boundingRect() for poly in self.path.toSubpathPolygons())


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
        self._fixed_geo_history=OrderedDict()
        self._fixed_geo_history_limit=256
        self.blocs=FactionGeometry()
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
        self._fixed_geo_history.clear()
        self.blocs=FactionGeometry()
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
        return bool((self.view.display_mode in ('political','faction') or getattr(self.view, 'lod', None) and self.view.lod.enabled) and layer and layer.visible and layer.ready and self.project is not None)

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
            item.setBrush(QColor(self.project.map_color(cid,self.view.display_mode=='faction')))
        if changed or self._legacy_dirty:
            self.border_item.setPath(geometry_path(self.engine.boundary))
        self._legacy_dirty=False

    def sync(self):
        if self.project is None: return
        changed=self.engine.sync(self.project)
        if self.view.display_mode=='faction':
            self.blocs.sync(self.engine.countries,self.project)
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
            if cid.startswith('bloc-') and self.view.display_mode=='faction':
                continue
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
            font=map_font(size)
            font.setLetterSpacing(QFont.SpacingType.PercentageSpacing,104 if size>=18 else 100)
            path=_new_text_path()
            # Compact world annotations retain the full name, including CJK.
            lines=[name]
            if compact and len(name)>4:
                cut=len(name)-2 if len(name)<=8 and name.endswith(('帝国','王国','联邦')) else ceil(len(name)/2)
                lines=[name[:cut],name[cut:]]
            for index,line in enumerate(lines):
                glyphs=_new_text_path()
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
            font=map_font(size)
            path=_new_text_path()
            path.addText(0,0,font,character)
            metrics = QFontMetricsF(font)
            advance = metrics.horizontalAdvance(character)
            # Use the same typographic baseline for all glyphs, including
            # short strokes and punctuation, independent of their ink bounds.
            center_y = (metrics.ascent()-metrics.descent())*.5
            path = QTransform.fromTranslate(-advance*.5,center_y).map(path)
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
                font=map_font(size)
                font.setLetterSpacing(QFont.SpacingType.PercentageSpacing,125)
                path=_new_text_path()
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
            # Try one straight line first, then one gentle arc if necessary.
            for curved in (False,True) if route.curved else (False,):
                spacings=(.55,.22) if curved else (.95,.45,.18)
                for spacing in spacings:
                    gap=min(size*spacing,max(size*.08,(available-base)/(len(glyphs)-1)))
                    length=base+gap*(len(glyphs)-1)
                    if length>available+1: continue
                    for side_shift in (0.0,-route.span*.035,route.span*.035):
                        for along_shift in (0.0,route.span*.08,-route.span*.08):
                            if budget[0]>=max_attempts: return None
                            budget[0]+=1
                            path=_new_text_path()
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
                                if curved and abs(tangent)>25:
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
             tuple((cid,id(shape),self.project.display_country(cid).name)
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
            name=self.project.display_country(shape.country_id).name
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

    def _territory_label(self, key, group, route, name, *, banner=False):
        """The same geographic glyph path is used by scene items and PNG export."""
        chars = self._glyphs(name)
        size = int(FIXED_CANONICAL_PX)
        if route is None or len(chars) < 2:
            part = group.parts[0]
            center = part.representative_point()
            word = self.text_path(name, size, compact=False)
            b = word.boundingRect()
            height = min(13. if banner else 10., sqrt(group.area)*.35,
                         (part.bounds[2]-part.bounds[0])*.8*size/max(1.,b.width()),
                         (part.bounds[3]-part.bounds[1])*.7*size/max(1.,b.height()))
            path = QTransform.fromScale(height/size,height/size).map(word)
            return FixedGeoLabel(key,path,QPointF(center.x,-center.y),height,
                                 'banner' if banner else 'compact')

        glyphs = [self._glyph_path(ch,size) for ch in chars]
        height, points = lettering(route, [advance/size for _,advance in glyphs], banner)
        cx, cy = route.center
        path = _new_text_path()
        boxes = []
        for (glyph,_), (x,y,angle) in zip(glyphs,points):
            t = QTransform()
            t.translate(float(x-cx), float(cy-y))
            t.rotate(float(angle))
            t.scale(height/size,height/size)
            placed = t.map(glyph)
            if not placed.isEmpty():
                boxes.append(placed.boundingRect())
            path.addPath(placed)
        curved = abs(points[-1][2]-points[0][2]) > 1e-6
        kind = 'banner' if banner else ('curve' if curved else 'axis')
        return FixedGeoLabel(key,path,QPointF(float(cx),float(-cy)),height,kind,glyph_boxes=tuple(boxes))

    def _build_fixed_geo_label(self, shape, name):
        key = (shape.country_id, 'fixed')
        cached = self.territory_routes.get(key)
        if cached is None or cached[0] is not shape:
            group = land_groups(shape)[0]
            cached = (shape,group,spine(group))
            self.territory_routes[key] = cached
            self.route_analyses += 1
        return self._territory_label(shape.country_id,cached[1],cached[2],name)

    def banner_label(self, group, name):
        key, land, route = group
        label = self._territory_label(key,land,route,name,banner=True)
        fade_at = min(90., max(18.,11./max(.001,label.geo_height)))
        return replace(label,fade_at=fade_at)

    def label_band(self):
        if self.view.display_mode=='faction' and self.label_policy.mode!='hidden':
            return 'fixed'
        return self.label_policy.visible_band()

    def fixed_labels(self):
        """获取当前所有国家的地理固定国名（增量缓存，平移/缩放时零重算）。"""
        if self.project is None:
            return ()
        for cid in set(self.fixed_geo_cache) - set(self.engine.countries):
            self.fixed_geo_cache.pop(cid, None)
        results = []
        faction = self.view.display_mode == 'faction'
        banners = tuple(self.blocs.banners(self)) if faction else ()
        for cid, shape in sorted(self.engine.countries.items()):
            if cid not in self.project.countries:
                continue
            country = self.project.display_country(cid)
            if not country.name:
                continue
            name = country.name
            cached = self.fixed_geo_cache.get(cid)
            if cached is None or cached[0] is not shape or cached[1] != name:
                hkey = (cid, id(shape), name)
                hist = self._fixed_geo_history.get(hkey)
                if hist is not None and hist[0] is shape:
                    self._fixed_geo_history.move_to_end(hkey)
                    label = hist[1]
                else:
                    label = self._build_fixed_geo_label(shape, name)
                    self._fixed_geo_history[hkey] = (shape, label)
                    while len(self._fixed_geo_history) > self._fixed_geo_history_limit:
                        self._fixed_geo_history.popitem(last=False)
                    self.fixed_computations += 1
                self.fixed_geo_cache[cid] = (shape, name, label)
            else:
                label = cached[2]
            if faction:
                label = replace(label,layout_kind='member' if country.faction_id else 'neutral',
                                fade_at=self.blocs.member_fade(country.faction_id))
            results.append(label)
        results.extend(banners)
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
                    and self.label_band() is not None)

    def set_label_mode(self,mode):
        self.label_policy.set_mode(mode)
        self._label_signature=None
        self.update_labels()
        tile_engine=getattr(self.view,'tile_engine',None)
        if tile_engine is not None and tile_engine.active():
            self.view.viewport().update()

    def update_labels(self, *, defer=False):
        if getattr(self.view, '_wheel_updating', False): return
        if self.label_band() == 'fixed':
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
        band=self.label_band()
        if band == 'fixed':
            # 签名仅依赖国家集合、名称与版图，彻底与相机位置/缩放/视口大小解耦。
            is_bloc = self.view.display_mode=='faction'
            signature = ('fixed',is_bloc,
                         tuple((k,f.name) for k,f in self.project.factions.items()) if is_bloc else (),
                         tuple((k,self.project.display_country(k).faction_id) for k in self.project.countries) if is_bloc else (),
                         tuple((cid, id(shape), self.project.display_country(cid).name)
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
                elif (getattr(item,'source_path',None) is not label.path
                      or item.layout_kind != label.layout_kind):
                    item.update_label(label)
                item.geo_label = label
                item.source_path = label.path
                item.fade_at = label.fade_at
                item.setData(0, label.country_id)
                item.setData(2, label.geo_height)
                item.setVisible(True)
            for cid in self.fixed_label_items.keys()-active_ids:
                self.view.scene().removeItem(self.fixed_label_items.pop(cid))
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
                     tuple((cid,self.project.display_country(cid).name) for cid in self.project.countries),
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
            item.placement = placement
            item.setPath(placement.path)
            item.setPos(placement.anchor)
            item.setData(0,placement.country_id)
            item.setData(2,placement.font_size)
            item.setVisible(True)
        tile_engine=getattr(self.view,'tile_engine',None)
        if tile_engine is not None and tile_engine.active():
            self.view.viewport().update()
