import unittest,tempfile
import json
from pathlib import Path
from time import perf_counter
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QPointF,QEvent,Qt,QRectF
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from worldforge.app import MainWindow
from test_freehand import fixtures

class Source:
    def __init__(self,f):self.f=f
    def load(self):return self.f

class FreehandUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        from worldforge.loader import GeoJSONSource
        self.temp=tempfile.TemporaryDirectory();path=Path(self.temp.name)/'base.geojson'
        path.write_text(json.dumps({'type':'FeatureCollection','features':[{'type':'Feature','id':f.feature_id,'properties':{'name':f.name},'geometry':{'type':'Polygon','coordinates':f.polygons[0]}} for f in fixtures()]}),encoding='utf-8')
        self.w=MainWindow(Source(()),GeoJSONSource(path,1));self.w.resize(1900,1000);self.w.show()
        t=perf_counter()
        while not self.w._is_editor_ready() and perf_counter()-t<5:self.app.processEvents()
        self.v=self.w.map_view;self.original=self.w.editor
        self.cid=self.w.create_country('自由国','#3344aa');self.w._apply_edit(self.original.assign_many(['ne:adm1:0','ne:adm1:1'],self.cid))
        self.rid,event=self.original.create_region('源地区',('ne:adm1:0','ne:adm1:2'));self.w._apply_edit(event)
        self.v.set_selection({'ne:adm1:0','ne:adm1:1'});self.w.create_freehand_layer();self.d=self.w.freehand_dialog;self.assertIsNotNone(self.d)
        self.app.processEvents();self.v.fitInView(QRectF(-2,-6,12,9),Qt.AspectRatioMode.KeepAspectRatio);self.v.centerOn(QPointF(4,-2))
        self.before=self.w.editor.project.custom_features
    def tearDown(self):
        if self.w.freehand_dialog:self.w.freehand_dialog.close()
        for ws in self.w.geographies.values():ws.editor.mark_saved()
        self.w.close();self.app.processEvents()
        self.temp.cleanup()
    def draw(self):
        QTest.mousePress(self.v.viewport(),Qt.MouseButton.LeftButton,pos=self.v.mapFromScene(QPointF(-1,-2)))
        for x in range(10):
            local=QPointF(self.v.mapFromScene(QPointF(x,-2)))
            e=QMouseEvent(QEvent.Type.MouseMove,local,QPointF(self.v.viewport().mapToGlobal(local.toPoint())),Qt.MouseButton.NoButton,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier);self.app.sendEvent(self.v.viewport(),e)
        QTest.mouseRelease(self.v.viewport(),Qt.MouseButton.LeftButton,pos=self.v.mapFromScene(QPointF(9,-2)));self.app.processEvents()
    def test_draw_preview_confirm_undo_redo_save_lod_png(self):
        index=self.v.layers['ADM1'].hit_index;self.draw();self.assertIsNotNone(self.d.plan,self.d.info.text())
        self.assertIs(self.w.editor.project.custom_features,self.before);self.assertIs(self.v.layers['ADM1'].hit_index,index)
        self.d.commit();after=self.w.editor.project.custom_features;self.assertEqual(len(after),5)
        self.w._apply_edit(self.w.editor.undo());self.assertEqual(self.w.editor.project.custom_features,self.before)
        self.w._apply_edit(self.w.editor.redo());self.assertEqual(self.w.editor.project.custom_features,after)
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'test.json';self.assertTrue(self.w.save_project(path));self.assertTrue(self.w.open_project(path));self.assertEqual(self.w.editor.project.custom_features,after)
            for level in range(3):
                self.w.lod_selector.setCurrentIndex(level+1);self.assertIsNotNone(self.v.feature_at(QPointF(1,-1)))
            self.v.export_png(Path(temp)/'test.png',800)
        self.assertEqual(self.original.project.ownership,{'ne:adm1:0':self.cid,'ne:adm1:1':self.cid})
    def test_escape_no_formal_changes(self):
        self.draw();QTest.keyClick(self.v,Qt.Key.Key_Escape);self.assertIsNone(self.d.plan)
        self.assertIs(self.w.editor.project.custom_features,self.before);self.assertFalse(self.w.editor.can_undo)
    def test_unselected_C_remains_editable_after_X_and_mixed_assignment(self):
        import json
        self.assertIn('ne:adm1:2',self.w.editor.feature_ids)
        scene=self.v.scene();self.draw();self.d.close();self.app.processEvents()
        self.assertIs(self.v.scene(),scene);self.assertIs(self.w.editor.project.custom_features,self.before)
        self.assertEqual(self.v.feature_at(QPointF(13,-2)).feature_id,'ne:adm1:2')
        self.v.centerOn(QPointF(13,-2));self.app.processEvents()
        QTest.mouseClick(self.v.viewport(),Qt.MouseButton.LeftButton,pos=self.v.mapFromScene(QPointF(13,-2)))
        self.assertEqual(self.v.selected_ids,{'ne:adm1:2'})
        self.v.centerOn(QPointF(4,-2));self.app.processEvents()
        self.d=self.w.open_freehand();self.d.points=[(-1,2),(4,2)];self.d.preview();self.assertIsNotNone(self.d.plan)
        self.d.commit();e=self.w.editor
        self.assertNotIn('ne:adm1:0',e.feature_ids);self.assertIn('ne:adm1:1',e.feature_ids)
        self.assertEqual(len(e.project.regions[self.rid].member_feature_ids),3)
        self.assertNotIn('ne:adm1:0',e.project.regions[self.rid].member_feature_ids)
        child=next(f.feature_id for f in e.project.custom_features if f.properties.get('base_feature_id')=='ne:adm1:0')
        cid=self.w.create_country('混合新国','#bb4422');self.v.set_selection({child,'ne:adm1:1','ne:adm1:2'});self.assertTrue(self.w.assign_selected())
        self.assertTrue(all(e.project.ownership[fid]==cid for fid in (child,'ne:adm1:1','ne:adm1:2')))
        after=e.project.custom_features
        self.w._apply_edit(e.undo());self.w._apply_edit(e.redo());self.assertEqual(e.project.custom_features,after)
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'cow.json';self.assertTrue(self.w.save_project(path));raw=json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(raw['schema_version'],7);self.assertEqual(len(raw['payload']['features']),2)
            self.assertTrue(self.w.open_project(path));self.assertEqual(self.w.editor.project.custom_features,after)
            self.assertEqual(self.w.editor.project.ownership,e.project.ownership)
    def test_missing_or_changed_base_rejected_and_schema6_not_overwritten(self):
        from worldforge.storage import encode_project,decode_project,ProjectError,save_project
        data=encode_project(self.w.editor.project);path=Path(self.w.editor.project.cow.path);original=path.read_bytes()
        path.write_bytes(original+b' ')
        with self.assertRaises(ProjectError):decode_project(data)
        path.write_bytes(original);path.rename(path.with_suffix('.hold'))
        try:
            with self.assertRaises(ProjectError):decode_project(data)
        finally:path.with_suffix('.hold').rename(path)
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)/'old.json';old=b'{"schema_version":6}';target.write_bytes(old)
            with self.assertRaises(ProjectError):save_project(target,self.w.editor.project,overwrite=True)
            self.assertEqual(target.read_bytes(),old)
