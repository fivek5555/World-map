"""Political overlay and shared on-screen/export label placement."""
from collections import OrderedDict
from dataclasses import dataclass
from math import sqrt, hypot, ceil
from unicodedata import combining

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
    pen=QPen(QColor('#31434a'),1.6)
    pen.setCosmetic(True)
    pen.setJoinStyle(Qt.PenJoinStyle.BevelJoin)
    return pen


def label_pen():
    pen=QPen(QColor('#fffdf2'),3)
    pen.setJoinStyle(Qt.PenJoinStyle.BevelJoin)
    pen.setCosmetic(True)
    return pen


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
                p.setBrush(QColor('#1c2c35'))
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
                painter.setBrush(QColor('#1c2c35'))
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
        for item in (*self.fill_items.values(),*self.label_items.values()):
            self.view.scene().removeItem(item)
        self.fill_items.clear()
        self.label_items.clear()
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
            for key in [key for key in self.territory_routes if key[0] in changed]:
                self.territory_routes.pop(key)
        for cid in set(self.label_items)-set(self.engine.countries):
            label=self.label_items.pop(cid,None)
            if label: self.view.scene().removeItem(label)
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

    def update_labels(self, *, defer=False):
        if getattr(self.view, '_wheel_updating', False): return
        if defer and getattr(self.view, '_render_interacting', False):
            # Keep existing passive labels anchored to their territory while the
            # camera moves. Reflow once at rest, not every 80ms during slow frames.
            self.label_timer.stop()
            self._label_pending = True
            return
        if not self.labels_visible():
            self.label_timer.stop()
            self._label_signature=None
            for item in self.label_items.values(): item.setVisible(False)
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
            for item in self.label_items.values(): item.setVisible(False)
            return
        band=self.label_policy.visible_band()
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
