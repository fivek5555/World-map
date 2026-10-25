"""Offscreen end-to-end raster registration with generated, nonhistorical fixtures."""
from dataclasses import replace
import hashlib
import os
from pathlib import Path
import tempfile
from time import perf_counter
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from worldforge.app import MainWindow
from worldforge.georeferencing import ControlPoint, fit_affine
from worldforge.loader import ADM1_PATH, load_geojson
from worldforge.map_export import render_map
from worldforge.reference_ui import RegistrationDialog
from worldforge.project import Editor, Project
from worldforge.geography_ui import GeographyWorkspace


class StaticSource:
    def __init__(self, features):
        self.features = features

    def load(self):
        return self.features


class ReferenceUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.features = tuple(f for f in load_geojson(ADM1_PATH, admin_level=1) if f.properties.get('name') == 'Beijing')

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.path = self.root/'test-only.png'
        image = QImage(200, 100, QImage.Format.Format_RGB32)
        image.fill(QColor('#ff0000'))
        self.assertTrue(image.save(str(self.path)))
        self.original = self.path.read_bytes()
        self.window = MainWindow(StaticSource(()), StaticSource(self.features))
        self.window.show()
        self.window.activateWindow()
        start = perf_counter()
        while not self.window._is_editor_ready() and perf_counter()-start < 10:
            self.app.processEvents()
            QTest.qWait(5)
        self.assertTrue(self.window._is_editor_ready())

    def tearDown(self):
        for workspace in self.window.geographies.values():
            workspace.editor.mark_saved()
        self.window.editor.mark_saved()
        self.window.close()
        self.app.processEvents()
        self.temp.cleanup()

    def register(self):
        layer = self.window.import_reference(self.path)
        points = tuple(ControlPoint(x, y, 110+x*.05, 45-y*.05)
                       for x, y in ((0, 0), (200, 0), (0, 100), (200, 100)))
        layer = replace(layer, control_points=points, transform=fit_affine(points).coefficients)
        self.window.replace_reference(layer)
        return layer

    def test_import_visibility_opacity_stack_remove_and_undo(self):
        layer = self.register()
        window = self.window
        item = window.map_view.references.items[layer.layer_id]
        self.assertTrue(item.isVisible())
        self.assertEqual(item.acceptedMouseButtons(), Qt.MouseButton.NoButton)
        self.assertAlmostEqual(item.mapToScene(QPointF(100, 50)).x(), 115)
        window.change_reference(opacity=.25, stack='below', visible=False)
        self.assertEqual(window.map_view.references.items[layer.layer_id], item)
        self.assertFalse(item.isVisible())
        self.assertEqual(item.opacity(), .25)
        self.assertLess(item.zValue(), 10)
        window.remove_reference()
        self.assertFalse(window.map_view.references.items)
        window._apply_edit(window.editor.undo())
        self.assertEqual(len(window.editor.project.reference_layers), 1)
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_control_point_dialog_apply_modify_delete_and_errors(self):
        layer = self.window.import_reference(self.path)
        dialog = RegistrationDialog(self.window, layer)
        dialog.show()
        for x, y in ((0, 0), (200, 0), (0, 100), (200, 100)):
            dialog.add_point(x, y, 110+x*.05, 45-y*.05)
        dialog.apply_registration()
        self.assertIsNotNone(self.window.editor.project.reference_layers[0].transform)
        self.assertIn('RMS', dialog.message.text())
        dialog.table.item(0, 2).setText('111')
        dialog.apply_registration()
        self.assertEqual(self.window.editor.project.reference_layers[0].control_points[0].longitude, 111)
        dialog.table.selectRow(3)
        dialog.delete_points()
        self.assertEqual(dialog.table.rowCount(), 3)
        dialog.table.selectRow(2)
        dialog.delete_points()
        with patch('worldforge.reference_ui.QMessageBox.warning') as warning:
            dialog.apply_registration()
            warning.assert_called_once()
        dialog.close()

    def test_map_pick_does_not_paint_and_passive_layer_keeps_hit_testing(self):
        layer = self.register()
        view = self.window.map_view
        cid = self.window.create_country('Test', '#123456')
        self.window.country_panel.mode.setCurrentIndex(1)
        view.fit_world()
        view.scale(18, 18)
        view.centerOn(116.4, -39.9)
        self.app.processEvents()
        position = view.mapFromScene(QPointF(116.4, -39.9))
        dialog = RegistrationDialog(self.window, layer)
        dialog.show()
        dialog.table.selectRow(0)
        dialog.arm_map_pick()
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=position)
        self.assertFalse(self.window.editor.project.ownership)
        self.assertAlmostEqual(float(dialog.table.item(0, 2).text()), 116.4, delta=.1)
        dialog.close()
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=position)
        self.assertEqual(self.window.editor.project.ownership[self.features[0].feature_id], cid)

    def test_save_reopen_missing_image_relink_and_save_as(self):
        layer = self.register()
        path = self.root/'project.json'
        self.assertTrue(self.window.save_project(path))
        self.assertTrue(self.window.new_project())
        moved = self.root/'moved.png'
        self.path.rename(moved)
        self.assertTrue(self.window.open_project(path))
        self.assertEqual(len(self.window.editor.project.reference_layers), 1)
        self.assertIn('缺失', self.window.reference_status.text())
        self.window.relink_reference(layer.layer_id, moved)
        self.assertTrue(self.window.map_view.references.items[layer.layer_id].isVisible())
        self.assertEqual(self.window.editor.project.reference_layers[0].transform, layer.transform)
        self.assertTrue(self.window.save_project(self.root/'second.json'))
        self.assertTrue(self.window.open_project(self.root/'second.json'))
        self.assertEqual(self.window.editor.project.reference_layers[0].image_path, str(moved.resolve()))

    def test_export_raster_alignment_visibility_and_source_protection(self):
        layer = self.register()
        view = self.window.map_view
        self.window.change_reference(opacity=1)
        image = render_map(view, QRectF(100, -50, 30, 20), 600)
        self.assertEqual(image.pixelColor(300, 150).name(), '#ff0000')
        self.window.change_reference(visible=False)
        image = render_map(view, QRectF(100, -50, 30, 20), 600)
        self.assertNotEqual(image.pixelColor(300, 150).name(), '#ff0000')
        with self.assertRaises(ValueError):
            view.export_png(self.path, overwrite=True)
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_replaced_file_not_silently_used_and_relink_checks_hash(self):
        layer = self.register()
        self.path.write_bytes(b'corrupt image')
        self.window.refresh_references(force=True)
        self.assertNotIn(layer.layer_id, self.window.map_view.references.items)
        self.assertEqual(len(self.window.editor.project.reference_layers), 1)
        with self.assertRaisesRegex(ValueError, '参考图片缺失'):
            self.window.map_view.render_map_image(640)
        image = QImage(200, 100, QImage.Format.Format_RGB32)
        image.fill(QColor('blue'))
        different = self.root/'different.png'
        image.save(str(different))
        with self.assertRaises(ValueError):
            self.window.relink_reference(layer.layer_id, different)

    def test_verified_export_reuses_pixmap_but_detects_same_size_content_change(self):
        layer = self.register()
        overlay = self.window.map_view.references
        item = overlay.items[layer.layer_id]
        key = item.pixmap().cacheKey()
        with patch('worldforge.reference_view.read_reference_image') as decode:
            for _ in range(3):
                render_map(self.window.map_view, QRectF(100, -50, 30, 20), 600)
            decode.assert_not_called()
        self.assertIs(overlay.items[layer.layer_id], item)
        self.assertEqual(item.pixmap().cacheKey(), key)
        self.path.write_bytes(self.original[:-1] + bytes([self.original[-1] ^ 1]))
        with self.assertRaisesRegex(ValueError, '参考图片缺失'):
            render_map(self.window.map_view, QRectF(100, -50, 30, 20), 600)
        self.assertNotIn(layer.layer_id, overlay.items)

    def test_workspace_switch_preserves_references_and_closes_stale_dialog(self):
        layer = self.register()
        editor = self.window.editor
        other = Editor(Project(), (f.feature_id for f in self.features))
        self.window.geographies['test-other'] = GeographyWorkspace(self.features, other, enabled=True)
        self.window.geography_selector.addItem('Test workspace', 'test-other')
        self.window.edit_reference_dialog()
        dialog = self.window.reference_dialog
        self.window.activate_geography('test-other')
        self.assertFalse(dialog.isVisible())
        self.assertFalse(self.window.map_view.references.items)
        self.window.activate_geography('modern')
        self.assertIs(self.window.editor, editor)
        self.assertEqual(self.window.editor.project.reference_layers[0], layer)
        self.assertTrue(self.window.map_view.references.items[layer.layer_id].isVisible())
        self.assertTrue(editor.can_undo)

    def test_opacity_drag_commits_once_and_keyboard_change_is_saved(self):
        layer = self.register()
        slider = self.window.reference_opacity
        position = self.window.editor.history_position
        slider.setSliderDown(True)
        slider.setValue(40)
        slider.setValue(30)
        slider.setValue(20)
        self.assertEqual(self.window.editor.history_position, position)
        slider.setSliderDown(False)
        self.assertEqual(self.window.editor.history_position, position+1)
        self.assertEqual(self.window.editor.project.reference_layers[0].opacity, .2)
        self.window._apply_edit(self.window.editor.undo())
        self.assertEqual(self.window.editor.project.reference_layers[0].opacity, .5)
        slider.setValue(60)
        self.assertEqual(self.window.editor.project.reference_layers[0].opacity, .6)

    def test_escape_cancels_geographic_point_pick(self):
        layer = self.register()
        dialog = RegistrationDialog(self.window, layer)
        dialog.show()
        dialog.table.selectRow(0)
        dialog.arm_map_pick()
        QTest.keyClick(self.window.map_view, Qt.Key.Key_Escape)
        self.assertIsNone(dialog.pick_row)
        dialog.close()

    def test_historical_geography_schema4_keeps_scope_and_territory(self):
        self.window.activate_registered_dataset('histogis-1914-provinces')
        self.register()
        country = self.window.create_country('测试国家', '#123456')
        fid = next(iter(self.window.editor.feature_ids))
        self.window._apply_edit(self.window.editor.assign(fid, country))
        path = self.root/'history-with-raster.json'
        self.assertTrue(self.window.save_project(path))
        self.assertTrue(self.window.new_project())
        self.assertTrue(self.window.open_project(path))
        project = self.window.editor.project
        self.assertEqual(project.geography_metadata.geographic_scope, 'prussia')
        self.assertEqual(project.dataset.dataset_id, 'histogis-1914-provinces')
        self.assertEqual(project.ownership[fid], country)
        self.assertEqual(len(project.reference_layers), 1)

    def test_manual_transform_drag_keyboard_undo_save_and_reset(self):
        layer = self.register()
        view = self.window.map_view
        view.fit_world()
        view.scale(12,12)
        view.centerOn(115,-42.5)
        self.app.processEvents()
        self.window.reference_move.setChecked(True)
        start = view.mapFromScene(QPointF(115,-42.5))
        history = self.window.editor.history_position
        QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(view.viewport(), start+QPoint(30,20))
        QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=start+QPoint(30,20))
        updated = self.window.editor.project.reference_layers[0]
        self.assertNotEqual(updated.adjustment, layer.adjustment)
        self.assertEqual(updated.transform, layer.transform)
        self.assertEqual(updated.control_points, layer.control_points)
        self.assertEqual(self.window.editor.history_position, history+1)
        self.assertFalse(self.window.editor.project.ownership)
        QTest.keyClick(view, Qt.Key.Key_Right)
        self.assertNotEqual(self.window.editor.project.reference_layers[0].adjustment, updated.adjustment)
        self.window.nudge_reference(angle=.1, factor=1.01)
        adjusted = self.window.editor.project.reference_layers[0]
        self.assertTrue(self.window.save_project(self.root/'manual.json'))
        self.assertTrue(self.window.open_project(self.root/'manual.json'))
        self.assertEqual(self.window.editor.project.reference_layers[0], adjusted)
        self.window.change_reference(adjustment=(0,0,0,1))
        self.window._apply_edit(self.window.editor.undo())
        self.assertEqual(self.window.editor.project.reference_layers[0], adjusted)

    def test_empty_coordinates_give_row_and_field(self):
        layer = self.window.import_reference(self.path)
        dialog = RegistrationDialog(self.window, layer)
        dialog.add_point(10,20)
        with patch('worldforge.reference_ui.QMessageBox.warning') as warning:
            dialog.apply_registration()
            self.assertIn('第 1 行的经度为空', warning.call_args.args[2])
        dialog.close()

    def test_manual_transform_maps_center_independently(self):
        from worldforge.reference_view import reference_transform
        layer = self.register()
        base = reference_transform(layer).map(QPointF(100,50))
        changed = replace(layer, adjustment=(2,3,90,1.1))
        center = reference_transform(changed).map(QPointF(100,50))
        self.assertAlmostEqual(center.x(), base.x()+2)
        self.assertAlmostEqual(center.y(), base.y()+3)

    def test_manual_drag_escape_rolls_back_and_exits(self):
        layer = self.register()
        view = self.window.map_view
        view.fit_world()
        view.scale(12,12)
        view.centerOn(115,-42.5)
        self.app.processEvents()
        self.window.reference_move.setChecked(True)
        start = view.mapFromScene(QPointF(115,-42.5))
        before = self.window.editor.history_position
        QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(view.viewport(), start+QPoint(20,20))
        QTest.keyClick(view, Qt.Key.Key_Escape)
        QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=start+QPoint(20,20))
        self.assertFalse(self.window.reference_move.isChecked())
        self.assertEqual(self.window.editor.project.reference_layers[0], layer)
        self.assertEqual(self.window.editor.history_position, before)


if __name__ == '__main__':
    unittest.main()
