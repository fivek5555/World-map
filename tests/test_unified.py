import unittest
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QInputDialog
import test_freehand_ui as fixture


class UnifiedTests(unittest.TestCase):
    setUpClass = classmethod(fixture.FreehandUI.setUpClass.__func__)
    tearDown = fixture.FreehandUI.tearDown
    draw = fixture.FreehandUI.draw

    def setUp(self):
        # Flush deferred Qt destruction from preceding whole-world fixtures
        # on the GUI thread before starting the background preparation job.
        import gc
        from PySide6.QtCore import QCoreApplication, QEvent
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        gc.collect()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        # Make unexpected validation dialogs fail the test instead of waiting
        # for input in an unattended offscreen run.
        for name in ('warning','critical'):
            guard = patch('PySide6.QtWidgets.QMessageBox.'+name,
                          side_effect=lambda _,title,msg,*args: self.fail(title+' '+msg))
            guard.start()
            self.addCleanup(guard.stop)
        fixture.FreehandUI.setUp(self)
        self.d.close()
        self.legacy = self.w.geographies.pop(self.w.active_geography)
        self.w.activate_geography('modern')

    def begin(self):
        self.w.open_freehand()
        start = perf_counter()
        while self.w.workspace_worker and perf_counter()-start < 5:
            QTest.qWait(10)
        self.d = self.w.freehand_dialog
        self.assertIsNotNone(self.d)
        self.draw()
        self.assertIsNotNone(self.d.plan,self.d.info.text())

    def test_cancel_and_atomic_cut(self):
        ed = self.original
        self.v.tile_engine.min_features=1
        self.begin()
        self.d.reject()
        self.assertIsNone(ed.project.cow)
        self.begin()
        children = self.d.plan.children['ne:adm1:0']
        engine = self.v.tile_engine
        with patch.object(engine,'invalidate_rect', wraps=engine.invalidate_rect) as dirty:
            self.d.commit()
            self.assertTrue(dirty.called)
        self.assertIs(ed,self.w.editor)
        self.assertTrue(engine.active())
        self.v.set_selection(set())
        self.app.processEvents()
        visible = self.v.viewport()
        for _ in range(4):
            visible.repaint()
            self.app.processEvents()
        cached = visible.grab().toImage()
        engine.clear()
        for _ in range(4):
            visible.repaint()
            self.app.processEvents()
        self.assertEqual(cached,visible.grab().toImage())
        after = ed.project.custom_features
        self.assertTrue(set(children)<=set(ed.project.regions[self.rid].member_feature_ids))
        self.assertTrue(all(ed.project.ownership[c]==self.cid for c in children))
        self.w.undo_action.trigger()
        self.assertIn('ne:adm1:0',ed.feature_ids)
        self.assertIn('ne:adm1:0',ed.project.regions[self.rid].member_feature_ids)
        self.w.undo_action.trigger()
        self.assertNotIn(self.rid,ed.project.regions)
        self.w.redo_action.trigger()
        self.w.redo_action.trigger()
        self.assertEqual(after,ed.project.custom_features)
        self.assertTrue(self.w.save_project(Path(self.temp.name)/'result.json'))

    def test_conflict_cancel_and_choose(self):
        path = Path(self.temp.name)/'dual.json'
        from worldforge.workspace_container import encode
        cut = self.legacy.editor
        cut.assign_many(['ne:adm1:2'],self.cid)
        key = cut.project.dataset.dataset_id
        path.write_bytes(encode({'modern':self.original.project,key:cut.project},key))
        before = path.read_bytes()
        self.original.mark_saved()
        with patch.object(QInputDialog,'getItem',return_value=('',False)):
            self.assertFalse(self.w.open_project(path))
        self.assertIs(self.w.editor,self.original)
        for choice in (0,1):
            with patch.object(QInputDialog,'getItem',side_effect=lambda *args:(args[3][choice],True)):
                self.assertTrue(self.w.open_project(path))
            self.assertEqual('ne:adm1:2' in self.w.editor.project.ownership,bool(choice))
            self.assertTrue(self.w.save_project(path.with_name(str(choice)+'.json')))
            self.assertEqual(before,path.read_bytes())

    def test_container_relocation_validates_both_checksums(self):
        from worldforge.workspace_container import encode,decode
        import json
        source=Path(self.w.worker.source.path)
        copy=source.with_name('copy.geojson')
        copy.write_bytes(source.read_bytes())
        p=self.legacy.editor.project
        key=p.dataset.dataset_id
        raw=encode({'modern':self.original.project,key:p},key)
        source.unlink()  # disposable fixture only
        with self.assertRaises(ValueError):
            decode(raw)
        states,_=decode(raw,source=copy)
        self.assertEqual(states[key].cow.path,str(copy.resolve()))
        copy.write_bytes(b'{}')
        with self.assertRaises(ValueError):
            decode(raw,source=copy)

    def test_rapid_cancel_reopen_and_close_cleanup(self):
        # 反复“开始准备→立即取消→立即重开→拒绝对话框→再重开”，验证无残留进度窗/线程死锁/重复移除崩溃
        for _ in range(3):
            self.w.open_freehand()
            if self.w.workspace_progress is not None:
                self.w.workspace_progress.canceled.emit()
            self.app.processEvents()
            self.begin()
            self.d.reject()
            # 再次触发关闭/清理守卫也不应引发重复 removeItem 异常
            self.d.close()
            self.app.processEvents()
        self.assertIsNone(self.w.freehand_dialog)
        self.assertIsNone(self.w.workspace_progress)
        self.assertEqual(self.w._active_workspace_workers(), [])
