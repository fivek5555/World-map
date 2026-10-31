"""Separate per-phase profiles, including fresh-process project reopening."""
import argparse,sys,os,cProfile,pstats,time,json
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--code-root',type=Path);p.add_argument('--project',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--land-cache-dir',type=Path);args=p.parse_args()
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(args.code_root or root));os.environ['QT_QPA_PLATFORM']='windows'
from PySide6.QtWidgets import QApplication,QMessageBox
from worldforge.app import MainWindow
from worldforge.loader import GeoJSONSource
from worldforge.historical_registry import HistoricalRegistry
from worldforge.custom_geography import geometry
from worldforge.freehand import plan_cut,commit_cut
app=QApplication([]);args.output.mkdir(parents=True,exist_ok=False)
if args.land_cache_dir:
 from worldforge import land_cache
 land_cache.ROOT=args.land_cache_dir
def failure(*a):raise RuntimeError(str(a[2]))
QMessageBox.warning=failure;QMessageBox.critical=failure
w=MainWindow(GeoJSONSource(root/'data/ne_110m_admin_0_countries.geojson'),GeoJSONSource(root/'data/ne_10m_admin_1_states_provinces.geojson',1),historical_registry=HistoricalRegistry.load(root/'data/historical/registry.json'));w.smoke_test=True;w.show()
while not w._is_editor_ready():app.processEvents()
result={}
def measure(name,fn):
 prof=cProfile.Profile();start=time.perf_counter();value=prof.runcall(fn);result[name]=time.perf_counter()-start
 prof.dump_stats(str(args.output/f'{name}.pstats'))
 with (args.output/f'{name}.txt').open('w',encoding='utf-8') as f:pstats.Stats(prof,stream=f).strip_dirs().sort_stats('cumtime').print_stats(50)
 print(name,result[name],flush=True);return value
assert measure('cold_open',lambda:w.open_project(args.project))
source=w.geographies['modern'].features
f=next(f for f in source if f.country_name=='Germany' and f.name=='萨克森');b=geometry(f).bounds;y=b[1]+.71*(b[3]-b[1])
plan=measure('cut_plan',lambda:plan_cut(w.editor.project.custom_features,((b[0]-.1,y),(b[2]+.1,y)),w.editor.project.dataset,w.editor.project.cow))
measure('cut_commit',lambda:w._apply_edit(commit_cut(w.editor,plan)))
assert measure('save',lambda:w.save_project(args.output/'new-project.json'))
assert measure('warm_open',lambda:w.open_project(args.output/'new-project.json'))
(args.output/'results.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
for workspace in w.geographies.values():workspace.editor.mark_saved()
w.close()
