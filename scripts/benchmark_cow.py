"""Repeatable full-map Windows CPU timings; no personal files, no FPS claims."""
import argparse,sys,os,time,json,cProfile,pstats,statistics
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--code-root',type=Path);p.add_argument('--output',type=Path,required=True);p.add_argument('--rounds',type=int,default=3);p.add_argument('--land-cache-dir',type=Path);p.add_argument('--disable-land-cache',action='store_true');args=p.parse_args()
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(args.code_root or root));os.environ['QT_QPA_PLATFORM']='windows'
from PySide6.QtWidgets import QApplication,QMessageBox
from PySide6.QtCore import QRectF,QPointF,Qt
from worldforge.app import MainWindow
from worldforge.loader import GeoJSONSource
from worldforge.custom_geography import geometry
from worldforge.freehand import plan_cut,commit_cut
from worldforge.historical_registry import HistoricalRegistry
from shapely.geometry import LineString
from shapely.ops import nearest_points
app=QApplication([]);args.output.mkdir(parents=True,exist_ok=False)
if args.land_cache_dir:
 from worldforge import land_cache
 land_cache.ROOT=args.land_cache_dir
if args.disable_land_cache:
 from worldforge import land_cache
 land_cache.load=lambda *a,**k:None
 land_cache.store=lambda *a,**k:None
def failure(*a):raise RuntimeError(str(a[2]))
QMessageBox.warning=failure;QMessageBox.critical=failure
records=[];prof=cProfile.Profile();prof.enable()
def timed(name,fn,r):
 t=time.perf_counter();value=fn();elapsed=time.perf_counter()-t;r[name]=elapsed
 print(json.dumps({'round':len(records)+1,'phase':name,'seconds':elapsed}),flush=True)
 prof.dump_stats(str(args.output/'live-profile.pstats'))
 with (args.output/'live-profile.txt').open('w',encoding='utf-8') as f:pstats.Stats(prof,stream=f).strip_dirs().sort_stats('cumtime').print_stats(40)
 return value
for iteration in range(args.rounds):
 r={};w=MainWindow(GeoJSONSource(root/'data/ne_110m_admin_0_countries.geojson'),GeoJSONSource(root/'data/ne_10m_admin_1_states_provinces.geojson',1),historical_registry=HistoricalRegistry.load(root/'data/historical/registry.json'));w.smoke_test=True;w.resize(1600,950);w.show()
 while not w._is_editor_ready():app.processEvents()
 v=w.map_view;f=next(f for f in v.layers['ADM1'].features.values() if f.country_name=='Germany' and f.name=='萨克森')
 cid=w.create_country('基准国家','#4466aa');w._apply_edit(w.editor.assign(f.feature_id,cid));w.editor.mark_saved()
 timed('setup',w.create_freehand_layer,r);w.freehand_dialog.close()
 shape=geometry(f);b=shape.bounds
 def cut_at(fraction):
  y=b[1]+(b[3]-b[1])*fraction
  segment=shape.intersection(LineString(((b[0]-.1,y),(b[2]+.1,y))))
  lines=list(segment.geoms) if hasattr(segment,'geoms') else [segment];s=max(lines,key=lambda s:s.length)
  path=((s.coords[0][0]-1e-5,y),(s.coords[-1][0]+1e-5,y))
  plan=plan_cut(w.editor.project.custom_features,path,w.editor.project.dataset,w.editor.project.cow)
  w._apply_edit(commit_cut(w.editor,plan))
 timed('single_cut',lambda:cut_at(.51),r)
 def multi():
  plan=plan_cut(w.editor.project.custom_features,((b[0]-.1,b[1]+.23*(b[3]-b[1])),(b[2]+.1,b[1]+.23*(b[3]-b[1]))),w.editor.project.dataset,w.editor.project.cow)
  w._apply_edit(commit_cut(w.editor,plan))
 timed('multi_cut',multi,r)
 timed('ten_cuts',lambda:[cut_at(.31+i*.012) for i in range(10)],r)
 timed('undo',lambda:w._apply_edit(w.editor.undo()),r);timed('redo',lambda:w._apply_edit(w.editor.redo()),r)
 v.fitInView(QRectF(0,-60,30,25),Qt.AspectRatioMode.KeepAspectRatio)
 timed('zoom_refresh',lambda:(v.scale(1.12,1.12),v.lod.scale_changed(),app.processEvents()),r)
 timed('pan_refresh',lambda:(v.centerOn(QPointF(15,-48)),app.processEvents()),r)
 timed('draw',lambda:v.render_map_image(1000),r)
 timed('batch_assign',lambda:w._apply_edit(w.editor.assign_many(list(w.editor.feature_ids)[:20],cid)),r)
 path=args.output/f'project-{iteration}.json';timed('save',lambda:w.save_project(path),r)
 timed('reopen',lambda:w.open_project(path),r);r['file_bytes']=path.stat().st_size
 if args.land_cache_dir:
  r['persistent_hits']=land_cache.STATS['hits'];r['persistent_writes']=land_cache.STATS['writes']
 for workspace in w.geographies.values():workspace.editor.mark_saved()
 w.close();app.processEvents();records.append(r)
 (args.output/'results.json').write_text(json.dumps({'rounds':records,'medians':{k:statistics.median(x[k] for x in records) for k in r}},indent=2),encoding='utf-8')
prof.disable();prof.dump_stats(str(args.output/'profile.pstats'))
with (args.output/'profile.txt').open('w',encoding='utf-8') as f:pstats.Stats(prof,stream=f).strip_dirs().sort_stats('cumtime').print_stats(55)
