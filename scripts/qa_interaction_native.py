"""Native Windows functional/visual audit on a private project COPY, not FPS."""
import argparse
import atexit
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));os.environ['QT_QPA_PLATFORM']='windows'
from PySide6.QtCore import Qt,QRectF,QPoint,QPointF,QEventLoop
from PySide6.QtGui import QImage,QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QMessageBox
from worldforge.app import MainWindow
from worldforge.loader import GeoJSONSource
from worldforge.custom_geography import geometry
from worldforge.georeferencing import ControlPoint,fit_affine
from worldforge.container_ui import save_container

p=argparse.ArgumentParser();p.add_argument('--project',type=Path,required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
args.output.mkdir(parents=True,exist_ok=False);raw=args.project.read_bytes()
copy=args.output/'input-copy.json';copy.write_bytes(raw)
app=QApplication([]);app.setQuitOnLastWindowClosed(False)
def failure(*args):raise AssertionError(str(args[1:]))
QMessageBox.warning=failure;QMessageBox.critical=failure
w=MainWindow(GeoJSONSource(ROOT/'data/ne_110m_admin_0_countries.geojson'),GeoJSONSource(ROOT/'data/ne_10m_admin_1_states_provinces.geojson',1))
w.smoke_test=True;w.resize(1600,900);w.show();w.raise_();w.activateWindow()
def cleanup():
 import shiboken6
 if not shiboken6.isValid(w):return
 for ws in w.geographies.values():ws.editor.mark_saved()
 if w.freehand_dialog:w.freehand_dialog.close()
 w.close();deadline=time.perf_counter()+30
 while w.isVisible() and time.perf_counter()<deadline:app.processEvents();QTest.qWait(5)
atexit.register(cleanup)
while not w._is_editor_ready():app.processEvents();QTest.qWait(2)
assert w.open_project(copy);v=w.map_view
def settle():
 app.processEvents()
 for overlay in (v.lod.aggregation,v.lod.coast_render):
  while overlay.worker is not None:
   worker=overlay.worker;loop=QEventLoop();worker.finished.connect(loop.quit)
   if worker.isRunning():loop.exec()
   app.processEvents()
 QTest.qWait(160)
def capture():
 origin=v.viewport().mapTo(w,QPoint())
 return w.screen().grabWindow(w.winId(),origin.x(),origin.y(),v.viewport().width(),v.viewport().height()).toImage()
def pixels(image):
 image=image.convertToFormat(image.Format.Format_RGBA8888)
 return np.frombuffer(image.bits(),np.uint8).reshape(image.height(),image.bytesPerLine())[:,:image.width()*4].reshape(image.height(),image.width(),4).copy()
model=w.editor.project;initial_features=model.custom_features;initial_owners=dict(model.ownership)
records=[]
for name,rect in [('world',v.sceneRect()),('europe',QRectF(-20,-72,65,65)),('austria',QRectF(9,-51,10,10)),('balkans',QRectF(13,-49,18,18))]:
 v.fitInView(rect,Qt.AspectRatioMode.KeepAspectRatio)
 if name=='world':v.scale(1.5,1.5)
 settle();center=v.viewport().rect().center();QTest.mousePress(v.viewport(),Qt.MouseButton.MiddleButton,pos=center)
 for i in range(12):
  QTest.mouseMove(v.viewport(),center+QPoint((i+1)*6,(i+1)*3),delay=0);app.processEvents()
  if i in (0,5,11):
   image=capture();a=pixels(image)[2:-2,2:-2,:3];white=np.all(a==255,axis=2)
   stripe=bool(np.any(white.mean(axis=1)>.75) or np.any(white.mean(axis=0)>.75))
   assert not stripe,(name,i)
   if i==5:image.save(str(args.output/f'drag-{name}.png'))
   records.append({'view':name,'move':i,'lod':v.lod.level,'white_stripe':stripe,'snapshot_active':v.pan_cache.active})
 QTest.mouseRelease(v.viewport(),Qt.MouseButton.MiddleButton,pos=center+QPoint(72,36));settle()
 before=pixels(capture());v.viewport().repaint();app.processEvents();QTest.qWait(50);after=pixels(capture())
 assert np.array_equal(before[2:-2,2:-2],after[2:-2,2:-2]),name
 assert not v.pan_cache.active and not v._render_interacting
assert model.custom_features is initial_features and model.ownership==initial_owners
aggregation=dict(v.lod.aggregation.metrics)
# Passive reference, with a genuine fitted affine transform plus manual adjustment.
image_path=args.output/'reference-fixture.png';image=QImage(100,60,QImage.Format.Format_RGB32);image.fill(QColor('#749ab9'));assert image.save(str(image_path))
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tests'))
from legacy_maps import install_reference
layer=install_reference(w, image_path)
points=tuple(ControlPoint(x,y,9+x*.05,54-y*.05) for x,y in ((0,0),(100,0),(0,60),(100,60)))
layer=replace(layer,control_points=points,transform=fit_affine(points).coefficients,opacity=.25,adjustment=(.2,.1,2,1.05));w.replace_reference(layer)
reference_matrix=v.references.items[layer.layer_id].transform()
# Actual freehand gesture and preview/confirm, not merely a direct geometry API.
feature=next(f for f in model.custom_features if f.country_code=='DEU' and geometry(f).area>.1)
b=geometry(feature).bounds;y=(b[1]+b[3])/2
v.fitInView(QRectF(b[0]-.1,-b[3]-.1,b[2]-b[0]+.2,b[3]-b[1]+.2),Qt.AspectRatioMode.KeepAspectRatio);settle()
d=w.open_freehand();assert d
app.processEvents();w.activateWindow();w.raise_();QTest.qWait(150)
QTest.mousePress(v.viewport(),Qt.MouseButton.LeftButton,pos=v.mapFromScene(QPointF(b[0]-.05,-y)))
for step in range(1,31):
 x=b[0]-.05+(b[2]-b[0]+.1)*step/30
 QTest.mouseMove(v.viewport(),v.mapFromScene(QPointF(x,-y)),delay=1);app.processEvents()
QTest.mouseRelease(v.viewport(),Qt.MouseButton.LeftButton,pos=v.mapFromScene(QPointF(b[2]+.05,-y)));app.processEvents()
assert d.plan,d.info.text();w.grab().save(str(args.output/'cut-preview.png'));d.commit()
after_cut=w.editor.project.custom_features;assert len(after_cut)>len(initial_features)
fid0=next(f.feature_id for f in after_cut if f.feature_id not in {f.feature_id for f in initial_features})
fid1=next(f.feature_id for f in after_cut if f.feature_id!=fid0)
cid=w.create_country('渲染回归验收国','#ab633b');v.set_selection({fid0,fid1});assert w.assign_selected()
assert all(w.editor.project.ownership[fid]==cid for fid in (fid0,fid1))
w._apply_edit(w.editor.undo());w._apply_edit(w.editor.redo());owners=dict(w.editor.project.ownership)
dialog=w.open_freehand();dialog.close();assert w.editor.project.custom_features==after_cut
assert v.references.items[layer.layer_id].transform()==reference_matrix
file=args.output/'verified-container.json';assert save_container(w,file);assert w.open_project(file)
assert w.editor.project.custom_features==after_cut and w.editor.project.ownership==owners
assert w.editor.project.reference_layers[0]==layer
for index in (1,2,3,0):w.lod_selector.setCurrentIndex(index);app.processEvents()
v.fitInView(QRectF(-20,-72,65,65),Qt.AspectRatioMode.KeepAspectRatio);settle()
v.export_png(args.output/'map-only.png',1200);w.grab().save(str(args.output/'final-window.png'))
assert args.project.read_bytes()==raw
report={'native_windows':True,'effective_before':len(initial_features),'effective_after':len(after_cut),'drag_checks':records,'restored_pixel_differences':0,'freehand_preview_confirm':True,'multi_assignment_undo_redo':True,'container_roundtrip':True,'reference_transform_preserved':True,'png_export':True,'original_project_sha256':hashlib.sha256(raw).hexdigest(),'source_project_unchanged':True,'lod1_aggregation':aggregation,'cache':v.pan_cache.stats,'coast':v.lod.coast_render.metrics}
(args.output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report,ensure_ascii=False),flush=True)
for ws in w.geographies.values():ws.editor.mark_saved()
w.close();deadline=time.perf_counter()+30
while w.isVisible() and time.perf_counter()<deadline:app.processEvents();QTest.qWait(5)
assert not w.isVisible()
