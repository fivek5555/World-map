import os,json,hashlib,time,sys,argparse
sys.path.insert(0,os.environ.get('WORLDFORGE_CODE_ROOT',str(__import__('pathlib').Path(__file__).resolve().parents[1])))
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='windows'
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt,QRectF,QPointF,QTimer,QEventLoop
from PySide6.QtTest import QTest
from worldforge.app import MainWindow
from worldforge.loader import GeoJSONSource,ADM1_PATH,DATA_PATH
from worldforge.freehand import plan_cut
parser=argparse.ArgumentParser();parser.add_argument('--output-dir',type=Path,default=Path('outputs/cow-world-native-cached'));args=parser.parse_args()
ADM1_PATH=Path.cwd()/'data/ne_10m_admin_1_states_provinces.geojson';DATA_PATH=Path.cwd()/'data/ne_110m_admin_0_countries.geojson'
out=args.output_dir;out.mkdir(parents=True,exist_ok=False)
if os.environ.get('WORLDFORGE_LAND_CACHE'):
 from worldforge import land_cache
 land_cache.ROOT=Path(os.environ['WORLDFORGE_LAND_CACHE'])
hashes={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in (ADM1_PATH,DATA_PATH)}
a=QApplication([])
heartbeat=[];last_tick=[time.perf_counter()]
def tick():
 now=time.perf_counter();heartbeat.append((now-last_tick[0])*1000);last_tick[0]=now
timer=QTimer();timer.setInterval(20);timer.timeout.connect(tick);timer.start()
response={}
def flush_phase(name,start_index):
 a.processEvents();response[name]=max(heartbeat[start_index:],default=0)

from PySide6.QtWidgets import QMessageBox
def failure(*args):raise RuntimeError(str(args[2]))
QMessageBox.warning=failure;QMessageBox.critical=failure
QMessageBox.question=lambda *args:QMessageBox.StandardButton.Discard
w=MainWindow(GeoJSONSource(DATA_PATH),GeoJSONSource(ADM1_PATH,1));w.smoke_test=True;w.resize(1900,1000);w.show()
def wait():
 t=time.perf_counter()
 while not w._is_editor_ready() and time.perf_counter()-t<120:a.processEvents()
 assert w._is_editor_ready()
wait();before=w.editor;source=w.map_view.layers['ADM1'].features
f=next(f for f in source.values() if f.country_name=='Germany' and f.name=='萨克森');from worldforge.custom_geography import geometry
b=geometry(f).bounds;y=(b[1]+b[3])/2
lod_records=[]
def inspect_lod(stage):
 v=w.map_view
 for label,rect in [('world',v.sceneRect()),('europe',QRectF(-20,-72,65,65)),('near',QRectF(10,-54,8,8))]:
  w.lod_selector.setCurrentIndex(0);v.fitInView(rect,Qt.AspectRatioMode.KeepAspectRatio);a.processEvents()
  aggregation=v.lod.aggregation
  while aggregation.worker is not None:
   worker=aggregation.worker;loop=QEventLoop();worker.finished.connect(loop.quit)
   if worker.isRunning():loop.exec()
   a.processEvents()
  if label=='europe':
   import statistics
   measurements={}
   for chosen in (1,2):
    w.lod_selector.setCurrentIndex(chosen+1);a.processEvents()
    durations=[]
    for _ in range(3):
     started=time.perf_counter();v.render_map_image(1200);durations.append(time.perf_counter()-started)
    measurements[f'lod{chosen}_draw_s']=durations
    zoom_times=[];pan_times=[];builds=aggregation.cache.builds
    for _ in range(3):
     t=time.perf_counter();v.scale(1.02,1.02);a.processEvents();zoom_times.append(time.perf_counter()-t)
     t=time.perf_counter();v.horizontalScrollBar().setValue(v.horizontalScrollBar().value()+6);a.processEvents();pan_times.append(time.perf_counter()-t)
    v.fitInView(rect,Qt.AspectRatioMode.KeepAspectRatio)
    measurements[f'lod{chosen}_zoom_refresh_s']=zoom_times
    measurements[f'lod{chosen}_pan_refresh_s']=pan_times
    measurements[f'lod{chosen}_camera_bucket_rebuilds']=aggregation.cache.builds-builds
   w.lod_selector.setCurrentIndex(0)
   measurements['aggregation']=dict(aggregation.metrics)
   (out/f'{stage}-metrics.json').write_text(json.dumps(measurements,indent=2),encoding='utf-8')
  w.grab().save(str(out/f'{stage}-{label}.png'))
  v.export_png(out/f'{stage}-{label}-map.png',900)
  lod_records.append({'stage':stage,'view':label,'scale':v.transform().m11(),'level':v.lod.level,'visible_units':sum(k.startswith('unit:') and i.isVisible() for k,i in v.lod.items.items())})
 if stage=='cow':
  for level in range(3):
   w.lod_selector.setCurrentIndex(level+1);a.processEvents()
   lod_records.append({'stage':'manual','level':v.lod.level,'visible_units':sum(k.startswith('unit:') and i.isVisible() for k,i in v.lod.items.items())})
  w.lod_selector.setCurrentIndex(0)
 (out/'lod.json').write_text(json.dumps(lod_records,indent=2),encoding='utf-8')
inspect_lod('modern')
cid=w.create_country('手绘测试国','#4477bb');w._apply_edit(before.assign(f.feature_id,cid));w.map_view.set_selection({f.feature_id});before.mark_saved()
a.processEvents();j=len(heartbeat);print('Creating workspace',flush=True);t=time.perf_counter();
if hasattr(w,'start_workspace_loading'):
 w.start_workspace_loading()
 loop=QEventLoop();w.workspace_worker.finished.connect(loop.quit);loop.exec()
else:w.create_freehand_layer()
setup=time.perf_counter()-t;d=w.freehand_dialog;assert d;flush_phase('workspace',j);prepared_stages=getattr(w.editor.project,'_preparation_timings',{})
inspect_lod('cow')
assert len(w.editor.feature_ids)==4596
assert all(w.editor.project.cow.by_id[k] is source[k] for k in source)
w.map_view.fitInView(QRectF(b[0]-.3,-b[3]-.3,b[2]-b[0]+.6,b[3]-b[1]+.6),Qt.AspectRatioMode.KeepAspectRatio)
a.processEvents();j=len(heartbeat);t=time.perf_counter()
QTest.mousePress(w.map_view.viewport(),Qt.MouseButton.LeftButton,pos=w.map_view.mapFromScene(QPointF(b[0]-.1,-y)))
for step in range(1,51):
 x=b[0]-.1+(b[2]-b[0]+.2)*step/50
 QTest.mouseMove(w.map_view.viewport(),w.map_view.mapFromScene(QPointF(x,-y)));QTest.qWait(2)
QTest.mouseRelease(w.map_view.viewport(),Qt.MouseButton.LeftButton,pos=w.map_view.mapFromScene(QPointF(b[2]+.1,-y)))
preview=time.perf_counter()-t;assert d.plan,d.info.text();plan=d.plan;flush_phase('stroke_and_preview',j)
w.grab().save(str(out/'preview.png'));d.grab().save(str(out/'controls.png'))
j=len(heartbeat);t=time.perf_counter();d.commit();commit=time.perf_counter()-t;assert w.freehand_dialog is None;flush_phase('confirm',j)
expected=w.editor.project.custom_features;assert len(expected)==4596+sum(len(c)-1 for c in plan.children.values())
assert f.feature_id not in w.editor.feature_ids
other=next(fid for fid in source if fid not in plan.children);child=next(iter(plan.children.values()))[0]
newcid=w.create_country('混合国家','#cc5533');w.map_view.set_selection({other,child});assert w.assign_selected()
w._apply_edit(w.editor.undo());w._apply_edit(w.editor.redo());owners=dict(w.editor.project.ownership)
d=w.open_freehand();d.close();assert w.editor.project.custom_features==expected
path=out/'world.json';t=time.perf_counter();assert w.save_project(path);save=time.perf_counter()-t
j=len(heartbeat);t=time.perf_counter();assert w.open_project(path);load=time.perf_counter()-t;flush_phase('reopen',j)
assert w.editor.project.custom_features==expected;assert w.editor.project.ownership==owners
inspect_lod('reopened')
for level in range(3):w.lod_selector.setCurrentIndex(level+1)
w.map_view.export_png(out/'world.png',1200);w.grab().save(str(out/'confirmed.png'))
assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==h for p,h in hashes.items())
report={'base_count':4596,'effective_count':len(expected),'source_objects_reused':True,'modified_features_saved':len(json.loads(path.read_text(encoding='utf-8'))['payload']['features']),'file_bytes':path.stat().st_size,'setup_s':setup,'preview_s':preview,'commit_s':commit,'save_s':save,'load_s':load,'X_does_not_change_model':True,'mixed_assignment_roundtrip':True,'source_hashes_unchanged':True,'backend':'windows','preparation_stages':prepared_stages,'qt_20ms_timer_max_gap_ms':response,'timer_samples':len(heartbeat)}
(out/'result.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report),flush=True)
for ws in w.geographies.values():ws.editor.mark_saved()
w.close()
