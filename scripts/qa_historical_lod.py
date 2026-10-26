"""Native QA: real modern ADM1 under four SYNTHETIC historical units and raster."""
import argparse
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
import unittest

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output-dir',type=Path,required=True)
parser.add_argument('--backend',choices=('windows','offscreen'),default='windows')
args=parser.parse_args()
args.output_dir.mkdir(parents=True,exist_ok=False)
os.environ['QT_QPA_PLATFORM']=args.backend
root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/'tests')]
from PySide6.QtCore import QPointF,QRectF,Qt
from PySide6.QtTest import QTest
from worldforge.loader import GeoJSONSource,ADM1_PATH
from worldforge.project import Editor,Project,DatasetRef
from worldforge.georeferencing import fit_affine
from worldforge.extraction_ui import effective_coefficients
from test_historical_selection import HistoricalSelectionTests
from test_historical_lod import HistoricalLODTests

HistoricalSelectionTests.setUpClass()
case=HistoricalSelectionTests()
case.setUp()
report={'backend':args.backend,'fixture':'Four SYNTHETIC historical units; not authentic 1914 borders','views':[]}
try:
    w,view=case.window,case.view
    w.resize(1900,1000)
    w.setWindowTitle('WorldForge v0.9.0 · LOD 合成历史地块验证 / 真实现代只读底图')
    modern=w.geographies['modern']
    modern.features=GeoJSONSource(ADM1_PATH,1).load()
    project=Project(DatasetRef(),countries=dict(w.editor.project.countries),current_country_id=case.cid)
    project.ownership={f.feature_id:case.cid for f in modern.features if f.country_code=='DEU'}
    modern.editor=Editor(project,[f.feature_id for f in modern.features])
    # Move QA-only synthetic polygons/raster to Europe; never save user inputs.
    points=tuple(replace(p,longitude=p.longitude+5,latitude=p.latitude+45) for p in case.reference.control_points)
    reference=replace(case.reference,control_points=points,transform=fit_affine(points).coefficients,opacity=.55)
    w.replace_reference(reference)
    features=tuple(replace(f,polygons=tuple(tuple(tuple((x+5,y+45) for x,y in ring) for ring in polygon) for polygon in f.polygons),
                     properties=dict(f.properties,effective_pixel_to_scene=list(effective_coefficients(reference))))
                   for f in w.editor.project.custom_features)
    w._apply_edit(w.editor.set_custom_features(features))
    w._apply_edit(w.editor.update_country(case.cid,name='测试国'))
    w._apply_edit(w.editor.create_region('合成历史地区',case.ids[:2])[1])
    w._apply_edit(w.editor.assign_many(case.ids[:2],case.cid))
    w.country_panel.raise_()
    w.lod_selector.setCurrentIndex(0)
    for name,rect in [('world',None),('europe-africa',QRectF(-30,-70,100,115)),
                      ('europe',QRectF(-15,-70,65,45)),('close',QRectF(3,-59,24,18))]:
        view.fit_world() if rect is None else view.fitInView(rect,Qt.AspectRatioMode.KeepAspectRatio)
        case.app.processEvents()
        assert view.context.level==view.lod.level
        fine=sum(i.isVisible() for n,i in enumerate(view.context.items['modern']) if n%2)
        assert bool(fine)==(view.lod.level==2)
        report['views'].append({'view':name,'scale':view.transform().m11(),'lod':view.lod.level,'modern_fine_items_visible':fine})
        assert w.grab().save(str(args.output_dir/(name+'.png')))
        view.export_png(args.output_dir/(name+'-map.png'),1400)
    for level in range(3):
        w.lod_selector.setCurrentIndex(level+1)
        case.app.processEvents()
        assert w.grab().save(str(args.output_dir/f'manual-lod-{level}.png'))
    w.lod_selector.setCurrentIndex(1)
    view.cancel_selection()
    QTest.mouseClick(view.viewport(),Qt.MouseButton.LeftButton,pos=view.mapFromScene(QPointF(7,-47)))
    QTest.mouseClick(view.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ControlModifier,view.mapFromScene(QPointF(20,-46)))
    assert view.selected_ids=={case.ids[0],case.ids[2]}
    w.clear_selected()
    w.undo_action.trigger()
    assert w.editor.project.ownership=={fid:case.cid for fid in case.ids[:2]}
    w.assign_selected()
    w.undo_action.trigger()
    w.redo_action.trigger()
    assert w.editor.project.ownership[case.ids[2]]==case.cid
    saved=args.output_dir/'synthetic-lod-project.json'
    assert w.save_project(saved)
    w.activate_geography('modern')
    assert len(view.layers['ADM1'].features)==4596
    assert view.context.level==0
    assert w.open_project(saved)
    assert len(w.editor.feature_ids)==4
    assert view.lod.level==0
    report.update({'modern_adm1_count':4596,'history_features':4,'multi_batch_undo_redo_roundtrip':True})
finally:
    case.tearDown()
with (args.output_dir/'native-tests.txt').open('w',encoding='utf-8') as log:
    result=unittest.TextTestRunner(stream=log,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(HistoricalLODTests))
report['tests']=result.testsRun
report['success']=result.wasSuccessful()
(args.output_dir/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(report,ensure_ascii=False),flush=True)
raise SystemExit(not result.wasSuccessful())
