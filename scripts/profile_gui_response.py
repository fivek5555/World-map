"""Native GUI phase profile using read-only personal project copies."""
import os,sys,json,time,cProfile,pstats,argparse,hashlib
import ctypes
from ctypes import wintypes
import numpy as np
from pathlib import Path
sys.path.insert(0,os.environ.get('WORLDFORGE_CODE_ROOT',str(Path(__file__).resolve().parents[1])) );os.environ['QT_QPA_PLATFORM']='windows'
from PySide6.QtWidgets import QApplication,QGraphicsItem
from PySide6.QtCore import Qt,QRectF,QPointF,QPoint,QEventLoop
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from worldforge.app import MainWindow
from worldforge.map_view import MapView
from worldforge.loader import GeoJSONSource,ADM1_PATH
p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--project',type=Path,required=True);p.add_argument('--cache-test',action='store_true');p.add_argument('--open-only',action='store_true');p.add_argument('--no-profile',action='store_true');args=p.parse_args();args.output.mkdir(parents=True,exist_ok=False)
source=args.project.resolve();raw=source.read_bytes();sha=hashlib.sha256(raw).hexdigest();test=args.output/'project-copy.json';test.write_bytes(raw)
class Memory(ctypes.Structure):
 _fields_=[('cb',wintypes.DWORD),('faults',wintypes.DWORD)]+[(name,ctypes.c_size_t) for name in ('peak_working','working','peak_paged','paged','peak_nonpaged','nonpaged','pagefile','peak_pagefile','private')]
def memory():
 kernel=ctypes.windll.kernel32;kernel.GetCurrentProcess.restype=wintypes.HANDLE
 psapi=ctypes.windll.psapi;psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(Memory),wintypes.DWORD]
 counters=Memory();counters.cb=ctypes.sizeof(counters)
 if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(),ctypes.byref(counters),counters.cb):return {}
 return {'private_mib':counters.private/1048576,'working_mib':counters.working/1048576}
app=QApplication([]);app.setQuitOnLastWindowClosed(False);paints=[];original_paint=MapView.paintEvent

def paint(self,event):
 t=time.perf_counter();original_paint(self,event);paints.append(time.perf_counter()-t)
MapView.paintEvent=paint
from worldforge.historical_registry import HistoricalRegistry
from worldforge import land_cache
land_cache.ROOT=Path.cwd()/'work/cache/exact-land-v1'
w=MainWindow(GeoJSONSource(Path.cwd()/'data/ne_110m_admin_0_countries.geojson'),GeoJSONSource(Path.cwd()/'data/ne_10m_admin_1_states_provinces.geojson',1),historical_registry=HistoricalRegistry.load(Path.cwd()/'data/historical/registry.json'));w.smoke_test=True;w.resize(1600,900);w.show()
while not w._is_editor_ready():app.processEvents();QTest.qWait(2)
opening=cProfile.Profile();t=time.perf_counter();assert (w.open_project(test) if args.no_profile else opening.runcall(w.open_project,test));opened=time.perf_counter()-t
if not args.no_profile:
 opening.dump_stats(str(args.output/'opening.pstats'))
 with (args.output/'opening.txt').open('w',encoding='utf-8') as f:pstats.Stats(opening,stream=f).strip_dirs().sort_stats('cumtime').print_stats(45)
if args.open_only:
 (args.output/'open-result.json').write_text(json.dumps({'open_s':opened,'memory':memory()},indent=2))
 for ws in w.geographies.values():ws.editor.mark_saved()
 w.close();sys.exit(0)
v=w.map_view;results=[];profile=cProfile.Profile()
for mode in ('administrative','political'):
 w.display_selector.setCurrentIndex(w.display_selector.findData(mode))
 for name,rect in [('world',v.sceneRect()),('europe',QRectF(-20,-72,65,65)),('near',QRectF(9,-55,10,10))]:
  v.fitInView(rect,Qt.AspectRatioMode.KeepAspectRatio);app.processEvents()
  while v.lod.aggregation.worker is not None:
   worker=v.lod.aggregation.worker;loop=QEventLoop();worker.finished.connect(loop.quit)
   if worker.isRunning():loop.exec()
   app.processEvents()
  if args.cache_test:
   for key,item in v.lod.items.items():
    if key=='coast' or key.startswith('country:'):item.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)
  QTest.qWait(120);before_memory=memory();paints.clear();events=[];refresh=[];layouts=v.political.layout_computations
  profile.enable()
  for i in range(6):
   pos=QPointF(v.viewport().rect().center());event=QWheelEvent(pos,QPointF(v.viewport().mapToGlobal(pos.toPoint())),QPoint(),QPoint(0,120 if i%2==0 else -120),Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.NoScrollPhase,False)
   t=time.perf_counter();app.sendEvent(v.viewport(),event);events.append(time.perf_counter()-t)
   t=time.perf_counter();app.processEvents();QTest.qWait(5);refresh.append(time.perf_counter()-t)
  center=v.viewport().rect().center();QTest.mousePress(v.viewport(),Qt.MouseButton.MiddleButton,pos=center)
  for i in range(6):
   t=time.perf_counter();QTest.mouseMove(v.viewport(),center+QPoint((i+1)*5,2));app.processEvents();QTest.qWait(5);refresh.append(time.perf_counter()-t)
  QTest.mouseRelease(v.viewport(),Qt.MouseButton.MiddleButton,pos=center+QPoint(30,2));QTest.qWait(100)
  profile.disable();results.append({'mode':mode,'view':name,'lod':v.lod.level,'wheel_event_s':events,'event_refresh_s':refresh,'native_paint_s':list(paints),'label_layouts':v.political.layout_computations-layouts,'memory_before':before_memory,'memory_after':memory()})
if args.cache_test:
 checks=[]
 for name,rect in [('world',v.sceneRect()),('europe',QRectF(-20,-72,65,65)),('near',QRectF(9,-55,10,10))]:
  for key,item in v.lod.items.items():
   if key=='coast' or key.startswith('country:'):item.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)
  v.fitInView(rect,Qt.AspectRatioMode.KeepAspectRatio);app.processEvents();QTest.qWait(160)
  for index in range(2):
   origin=v.viewport().mapTo(w,QPoint(0,0))
   image=w.screen().grabWindow(w.winId(),origin.x(),origin.y(),v.viewport().width(),v.viewport().height()).toImage();image=image.convertToFormat(image.Format.Format_RGBA8888)
   image.save(str(args.output/f'{name}-cache-{index}.png'))
   pixels=np.frombuffer(image.bits(),np.uint8).reshape(image.height(),image.bytesPerLine())[:,:image.width()*4].copy()
   if index==0:
    cached=pixels
    for key,item in v.lod.items.items():
     if key=='coast' or key.startswith('country:'):item.setCacheMode(QGraphicsItem.CacheMode.NoCache)
    v.viewport().repaint();app.processEvents();QTest.qWait(160)
  checks.append({'view':name,'different_pixels':int(np.any(cached.reshape(-1,4)!=pixels.reshape(-1,4),axis=1).sum()),'max_channel_difference':int(np.abs(cached.astype('int16')-pixels.astype('int16')).max())})
 (args.output/'pixel-checks.json').write_text(json.dumps(checks,indent=2))
profile.dump_stats(str(args.output/'gui.pstats'))
with (args.output/'gui-profile.txt').open('w',encoding='utf-8') as f:pstats.Stats(profile,stream=f).strip_dirs().sort_stats('cumtime').print_stats(50)
(args.output/'result.json').write_text(json.dumps({'open_s':opened,'cases':results},indent=2),encoding='utf-8')
t=time.perf_counter();assert w.save_project();save_s=time.perf_counter()-t
assert source.read_bytes()==raw
for ws in w.geographies.values():ws.editor.mark_saved()
t=time.perf_counter();w.close();close_s=time.perf_counter()-t
(args.output/'persistence.json').write_text(json.dumps({'save_s':save_s,'close_s':close_s,'source_unchanged':source.read_bytes()==raw},indent=2))
