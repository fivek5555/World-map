"""Independent Qt batch-review, thread lifecycle and atomic persistence tests."""
from dataclasses import replace
import hashlib
from time import perf_counter,sleep
import unittest
from unittest.mock import patch
from PySide6.QtCore import QPointF,QTimer,Qt,QRectF
from PySide6.QtGui import QImage,QPainter,QColor
from PySide6.QtTest import QTest
from worldforge.georeferencing import ControlPoint,fit_affine
from worldforge.reference_view import reference_transform
from worldforge.batch_extraction import BatchCancelled
import test_extraction_ui as fixtures


class BatchUITests(unittest.TestCase):
    setUpClass=classmethod(fixtures.ExtractionUITests.setUpClass.__func__)
    tearDown=fixtures.ExtractionUITests.tearDown

    def setUp(self):
        fixtures.ExtractionUITests.setUp(self)
        path=self.root/'batch-fixture.png'
        image=QImage(300,200,QImage.Format.Format_RGB32);image.fill(QColor('#eee6d6'))
        painter=QPainter(image)
        painter.fillRect(25,30,80,105,QColor('#c27655'))
        painter.fillRect(105,30,85,105,QColor('#61a56a'))
        painter.fillRect(215,45,50,60,QColor('#61a56a'))
        painter.end();image.save(str(path))
        layer=self.window.import_reference(path,year=1914)
        points=tuple(ControlPoint(x,y,5+x*.05,60-y*.05) for x,y in ((0,0),(300,0),(0,200),(300,200)))
        layer=replace(layer,control_points=points,transform=fit_affine(points).coefficients,adjustment=(.4,-.3,7,1.04))
        self.window._apply_edit(self.window.editor.set_reference_layers([layer]))
        self.window.reference_list.setCurrentRow(0)
        self.layer=layer;self.image_path=path
        self.digest=hashlib.sha256(path.read_bytes()).hexdigest()
        self.view.fitInView(self.view.references.items[layer.layer_id].sceneBoundingRect().adjusted(-1,-1,1,1),Qt.AspectRatioMode.KeepAspectRatio)
        self.dialog=self.window.open_batch_dialog()
        self.assertIsNotNone(self.dialog)
        self.app.processEvents()

    def tearDown(self):
        if getattr(self.window,'batch_dialog',None): self.window.batch_dialog.close()
        self.wait(lambda:not self.window._batch_workers)
        fixtures.ExtractionUITests.tearDown(self)

    def wait(self,predicate,timeout=10):
        started=perf_counter()
        while not predicate() and perf_counter()-started<timeout:
            self.app.processEvents();QTest.qWait(5)
        self.assertTrue(predicate(),'Worker/GUI timeout')

    def compute(self):
        self.dialog.edges.setValue(0)
        self.dialog.start()
        self.wait(lambda:self.dialog.worker is None)
        self.assertIsNotNone(self.dialog.result,self.dialog.status.text())
        return self.dialog.result

    def select_rows(self,rows):
        for row in rows: self.dialog.table.item(row,0).setCheckState(Qt.CheckState.Checked)

    def test_review_selection_atomic_undo_redo_and_roundtrip(self):
        result=self.compute()
        self.assertEqual(len(result.candidates),3)
        self.assertFalse(self.dialog.confirm.isEnabled())
        self.assertIs(self.window.editor,self.modern)
        self.assertEqual(len(self.window.geographies),1)
        self.assertTrue(all(self.dialog.table.item(i,0).checkState()==Qt.CheckState.Unchecked for i in range(3)))
        self.select_rows((0,2))
        self.assertTrue(self.dialog.confirm.isEnabled())
        self.dialog.commit()
        editor=self.window.editor;ids=set(editor.feature_ids)
        self.assertEqual(len(ids),2)
        self.assertEqual(editor.history_position,1)
        shapes=editor.project.custom_features
        for feature in shapes:
            self.assertEqual(feature.properties['extraction_method'],'batch-color-components-v1')
            self.assertEqual(feature.properties['effective_pixel_to_scene'],list(self.dialog.coefficients))
        self.window._apply_edit(editor.undo())
        self.assertFalse(editor.feature_ids)
        self.window._apply_edit(editor.redo())
        self.assertEqual(editor.feature_ids,ids)
        self.assertEqual(editor.project.custom_features,shapes)
        self.window.region_mode_selector.setCurrentIndex(0)
        self.view.set_selection(ids)
        self.assertTrue(self.window.assign_selected())
        expected={fid:self.cid for fid in ids}
        self.assertEqual(editor.project.ownership,expected)
        saved=self.root/'batch-project.json'
        self.assertTrue(self.window.save_project(saved))
        self.modern.mark_saved();self.window.activate_geography('modern')
        self.assertEqual(self.window.editor.project.ownership,{'0':self.cid})
        self.assertTrue(self.window.open_project(saved))
        self.assertEqual(self.window.editor.project.custom_features,shapes)
        self.assertEqual(self.window.editor.project.ownership,expected)
        for level in (0,1,2):
            self.window.lod_selector.setCurrentIndex(level+1)
            for candidate in (result.candidates[0],result.candidates[2]):
                point=candidate.extraction.geography.representative_point()
                self.assertIn(self.view.feature_at(QPointF(point.x,-point.y)).feature_id,ids)
        self.assertEqual(hashlib.sha256(self.image_path.read_bytes()).hexdigest(),self.digest)

    def test_invalid_name_and_duplicate_commit_leave_whole_project_unchanged(self):
        result=self.compute();self.select_rows((0,1))
        self.dialog.table.item(1,2).setText(' ')
        self.dialog.commit()
        self.assertIs(self.window.editor,self.modern)
        self.assertEqual(len(self.window.geographies),1)
        c=result.candidates[0]
        entries=[(c.extraction,[c.seed],self.dialog.options(),'A')]*2
        with self.assertRaisesRegex(ValueError,'重叠'):
            self.window.commit_extractions(entries,self.layer,self.dialog.coefficients,batch_roi=result.roi)
        self.assertIs(self.window.editor,self.modern)
        self.assertEqual(len(self.window.geographies),1)

    def test_parameter_change_clears_preview_without_formal_changes(self):
        self.compute();self.select_rows((0,))
        self.assertTrue(self.dialog.previews)
        self.dialog.tolerance.setValue(30)
        self.assertFalse(self.dialog.previews)
        self.assertIsNone(self.dialog.result)
        self.assertFalse(self.dialog.confirm.isEnabled())
        self.assertIs(self.window.editor,self.modern)

    def test_roi_drag_maps_to_original_pixels_with_manual_adjustment(self):
        self.dialog.roi_button.setChecked(True)
        transform=reference_transform(self.layer)
        a=self.view.mapFromScene(transform.map(QPointF(10,10)))
        b=self.view.mapFromScene(transform.map(QPointF(280,170)))
        QTest.mousePress(self.view.viewport(),Qt.MouseButton.LeftButton,pos=a)
        QTest.mouseMove(self.view.viewport(),b)
        QTest.mouseRelease(self.view.viewport(),Qt.MouseButton.LeftButton,pos=b)
        x,y,w,h=self.dialog.roi()
        self.assertLessEqual(x,12);self.assertLessEqual(y,12)
        self.assertGreaterEqual(x+w,275);self.assertGreaterEqual(y+h,165)
        self.assertTrue(self.dialog.roi_item.isVisible())
        self.assertFalse(self.dialog.roi_button.isChecked())
        self.assertEqual(self.modern.project.ownership,{'0':self.cid})

    def test_live_cancellation_keeps_gui_ticking_and_no_partial_geometry(self):
        def slow(*args,**kwargs):
            for i in range(100):
                if kwargs['cancelled'](): raise BatchCancelled()
                kwargs['progress'](i,'controlled cancellable fixture')
                sleep(.005)
            raise AssertionError('Cancellation was not delivered')
        ticks=[];timer=QTimer();timer.timeout.connect(lambda:ticks.append(1));timer.start(2)
        with patch('worldforge.batch_ui.extract_batch',side_effect=slow):
            self.dialog.start()
            self.wait(lambda:len(ticks)>=5)
            self.assertIsNotNone(self.dialog.worker)
            self.dialog.cancel_button.click()
            self.wait(lambda:self.dialog.worker is None)
        timer.stop()
        self.assertIn('取消',self.dialog.status.text())
        self.assertIsNone(self.dialog.result)
        self.assertIs(self.window.editor,self.modern)
        self.assertEqual(len(self.window.geographies),1)

    def test_failed_worker_has_no_partial_candidates(self):
        with patch('worldforge.batch_ui.extract_batch',side_effect=RuntimeError('fixture failure')):
            self.dialog.start();self.wait(lambda:self.dialog.worker is None)
        self.assertIn('fixture failure',self.dialog.status.text())
        self.assertFalse(self.dialog.previews)
        self.assertIs(self.window.editor,self.modern)

    def test_workspace_or_transform_change_closes_stale_job(self):
        self.compute()
        self.window.nudge_reference(angle=.1)
        self.app.processEvents()
        self.assertIsNone(self.window.batch_dialog)
        self.assertFalse(self.window._batch_workers)
        self.assertEqual(len(self.window.geographies),1)

    def test_close_dialog_during_task_keeps_thread_alive_until_cancelled(self):
        def slow(*args,**kwargs):
            while not kwargs['cancelled'](): sleep(.005)
            raise BatchCancelled()
        with patch('worldforge.batch_ui.extract_batch',side_effect=slow):
            self.dialog.start()
            self.assertTrue(self.window._batch_workers)
            self.dialog.close()
            self.assertIsNone(self.window.batch_dialog)
            self.wait(lambda:not self.window._batch_workers)
        self.assertIs(self.window.editor,self.modern)

    def test_existing_candidates_are_blocked_on_second_pass(self):
        self.compute();self.select_rows((0,1,2));self.dialog.commit()
        self.dialog=self.window.open_batch_dialog();result=self.compute()
        self.assertTrue(all(c.blocked for c in result.candidates))
        self.assertFalse(self.dialog.confirm.isEnabled())
        self.assertEqual(len(self.window.editor.feature_ids),3)

    def test_main_window_closes_only_after_worker_cancellation(self):
        def slow(*args,**kwargs):
            while not kwargs['cancelled'](): sleep(.005)
            raise BatchCancelled()
        for workspace in self.window.geographies.values(): workspace.editor.mark_saved()
        with patch('worldforge.batch_ui.extract_batch',side_effect=slow):
            self.dialog.start();self.window.close()
            self.wait(lambda:not self.window._batch_workers and not self.window.isVisible())
        self.assertIs(self.window.editor,self.modern)

    def test_source_file_change_rejects_whole_confirm(self):
        self.compute();self.select_rows((0,1))
        # Only an independent fixture file is deliberately changed.
        self.image_path.write_bytes(b'changed test fixture')
        self.dialog.commit()
        self.assertIs(self.window.editor,self.modern)
        self.assertEqual(len(self.window.geographies),1)
        self.assertIn('未创建任何地块',self.dialog.status.text())

    def test_geometry_undo_invalidates_existing_candidate_conflict_snapshot(self):
        self.compute();self.select_rows((0,1));self.dialog.commit()
        self.dialog=self.window.open_batch_dialog();self.compute()
        self.window._apply_edit(self.window.editor.undo())
        self.app.processEvents()
        self.assertIsNone(self.window.batch_dialog)
        self.assertFalse(self.window.editor.feature_ids)
