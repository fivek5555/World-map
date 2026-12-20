"""Camera-local city overlay. Neither map tiles nor geographic labels contain cities."""
from math import cos, sin, pi, floor, ceil
from collections import defaultdict

import numpy as np
from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QRegion, QTransform

from .cache import BoundedCache
from .places import PointGrid
from .political_view import map_font, paint_text_ink, _new_text_path, _fixed_label_alpha
from .faction_map import label_weight


CITY_MAX_SPAN_DEG = 120.0
CITY_FADED_LABEL_OPACITY = 0.40


def city_lod_visible(longitude_span):
    # Allow for roundoff when the viewport is mapped back to degrees.
    return longitude_span <= CITY_MAX_SPAN_DEG + 1e-9


def ink_fraction(cache, source, box, overlap):
    """Sample a cached glyph mask in local coordinates, independent of zoom."""
    path, local = source
    key = (id(path), local.getRect())
    n = 32
    if key not in cache:
        # Rasterize only the relevant part of the original winding-fill path.
        image = QImage(n, n, QImage.Format.Format_Alpha8)
        image.fill(0)
        sx, sy = n / local.width(), n / local.height()
        painter = QPainter(image)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setTransform(QTransform(sx, 0, 0, sy, -local.left()*sx, -local.top()*sy))
            painter.fillPath(path, QColor('white'))
        finally:
            painter.end()
        pixels = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(n, n)
        # Summed areas keep the per-candidate lookup constant time. Retain the
        # path with the table so that its Python id cannot be recycled.
        sums = np.zeros((n+1, n+1), dtype=np.int32)
        sums[1:, 1:] = pixels.cumsum(0, dtype=np.int32).cumsum(1, dtype=np.int32)
        cache[key] = path, sums
    _, sums = cache[key]
    x = n / box.width()
    y = n / box.height()
    left = max(0, floor((overlap.left()-box.left())*x))
    top = max(0, floor((overlap.top()-box.top())*y))
    right = min(n, ceil((overlap.right()-box.left())*x))
    bottom = min(n, ceil((overlap.bottom()-box.top())*y))
    area = (right-left)*(bottom-top)
    if area <= 0:
        return 0.
    ink = sums[bottom,right]-sums[top,right]-sums[bottom,left]+sums[top,left]
    return int(ink)/(area*255)


class Obstacles:
    def __init__(self, masks=None):
        self.cells = defaultdict(list)
        self.masks = masks

    def keys(self, r):
        for x in range(floor(r.left()/64),floor(r.right()/64)+1):
            for y in range(floor(r.top()/64),floor(r.bottom()/64)+1):
                yield x,y

    def add(self, r, opacity=1., source=None, clip=None):
        for k in self.keys(r.intersected(clip) if clip is not None else r):
            self.cells[k].append((r,opacity,source))

    def free(self, r):
        return not any(r.intersects(other) for k in self.keys(r)
                       for other,_,_ in self.cells.get(k,()))

    def cost(self, rect):
        """Count a glyph spanning several spatial buckets only once."""
        seen = set()
        total = 0.
        for k in self.keys(rect):
            for box,opacity,source in self.cells.get(k,()):
                if id(box) in seen or not rect.intersects(box):
                    continue
                seen.add(id(box))
                overlap = rect.intersected(box)
                fraction = ink_fraction(self.masks,source,box,overlap) if source else 1.
                total += overlap.width()*overlap.height()*opacity**2*fraction
        return total


def reserve_fixed(reserved, label, transform, visible_scale, *, export=False):
    """Project cached local glyph bounds with the same fade used to draw them."""
    alpha = _fixed_label_alpha(label.geo_height*transform.m11(),for_export=export)[0]
    opacity = alpha*label_weight(label.layout_kind,visible_scale,label.fade_at)
    # A country/faction label that has faded into a background watermark
    # should not reserve the spaces where readable city names can go.
    if opacity <= CITY_FADED_LABEL_OPACITY:
        return
    for box in label.glyph_boxes or (label.path.boundingRect(),):
        reserved.append((transform.mapRect(box.translated(label.anchor)),opacity,(label.path,box)))


def reserve_word(reserved, placement, center):
    reserved.extend((box.translated(center),1.,None) for box in placement.ink_boxes)


def place_name(pos, bounds, gap, frame, occupied, ink, capital, important=False):
    """Use a bounded set of offsets from the actual marker, never a prior label."""
    w,h = bounds.width(),bounds.height()
    best, best_cost = None, float('inf')
    for distance in ((gap,gap+6) if capital else (gap,)):
        for dx,dy in ((distance,-h/2),(-w-distance,-h/2),(-w/2,-distance-h),(-w/2,distance),
                      (distance,distance),(-distance-w,distance),
                      (distance,-distance-h),(-distance-w,-distance-h)):
            origin = pos + QPointF(dx,dy)
            rect = bounds.translated(origin).adjusted(-3,-2,3,2)
            if not frame.contains(rect) or not occupied.free(rect):
                continue
            if ink.free(rect):
                return origin,rect
            if capital or important:
                cost = ink.cost(rect)
                if not cost:
                    return origin,rect
                if capital and cost < best_cost:
                    best, best_cost = (origin,rect),cost
    return best


def symbol(kind):
    path = QPainterPath()
    if kind == 'capital':
        for i in range(10):
            angle = pi*i/5 - pi/2
            radius = 8. if i%2==0 else 3.6
            (path.lineTo if i else path.moveTo)(radius*cos(angle),radius*sin(angle))
        path.closeSubpath()
    else:
        r = {'important':4.,'city':3.,'place':2.35}[kind]
        path.addEllipse(QPointF(),r,r)
    return path


class CityOverlay:
    def __init__(self, view):
        self.view = view
        self.project = None
        self.catalogue = None
        self.grid = PointGrid()
        self.records = {}
        self.markers = self.names = True
        self.selected = None
        self.stamp = None
        self.margin = 0
        self.origin = self.base_origin = QPointF()
        self.base_rows = {}
        self.rows = {}
        self.text = BoundedCache(600)
        self.ink_masks = BoundedCache(256)
        self.symbols = {kind:symbol(kind) for kind in ('capital','important','city','place')}
        self.colors = {k:QColor(v) for k,v in dict(capital='#e6bc68', important='#c8ad79',
                                                  city='#bfced9',place='#9cd3dc').items()}

    def bind(self, project):
        if self.project is project:
            return
        self.project = project
        self.ink_masks.clear()
        self.selected = self.stamp = None
        self.base_rows = {}
        self.rows = {}
        self.grid = PointGrid()
        self.records = dict(project.cities)
        for city in self.records.values():
            self.grid.add(city)
        self.view.viewport().update()

    def change(self, ids=(), *, select=False, key=None):
        # Update only changed buckets. Include neighbours if a name became
        # visible or shifted to another side of its marker.
        if self.project is None:
            return
        old = self.screen()
        if select:
            self.selected = key
        for cid in ids:
            previous = self.records.pop(cid,None)
            if previous:
                self.grid.remove(previous)
            current = self.project.cities.get(cid)
            if current:
                self.records[cid] = current
                self.grid.add(current)
        self.stamp = None
        new = self.screen()
        dirty = QRegion()
        for cid in old.keys() | new.keys():
            if old.get(cid) != new.get(cid):
                for row in (old.get(cid),new.get(cid)):
                    if row:
                        dirty |= row[-1].adjusted(-3,-3,3,3).toAlignedRect()
        if not dirty.isEmpty():
            self.view.viewport().update(dirty)

    def invalidate(self):
        self.stamp = None
        self.view.viewport().update()

    def name_path(self, name, size):
        key = (name,size)
        if key not in self.text:
            path = _new_text_path()
            path.addText(0,0,map_font(size),name)
            rect = path.boundingRect()
            self.text[key] = QTransform.fromTranslate(-rect.left(),-rect.top()).map(path)
        return self.text[key]

    def screen(self):
        v = self.view
        if self.project is None or not (self.markers or self.names):
            return {}
        editing = v.tool=='city'
        if not self.records and not editing:
            return {}
        transform = v.viewportTransform()
        rect = QRectF(v.viewport().rect())
        scale = transform.m11()
        if not editing and not city_lod_visible(rect.width()/scale):
            # Skip even the country label reservations at overview scales.
            return {}
        key = (scale,rect.width(),rect.height(),editing,self.markers,self.names,
               v.display_mode,v.political._label_signature)
        origin = QPointF(transform.dx(),transform.dy())
        if self.stamp == key and self.margin and not v._render_interacting:
            self.stamp = None
        if self.stamp == key and origin == self.origin:
            return self.rows
        if self.stamp == key and v._render_interacting:
            # Pan inside a padded layout without rerunning placement or
            # querying hidden points. Positions always use the current camera.
            delta = origin-self.base_origin
            if max(abs(delta.x()),abs(delta.y())) <= self.margin:
                shifted = {}
                for cid,(kind,pos,label,active,area) in self.base_rows.items():
                    if rect.contains(pos+delta):
                        moved = (label[0],label[1],label[2]+delta) if label else None
                        if kind=='capital' and moved and not rect.contains(
                                self.name_path(*moved[:2]).boundingRect().translated(moved[2])):
                            # The marker reached the edge. Try the inward side.
                            break
                        shifted[cid] = kind,pos+delta,moved,active,area.translated(delta)
                else:
                    self.rows = shifted
                    self.origin = origin
                    return self.rows
        if self.stamp != key or origin != self.origin:
            obstacles = []
            self.margin = 100 if v._render_interacting else 0
            pad = self.margin
            frame = rect.adjusted(-pad,-pad,pad,pad)
            overlay = v.political
            if self.names and overlay.label_band()=='fixed':
                source = transform.inverted()[0].mapRect(frame)
                for item in overlay.fixed_label_items.values():
                    if not item.isVisible():
                        continue
                    label = item.geo_label
                    if source.intersects(label.path.boundingRect().translated(label.anchor)):
                        reserve_fixed(obstacles,label,transform,scale)
            elif self.names:
                for item in overlay.label_items.values():
                    if item.isVisible():
                        reserve_word(obstacles,item.placement,transform.map(item.pos()))
            self.base_rows = self.layout(transform,frame,scale,editing,obstacles,viewport=rect)
            self.origin = self.base_origin = origin
            self.rows = ({cid:row for cid,row in self.base_rows.items() if rect.contains(row[1])}
                         if pad else self.base_rows)
            self.stamp = key
        return self.rows

    def layout(self, transform, frame, scale, editing, reserved, *, viewport=None):
        # Pan padding and PNG pixel resolution must not affect the threshold.
        window = viewport if viewport is not None else frame
        detailed = city_lod_visible(window.width()/transform.m11())
        if not editing and not detailed:
            return {}
        source = transform.inverted()[0].mapRect(frame)
        bounds = source.left(),-source.bottom(),source.right(),-source.top()
        caps = set(self.project.capitals.values())
        selected = self.selected if editing else None
        points = []
        for city in self.grid.visible(*bounds):
            kind = 'capital' if city.city_id in caps else 'important' if city.importance else 'city'
            if not editing and kind=='city':
                continue
            points.append((city,kind))
        points.sort(key=lambda pair:(pair[1]!='capital',pair[0].city_id!=selected,
                                     pair[1]=='city',pair[0].city_id))
        if editing and self.catalogue:
            limit = 1 if scale<6 else 3 if scale<14 else 5 if scale<30 else 7 if scale<65 else 10
            chosen = self.catalogue.by_id.get(selected)
            if chosen and selected not in self.records:
                points.append((chosen,'place'))
            points.extend((c,'place') for c in self.catalogue.visible(bounds,limit)
                          if c.city_id not in self.records and c.city_id!=selected)

        occupied, ink = Obstacles(), Obstacles(self.ink_masks)
        for box,opacity,source_ink in reserved:
            if box.intersects(frame):
                ink.add(box,opacity,source_ink,clip=frame)
        visible = []
        dots = Obstacles()
        for c,kind in points:
            pos = transform.map(QPointF(c.lon,-c.lat))
            if not frame.contains(pos):
                continue
            radius = 9 if kind=='capital' else 5
            box = QRectF(pos.x()-radius,pos.y()-radius,2*radius,2*radius)
            if kind=='place' and c.city_id!=selected and not dots.free(box):
                continue
            dots.add(box)
            if self.markers and kind!='place':
                occupied.add(box)
            visible.append((c,kind,pos,radius,box))
        rows = {}
        for c,kind,pos,radius,box in visible:
            active = c.city_id==selected
            if kind=='place' and self.markers:
                # Optional catalogue points must not suppress project names.
                if not active and not occupied.free(box):
                    continue
                occupied.add(box)
            allowed = (active or (detailed and kind in ('capital','important')) or
                       (kind=='city' and scale>=16) or (kind=='place' and scale>=32))
            label = None
            area = QRectF(pos.x()-13,pos.y()-13,26,26)
            if self.names and allowed:
                size = 15 if kind=='capital' else 13 if kind=='important' else 12
                b = self.name_path(c.name,size).boundingRect()
                gap = radius+3 if self.markers else 2
                limit = viewport if viewport is not None and viewport.contains(pos) else frame
                choice = place_name(pos,b,gap,limit,occupied,ink,kind=='capital',kind=='important')
                if choice:
                    origin,rect = choice
                    label = (c.name,size,origin)
                    occupied.add(rect)
                    area = area.united(rect)
            if self.markers or label:
                rows[c.city_id] = (kind,pos,label,active,area)
        return rows

    def hit(self, point):
        nearest, distance = None, 10.
        for key,(_,pos,label,_,_) in self.screen().items():
            d = (pos-point).manhattanLength()
            if d < distance:
                nearest,distance = key,d
            if label and self.name_path(*label[:2]).boundingRect().translated(label[2]).contains(point):
                return key
        return nearest

    def draw(self,painter,rows,clip=None):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor('#17212d'),1.2)
        for kind,pos,label,active,area in reversed(rows.values()):
            if clip is not None and not area.intersects(clip):
                continue
            if self.markers:
                painter.save()
                painter.translate(pos)
                if active:
                    painter.setPen(QPen(QColor('#e6bc68'),1.5))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawEllipse(QPointF(),11,11)
                painter.setPen(pen)
                painter.setBrush(self.colors[kind])
                painter.drawPath(self.symbols[kind])
                painter.restore()
            if label:
                painter.save()
                painter.translate(label[2])
                paint_text_ink(painter,self.name_path(*label[:2]),1.7)
                painter.restore()

    def paint(self,event):
        rows = self.screen()
        if not rows:
            return
        painter = QPainter(self.view.viewport())
        try:
            painter.setClipRegion(event.region())
            self.draw(painter,rows,QRectF(event.rect()))
        finally:
            painter.end()

    def export(self,painter,transform,width,height,reserved,visible_scale):
        if self.project is None or not self.records or not (self.markers or self.names):
            return
        painter.save()
        try:
            painter.resetTransform()
            rows = self.layout(transform,QRectF(0,0,width,height),visible_scale,False,reserved)
            self.draw(painter,rows)
        finally:
            painter.restore()
