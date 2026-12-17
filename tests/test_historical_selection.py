"""Synthetic historical geometry only; independent temporary images and saves."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter
from PySide6.QtTest import QTest
from shapely.geometry import Polygon, MultiPolygon
from shapely.affinity import affine_transform

import test_region_mode as fixtures
from worldforge.boundary_extraction import ExtractionCandidate, ExtractionOptions
from worldforge.custom_geography import new_custom_project, feature_from_candidate
from worldforge.extraction_ui import effective_coefficients
from worldforge.georeferencing import ControlPoint, fit_affine
from worldforge.project import Editor


def rectangle(x, y, w, h):
    return Polygon([(x,y), (x+w,y), (x+w,y+h), (x,y+h)])


class HistoricalSelectionTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.RegionModeTests.setUpClass.__func__)

    def setUp(self):
        fixtures.RegionModeTests.setUp(self)
        self.window.region_mode_selector.setCurrentIndex(0)
        self.modern = self.window.editor
        self.cid = self.window.create_country('历史选择验收国家', '#365e9e')
        self.window._apply_edit(self.modern.assign('4', self.cid))
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.image_path = self.root / '合成历史图片.png'
        image = QImage(220, 180, QImage.Format.Format_RGB32)
        image.fill(QColor('#f0dfb4'))
        painter = QPainter(image)
        painter.fillRect(10, 120, 40, 40, QColor('#86b66a'))
        painter.fillRect(50, 120, 40, 40, QColor('#dca06b'))
        painter.fillRect(110, 140, 20, 20, QColor('#86b66a'))
        painter.fillRect(150, 140, 20, 20, QColor('#86b66a'))
        painter.fillRect(10, 40, 60, 60, QColor('#86b66a'))
        painter.fillRect(30, 60, 20, 20, QColor('#f0dfb4'))
        # Visible image-only colored area: never confirmed as vector geometry.
        painter.fillRect(110, 40, 70, 50, QColor('#b78bc9'))
        painter.end()
        assert image.save(str(self.image_path))
        reference = self.window.import_reference(self.image_path, year=1914)
        points = tuple(ControlPoint(x,y,x*.1-1,16-y*.1) for x,y in ((0,0),(220,0),(0,180),(220,180)))
        self.reference = replace(reference, opacity=1, stack='above', control_points=points,
                                 transform=fit_affine(points).coefficients)
        self.window.replace_reference(self.reference)
        target = new_custom_project('合成历史选择测试（非真实历史数据）', 1914)
        target.countries = dict(self.modern.project.countries)
        target.current_country_id = self.cid
        target.reference_layers = [self.reference]
        editor = Editor(target, ())
        shapes = [rectangle(0,0,4,4), rectangle(4,0,4,4),
                  MultiPolygon([rectangle(10,0,2,2), rectangle(14,0,2,2)]),
                  Polygon(rectangle(0,6,6,6).exterior.coords, [rectangle(2,8,2,2).exterior.coords])]
        features = []
        for name, shape in zip(('相邻西区','相邻东区','分离岛屿地区','带洞地区'), shapes):
            candidate = ExtractionCandidate(affine_transform(shape,[10,0,0,-10,10,160]), shape, 100, 1, 0, ())
            features.append(feature_from_candidate(candidate, target.dataset, self.reference,
                            [(20,140)], ExtractionOptions(), effective_coefficients(self.reference), name))
        editor.set_custom_features(tuple(features))
        self.window._activate_user_project(target, editor)
        self.key = self.window.active_geography
        self.ids = [f.feature_id for f in features]
        self.view.fitInView(QRectF(-2,-14,23,18), Qt.AspectRatioMode.KeepAspectRatio)
        self.window.country_panel.raise_()
        self.view.activateWindow()
        self.view.setFocus()
        self.app.processEvents()

    def tearDown(self):
        if self.window.extraction_dialog: self.window.extraction_dialog.close()
        for workspace in self.window.geographies.values(): workspace.editor.mark_saved()
        fixtures.RegionModeTests.tearDown(self)
        self.temp.cleanup()

    def click(self, x, y, modifiers=Qt.KeyboardModifier.NoModifier):
        QTest.mouseClick(self.view.viewport(), Qt.MouseButton.LeftButton, modifiers,
                        self.view.mapFromScene(QPointF(x,-y)))
        self.app.processEvents()

    def test_all_parts_holes_and_image_only_at_every_lod(self):
        for enabled,level in ((True,0),(True,1),(True,2),(False,2)):
            self.view.lod.enabled = enabled
            self.view.lod.policy.manual = level
            self.view.lod.scale_changed()
            self.view.sync_regions()
            for point, fid in zip(((2,2),(6,2),(11,1),(15,1),(1,7)),
                                  (self.ids[0],self.ids[1],self.ids[2],self.ids[2],self.ids[3])):
                self.click(*point)
                self.assertEqual(self.view.selected_ids, {fid}, (enabled,level,point))
                self.assertTrue(all(i.brush().color().name() == '#e6bc68' for i in self.view.feature_items[fid]))
            for point in ((3,9),(13,1),(12,9),(15,3)):
                self.click(*point)
                self.assertFalse(self.view.selected_ids, (enabled,level,point))

    def test_ctrl_shift_single_blank_and_escape_in_browse_and_select(self):
        for tool in ('browse','select'):
            self.window.country_panel.mode.setCurrentIndex(self.window.country_panel.mode.findData(tool))
            self.click(2,2)
            self.click(6,2,Qt.KeyboardModifier.ControlModifier)
            self.assertEqual(self.view.selected_ids, set(self.ids[:2]))
            self.click(11,1,Qt.KeyboardModifier.ShiftModifier)
            self.assertEqual(self.view.selected_ids, set(self.ids[:3]))
            self.click(15,1,Qt.KeyboardModifier.ShiftModifier)
            self.assertEqual(self.view.selected_ids, set(self.ids[:3]))
            self.click(2,2,Qt.KeyboardModifier.ControlModifier)
            self.assertEqual(self.view.selected_ids, set(self.ids[1:3]))
            self.click(12,9,Qt.KeyboardModifier.ControlModifier)
            self.assertEqual(self.view.selected_ids, set(self.ids[1:3]))
            self.assertIn('已选 2', self.window.historical_selection_info.text())
            QTest.keyClick(self.view,Qt.Key.Key_Escape)
            self.assertFalse(self.view.selected_ids)
            self.click(2,2)
            self.click(12,9)
            self.assertFalse(self.view.selected_ids)
            self.assertFalse(self.window.editor.project.ownership)

    def test_exact_hit_no_stroke_tolerance_or_bbox_false_positive(self):
        for x, fid in ((4-1e-7,self.ids[0]),(4+1e-7,self.ids[1])):
            self.assertEqual(self.view.feature_at(QPointF(x,-2)).feature_id,fid)
        self.assertIsNone(self.view.feature_at(QPointF(3,-9)))
        self.assertIsNone(self.view.feature_at(QPointF(13,-1)))
        for i in self.view.feature_items[self.ids[0]]: i.setOpacity(0)
        self.view.lod.enabled = False
        self.assertEqual(self.view.feature_at(QPointF(2,-2)).feature_id,self.ids[0])
        self.view.set_layer_visible('ADM1',False)
        self.assertIsNone(self.view.feature_at(QPointF(2,-2)))
        self.view.set_layer_visible('ADM1',True)

    def test_batch_transaction_save_reload_workspace_isolation(self):
        self.click(2,2)
        self.click(6,2,Qt.KeyboardModifier.ControlModifier)
        self.click(15,1,Qt.KeyboardModifier.ShiftModifier)
        editor = self.window.editor
        before = editor.history_position
        self.assertTrue(self.window.assign_selected())
        self.assertEqual(editor.history_position,before+1)
        expected = {fid:self.cid for fid in self.ids[:3]}
        self.assertEqual(editor.project.ownership,expected)
        self.window._apply_edit(editor.undo())
        self.assertFalse(editor.project.ownership)
        self.window._apply_edit(editor.redo())
        self.assertEqual(editor.project.ownership,expected)
        self.assertTrue(self.window.clear_selected())
        self.assertEqual(editor.history_position,before+2)
        self.assertFalse(editor.project.ownership)
        self.window._apply_edit(editor.undo())
        self.assertEqual(editor.project.ownership,expected)
        saved = self.root/'批量历史项目.json'
        self.assertTrue(self.window.save_project(saved))
        self.window.activate_geography('modern')
        self.assertEqual(self.window.editor.project.ownership,{'4':self.cid})
        self.assertEqual(self.view.feature_at(QPointF(13,-2)).feature_id,'4')
        self.modern.mark_saved()
        self.assertTrue(self.window.open_project(saved))
        self.assertEqual(self.window.editor.project.ownership,expected)
        self.click(1,7)
        self.click(6,2,Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.view.selected_ids,{self.ids[3],self.ids[1]})
        self.assertTrue(self.view.selected_ids.isdisjoint(self.modern.feature_ids))

    def test_hover_distinguishes_created_vector_image_and_readonly(self):
        for point, text in ((QPointF(2,-2),'已创建历史矢量'),
                            (QPointF(12,-9),'仅参考图片'),
                            (QPointF(24,-2),'只读背景')):
            self.window._historical_pointer(point)
            self.assertIn(text,self.window.historical_hover_info.text())
        self.assertIn('已创建 4',self.window.historical_selection_info.text())
        self.assertTrue(all(item.acceptedMouseButtons() == Qt.MouseButton.NoButton for item in self.view.references.items.values()))
        self.assertTrue(self.view.viewport().hasMouseTracking())
        local = QPointF(self.view.mapFromScene(QPointF(12,-9)))
        self.assertTrue(self.view.viewport().rect().contains(local.toPoint()))
        # Dispatch the viewport event explicitly: native OS cursor moves can be
        # coalesced across rapidly created/closed QA windows.
        event = QMouseEvent(QEvent.Type.MouseMove,local,
                            QPointF(self.view.viewport().mapToGlobal(local.toPoint())),
                            Qt.MouseButton.NoButton,Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier)
        self.app.sendEvent(self.view.viewport(),event)
        self.app.processEvents()
        self.assertIn('仅参考图片',self.window.historical_hover_info.text())

    def test_modified_clicks_do_not_paint_in_region_browse_mode(self):
        editor = self.window.editor
        self.window._apply_edit(editor.create_region('测试逻辑地区',self.ids[:2])[1])
        self.window.region_mode_selector.setCurrentIndex(1)
        self.click(2,2,Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.view.selected_ids,set(self.ids[:2]))
        self.assertFalse(editor.project.ownership)
        self.click(15,1,Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(self.view.selected_ids,set(self.ids[:3]))
        self.assertFalse(editor.project.ownership)

    def test_geometry_change_replaces_index_and_undo_restores_all_parts(self):
        first = self.view.layers['ADM1'].hit_index
        self.assertIsNotNone(first)
        editor = self.window.editor
        self.window._apply_edit(editor.set_custom_features(editor.project.custom_features[:3]))
        self.assertIsNone(self.view.feature_at(QPointF(1,-7)))
        self.assertIsNot(first,self.view.layers['ADM1'].hit_index)
        self.assertIn('已创建 3',self.window.historical_selection_info.text())
        self.window._apply_edit(editor.undo())
        self.click(1,7)
        self.assertEqual(self.view.selected_ids,{self.ids[3]})
        self.assertIn('已创建 4',self.window.historical_selection_info.text())
        index = self.view.layers['ADM1'].hit_index
        self.click(15,1,Qt.KeyboardModifier.ShiftModifier)
        self.assertIs(self.view.layers['ADM1'].hit_index,index)

    def test_reference_micro_adjustment_keeps_its_explicit_click_mode(self):
        self.view.cancel_selection()
        self.window.reference_list.setCurrentRow(0)
        self.window.reference_move.setChecked(True)
        self.assertIn('自由微调',self.window.historical_hover_info.text())
        self.click(2,2)
        self.assertFalse(self.view.selected_ids)
        self.window.reference_move.setChecked(False)
        self.click(2,2)
        self.click(6,2,Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.view.selected_ids,set(self.ids[:2]))
