"""Layout in a fixed design space. No editor camera, tile or selection mutations."""
from dataclasses import dataclass, field
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen
from shapely import box

from .emblem_ui import fit_image, image_for, thumbnail
from .map_export import render_map, set_metadata
from .map_view import WORLD_RECT
from .political_view import map_font

INK = '#25394a'
PAPER = '#f6f2e9'
BRASS = '#9a793e'
ALIGN = (Qt.AlignLeft, Qt.AlignHCenter, Qt.AlignRight)


@dataclass
class Label:
    text: str
    size: int
    color: str = INK
    align: int = 1
    show: bool = True


@dataclass
class Layout:
    scope: str = 'viewport'
    orientation: int = 0
    width: int = 2400
    bounds: list | None = None
    margin: int = 54
    background: str = PAPER
    paper: bool = True
    frame: bool = True
    frame_color: str = '#526270'
    frame_width: int = 2
    title: Label = field(default_factory=lambda: Label('政治地图',54))
    subtitle: Label = field(default_factory=lambda: Label('架空历史地图',21,'#596875'))
    date: Label = field(default_factory=lambda: Label('',20,BRASS,1,False))
    author: Label = field(default_factory=lambda: Label('',18,INK,2,False))
    legend: bool = True
    heading: str = '国家图例'
    symbols: int = 2
    columns: int = 0
    legend_side: int = 0
    legend_size: int = 19
    legend_color: str = INK
    legend_bg: str = '#ffffff'
    opacity: int = 0
    unowned: bool = False
    independent: bool = True
    excluded: set = field(default_factory=set)
    scale: bool = True
    scale_size: int = 17
    scale_color: str = INK
    scale_align: int = 0
    latitude: float | None = None


def defaults(view):
    p = view.political.project
    spec = Layout()
    faction = view.display_mode == 'faction'
    spec.title.text = '阵营地图' if faction else '政治地图'
    spec.heading = '阵营图例' if faction else '国家图例'
    tl = getattr(p, 'timeline', None)
    if tl is not None and not tl.is_empty() and tl.active_frame is not None:
        spec.date.text = tl.active_frame.date_text
        spec.date.show = True
    else:
        year = getattr(getattr(p,'geography_metadata',None),'year',0)
        if year:
            spec.date.text = str(year)+' 年'
            spec.date.show = True
    return spec


def source_rect(view, scope, bounds=None):
    if scope == 'custom' and bounds:
        west,east,south,north = bounds
        return QRectF(west,-north,east-west,north-south)
    if scope == 'world':
        return QRectF(WORLD_RECT)
    return view.mapToScene(view.viewport().rect()).boundingRect().intersected(WORLD_RECT)


def entries(view, source):
    """An actual area intersection excludes holes, islands outside and point contacts."""
    p = view.political.project
    if not p or not view.political.active():
        return {}
    bounds = box(source.left(),-source.bottom(),source.right(),-source.top())
    faction = view.display_mode == 'faction'
    result = {}
    for cid, shape in view.political.engine.countries.items():
        c = p.display_country(cid)
        key = (c.faction_id or '@neutral') if faction else cid
        if key in result or not bounds.intersects(shape.geometry):
            continue
        if not bounds.covers(shape.geometry) and bounds.intersection(shape.geometry).area <= 0:
            continue
        if key == '@neutral':
            result[key] = ('无阵营国家','#9b9fa2',None)
        else:
            record = p.factions[key] if faction else c
            result[key] = record.name, record.color, record.emblem
    order = list(p.factions if faction else p.countries)+['@neutral']
    return {key:result[key] for key in order if key in result}


def scale_bar(source, map_width, latitude=None):
    # WGS84 length along the reference parallel. Never imply a uniform global scale.
    if source.width() > 120:
        return None
    lat = -source.center().y() if latitude is None else latitude
    if abs(lat)>=90:
        return None
    phi = math.radians(lat)
    km_per_degree = (math.pi/180 * 6378.137 * math.cos(phi)
                     / math.sqrt(1 - .00669437999014 * math.sin(phi)**2))
    per_unit = km_per_degree*source.width()/map_width
    target = min(290.,map_width*.27)*per_unit
    base = 10**math.floor(math.log10(target))
    km = max(k*base for k in (1,2,5,10) if k*base <= target)
    return km/per_unit, km, lat


def font(size, serif=False, bold=False):
    f = map_font(size)
    if serif:
        f.setFamilies(['Noto Serif SC','Source Han Serif SC','SimSun','Microsoft YaHei'])
    if bold:
        f.setWeight(QFont.Weight.Bold)
    return f


def wrap(text, f, width):
    fm = QFontMetricsF(f)
    lines, line = [], ''
    for ch in text:
        if line and fm.horizontalAdvance(line+ch)>width:
            lines.append(line)
            line = ''
        line += ch
    return lines+[line]


def _legend(spec, items, width):
    size = spec.legend_size
    columns = spec.columns or min(len(items),max(1,int((width-24)/(size*13))))
    columns = min(columns,len(items))
    if not columns:
        return [], 0
    cell = (width-32)/columns
    if cell < size*6:
        raise ValueError('图例列数过多，请减少列数或调小字号')
    rows = []
    f = font(size)
    top = 16+(size*2.2 if spec.heading else 0)
    for i in range(0,len(items),columns):
        row = []
        for j,(name,color,art) in enumerate(items[i:i+columns]):
            picture = art if spec.symbols else None
            chip = not picture or spec.symbols==2
            gap = (size*2.45 if picture else 0)+(1.52*size if chip else 0)
            lines = wrap(name,f,cell-gap-12)
            row.append((16+j*cell,top,color,picture,chip,gap,lines))
        h = max(len(r[-1]) for r in row)*size*1.45+size*.76
        rows.extend((pos,h) for pos in row)
        top += h
    return rows, top+14


def _text(p, rect, text, f, color, align=0):
    p.setFont(f)
    p.setPen(QColor(color))
    p.drawText(rect,ALIGN[align]|Qt.AlignVCenter,text)


def _rule(p, x1, y, x2, color, width=1):
    p.setPen(QPen(QColor(color),width))
    p.drawLine(QPointF(x1,y),QPointF(x2,y))


def _paint_legend(p, rect, spec, rows, small):
    p.save()
    p.translate(rect.topLeft())
    bg = QColor(spec.legend_bg)
    bg.setAlphaF(spec.opacity/100)
    p.fillRect(QRectF(0,0,rect.width(),rect.height()),bg)
    color = spec.legend_color
    size = spec.legend_size
    if spec.heading:
        f = font(size+3,bold=True)
        w = QFontMetricsF(f).horizontalAdvance(spec.heading)
        if w>rect.width()-32:
            raise ValueError('图例标题太长，请缩短标题')
        _text(p,QRectF(16,10,rect.width()-32,size*1.8),spec.heading,f,color)
        if w<rect.width()-72:
            _rule(p,w+38,10+size*.93,rect.width()-16,'#918269',1)
    for (x,y,col,art,chip,gap,lines),height in rows:
        cy = y+height/2
        pos = x
        if art:
            fit_image(p,QRectF(x,cy-size*.74,size*2.05,size*1.48),thumbnail(art) if small else image_for(art))
            pos += size*2.45
        if chip:
            p.fillRect(QRectF(pos,cy-size*.48,size*.96,size*.96),QColor(col))
        for i,line in enumerate(lines):
            yy = cy + (i-len(lines)*.5)*size*1.45
            _text(p,QRectF(x+gap,yy,rect.width()-x-gap,size*1.45),line,font(size),color)
    p.restore()


def _paint_scale(p, area, spec, scale):
    length, km, lat = scale
    size = spec.scale_size
    label = f'{km:g} km   ·   {abs(lat):.1f}°' + (' N' if lat>0 else ' S' if lat<0 else '')
    f = font(size)
    span = max(length,QFontMetricsF(f).horizontalAdvance(label))
    start = area.left()+(area.width()-span)*spec.scale_align/2
    y = area.center().y()-size*.66
    color = spec.scale_color
    _rule(p,start,y,start+length,color,2.5)
    for i in range(5):
        x = start+length*i/4
        p.drawLine(QPointF(x,y-size*(.56 if i%2==0 else .28)),QPointF(x,y+2))
    _text(p,QRectF(start,y+4,span+4,size*1.65),label,f,color)


def page_plan(view, spec, source, catalog, preview=None):
    """Only a final export renders a new map. Layout never changes the camera."""
    items = [value for key,value in catalog.items() if key not in spec.excluded
             and (key!='@neutral' or spec.independent)] if spec.legend else []
    if spec.legend and spec.unowned:
        items.append(('未归属陆地',view.theme.land,None))
    width = 1600
    m = spec.margin
    inside = width-2*m
    side = spec.legend_side if items else 0
    gap = 25 if items else 0
    legend_w = min(inside*.39, max(370, spec.columns*185)) if side else inside
    map_w = inside-legend_w-gap if side else inside
    rows, legend_h = _legend(spec,items,legend_w)
    headers = []
    head = 0
    for label in (spec.date,spec.title,spec.subtitle):
        if not label.show or not label.text.strip():
            continue
        f = font(label.size, label is spec.title, label is spec.title)
        lines = wrap(label.text.strip(),f,inside-6)
        h = label.size*1.5
        for line in lines:
            headers.append((line, label, f, head, h))
            head += h
        head += 5
    if head:
        head += 20
    byline = spec.author.show and spec.author.text.strip()
    scale = spec.scale and source.width() <= 120
    same = scale and byline and spec.author.align==spec.scale_align
    foot = max(spec.author.size*1.6 if byline else 0, spec.scale_size*3.2 if scale else 0)
    if same:
        foot += spec.author.size*1.7
    if foot:
        foot += 28
    reserved = 2*m+head+foot+(0 if side else legend_h+gap)
    natural = map_w*source.height()/source.width()
    if spec.orientation:
        height = (0,1132,2263)[spec.orientation]
    else:
        height = reserved + max(natural,legend_h if side else 0)
    area_h = height-reserved
    if (area_h < 160 and spec.orientation) or area_h<=0 or (side and legend_h>area_h):
        raise ValueError('图例或文字超出画幅，请选自动版式、增加列数或减少条目')
    zoom = min(1.,area_h/natural)
    target = QRectF(0,0,map_w*zoom,natural*zoom)
    map_left = m+(legend_w+gap if side==1 else 0)
    target.moveCenter(QPointF(map_left+map_w/2,m+head+area_h/2))
    legend = QRectF(m if side!=2 else m+map_w+gap,
                    m+head+(area_h-legend_h)/2 if side else m+head+area_h+gap,
                    legend_w,legend_h)
    from types import SimpleNamespace
    factor = spec.width/max(width,height) if preview is None else min(1550/width,2600/height)
    output_w,output_h = round(width*factor),round(height*factor)
    if not 640 <= spec.width <= 16384 or min(output_w,output_h)<1:
        raise ValueError('请调整画幅或输出长边')
    left,top = round(target.x()*factor),round(target.y()*factor)
    mw = round(target.width()*factor)
    mh = round(target.height()*factor) if source.height()>source.width() else round(mw*source.height()/source.width())
    if mw < 1 or mh < 1 or mh>16384:
        raise ValueError('地图过窄，请调整画幅或取景范围')
    if preview is None:
        target = QRectF(left/factor,top/factor,mw/factor,mh/factor)
    def draw(p, base, start):
        p.setRenderHints(QPainter.Antialiasing|QPainter.TextAntialiasing|QPainter.SmoothPixmapTransform)
        p.scale(factor,factor)
        for line,label,f,head_y,h in headers:
            _text(p,QRectF(m,m+head_y,inside,h),line,f,label.color,label.align)
            if label is spec.date and label.align==1:
                half = QFontMetricsF(f).horizontalAdvance(line)*.5+22
                if half+72 < inside/2:
                    for sign in (-1,1):
                        _rule(p,width/2+sign*half,m+head_y+h/2,width/2+sign*(half+72),label.color,1.5)
        if preview is not None:
            p.drawImage(target,base)
        elif base is not None:
            p.save()
            p.scale(1/factor,1/factor)
            p.drawImage(QPointF(left,top+start),base)
            p.restore()
        if spec.frame:
            p.setPen(QPen(QColor(spec.frame_color),spec.frame_width))
            p.setBrush(Qt.NoBrush)
            p.drawRect(target)
        if rows:
            _paint_legend(p,legend,spec,rows,preview is not None)
        if foot:
            y = height-m-foot+12
            _rule(p,m,y,width-m,spec.frame_color if spec.frame else '#988c78')
            footer = QRectF(m,y+14,inside,foot-26)
            if scale:
                bar = scale_bar(source,target.width(),spec.latitude)
                if bar:
                    zone = QRectF(footer)
                    if same:
                        zone.setHeight(spec.scale_size*3.2)
                    _paint_scale(p,zone,spec,bar)
            if byline:
                if same:
                    footer.setTop(footer.bottom()-spec.author.size*1.65)
                elif scale:
                    if spec.scale_align==0:
                        footer.setLeft(footer.left()+350)
                    elif spec.scale_align==2:
                        footer.setRight(footer.right()-350)
                    else:
                        footer.setWidth(inside/2-190)
                        if spec.author.align==2:
                            footer.moveRight(width-m)
                f = font(spec.author.size)
                if QFontMetricsF(f).horizontalAdvance(spec.author.text) > footer.width():
                    raise ValueError('署名太长，请减小字号或调整位置')
                _text(p,footer,spec.author.text,f,spec.author.color,spec.author.align)
    return SimpleNamespace(size=(output_w,output_h), top=top, mw=mw, mh=mh, draw=draw)


def compose(view,spec,source,catalog,preview=None,*,page=None,plan=None,offset=0,rows=None,composed=None):
    page = page or page_plan(view,spec,source,catalog,preview)
    width,height = page.size
    rows = height if rows is None else rows
    if width*rows > 33554432:
        raise ValueError('请使用分条带导出')
    start = max(0,offset-page.top)
    stop = min(page.mh,offset+rows-page.top)
    base = preview
    if base is None and stop>start:
        if plan is None:
            plan = {"height":page.mh}
        base = render_map(view,source,page.mw,offset=start,rows=stop-start,plan=plan)
    if composed:
        composed()
    result = QImage(width,rows,QImage.Format_ARGB32_Premultiplied)
    if result.isNull():
        raise ValueError('内存不足，请调低输出长边')
    result.fill(QColor(spec.background) if spec.paper else QColor(0,0,0,0))
    set_metadata(result,view)
    with QPainter(result) as p:
        p.translate(0,-offset)
        page.draw(p,base,start)
    return result
