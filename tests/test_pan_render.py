"""Same-scale gesture cache correctness, lifetime and editing independence."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import unittest
import numpy as np
from PySide6.QtCore import Qt, QRectF, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from worldforge.map_view import MapView
from worldforge.models import MapFeature


def pixels(image):
    image = image.convertToFormat(image.Format.Format_RGBA8888)
    return np.frombuffer(image.bits(), np.uint8).reshape(image.height(), image.bytesPerLine())[:, :image.width()*4].copy()


class PanRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        ring = ((0, 0), (30, 0), (30, 30), (0, 30), (0, 0))
        hole = ((8, 8), (12, 8), (12, 12), (8, 12), (8, 8))
        self.feature = MapFeature('fixture', 'Holes', ((ring, hole),), {})
        self.view = MapView((self.feature,))
        self.view.pan_cache.enabled = True
        self.view.resize(640, 480); self.view.show(); self.app.processEvents()
        self.view.fitInView(QRectF(0, -30, 30, 30), Qt.AspectRatioMode.KeepAspectRatio)
        self.app.processEvents(); QTest.qWait(10)

    def tearDown(self):
        self.view.pan_cache.end(); self.view.close(); self.app.processEvents()

    def test_same_scale_pixels_and_exposed_strips_restore_exactly(self):
        v = self.view; v.pan_cache.begin()
        self.assertTrue(v.pan_cache.active)
        for dx, dy in ((9, 5), (-21, 13), (2, -34)):
            v.horizontalScrollBar().setValue(v.horizontalScrollBar().value()+dx)
            v.verticalScrollBar().setValue(v.verticalScrollBar().value()+dy)
            self.app.processEvents()
            during = pixels(v.viewport().grab().toImage())
            v.pan_cache.end(); self.app.processEvents()
            exact = pixels(v.viewport().grab().toImage())
            difference = np.abs(during.astype('int16')-exact.astype('int16'))
            self.assertLessEqual(int(difference.max()), 2)  # gesture strip AA rounding
            self.app.processEvents()
            np.testing.assert_array_equal(exact, pixels(v.viewport().grab().toImage()))
            v.pan_cache.begin()
        self.assertGreater(v.pan_cache.stats['hits'], 0)

    def test_scene_changes_invalidate_snapshot(self):
        v = self.view; v.pan_cache.begin()
        v.feature_items['fixture'][0].setOpacity(.5)
        self.app.processEvents()
        self.assertFalse(v.pan_cache.active)
        self.assertGreater(v.pan_cache.stats['invalidations'], 0)

    def test_camera_scale_and_resize_release_snapshot(self):
        v = self.view; v.pan_cache.begin(); v.scale(1.1, 1.1)
        self.assertFalse(v.pan_cache.active)
        v.pan_cache.begin(); v.resize(660, 500); self.app.processEvents()
        self.assertFalse(v.pan_cache.active)

    def test_memory_bound_and_gesture_end(self):
        v = self.view; v.pan_cache.limit_bytes = 1; v.pan_cache.begin()
        self.assertFalse(v.pan_cache.active)
        v.pan_cache.limit_bytes = 32*1024*1024; v.pan_cache.begin()
        self.assertLessEqual(v.pan_cache.stats['bytes'], v.pan_cache.limit_bytes)
        QTest.keyClick(v, Qt.Key.Key_Escape)
        self.assertFalse(v.pan_cache.active)
        self.assertEqual(v.pan_cache.stats['bytes'], 0)

    def test_panning_does_not_replace_features_or_hit_items(self):
        v = self.view; layer = v.layers['ADM0']; items = tuple(v.scene().items())
        v.pan_cache.begin(); v.horizontalScrollBar().setValue(v.horizontalScrollBar().value()+25)
        self.app.processEvents(); v.pan_cache.end()
        self.assertIs(layer.features['fixture'], self.feature)
        self.assertEqual(set(v.scene().items()), set(items))
        self.assertEqual(len(v.feature_items['fixture']), 1)
        self.assertTrue(v.feature_items['fixture'][0].path().contains(v.mapToScene(v.mapFromScene(2, -2))))

    def test_browse_and_middle_pan_release_leave_selection_working(self):
        v = self.view; point = v.viewport().rect().center()
        QTest.mousePress(v.viewport(), Qt.MouseButton.MiddleButton, pos=point)
        QTest.mouseMove(v.viewport(), point+QPoint(20, 10))
        QTest.mouseRelease(v.viewport(), Qt.MouseButton.MiddleButton, pos=point+QPoint(20, 10))
        self.assertFalse(v.pan_cache.active)
        self.assertIsNone(v._pan_position)
        self.assertEqual(v.tool, 'browse')

    def test_tool_switch_and_wheel_idle_finish_fast_render(self):
        v = self.view
        v._begin_render_interaction(); v.pan_cache.begin(); v.set_tool('select')
        self.assertFalse(v.pan_cache.active); self.assertFalse(v._render_interacting)
        v._begin_render_interaction(); v._render_timer.start()
        QTest.qWait(150)
        self.assertFalse(v._render_interacting)

    def test_slow_frame_does_not_expire_zoom_idle_budget_inside_paint(self):
        import time
        from unittest.mock import patch
        v = self.view; original = v.pan_cache.paint
        def slow(event, exact):
            time.sleep(.04)
            original(event, exact)
        with patch.object(v.pan_cache, 'paint', side_effect=slow):
            v._begin_render_interaction(); v._render_timer.start(25)
            v.viewport().repaint()
            self.assertGreater(v._render_timer.remainingTime(), 0)
        self.assertTrue(v._render_interacting)
        QTest.qWait(80)
        self.assertFalse(v._render_interacting)

    def test_camera_reuses_labels_then_flushes_once_at_rest(self):
        from unittest.mock import patch
        v = self.view
        with patch.object(v.political, 'labels_visible', return_value=True), patch.object(v.political, '_flush_labels') as flush:
            v._begin_render_interaction()
            for _ in range(8): v.political.update_labels(defer=True)
            self.assertFalse(v.political.label_timer.isActive())
            self.assertTrue(v.political._label_pending)
            flush.assert_not_called()
            v._end_render_interaction()
            flush.assert_called_once()

    def test_reference_image_and_manual_adjustment_do_not_drift(self):
        import tempfile, hashlib
        from pathlib import Path
        from PySide6.QtGui import QImage, QColor
        from worldforge.georeferencing import ReferenceLayer
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'fixture.png'
            image = QImage(100,100,QImage.Format.Format_RGB32); image.fill(QColor('#b3cdef')); image.save(str(path))
            layer = ReferenceLayer(str(path),'Test image',image_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                width=100,height=100,transform=(.1,0,2,0,.1,-20),adjustment=(1,2,7,.8))
            self.view.references.sync([layer]); self.app.processEvents()
            item = self.view.references.items[layer.layer_id]; matrix = item.transform()
            self.view.pan_cache.begin(); self.view.horizontalScrollBar().setValue(self.view.horizontalScrollBar().value()+8)
            self.app.processEvents(); self.view.pan_cache.end(); self.view.scale(1.2,1.2)
            self.assertEqual(item.transform(), matrix)
            self.assertEqual(item.acceptedMouseButtons(), Qt.MouseButton.NoButton)
            self.assertEqual(self.view.references.layers, [layer])


class WorkspaceRenderCompatibility(unittest.TestCase):
    import test_freehand_ui as fixtures
    setUpClass = classmethod(fixtures.FreehandUI.setUpClass.__func__)
    setUp = fixtures.FreehandUI.setUp
    tearDown = fixtures.FreehandUI.tearDown

    def test_snapshot_does_not_enter_png_or_change_schema7_ownership(self):
        v = self.v; before = self.w.editor.project.custom_features
        owners = dict(self.w.editor.project.ownership)
        for level in range(3):
            self.w.lod_selector.setCurrentIndex(level+1); self.app.processEvents()
            exact = pixels(v.render_map_image(400))
            v._begin_render_interaction(); v.pan_cache.begin()
            np.testing.assert_array_equal(exact, pixels(v.render_map_image(400)))
            v.pan_cache.end(); v._end_render_interaction()
        self.assertIs(self.w.editor.project.custom_features, before)
        self.assertEqual(self.w.editor.project.ownership, owners)

    def test_pan_then_draw_cut_undo_redo_keeps_full_model(self):
        v = self.v; v.pan_cache.begin()
        v.horizontalScrollBar().setValue(v.horizontalScrollBar().value()+10)
        self.app.processEvents(); v.pan_cache.end(); v._end_render_interaction()
        self.fixtures.FreehandUI.draw(self)
        self.assertIsNotNone(self.d.plan)
        self.d.commit(); after = self.w.editor.project.custom_features
        self.w._apply_edit(self.w.editor.undo())
        self.assertEqual(self.w.editor.project.custom_features, self.before)
        self.w._apply_edit(self.w.editor.redo())
        self.assertEqual(self.w.editor.project.custom_features, after)
        self.assertFalse(v.pan_cache.active)
