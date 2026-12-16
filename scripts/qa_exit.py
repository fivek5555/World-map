"""Native Windows exit profiling using independent temporary projects only."""
import sys,os,json,time,argparse
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]));os.environ['QT_QPA_PLATFORM']='windows'
from PySide6.QtWidgets import QApplication,QMessageBox,QFileDialog
from PySide6.QtCore import QEventLoop,QTimer,QEvent
from PySide6.QtTest import QTest
from worldforge.app import MainWindow
from worldforge.loader import GeoJSONSource,ADM1_PATH
p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);args=p.parse_args();args.output.mkdir(parents=True,exist_ok=False)
app=QApplication([]);app.setQuitOnLastWindowClosed(False);records=[]
for case in ('none','modern','cow','both','saved','busy'):
 out=args.output/case;out.mkdir();w=MainWindow(GeoJSONSource(),GeoJSONSource(ADM1_PATH,1));w.smoke_test=True;w.show()
 while not w._is_editor_ready():app.processEvents();QTest.qWait(2)
 if case in ('modern','both','saved'):w.create_country('退出测试国','#335577')
 if case in ('cow','both','saved'):
  w.start_workspace_loading();loop=QEventLoop();w.workspace_worker.finished.connect(loop.quit);loop.exec();w._close_freehand()
  cid=w.create_country('手绘测试国','#553377');w._apply_edit(w.editor.assign(next(iter(w.editor.feature_ids)),cid))
 if case=='busy':
  w.lod_selector.setCurrentIndex(2);app.processEvents();QTest.qWait(10)
 if case=='saved':
  from worldforge.container_ui import save_container
  assert save_container(w,out/'manual.json')
 prompts=[];activations=[];saves=[];original=w.activate_geography;save=w.save_project
 def activate(key):
  t=time.perf_counter();result=original(key);activations.append({'key':key,'seconds':time.perf_counter()-t});return result
 def write(*a,**k):
  t=time.perf_counter();result=save(*a,**k);saves.append(time.perf_counter()-t);return result
 w.activate_geography=activate;w.save_project=write
 QMessageBox.question=lambda *a:(prompts.append(a[1:3]) or QMessageBox.StandardButton.Save)
 QMessageBox.critical=lambda *a:(_ for _ in ()).throw(RuntimeError(str(a[2])))
 QFileDialog.getSaveFileName=lambda *a,**k:(str((out/('source.json' if '独立工作区' in a[1] else 'active.json')).resolve()),'')
 import worldforge.storage as storage
 import worldforge.editing as editing
 import worldforge.exit_flow as exit_flow
 storage_times=[];encode_times=[];actual_store=storage.save_project;actual_encode=storage.encode_project
 def store(*a,**k):
  t=time.perf_counter();value=actual_store(*a,**k);storage_times.append(time.perf_counter()-t);return value
 def encode(*a,**k):
  t=time.perf_counter();value=actual_encode(*a,**k);encode_times.append(time.perf_counter()-t);return value
 import worldforge.workspace_container as bundle
 actual_bundle=bundle.save
 def bundle_store(*a,**k):
  t=time.perf_counter();value=actual_bundle(*a,**k);storage_times.append(time.perf_counter()-t);return value
 bundle.save=bundle_store;bundle.encode_project=encode
 editing.write_project=store;exit_flow.save_project=store;storage.encode_project=encode
 dirty=[key for key,ws in w.geographies.items() if ws.editor.dirty]
 t=time.perf_counter();w.close();request_time=time.perf_counter()-t
 if w.isVisible() and getattr(w,'_closing',False):
  loop=QEventLoop();timer=QTimer();timer.timeout.connect(lambda:loop.quit() if not w.isVisible() else None);timer.start(10);loop.exec();timer.stop()
 close=time.perf_counter()-t;app.processEvents()
 records.append({'case':case,'dirty':dirty,'prompts':len(prompts),'activation_calls':activations,'save_s':saves,'close_event_s':close,'request_return_s':request_time,'storage_s':storage_times,'encode_s':encode_times,'closed':not w.isVisible()})
 bundle.save=actual_bundle;bundle.encode_project=actual_encode
 storage.encode_project=actual_encode;editing.write_project=actual_store;exit_flow.save_project=actual_store
 t=time.perf_counter();w.deleteLater();app.sendPostedEvents(None,QEvent.Type.DeferredDelete);records[-1]['Qt_disposal_s']=time.perf_counter()-t
 (args.output/'results.json').write_text(json.dumps(records,indent=2),encoding='utf-8');print(records[-1],flush=True)
