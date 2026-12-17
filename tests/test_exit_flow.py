import unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtWidgets import QMessageBox
import test_freehand_ui as fixtures
from worldforge.storage import ProjectError,load_project

class ExitFlowTests(unittest.TestCase):
    setUpClass=classmethod(fixtures.FreehandUI.setUpClass.__func__)
    setUp=fixtures.FreehandUI.setUp
    tearDown=fixtures.FreehandUI.tearDown
    def test_cancel_preserves_both_editors_and_scene(self):
        editor=self.w.editor;scene=self.v.scene()
        with patch.object(self.w,'activate_geography',side_effect=AssertionError('exit must not switch scenes')),patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Cancel) as ask:
            self.assertFalse(self.w._confirm_geography_workspaces())
        self.assertEqual(ask.call_count,1);self.assertIs(self.w.editor,editor);self.assertIs(self.v.scene(),scene)
        self.assertTrue(self.original.dirty);self.assertTrue(editor.dirty)
    def test_discard_one_prompt_without_scene_activation(self):
        with patch.object(self.w,'activate_geography',side_effect=AssertionError('scene switch')),patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Discard) as ask:
            self.assertTrue(self.w._confirm_geography_workspaces())
        self.assertEqual(ask.call_count,1)
        self.assertTrue(self.original.dirty);self.assertTrue(self.w.editor.dirty)
    def test_save_all_preserves_both_states_and_clean_exit_no_second_prompt(self):
        from PySide6.QtWidgets import QFileDialog
        editor=self.w.editor
        def filename(*args,**kw):return (str(Path(self.temp.name)/('source.json' if '独立' in args[1] else 'cow.json')),'')
        with patch.object(self.w,'activate_geography',side_effect=AssertionError('scene switch')),patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Save) as ask,patch.object(QFileDialog,'getSaveFileName',side_effect=filename):
            self.assertTrue(self.w._confirm_geography_workspaces());self.assertTrue(self.w._confirm_geography_workspaces())
        self.assertEqual(ask.call_count,1);self.assertIs(self.w.editor,editor)
        self.assertFalse(self.original.dirty);self.assertFalse(editor.dirty)
        from worldforge.workspace_container import decode
        states,active=decode(self.w.container_path.read_bytes())
        self.assertEqual(set(states),set(self.w.geographies))
        for key,project in states.items():self.assertEqual(project.ownership,self.w.geographies[key].editor.project.ownership)
    def test_failed_inactive_save_keeps_exit_cancelled_and_dirty(self):
        from PySide6.QtWidgets import QFileDialog
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Save),patch.object(QFileDialog,'getSaveFileName',return_value=(str(Path(self.temp.name)/'bad.json'),'')),patch('worldforge.workspace_container.save',side_effect=ProjectError('test failure')),patch.object(QMessageBox,'critical'):
            self.assertFalse(self.w._confirm_geography_workspaces())
        self.assertTrue(self.original.dirty);self.assertTrue(self.w.editor.dirty)

    def test_container_opens_once_restores_conflicts_and_region_geometry(self):
        from worldforge.container_ui import save_container
        from worldforge.freehand import plan_cut,commit_cut
        editor=self.w.editor;dataset=editor.project.dataset
        plan=plan_cut(editor.project.custom_features,((-1,2),(9,2)),dataset,editor.project.cow)
        self.w._apply_edit(commit_cut(editor,plan))
        expected=editor.project.custom_features;owners=dict(editor.project.ownership)
        path=Path(self.temp.name)/'session.json';self.assertTrue(save_container(self.w,path))
        self.assertTrue(self.w.open_project(path));self.assertEqual(self.w.editor.project.custom_features,expected)
        self.assertEqual(self.w.editor.project.ownership,owners)
        self.assertEqual(self.w.geographies['modern'].editor.project.ownership,self.original.project.ownership)
        self.assertTrue(self.w.editor.project.regions)
        with patch.object(QMessageBox,'question') as ask:self.assertTrue(self.w._confirm_geography_workspaces())
        ask.assert_not_called()
    def test_failed_container_atomic_replace_marks_neither_editor_saved(self):
        from worldforge.container_ui import save_container
        with patch('worldforge.workspace_container.os.replace',side_effect=OSError('disk test')),patch.object(QMessageBox,'critical'):
            self.assertFalse(save_container(self.w,Path(self.temp.name)/'new-container.json'))
        self.assertTrue(self.original.dirty);self.assertTrue(self.w.editor.dirty)
        self.assertFalse((Path(self.temp.name)/'new-container.json').exists())
    def test_container_rejects_overwriting_original_or_corrupt_inner_state(self):
        from worldforge.container_ui import save_container
        from worldforge.workspace_container import encode,decode
        from worldforge.storage import _canonical
        import json,hashlib
        original=Path(self.temp.name)/'original.json';original.write_text('keep me')
        with patch.object(QMessageBox,'critical'):self.assertFalse(save_container(self.w,original))
        self.assertEqual(original.read_text(),'keep me')
        raw=json.loads(encode({k:ws.editor.project for k,ws in self.w.geographies.items()},self.w.active_geography))
        raw['payload']['states'][0]['project']['sha256']='0'*64
        raw['sha256']=hashlib.sha256(_canonical(raw['payload'])).hexdigest()
        with self.assertRaises(ProjectError):decode(json.dumps(raw).encode())

    def test_update_failure_preserves_existing_container_and_clean_markers(self):
        from worldforge.container_ui import save_container
        path=Path(self.temp.name)/'session.json';self.assertTrue(save_container(self.w,path));before=path.read_bytes()
        self.w.create_country('后续编辑','#345678')
        with patch('worldforge.workspace_container.os.replace',side_effect=OSError('failure')),patch.object(QMessageBox,'critical'):
            self.assertFalse(save_container(self.w,path))
        self.assertEqual(path.read_bytes(),before);self.assertTrue(self.w.editor.dirty)
    def test_equal_states_migrate_without_overwriting_container(self):
        from worldforge.container_ui import save_container
        from worldforge.app import MainWindow
        from worldforge.loader import GeoJSONSource
        from PySide6.QtTest import QTest
        from time import perf_counter
        path=Path(self.temp.name)/'session.json';self.assertTrue(save_container(self.w,path))
        other=MainWindow(fixtures.Source(()),GeoJSONSource(self.w.worker.source.path,1));other.show()
        try:
            t=perf_counter()
            while not other._is_editor_ready() and perf_counter()-t<10:self.app.processEvents();QTest.qWait(2)
            before=path.read_bytes()
            with patch('PySide6.QtWidgets.QInputDialog.getItem',side_effect=AssertionError('equal states')):
                self.assertTrue(other.open_project(path))
            self.assertEqual(set(other.geographies),{'modern'})
            self.assertEqual(other.editor.project.ownership,self.original.project.ownership)
            self.assertTrue(other.editor.dirty)
            self.assertIsNone(other.project_path)
            with patch.object(QMessageBox,'critical'):
                self.assertFalse(other.save_project(path))
            self.assertEqual(path.read_bytes(),before)
        finally:
            for ws in other.geographies.values():ws.editor.mark_saved()
            other.close();self.app.processEvents()
    def test_existing_container_update_backup_and_stale_token(self):
        from worldforge.container_ui import save_container
        from worldforge.workspace_container import decode
        path=Path(self.temp.name)/'session.json';self.assertTrue(save_container(self.w,path));before=path.read_bytes()
        self.w.create_country('新增国家','#789abc');self.assertTrue(save_container(self.w,path))
        self.assertEqual(path.with_name(path.name+'.bak').read_bytes(),before)
        states,_=decode(path.read_bytes());self.assertEqual(states[self.w.active_geography].countries,self.w.editor.project.countries)
        path.write_bytes(path.read_bytes()+b' ')
        self.w.create_country('再改','#abcdef')
        with patch.object(QMessageBox,'critical'):self.assertFalse(save_container(self.w,path))
        self.assertTrue(self.w.editor.dirty)

    def test_cancel_window_exit_keeps_unconfirmed_cut_preview(self):
        self.d.points=((-1,2),(9,2));self.d.preview();self.assertIsNotNone(self.d.plan)
        before=self.w.editor.project.custom_features
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Cancel):self.w.close()
        self.assertTrue(self.w.isVisible());self.assertIs(self.w.freehand_dialog,self.d)
        self.assertIsNotNone(self.d.plan);self.assertIs(self.w.editor.project.custom_features,before)
