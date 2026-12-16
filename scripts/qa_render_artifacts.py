"""Read-only native viewport diagnostics; all projects are test copies."""
import sys,os,time,json,statistics
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]));os.environ['QT_QPA_PLATFORM']='windows'
from PySide6.QtCore import Qt,QRectF,QPointF,QEventLoop,QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QGraphicsView
from worldforge.app import MainWindow
from worldforge.loader import GeoJSONSource,ADM1_PATH
import numpy as np
app=QApplication([]);app.setQuitOnLastWindowClosed(False)
import argparse
p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);args=p.parse_args()
out=args.output;out.mkdir(parents=True,exist_ok=False)
w=MainWindow(GeoJSONSource(),GeoJSONSource(ADM1_PATH,1));w.smoke_test=True;w.resize(1600,900);w.show()
while not w._is_editor_ready():app.processEvents();QTest.qWait(2)
w.start_workspace_loading();loop=QEventLoop();w.workspace_worker.finished.connect(loop.quit);loop.exec();w._close_freehand()
v=w.map_view;cid=w.create_country('填充对照国','#dd6633');w._apply_edit(w.editor.assign('ne:adm1:KAZ-3197',cid));w.lod_selector.setCurrentIndex(3)
v.fitInView(QRectF(57,-49,12,10),Qt.AspectRatioMode.KeepAspectRatio)
def pixels(image):
 image=image.convertToFormat(image.Format.Format_RGBA8888);return np.frombuffer(image.bits(),np.uint8).reshape(image.height(),image.bytesPerLine())[:,:image.width()*4].reshape(image.height(),image.width(),4).copy()
def screen_capture():
 origin=v.viewport().mapTo(w,QPoint(0,0))
 return w.screen().grabWindow(w.winId(),origin.x(),origin.y(),v.viewport().width(),v.viewport().height()).toImage()
records=[]
for name,mode in [('minimal',QGraphicsView.ViewportUpdateMode.MinimalViewportUpdate),('bounding',QGraphicsView.ViewportUpdateMode.BoundingRectViewportUpdate),('full',QGraphicsView.ViewportUpdateMode.FullViewportUpdate)]:
 v.setViewportUpdateMode(mode);v.fitInView(QRectF(57,-49,12,10),Qt.AspectRatioMode.KeepAspectRatio);app.processEvents();QTest.qWait(120)
 timings=[];diffs=[];white=[];interior_white=[];interior_diff=[]
 for i in range(24):
  t=time.perf_counter()
  if i%4==0:v.scale(1.12,1.12)
  elif i%4==1:v.scale(1/1.12,1/1.12)
  elif i%4==2:v.horizontalScrollBar().setValue(v.horizontalScrollBar().value()+13)
  else:w.resize(1600+(i%8)*7,900+(i%8)*3)
  app.processEvents();QTest.qWait(100);timings.append(time.perf_counter()-t-.1)
  before=pixels(screen_capture())
  v.viewport().repaint();app.processEvents();QTest.qWait(30);after=pixels(screen_capture())
  interior_white.append(int(np.all(before[2:-2,2:-2,:3]==255,axis=2).sum()))
  interior_diff.append(int(np.any(before[2:-2,2:-2]!=after[2:-2,2:-2],axis=2).sum()))
  diffs.append(int(np.any(before!=after,axis=2).sum()));white.append(int(np.all(before[:,:,:3]==255,axis=2).sum()))
  if white[-1]:
   screen_capture().save(str(out/f'{name}-white-{i}.png'))
   yy,xx=np.where(np.all(before[:,:,:3]==255,axis=2));print(name,i,before.shape,'white_bounds',int(xx.min()),int(yy.min()),int(xx.max()),int(yy.max()),flush=True)
 v.viewport().grab().save(str(out/f'{name}.png'))
 records.append({'mode':name,'median_event_refresh_s':statistics.median(timings),'max_reference_pixel_diff':max(diffs),'max_white_pixels':max(white),'max_interior_white_pixels':max(interior_white),'max_interior_reference_pixel_diff':max(interior_diff),'samples':24})
assert all(r['max_interior_white_pixels']==0 and r['max_interior_reference_pixel_diff']==0 for r in records),records
for selected in (False,True):
 v.set_selection({'ne:adm1:KAZ-3197'} if selected else set());v.fitInView(QRectF(61,-47,5,3),Qt.AspectRatioMode.KeepAspectRatio);app.processEvents()
 v.viewport().grab().save(str(out/f'circle-selected-{selected}.png'));v.export_png(out/f'circle-{selected}-map.png',1000)
p=QPointF(63.383888,-45.9783315);hit=v.feature_at(p)
(out/'results.json').write_text(json.dumps({'update_modes':records,'hole_center_hit':hit.feature_id if hit else None},indent=2),encoding='utf-8');print(records,flush=True)
for ws in w.geographies.values():ws.editor.mark_saved()
w.close()
