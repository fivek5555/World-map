"""Repeatable offscreen CPU timings with real ADM1 and a read-only custom project."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import sys
from time import perf_counter

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--project',type=Path,required=True)
parser.add_argument('--output',type=Path,required=True)
parser.add_argument('--rounds',type=int,default=3)
args=parser.parse_args()
if args.output.exists(): raise SystemExit('Output already exists')
os.environ['QT_QPA_PLATFORM']='offscreen'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QPoint,QRectF,Qt
from PySide6.QtGui import QImage,QPainter
from PySide6.QtWidgets import QApplication
from worldforge.app import MainWindow
from worldforge.loader import GeoJSONSource,ADM1_PATH

app=QApplication([])
w=MainWindow(GeoJSONSource(),GeoJSONSource(ADM1_PATH,1))
w.smoke_test=True
w.resize(1900,1000)
w.show()
start=perf_counter()
while not w._is_editor_ready() and perf_counter()-start<90: app.processEvents()
assert w._is_editor_ready()
digest=hashlib.sha256(args.project.read_bytes()).hexdigest()
start=perf_counter()
assert w.open_project(args.project)
app.processEvents()
cold=(perf_counter()-start)*1000
view=w.map_view
rows=[]
for name,rect in [('world',QRectF(-180,-90,360,180)),('europe',QRectF(-15,-70,65,45)),('close',QRectF(17,-57,10,7))]:
    for mode in ('administrative','political'):
        view.set_display_mode(mode)
        view.lod.policy.manual=None
        view.fitInView(rect,Qt.AspectRatioMode.KeepAspectRatio)
        app.processEvents()
        image=QImage(view.viewport().size(),QImage.Format.Format_ARGB32)
        values=[]
        for i in range(args.rounds+1):
            t=perf_counter(); view.scale(1.02,1.02); event=(perf_counter()-t)*1000
            t=perf_counter(); app.processEvents(); refresh=(perf_counter()-t)*1000
            t=perf_counter(); painter=QPainter(image); view.viewport().render(painter,QPoint()); painter.end(); draw=(perf_counter()-t)*1000
            view.scale(1/1.02,1/1.02); app.processEvents()
            if i: values.append({'event_ms':event,'refresh_ms':refresh,'draw_ms':draw})
        rows.append({'view':name,'mode':mode,'lod':view.lod.level,'scale':view.transform().m11(),
                     'median':{k:statistics.median(r[k] for r in values) for k in values[0]},'rounds':values})
assert hashlib.sha256(args.project.read_bytes()).hexdigest()==digest
result={'backend':'Windows Qt offscreen CPU; not screen FPS','round_count':args.rounds,
        'adm1_count':4596,'custom_features':len(w.editor.feature_ids),'project_open_cold_ms':cold,'rows':rows}
args.output.write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps({'cold_ms':cold,'output':str(args.output)}),flush=True)
for ws in w.geographies.values(): ws.editor.mark_saved()
w.close()
