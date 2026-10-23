"""Use the existing real-geometry UI fixture with temporary project saves."""
from pathlib import Path
from unittest.mock import patch
from PySide6.QtWidgets import QMessageBox
import unittest
import test_reference_ui as fixtures


class RegionUITests(unittest.TestCase):
    setUpClass = classmethod(fixtures.ReferenceUITests.setUpClass.__func__)
    setUp = fixtures.ReferenceUITests.setUp
    tearDown = fixtures.ReferenceUITests.tearDown
    register = fixtures.ReferenceUITests.register
    # Inherit fixture setup only; region-specific tests also exercise v0.7 coexistence.
    def test_region_creation_selection_assignment_delete_and_reopen(self):
        self.register()
        window = self.window
        fid = self.features[0].feature_id
        window.map_view.set_selection([fid])
        with patch('worldforge.region_ui.QInputDialog.getText', return_value=('自定义地区', True)):
            window._create_region_dialog()
        self.assertEqual(window.region_list.count(), 1)
        region = window.current_region()
        country = window.create_country('甲', '#123456')
        window.assign_current_region()
        self.assertEqual(window.editor.project.ownership[fid], country)
        window.select_region()
        self.assertEqual(window.map_view.selected_ids, {fid})
        path = self.root/'regions.json'
        self.assertTrue(window.save_project(path))
        self.assertTrue(window.new_project())
        self.assertEqual(window.region_list.count(), 0)
        self.assertTrue(window.open_project(path))
        self.assertEqual(window.current_region(), region)
        self.assertEqual(len(window.editor.project.reference_layers), 1)
        with patch('worldforge.region_ui.QMessageBox.question', return_value=QMessageBox.StandardButton.Yes):
            window._delete_region_dialog()
        self.assertEqual(window.editor.project.ownership[fid], country)
        window._apply_edit(window.editor.undo())
        self.assertEqual(window.region_list.count(), 1)

    def test_workspaces_keep_separate_region_sets(self):
        window = self.window
        key, event = window.editor.create_region('现代分组', [self.features[0].feature_id])
        window._apply_edit(event)
        window.activate_registered_dataset('histogis-1914-provinces')
        self.assertEqual(window.region_list.count(), 0)
        ids = list(window.editor.feature_ids)[:2]
        other, event = window.editor.create_region('历史分组', ids)
        window._apply_edit(event)
        window.activate_geography('modern')
        self.assertEqual(set(window.editor.project.regions), {key})
        self.assertEqual(window.region_list.count(), 1)
