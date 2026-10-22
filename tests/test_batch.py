"""Atomic batch/stroke domain behavior and v0.3 save compatibility."""
from pathlib import Path
import tempfile
import unittest

from worldforge.project import DatasetRef,Editor,Project
from worldforge.storage import load_project,save_project
from worldforge.loader import ADM1_PATH,load_geojson


class BatchDomainTests(unittest.TestCase):
    def setUp(self):
        self.editor=Editor(Project(),{'p1','p2','p3'})
        self.a,_=self.editor.create_country('甲国','#112233')
        self.b,_=self.editor.create_country('乙国','#445566')
        self.editor.assign('p1',self.a)
        self.editor.assign('p2',self.b)
        self.editor.mark_saved()

    def test_batch_transfer_clear_and_single_step_undo(self):
        editor=self.editor
        position=editor.history_position
        event=editor.assign_many(['p1','p2','p3','p2'],self.a)
        self.assertEqual(event.feature_ids,frozenset({'p2','p3'}))
        self.assertEqual(editor.history_position,position+1)
        self.assertEqual(editor.project.ownership,dict.fromkeys(['p1','p2','p3'],self.a))
        editor.undo()
        self.assertEqual(editor.project.ownership,{'p1':self.a,'p2':self.b})
        self.assertFalse(editor.dirty)
        editor.redo()
        editor.assign_many(['p1','p2','p3'],None)
        self.assertFalse(editor.project.ownership)
        editor.undo()
        self.assertEqual(len(editor.project.ownership),3)

    def test_invalid_batch_is_rejected_before_any_mutation(self):
        editor=self.editor
        before=dict(editor.project.ownership)
        position=editor.history_position
        with self.assertRaises(ValueError):
            editor.assign_many(['p1','invalid'],self.b)
        with self.assertRaises(ValueError):
            editor.assign_many(['p1'],'invalid country')
        self.assertEqual(editor.project.ownership,before)
        self.assertEqual(editor.history_position,position)

    def test_continuous_stroke_deduplicates_and_records_once(self):
        editor=self.editor
        position=editor.history_position
        editor.begin_stroke(self.a)
        for fid in ['p1','p2','p3','p2','p1','p3']:
            editor.paint(fid)
        self.assertEqual(editor.history_position,position)
        self.assertTrue(editor.dirty)
        self.assertFalse(editor.can_undo)
        editor.commit_stroke()
        self.assertEqual(editor.history_position,position+1)
        editor.undo()
        self.assertEqual(editor.project.ownership,{'p1':self.a,'p2':self.b})
        editor.redo()
        self.assertEqual(editor.project.counts()[self.a],3)

    def test_eraser_stroke_cancel_and_noop_do_not_damage_history(self):
        editor=self.editor
        editor.assign_many(['p1','p2','p3'],self.a)
        editor.undo()
        position=editor.history_position
        editor.begin_stroke(None)
        for fid in ['p1','p2','p3','p2']:
            editor.paint(fid)
        self.assertFalse(editor.project.ownership)
        editor.cancel_stroke()
        self.assertEqual(editor.project.ownership,{'p1':self.a,'p2':self.b})
        self.assertEqual(editor.history_position,position)
        self.assertTrue(editor.can_redo)
        editor.begin_stroke(self.a)
        editor.paint('p1')
        editor.commit_stroke()
        self.assertEqual(editor.history_position,position)
        self.assertTrue(editor.can_redo)
        editor.begin_stroke(None)
        editor.paint('p1')
        editor.paint('p2')
        editor.commit_stroke()
        self.assertFalse(editor.can_redo)
        editor.undo()
        self.assertEqual(editor.project.ownership,{'p1':self.a,'p2':self.b})

    def test_stroke_captures_target_and_blocks_competing_commands(self):
        editor=self.editor
        editor.begin_stroke(self.a)
        editor.set_current(self.b)
        editor.paint('p2')
        self.assertEqual(editor.project.ownership['p2'],self.a)
        for action in (lambda:editor.delete_country(self.a),lambda:editor.assign_many(['p1'],self.b),editor.undo,editor.mark_saved):
            with self.assertRaises(ValueError):
                action()
        editor.cancel_stroke()
        self.assertEqual(editor.project.ownership['p2'],self.b)

    def test_delete_country_restores_identity_color_territory_and_current(self):
        editor=self.editor
        editor.set_current(self.a)
        country=editor.project.countries[self.a]
        position=editor.history_position
        editor.delete_country(self.a)
        self.assertNotIn(self.a,editor.project.countries)
        self.assertNotIn('p1',editor.project.ownership)
        self.assertEqual(editor.project.ownership['p2'],self.b)
        self.assertIsNone(editor.project.current_country_id)
        self.assertEqual(editor.history_position,position+1)
        editor.undo()
        self.assertEqual(editor.project.countries[self.a],country)
        self.assertEqual(editor.project.current_country_id,self.a)
        self.assertEqual(editor.project.ownership['p1'],self.a)
        editor.redo()
        self.assertNotIn(self.a,editor.project.countries)

    def test_empty_country_delete_and_noop_batches(self):
        editor=self.editor
        empty,_=editor.create_country('空国','#aabbcc')
        position=editor.history_position
        editor.assign_many([],self.a)
        editor.assign_many(['p3'],None)
        self.assertEqual(editor.history_position,position)
        editor.delete_country(empty)
        editor.undo()
        self.assertEqual(editor.project.countries[empty].name,'空国')

    def test_v03_fixture_load_and_v04_round_trip_use_same_schema(self):
        path=Path(__file__).resolve().parent/'fixtures'/'v03-project.json'
        ids={f.feature_id for f in load_geojson(ADM1_PATH,admin_level=1)}
        project,_=load_project(path,DatasetRef(),ids)
        editor=Editor(project,ids)
        country=next(iter(project.countries))
        owned=list(project.ownership)
        editor.assign_many(owned,None)
        editor.undo()
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)/'v04.json'
            save_project(target,project)
            restored,_=load_project(target,DatasetRef(),ids)
        self.assertEqual(restored,project)
        self.assertEqual(len(restored.ownership),10)


if __name__=='__main__':
    unittest.main()
