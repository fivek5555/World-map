"""Build handbook illustrations from an original scenario, never a user's work."""
from pathlib import Path
import sys,time
root = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from PySide6.QtCore import QEventLoop,QTimer,QRectF,QPointF,Qt
from PySide6.QtGui import QColor,QImage,QPainter,QPolygonF
from PySide6.QtWidgets import QApplication
from shapely.geometry import Point,Polygon
from worldforge import runtime
from worldforge.app import MainWindow
from worldforge.loader import GeoJSONSource,ADM1_PATH,ADM1_SHA256
from worldforge.project import Project,Editor
from worldforge.emblem_ui import import_image
from worldforge.work_settings import capture,freeze
from worldforge.atlas import defaults
from worldforge.atlas_ui import LayoutDialog
from worldforge.storage import encode_project,decode_project

app=QApplication([])
runtime.brand(app)
w=MainWindow(GeoJSONSource(),GeoJSONSource(ADM1_PATH,1,ADM1_SHA256))
w.smoke_test=True
v=w.map_view
w.resize(1320,810)
w.show()
docs=root/'docs'
def wait(ms):
    loop=QEventLoop()
    QTimer.singleShot(ms,loop.quit)
    loop.exec()

def flag(n,col):
    image=QImage(210,140,QImage.Format_ARGB32)
    image.fill(QColor(col))
    with QPainter(image) as p:
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(0,92 if n%2 else 32,210,18,QColor('#e6bc68'))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#fff0d5'))
        x=55+(n%3)*49
        if n%2:
            p.drawEllipse(QPointF(x,67),30,30)
        else:
            p.drawPolygon(QPolygonF([QPointF(x,19),QPointF(x+36,62),QPointF(x,105),QPointF(x-36,62)]))
    path=root/'work/qa'/f'mark{n}.png'
    assert image.save(str(path))
    return import_image(path)

try:
    until=time.monotonic()+100
    while not w._is_map_ready() and time.monotonic()<until:
        wait(100)
    features=w.modern_source[0]
    project=Project(w.modern_source[1])
    e=Editor(project,[f.feature_id for f in features])
    countries=[]
    for i,(code,name,col,lon,lat,capital) in enumerate([
        ('FRA','西陆联邦','#597B9B',2.35,48.85,'澄川'),
        ('DEU','琥珀共和国','#A86359',13.40,52.52,'橡山'),
        ('ITA','南湾公国','#788651',12.49,41.90,'晴港'),
        ('POL','青原王国','#806A93',21.01,52.23,'星野'),
        ('ESP','暮海联盟','#B39755',-3.70,40.42,'暮塔')]):
        cid,_=e.create_country(name,col)
        countries.append(cid)
        e.set_emblem(cid,flag(i,col))
        group=[f for f in features if f.country_code==code]
        e.assign_many([f.feature_id for f in group],cid)
        site=next(f for f in group if any(Polygon(g[0],g[1:]).covers(Point(lon,lat)) for g in f.polygons))
        e.create_city(capital,lon,lat,site.feature_id,capital=True)
    for i,(name,col,ids) in enumerate([('西海公约','#547f90',[countries[0],countries[4]]),('东陆同盟','#a35d55',[countries[1],countries[3]])]):
        k,_=e.create_faction(name,col)
        e.set_emblem(k,flag(5+i,col),faction=True)
        e.transfer_members(ids,k)
    e.set_current(countries[0])
    e.mark_saved()
    w.install_unified(e)
    w.display_selector.setCurrentIndex(w.display_selector.findData('political'))
    v.tile_engine.shade.action.setChecked(True)
    v.terrain.action.setChecked(True)
    v.ocean.action.setChecked(True)
    rect=QRectF(-12,-60,43,25)
    v.fitInView(rect,Qt.KeepAspectRatio)
    v.lod.scale_changed()
    v.political.update_labels()
    w.country_panel.show()
    w.country_panel.raise_()
    spec=defaults(v)
    spec.scope='custom'
    spec.bounds=[-12,31,35,60]
    spec.title.text='西陆与南湾'
    spec.subtitle.text='群星纪元    /    沿海诸国'
    spec.columns=5
    project.display=capture(w)
    project.works['ab'*16]=dict(name='西陆与南湾',layout=freeze(spec,rect),display=project.display)
    raw=encode_project(project)
    assert len(decode_project(raw).countries)==5
    (root/'assets/Westland.worldforge.json').write_bytes(raw)
    e.mark_saved()
    wait(2000)
    for _ in range(500):
        if not (v.lod.aggregation.worker or v.lod.coast_render.worker or v.tile_engine._pending_keys):break
        wait(100)
    wait(1800)
    assert w.grab().save(str(docs/'guide-map.png'))
    dlg=LayoutDialog(w,spec,w,'西陆与南湾')
    dlg.resize(1260,790)
    dlg.show()
    wait(250)
    if not dlg.update_page():raise ValueError(dlg.status.text())
    wait(400)
    assert dlg.grab().save(str(docs/'guide-layout.png'))
    dlg.accept()
finally:
    w.editor.mark_saved()
    v.lod.aggregation.stop()
    v.lod.coast_render.stop()
    w.close()
