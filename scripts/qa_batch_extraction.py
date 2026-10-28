"""Read-only real-raster batch QA. Outputs only into a new isolated directory."""
import argparse
from dataclasses import replace
import ctypes,hashlib,json,os
from pathlib import Path
import sys
from time import perf_counter
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--project',type=Path,required=True)
parser.add_argument('--reference-project',type=Path,required=True)
parser.add_argument('--output-dir',type=Path,required=True)
parser.add_argument('--accept-numbers',type=int,nargs='*',default=[])
parser.add_argument('--min-area',type=int,default=300)
parser.add_argument('--holes',type=int,default=64)
parser.add_argument('--edges',type=int,default=60)
parser.add_argument('--tolerance',type=int,default=20)
parser.add_argument('--backend',choices=('windows','offscreen'),default='windows')
args=parser.parse_args()
args.output_dir.mkdir(parents=True,exist_ok=False)
os.environ['QT_QPA_PLATFORM']=args.backend
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import Qt,QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from worldforge.app import MainWindow
from worldforge.loader import GeoJSONSource,ADM1_PATH
from worldforge.project import Editor
from worldforge.storage import load_project
app=QApplication([])
w=MainWindow(GeoJSONSource(),GeoJSONSource(ADM1_PATH,1));w.smoke_test=True;w.resize(1900,1000);w.show()
def wait(predicate,limit=120):
 start=perf_counter()
 while not predicate() and perf_counter()-start<limit: app.processEvents();QTest.qWait(5)
 assert predicate(),'QA timeout'
wait(w._is_editor_ready)
source_hashes={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in (args.project,args.reference_project)}
project,_=load_project(args.project,w.editor.project.dataset,w.editor.feature_ids)
refs,_=load_project(args.reference_project,project.dataset,w.editor.feature_ids)
reference=refs.reference_layers[0]
source_hashes[reference.image_path]=hashlib.sha256(Path(reference.image_path).read_bytes()).hexdigest()
project.reference_layers=[replace(reference,opacity=.55,visible=True)]
w._replace_editor(Editor(project,w.editor.feature_ids));w.reference_list.setCurrentRow(0)
modern=w.editor;owners=dict(project.ownership)
view=w.map_view
view.fitInView(view.references.items[reference.layer_id].sceneBoundingRect().adjusted(-1,-1,1,1),Qt.AspectRatioMode.KeepAspectRatio)
dialog=w.open_batch_dialog();assert dialog
dialog.min_area.setValue(args.min_area);dialog.holes.setValue(args.holes);dialog.edges.setValue(args.edges);dialog.tolerance.setValue(args.tolerance)
# Exercise cancellation on the actual raster, before reviewing a fresh run.
cancel_started=perf_counter();dialog.start()
QTimer.singleShot(10,dialog.cancel_task)
wait(lambda:dialog.worker is None and not w._batch_workers)
assert dialog.result is None
assert w.editor is modern and modern.project.ownership==owners
cancel_status=dialog.status.text();cancel_seconds=perf_counter()-cancel_started
def memory():
 class Counters(ctypes.Structure):
  _fields_=[('cb',ctypes.c_ulong),('faults',ctypes.c_ulong)]+[(key,ctypes.c_size_t) for key in ('peak_ws','ws','peak_paged','paged','peak_nonpaged','nonpaged','pagefile','peak_pagefile','private')]
 c=Counters();c.cb=ctypes.sizeof(c)
 fn=ctypes.windll.psapi.GetProcessMemoryInfo;fn.argtypes=[ctypes.c_void_p,ctypes.POINTER(Counters),ctypes.c_ulong]
 if not fn(ctypes.c_void_p(-1),ctypes.byref(c),c.cb): raise ctypes.WinError()
 return {'working_set_mb':round(c.ws/1048576,2),'private_mb':round(c.private/1048576,2),'process_peak_working_set_mb':round(c.peak_ws/1048576,2)}
memory_before=memory()
ticks=[];timer=QTimer();timer.timeout.connect(lambda:ticks.append(1));timer.start(10)
started=perf_counter();dialog.start();wait(lambda:dialog.worker is None and not w._batch_workers)
timer.stop();wall=perf_counter()-started
assert dialog.result is not None,dialog.status.text()
result=dialog.result
assert w.editor is modern and modern.project.ownership==owners
app.processEvents()
assert w.grab().save(str(args.output_dir/'batch-preview-map.png'))
assert dialog.grab().save(str(args.output_dir/'batch-review-table.png'))
entries=[]
for candidate in result.candidates:
 entries.append({'number':candidate.number,'blocked':candidate.blocked,'pixels':candidate.extraction.pixel_count,
                 'pixel_bounds':candidate.extraction.pixel_geometry.bounds,'geo_bounds':candidate.extraction.geography.bounds,
                 'warnings':candidate.warnings})
chosen=set(args.accept_numbers)
for row,candidate in enumerate(result.candidates):
 if candidate.number in chosen:
  assert not candidate.blocked
  dialog.table.item(row,0).setCheckState(Qt.CheckState.Checked)
  dialog.table.item(row,2).setText(f'批量候选{candidate.number}（待历史核验）')
assert chosen.issubset({c.number for c in result.candidates})
report={'backend':args.backend,'algorithm_seconds':result.elapsed,'wall_with_preview_seconds':wall,
        'memory_before_run':memory_before,'memory_with_preview':memory(),'cancel_seconds':cancel_seconds,
        'gui_timer_ticks':len(ticks),'cancelled_status':cancel_status,'roi':result.roi,
        'parameters':{'min_area':args.min_area,'holes':args.holes,'edges':args.edges,'tolerance':args.tolerance},
        'candidate_count':len(result.candidates),'accepted_count':len(chosen),'not_selected_count':len(result.candidates)-len(chosen),
        'blocked_count':sum(c.blocked for c in result.candidates),'issues':result.issues,'incomplete':result.incomplete,
        'candidates':entries,'historical_accuracy':'Not evaluated; original user map is not authenticated historical GIS'}
if chosen:
 dialog.commit();assert w.batch_dialog is None
 ids=set(w.editor.feature_ids);assert len(ids)==len(chosen)
 features=w.editor.project.custom_features
 w._apply_edit(w.editor.undo());assert not w.editor.feature_ids
 w._apply_edit(w.editor.redo());assert w.editor.project.custom_features==features
 view.set_selection(ids)
 cid=w.editor.project.current_country_id or w.create_country('批量提取验收国家','#397f9c')
 w.editor.set_current(cid);assert w.assign_selected()
 expected={fid:cid for fid in ids};assert w.editor.project.ownership==expected
 saved=args.output_dir/'batch-demo-project.json';assert w.save_project(saved)
 modern.mark_saved();w.activate_geography('modern');assert w.editor.project.ownership==owners
 assert w.open_project(saved)
 assert w.editor.project.custom_features==features and w.editor.project.ownership==expected
 for level in range(3):
  w.lod_selector.setCurrentIndex(level+1)
  for feature in features:
   from worldforge.custom_geography import geometry
   from PySide6.QtCore import QPointF
   p=geometry(feature).representative_point()
   assert view.feature_at(QPointF(p.x,-p.y)).feature_id==feature.feature_id
 view.export_png(args.output_dir/'batch-map.png',1400)
 assert w.grab().save(str(args.output_dir/'batch-reopened.png'))
 report['atomic_create_undo_redo_assign_save_reopen_lod']=True
else: dialog.close()
for path,digest in source_hashes.items(): assert hashlib.sha256(Path(path).read_bytes()).hexdigest()==digest
report['personal_inputs_unchanged']=True
(args.output_dir/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in report.items() if k!='candidates' and k!='issues'},ensure_ascii=False),flush=True)
for ws in w.geographies.values(): ws.editor.mark_saved()
w.close()
