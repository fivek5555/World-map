import unittest,tempfile,json
from pathlib import Path
from time import perf_counter
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from test_freehand_ui import Source
from test_freehand import fixtures
from worldforge.app import MainWindow
from worldforge.loader import GeoJSONSource
from worldforge.storage import save_project
from worldforge.relocation import relocate_project

class AsyncWorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'base.geojson'
        self.path.write_text(json.dumps({'type':'FeatureCollection','features':[{'type':'Feature','id':f.feature_id,'properties':{'name':f.name},'geometry':{'type':'Polygon','coordinates':f.polygons[0]}} for f in fixtures()]}),encoding='utf-8')
        self.w=MainWindow(Source(()),GeoJSONSource(self.path,1));self.w.show()
        t=perf_counter()
        while not self.w._is_editor_ready() and perf_counter()-t<10:self.app.processEvents();QTest.qWait(2)
        self.old=self.w.editor
    def wait(self):
        t=perf_counter()
        while self.w.workspace_worker is not None and perf_counter()-t<15:self.app.processEvents();QTest.qWait(2)
        self.assertIsNone(self.w.workspace_worker)
    def tearDown(self):
        if self.w.workspace_worker:self.w.workspace_worker.cancel();self.wait()
        self.w._close_freehand()
        for ws in self.w.geographies.values():ws.editor.mark_saved()
        self.w.close();self.app.processEvents();self.tmp.cleanup()
    def test_success_atomic_switch_preserves_features_and_business(self):
        cid=self.w.create_country('测试国','#334455');self.w._apply_edit(self.old.assign('ne:adm1:2',cid))
        self.w.start_workspace_loading();self.assertIs(self.w.editor,self.old);self.wait()
        self.assertEqual(len(self.w.editor.feature_ids),3);self.assertEqual(self.w.editor.project.ownership['ne:adm1:2'],cid)
        self.assertIsNotNone(self.w.freehand_dialog)
    def test_cancel_never_publishes(self):
        self.w.start_workspace_loading();self.w.workspace_worker.cancel();self.wait()
        self.assertIs(self.w.editor,self.old);self.assertEqual(self.w.active_geography,'modern')
    def test_close_during_loading_is_safe_and_cancels(self):
        # A three-feature warm fixture can complete before QWidget.close delivers
        # its event. Hold the worker at a real cancellation checkpoint so this
        # test deterministically checks closing DURING loading, not after it.
        from unittest.mock import patch
        from worldforge.workspace_loading import WorkspacePreparation
        original_run=WorkspacePreparation.run
        def blocked(worker):
            if not worker.cancelled.wait(2):original_run(worker)
        with patch.object(WorkspacePreparation,'run',blocked):
            self.w.start_workspace_loading();self.w.close();self.wait()
        self.assertIs(self.w.editor,self.old)
    def test_source_relocation_exact_match_and_no_save_writes(self):
        self.w.start_workspace_loading();self.wait()
        saved=Path(self.tmp.name)/'source.json';save_project(saved,self.w.editor.project)
        before=saved.read_bytes();moved=self.path.with_name('moved.geojson');moved.write_bytes(self.path.read_bytes());self.path.unlink()
        restored=relocate_project(saved,moved);self.assertEqual(restored.cow.path,str(moved.resolve()))
        self.assertEqual(saved.read_bytes(),before)
        moved.write_bytes(moved.read_bytes()+b' ')
        with self.assertRaises(ValueError):relocate_project(saved,moved)
        self.assertEqual(saved.read_bytes(),before)

    def test_stale_business_state_rejects_result(self):
        from unittest.mock import patch
        self.w.start_workspace_loading()
        self.w.create_country('后续变化','#223344')
        with patch('worldforge.freehand_ui.QMessageBox.warning') as warning:self.wait()
        self.assertIs(self.w.editor,self.old)
        self.assertTrue(warning.called)
    def test_worker_failure_does_not_replace_editor(self):
        from unittest.mock import patch
        with patch('worldforge.workspace_loading.new_project',side_effect=ValueError('test failure')),patch('worldforge.freehand_ui.QMessageBox.warning') as warning:
            self.w.start_workspace_loading();self.wait()
        self.assertIs(self.w.editor,self.old);self.assertTrue(warning.called)
    def test_advanced_entries_preserved_and_reference_panel_optional(self):
        actions={action.text():action for action in self.w.menuBar().actions()}
        self.assertIn('高级工具',actions)
        menus={action.text() for action in actions['高级工具'].menu().actions()}
        self.assertTrue({'参考图层','历史边界提取','批量历史提取'}<=menus)
        self.assertFalse(self.w.reference_dock.isVisible())
    def test_individual_cow_boundary_items_follow_lod_and_switch(self):
        self.w.start_workspace_loading();self.wait()
        v=self.w.map_view;key='unit:ne:adm1:2';item=v.lod.items[key]
        for level in range(3):
            self.w.lod_selector.setCurrentIndex(level+1)
            self.assertEqual(item.isVisible(),level==2)
            self.assertIs(v.lod.items[key],item)
        self.w._close_freehand();self.w.activate_geography('modern')
        self.assertFalse(any(k.startswith('unit:') for k in v.lod.items))

    def test_cancel_then_retry_succeeds(self):
        self.w.start_workspace_loading();self.w.workspace_worker.cancel();self.wait()
        self.assertIs(self.w.editor,self.old)
        self.w.start_workspace_loading();self.wait()
        self.assertIsNot(self.w.editor,self.old)
        self.assertEqual(len(self.w.editor.feature_ids),3)
    def test_source_changes_during_preparation_reject_publication(self):
        from unittest.mock import patch
        from worldforge.workspace_loading import new_project
        def changed(*args):
            project=new_project(*args)
            self.path.write_bytes(self.path.read_bytes()+b' ')
            return project
        with patch('worldforge.workspace_loading.new_project',side_effect=changed),patch('worldforge.freehand_ui.QMessageBox.warning') as warning:
            self.w.start_workspace_loading();self.wait()
        self.assertIs(self.w.editor,self.old);self.assertTrue(warning.called)

    def test_auto_lod_world_continent_and_near_matches_modern_and_cow(self):
        from PySide6.QtCore import QRectF,Qt
        v=self.w.map_view
        def levels():
            self.w.lod_selector.setCurrentIndex(0)
            result=[]
            for rect in (v.sceneRect(),QRectF(-20,-72,65,65),QRectF(10,-54,8,8)):
                v.fitInView(rect,Qt.AspectRatioMode.KeepAspectRatio);result.append(v.lod.level)
            return result
        before=levels();self.w.start_workspace_loading();self.wait()
        features=self.w.editor.project.custom_features;owners=dict(self.w.editor.project.ownership)
        self.assertEqual(before,[0,1,2]);self.assertEqual(levels(),before)
        for _ in range(3):
            for index in (1,2,3,0):self.w.lod_selector.setCurrentIndex(index)
            self.assertEqual(levels(),before)
        self.assertIs(self.w.editor.project.custom_features,features)
        self.assertEqual(self.w.editor.project.ownership,owners)
    def test_normalized_lod_hysteresis_transform_and_fit_after_resize(self):
        from PySide6.QtGui import QTransform
        v=self.w.map_view;v.fit_world();home=v.transform().m11()/v.lod.effective_scale()
        for zoom,level in ((4.01,1),(3.5,1),(3.19,0),(12.01,2),(10,2),(9.59,1),(2,0)):
            v.setTransform(QTransform.fromScale(home*zoom,home*zoom));self.assertEqual(v.lod.level,level)
        self.w.resize(1250,720);self.app.processEvents();v.fit_world();self.assertEqual(v.lod.level,0)
        v.resetTransform();self.assertEqual(v.lod.level,0)
    def test_cow_lod_one_only_regions_not_all_base_units(self):
        self.w.start_workspace_loading();self.wait()
        v=self.w.map_view;rid,event=self.w.editor.create_region('测试地区',('ne:adm1:0','ne:adm1:1'));self.w._apply_edit(event)
        self.w.lod_selector.setCurrentIndex(2)
        self.assertTrue(v.lod.items['regions'].isVisible())
        self.assertFalse(v.lod.items['regions'].path().isEmpty())
        self.assertFalse(any(k.startswith('unit:') and item.isVisible() for k,item in v.lod.items.items()))
        self.assertEqual(v.feature_at(__import__('PySide6.QtCore',fromlist=['QPointF']).QPointF(13,-2)).feature_id,'ne:adm1:2')

    def test_visual_clusters_cache_camera_and_business_independence(self):
        from PySide6.QtCore import QEventLoop,QPointF
        self.w.start_workspace_loading();self.wait()
        v=self.w.map_view;model=self.w.editor.project;features=model.custom_features
        self.w.lod_selector.setCurrentIndex(2)
        overlay=v.lod.aggregation
        while overlay.worker is not None:
            worker=overlay.worker;loop=QEventLoop();worker.finished.connect(loop.quit)
            if worker.isRunning():loop.exec()
            self.app.processEvents()
        self.assertGreater(overlay.metrics['hidden_shared_edges'],0)
        builds=overlay.cache.builds;items=dict(v.lod.items)
        for index in (1,3,2):self.w.lod_selector.setCurrentIndex(index);v.scale(1.01,1.01)
        self.assertEqual(overlay.cache.builds,builds)
        self.assertIs(model.custom_features,features);self.assertFalse(model.regions);self.assertFalse(model.ownership)
        self.assertEqual(v.feature_at(QPointF(13,-2)).feature_id,'ne:adm1:2')
        for key,item in items.items():
            if key.startswith('aggregate:'):self.assertIs(v.lod.items[key],item)

    def test_restored_cow_reuses_verified_shapes_without_seeding_replaced_parent(self):
        from worldforge.freehand import plan_cut,commit_cut
        self.w.start_workspace_loading();self.wait()
        v=self.w.map_view;project=self.w.editor.project;base=project.cow
        v.political.engine.feature_cache.clear();v.set_political_project(project)
        self.assertIs(v.political.engine.feature_cache['ne:adm1:2'],base.shape_by_id['ne:adm1:2'])
        plan=plan_cut(project.custom_features,((-1,2),(9,2)),project.dataset,base)
        self.w._apply_edit(commit_cut(self.w.editor,plan));v.set_political_project(project)
        self.assertNotIn('ne:adm1:0',v.political.engine.feature_cache)
        self.assertIs(v.political.engine.feature_cache['ne:adm1:2'],base.shape_by_id['ne:adm1:2'])
