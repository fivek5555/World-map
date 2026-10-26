"""Full opt-in extraction workflow with temporary synthetic raster/project files."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPointF, Qt, QRectF
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox
from worldforge.extraction_ui import effective_coefficients
from worldforge.georeferencing import ControlPoint, fit_affine
from worldforge.reference_view import reference_transform
from worldforge.storage import load_project, save_project
from worldforge.app import MainWindow
import test_region_mode as fixtures


class ExtractionUITests(unittest.TestCase):
    setUpClass = classmethod(fixtures.RegionModeTests.setUpClass.__func__)

    def setUp(self):
        fixtures.RegionModeTests.setUp(self)
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.image_path = self.root / '中文历史示意图.png'
        image = QImage(200, 150, QImage.Format.Format_RGB32)
        image.fill(QColor('#f5f5f5'))
        painter = QPainter(image)
        painter.fillRect(30, 25, 120, 95, QColor('#64aa5a'))
        painter.end()
        self.assertTrue(image.save(str(self.image_path)))
        self.digest = hashlib.sha256(self.image_path.read_bytes()).hexdigest()
        self.cid = self.window.create_country('原工作区国家', '#124466')
        self.window._apply_edit(self.window.editor.assign('0', self.cid))
        self.layer = self.window.import_reference(self.image_path, year=1914)
        points = tuple(ControlPoint(x, y, x * .05, 8 - y * .05)
                       for x, y in ((0, 0), (200, 0), (0, 150), (200, 150)))
        self.layer = replace(self.layer, control_points=points, transform=fit_affine(points).coefficients)
        self.window.replace_reference(self.layer)
        self.window.reference_list.setCurrentRow(0)
        self.modern = self.window.editor
        self.modern_features = self.view.layers['ADM1'].features

    def tearDown(self):
        if self.window.extraction_dialog: self.window.extraction_dialog.close()
        for workspace in self.window.geographies.values(): workspace.editor.mark_saved()
        fixtures.RegionModeTests.tearDown(self)
        self.temp.cleanup()

    def preview(self):
        dialog = self.window.open_extraction_dialog()
        self.assertIsNotNone(dialog)
        self.app.processEvents()
        point = reference_transform(self.window.selected_reference()).map(QPointF(60, 60))
        QTest.mouseClick(self.view.viewport(), Qt.MouseButton.LeftButton,
                        pos=self.view.mapFromScene(point))
        self.assertIsNotNone(dialog.candidate, dialog.status.text())
        self.assertTrue(dialog.confirm.isEnabled())
        return dialog

    def test_preview_cancel_does_not_edit_modern_or_capture_navigation(self):
        before = dict(self.modern.project.ownership)
        dialog = self.preview()
        self.assertIs(self.window.editor, self.modern)
        self.assertEqual(self.modern.project.ownership, before)
        self.assertEqual(dialog.preview.acceptedMouseButtons(), Qt.MouseButton.NoButton)
        dialog.tolerance.setValue(25)
        self.assertIsNone(dialog.candidate)
        self.assertFalse(dialog.confirm.isEnabled())
        dialog.reject()
        self.assertEqual(self.window.active_geography, 'modern')
        self.assertEqual(self.modern.project.ownership, before)
        self.assertIsNone(self.window.extraction_dialog)

    def test_confirm_edit_undo_save_reopen_and_modern_isolation(self):
        dialog = self.preview()
        dialog.name.setText('独立历史地块')
        dialog.commit()
        self.assertIsNone(self.window.extraction_dialog)
        fid = self.window.last_extracted_id
        key = self.window.active_geography
        self.assertNotEqual(key, 'modern')
        self.assertEqual(set(self.view.layers['ADM1'].features), {fid})
        feature = self.view.feature_at(reference_transform(self.layer).map(QPointF(60, 60)))
        self.assertEqual(feature.feature_id, fid)
        self.assertEqual(self.modern.project.ownership, {'0': self.cid})
        self.window._apply_edit(self.window.editor.assign(fid, self.cid))
        self.window._apply_edit(self.window.editor.undo())
        self.assertFalse(self.window.editor.project.ownership)
        self.window._apply_edit(self.window.editor.redo())
        self.window.rename_custom_feature(fid, '重命名地区')
        self.window._apply_edit(self.window.editor.create_region('历史分组', [fid])[1])
        saved = self.root / '内嵌历史项目.json'
        self.assertTrue(self.window.save_project(saved))
        self.assertEqual(json.loads(saved.read_text(encoding='utf-8'))['schema_version'], 6)
        self.modern.mark_saved()
        self.window.activate_geography('modern')
        self.assertEqual(set(self.view.layers['ADM1'].features), set(self.modern_features))
        self.assertTrue(self.window.open_project(saved))
        self.assertEqual(self.window.editor.project.ownership[fid], self.cid)
        self.assertEqual(self.view.layers['ADM1'].features[fid].name, '重命名地区')
        self.assertEqual(len(self.window.editor.project.regions), 1)
        self.assertTrue(self.view.references.items)
        self.assertEqual(hashlib.sha256(self.image_path.read_bytes()).hexdigest(), self.digest)

    def test_creation_undo_redo_refreshes_only_custom_layer(self):
        self.preview().commit()
        fid = self.window.last_extracted_id
        self.window._apply_edit(self.window.editor.undo())
        self.assertFalse(self.view.layers['ADM1'].features)
        self.assertEqual(self.modern.project.ownership, {'0': self.cid})
        self.window._apply_edit(self.window.editor.redo())
        self.assertIn(fid, self.view.layers['ADM1'].features)

    def test_adjusted_registration_and_inverse_seed_are_consistent(self):
        self.layer = replace(self.layer, adjustment=(1, -.4, 17, 1.2))
        self.window.replace_reference(self.layer)
        dialog = self.preview()
        pixel = dialog.candidate.pixel_geometry.exterior.coords[0]
        scene = reference_transform(self.layer).map(QPointF(*pixel))
        geo = dialog.candidate.geography.exterior.coords[0]
        self.assertAlmostEqual(geo[0], scene.x(), places=9)
        self.assertAlmostEqual(geo[1], -scene.y(), places=9)
        self.assertAlmostEqual(dialog.seeds[0][0], 60, delta=1)
        self.assertAlmostEqual(dialog.seeds[0][1], 60, delta=1)
        self.window.replace_reference(replace(self.layer, adjustment=(2, -.4, 17, 1.2)))
        self.assertIsNone(self.window.extraction_dialog)

    def test_missing_reference_does_not_discard_embedded_geometry(self):
        self.preview().commit()
        fid = self.window.last_extracted_id
        path = self.root / 'missing.json'
        self.assertTrue(self.window.save_project(path))
        self.image_path.unlink()
        self.assertTrue(self.window.open_project(path))
        self.assertIn(fid, self.window.editor.feature_ids)
        self.assertFalse(self.view.references.items)
        self.window._apply_edit(self.window.editor.assign(fid, self.cid))
        self.assertEqual(self.window.editor.project.ownership[fid], self.cid)

    def test_garbled_old_path_recovers_only_by_unique_hash_without_writing_source(self):
        path = self.root / '旧项目.json'
        self.modern.project.reference_layers = [replace(self.layer, image_path=str(self.root / '\ufffd乱码.png'))]
        save_project(path, self.modern.project)
        raw = path.read_bytes()
        restored, _ = load_project(path, self.modern.project.dataset, self.modern.feature_ids)
        self.assertEqual(Path(restored.reference_layers[0].image_path), self.image_path)
        self.assertEqual(path.read_bytes(), raw)
        # Two matching files are ambiguous: never choose a guessed filename.
        other = self.root / '另一个副本.png'
        other.write_bytes(self.image_path.read_bytes())
        restored, _ = load_project(path, self.modern.project.dataset, self.modern.feature_ids)
        self.assertIn('\ufffd', restored.reference_layers[0].image_path)

    def test_reopen_in_fresh_window_without_external_historical_dataset(self):
        self.preview().commit()
        fid = self.window.last_extracted_id
        self.window._apply_edit(self.window.editor.assign(fid, self.cid))
        path = self.root / '全新窗口重开.json'
        self.assertTrue(self.window.save_project(path))
        other = MainWindow(fixtures.Source(()), fixtures.Source(tuple(self.modern_features.values())))
        other.show()
        try:
            from time import perf_counter
            start = perf_counter()
            while not other._is_editor_ready() and perf_counter() - start < 5: self.app.processEvents()
            self.assertTrue(other.open_project(path))
            self.assertEqual(set(other.map_view.layers['ADM1'].features), {fid})
            self.assertEqual(other.editor.project.ownership[fid], self.cid)
            self.assertTrue(other.geography_editable)
            self.assertNotIn(other.active_geography, other.historical_registry.entries)
        finally:
            for workspace in other.geographies.values(): workspace.editor.mark_saved()
            other.editor.mark_saved()
            other.close()

    def test_hidden_dirty_custom_workspace_cannot_be_overwritten_by_open(self):
        self.preview().commit()
        fid = self.window.last_extracted_id
        path = self.root / '保护历史编辑.json'
        self.assertTrue(self.window.save_project(path))
        self.window.rename_custom_feature(fid, '未保存的名称')
        key, hidden = self.window.active_geography, self.window.editor
        self.modern.mark_saved()
        self.window.activate_geography('modern')
        with patch.object(QMessageBox, 'critical', return_value=QMessageBox.StandardButton.Ok):
            self.assertFalse(self.window.open_project(path))
        self.assertIs(self.window.geographies[key].editor, hidden)
        self.assertEqual(hidden.project.custom_features[0].name, '未保存的名称')

    def test_readonly_modern_background_survives_every_lod_and_visibility(self):
        self.preview().commit()
        fid = self.window.last_extracted_id
        inside = reference_transform(self.layer).map(QPointF(60, 60))
        background = self.view.context.items['modern']
        paths = [item.path() for item in background]
        for level in (0, 1, 2):
            self.view.lod.policy.manual = level
            self.view.lod.scale_changed()
            self.view.lod.sync()
            self.assertTrue(all(i.isVisible() == (level == 2) and i.opacity() == 1 for i in background))
            self.assertEqual(self.view.context.details['modern']['coast'].isVisible(),level<2)
            self.assertEqual(self.view.feature_at(inside).feature_id, fid)
            self.assertIsNone(self.view.feature_at(QPointF(13, -2)))
            self.assertTrue(all(i.acceptedMouseButtons() == Qt.MouseButton.NoButton for i in background))
        self.window.context_actions['modern'].setChecked(False)
        self.assertTrue(all(not i.isVisible() for i in background))
        self.window.context_actions['modern'].setChecked(True)
        self.assertEqual([i.path() for i in background], paths)
        self.assertEqual(self.modern.project.ownership, {'0': self.cid})

    def test_opaque_above_raster_cannot_cover_custom_vector_or_export(self):
        self.layer = replace(self.layer, opacity=1, stack='above')
        self.window.replace_reference(self.layer)
        self.preview().commit()
        fid = self.window.last_extracted_id
        self.window._apply_edit(self.window.editor.assign(fid, self.cid))
        raster = self.view.references.items[self.layer.layer_id]
        self.assertLess(raster.zValue(), min(i.zValue() for i in self.view.context.items['modern'] if i.pen().style() != Qt.PenStyle.NoPen))
        self.assertLess(raster.zValue(), self.view.layers['ADM1'].items[fid][0].zValue())
        from worldforge.map_export import render_map
        source = QRectF(0, -8, 10, 8)
        for mode in ('administrative', 'political'):
            self.view.set_display_mode(mode)
            for enabled, level in ((True, 0), (True, 1), (True, 2), (False, 2)):
                self.view.lod.enabled = enabled
                self.view.lod.policy.manual = level
                self.view.lod.scale_changed()
                self.view.lod.sync()
                image = render_map(self.view, source, 500)
                self.assertEqual(image.pixelColor(150, 150).name(), '#124466', (mode, enabled, level))
                self.assertEqual(self.view.feature_at(QPointF(3, -5)).feature_id, fid)

    def test_edit_workspace_switch_preserves_readonly_historical_and_histories(self):
        self.preview().commit()
        fid = self.window.last_extracted_id
        key = self.window.active_geography
        editor = self.window.editor
        self.window._apply_edit(editor.assign(fid, self.cid))
        self.window.activate_geography('modern')
        self.assertIs(self.window.editor, self.modern)
        self.assertTrue(all(i.isVisible() for i in self.view.context.items['historical']))
        self.assertEqual(self.view.feature_at(QPointF(13, -2)).feature_id, '4')
        self.window._apply_edit(self.modern.assign('4', self.cid))
        self.window.activate_geography(key)
        self.assertIs(self.window.editor, editor)
        self.window._apply_edit(editor.undo())
        self.assertNotIn(fid, editor.project.ownership)
        self.window._apply_edit(editor.redo())
        self.assertEqual(editor.project.ownership[fid], self.cid)
        self.assertEqual(self.modern.project.ownership, {'0': self.cid, '4': self.cid})
        self.assertTrue(all(i.isVisible() for i in self.view.context.items['modern']))

    def test_independent_visibility_roundtrip_and_old_defaults(self):
        self.preview().commit()
        fid = self.window.last_extracted_id
        self.window.context_actions['modern'].setChecked(False)
        self.window.context_actions['historical'].setChecked(False)
        self.assertIsNone(self.view.feature_at(QPointF(3, -5)))
        path = self.root / 'layer-visibility.json'
        self.assertTrue(self.window.save_project(path))
        project, _ = load_project(path, None, None)
        self.assertEqual(project.context_visibility, {'modern': False, 'historical': False})
        self.assertTrue(self.window.open_project(path))
        self.assertFalse(self.view.layers['ADM1'].visible)
        self.assertFalse(any(i.isVisible() for i in self.view.context.items['modern']))
        self.window.context_actions['historical'].setChecked(True)
        self.assertEqual(self.view.feature_at(QPointF(3, -5)).feature_id, fid)
        self.window.context_actions['modern'].setChecked(True)
        self.assertTrue(all(i.isVisible() for i in self.view.context.items['modern']))

    def test_readonly_backdrop_not_lost_by_geometry_undo_or_reference_hide(self):
        self.preview().commit()
        items = tuple(self.view.context.items['modern'])
        self.window._apply_edit(self.window.editor.undo())
        self.assertEqual(tuple(self.view.context.items['modern']), items)
        self.assertTrue(all(i.isVisible() for i in items))
        self.window._apply_edit(self.window.editor.redo())
        self.window.replace_reference(replace(self.window.selected_reference(), visible=False))
        self.assertTrue(all(i.isVisible() for i in items))
        self.assertTrue(self.view.layers['ADM1'].visible)
        self.assertEqual(len(self.modern.feature_ids), 5)

    def exercise_complete_workflow(self, output_dir=None):
        """Actual raster extraction of two units, an island and an inner ring."""
        destination = Path(output_dir) if output_dir is not None else self.root
        image_path = destination / 'acceptance-raster.png'
        self.assertFalse(image_path.exists())
        image = QImage(320,220,QImage.Format.Format_RGB32)
        image.fill(QColor('#eee6d6'))
        painter = QPainter(image)
        painter.fillRect(30,40,90,100,QColor('#d18b65'))
        painter.fillRect(55,75,20,25,QColor('#eee6d6'))  # genuine inner ring
        painter.fillRect(40,55,4,4,QColor('#292929'))  # small text-like mark
        painter.fillRect(150,40,100,100,QColor('#6bac78'))
        painter.fillRect(270,55,25,35,QColor('#6bac78'))  # explicit island seed
        painter.fillRect(145,170,70,30,QColor('#a885c3'))  # image-only region
        painter.end()
        self.assertTrue(image.save(str(image_path)))
        original_sha = hashlib.sha256(image_path.read_bytes()).hexdigest()
        reference = self.window.import_reference(image_path,year=1914)
        points = tuple(ControlPoint(x,y,5+x*.05,60-y*.05)
                       for x,y in ((0,0),(320,0),(0,220),(320,220)))
        reference = replace(reference,control_points=points,transform=fit_affine(points).coefficients,
                            opacity=.7,stack='above')
        self.window._apply_edit(self.window.editor.set_reference_layers([reference]))
        self.window.reference_list.setCurrentRow(0)
        self.window.nudge_reference(dx=.6,dy=-.45,angle=7,factor=1.04)
        reference = self.window.selected_reference()
        self.assertEqual(reference.adjustment,(.6,-.45,7,1.04))
        transform = reference_transform(reference)
        self.window.region_mode_selector.setCurrentIndex(0)
        self.window.country_panel.mode.setCurrentIndex(0)
        self.window.resize(1900,1000)
        self.app.processEvents()
        self.view.fitInView(self.view.references.items[reference.layer_id].sceneBoundingRect().adjusted(-1,-1,1,1),
                            Qt.AspectRatioMode.KeepAspectRatio)

        def click_pixel(x,y,modifiers=Qt.KeyboardModifier.NoModifier):
            point = transform.map(QPointF(x,y))
            QTest.mouseClick(self.view.viewport(),Qt.MouseButton.LeftButton,modifiers,
                            self.view.mapFromScene(point))
            self.app.processEvents()

        ids=[]
        for name,seeds in (('闭合地区（带内环）',((85,110),)),
                           ('分离地区及岛屿',((185,100),(280,65)))):
            dialog = self.window.open_extraction_dialog()
            self.assertIsNotNone(dialog)
            dialog.name.setText(name)
            dialog.closing.setValue(0)
            dialog.simplify.setValue(.25)
            self.app.processEvents()
            for index,seed in enumerate(seeds):
                if index: dialog.add_island.setChecked(True)
                click_pixel(*seed)
            self.assertIsNotNone(dialog.candidate,dialog.status.text())
            self.assertTrue(dialog.preview.isVisible())
            self.assertEqual(dialog.candidate.components,len(seeds))
            if output_dir is not None:
                self.assertTrue(self.window.grab().save(str(destination/f'preview-{len(ids)+1}.png')))
            dialog.confirm.click()
            self.assertIsNone(self.window.extraction_dialog)
            ids.append(self.window.last_extracted_id)
        self.assertEqual(len(self.window.editor.feature_ids),2)
        self.assertEqual(len(self.window.editor.project.custom_features[0].polygons[0]),2)
        self.assertEqual(len(self.window.editor.project.custom_features[1].polygons),2)
        self.assertIsNone(self.view.feature_at(transform.map(QPointF(65,85))))
        self.assertIsNone(self.view.feature_at(transform.map(QPointF(180,185))))
        click_pixel(280,65)
        self.assertEqual(self.view.selected_ids,{ids[1]})
        click_pixel(85,110)
        click_pixel(185,100,Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.view.selected_ids,set(ids))
        click_pixel(85,110,Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.view.selected_ids,{ids[1]})
        click_pixel(85,110,Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(self.view.selected_ids,set(ids))
        if output_dir is not None:
            self.assertTrue(self.window.grab().save(str(destination/'multiple-extracted-selected.png')))
        editor=self.window.editor
        before=editor.history_position
        self.assertTrue(self.window.assign_selected())
        self.assertEqual(editor.history_position,before+1)
        expected={fid:self.cid for fid in ids}
        self.assertEqual(editor.project.ownership,expected)
        self.window._apply_edit(editor.undo())
        self.assertFalse(editor.project.ownership)
        self.window._apply_edit(editor.redo())
        self.assertEqual(editor.project.ownership,expected)
        shapes=editor.project.custom_features
        dataset=editor.project.dataset
        saved=destination/'acceptance-project.json'
        self.assertTrue(self.window.save_project(saved))
        modern_ownership=dict(self.modern.project.ownership)
        self.modern.mark_saved()  # only the independent in-memory fixture
        self.window.activate_geography('modern')
        self.assertEqual(self.window.editor.project.ownership,modern_ownership)
        self.assertTrue(self.window.open_project(saved))
        self.assertEqual(self.window.editor.project.custom_features,shapes)
        self.assertEqual(self.window.editor.project.dataset,dataset)
        self.assertEqual(self.window.editor.project.ownership,expected)
        self.assertEqual(self.window.selected_reference(),reference)
        self.assertEqual(self.view.references.items[reference.layer_id].transform(),transform)
        for x,y,fid in ((85,110,ids[0]),(185,100,ids[1]),(280,65,ids[1])):
            self.assertEqual(self.view.feature_at(transform.map(QPointF(x,y))).feature_id,fid)
        self.view.cancel_selection()
        if output_dir is not None:
            self.assertTrue(self.window.grab().save(str(destination/'reopened-complete-project.png')))
            self.view.export_png(destination/'accepted-map.png',1400)
        # Missing paths are explicit and may not discard embedded geography.
        self.window.replace_reference(replace(reference,image_path=str(destination/'missing-image.png')))
        missing=destination/'missing-image-project.json'
        self.assertTrue(self.window.save_project(missing))
        self.assertTrue(self.window.open_project(missing))
        self.assertEqual(self.window.editor.project.custom_features,shapes)
        self.assertEqual(self.window.editor.project.ownership,expected)
        self.assertIn('图片缺失',self.view.references.status[reference.layer_id])
        with self.assertRaisesRegex(ValueError,'参考图片缺失'):
            self.view.render_map_image(800)
        self.window.replace_reference(reference)
        self.assertEqual(hashlib.sha256(image_path.read_bytes()).hexdigest(),original_sha)
        return {'features':2,'polygon_parts':3,'inner_rings':1,'registered_control_points':4,
                'manual_adjustment':reference.adjustment,'dataset_sha256':dataset.sha256,
                'multi_assign_atomic_undo_redo':True,'all_coordinates_and_reference_restored':True,
                'image_only_region_not_selectable':True,'missing_image_explicit_geometry_preserved':True,
                'raw_image_unchanged':True,'project':str(saved)}

    def test_multiple_actual_extractions_with_adjustment_roundtrip_and_missing_image(self):
        self.exercise_complete_workflow()
