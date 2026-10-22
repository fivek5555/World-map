"""Domain and persistence behavior, including interrupted and conflicting saves."""
from dataclasses import asdict,replace
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from worldforge.project import DatasetRef,Editor,Project
from worldforge.storage import (ProjectError,SaveConflict,decode_project,encode_project,
                               load_project,save_project)


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.editor=Editor(Project(),{"p1","p2","p3"})

    def test_exclusive_ownership_and_clear_with_history(self):
        editor=self.editor
        first,_=editor.create_country("国家甲","#AABBCC")
        second,_=editor.create_country("国家乙","#123456")
        editor.assign("p1",first)
        editor.assign("p2",first)
        self.assertEqual(editor.project.counts()[first],2)
        editor.assign("p1",second)
        self.assertEqual(editor.project.ownership,{"p1":second,"p2":first})
        self.assertEqual(dict(editor.project.counts()),{first:1,second:1})
        editor.assign("p1",None)
        self.assertNotIn("p1",editor.project.ownership)
        editor.undo()
        self.assertEqual(editor.project.ownership["p1"],second)
        editor.undo()
        self.assertEqual(editor.project.ownership["p1"],first)
        editor.redo()
        self.assertEqual(editor.project.ownership["p1"],second)

    def test_country_create_rename_color_undo_redo(self):
        editor=self.editor
        cid,_=editor.create_country("海国","#aabbcc")
        editor.update_country(cid,name="新海国",color="#FEDCBA")
        self.assertEqual(editor.project.countries[cid].color,"#fedcba")
        editor.undo()
        self.assertEqual(editor.project.countries[cid].name,"海国")
        editor.undo()
        self.assertNotIn(cid,editor.project.countries)
        self.assertIsNone(editor.project.current_country_id)
        editor.redo()
        editor.redo()
        self.assertEqual(editor.project.countries[cid].name,"新海国")
        self.assertEqual(editor.project.countries[cid].country_id,cid)

    def test_clean_history_and_branch(self):
        editor=self.editor
        cid,_=editor.create_country("A","#123456")
        editor.mark_saved()
        self.assertFalse(editor.dirty)
        editor.assign("p1",cid)
        self.assertTrue(editor.dirty)
        editor.undo()
        self.assertFalse(editor.dirty)
        editor.redo()
        editor.mark_saved()
        editor.undo()
        editor.assign("p2",cid)
        self.assertFalse(editor.can_redo)
        self.assertTrue(editor.dirty)
        editor.undo()
        self.assertTrue(editor.dirty)

    def test_noops_and_invalid_edits_leave_history_unchanged(self):
        editor=self.editor
        editor.assign("p1",None)
        self.assertFalse(editor.can_undo)
        cid,_=editor.create_country("A","#123456")
        editor.mark_saved()
        editor.update_country(cid,name="A")
        self.assertFalse(editor.dirty)
        for action in (lambda:editor.create_country(" ","#123456"),
                       lambda:editor.create_country("A","red"),
                       lambda:editor.assign("bad",cid),lambda:editor.assign("p1","bad")):
            with self.assertRaises(ValueError):
                action()
        self.assertFalse(editor.dirty)
        self.assertEqual(len(editor.project.countries),1)


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.editor=Editor(Project(),{"p1","p2"})
        self.cid,_=self.editor.create_country("测试国","#123456")
        self.editor.assign("p1",self.cid)
        self.temporary=tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path=Path(self.temporary.name)/"project.json"

    def forged(self,modify):
        envelope=json.loads(encode_project(self.editor.project))
        modify(envelope)
        payload=json.dumps(envelope["payload"],ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
        envelope["sha256"]=hashlib.sha256(payload).hexdigest()
        return json.dumps(envelope).encode()

    def test_round_trip_restores_all_state_and_dataset(self):
        token=save_project(self.path,self.editor.project)
        restored,loaded_token=load_project(self.path,DatasetRef(),{"p1","p2"})
        self.assertEqual(restored,self.editor.project)
        self.assertEqual(token,loaded_token)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["payload"]["dataset"]["sha256"],DatasetRef().sha256)
        self.assertEqual(set(Path(self.temporary.name).iterdir()),{self.path})

    def test_backup_is_exact_previous_save(self):
        token=save_project(self.path,self.editor.project)
        original=self.path.read_bytes()
        self.editor.assign("p2",self.cid)
        save_project(self.path,self.editor.project,expected_token=token)
        backup=self.path.with_name("project.json.bak")
        self.assertEqual(backup.read_bytes(),original)
        old,_=load_project(backup,DatasetRef(),{"p1","p2"})
        self.assertNotIn("p2",old.ownership)

    def test_explicit_overwrite_required(self):
        self.path.write_bytes(b"existing user document")
        with self.assertRaises(SaveConflict):
            save_project(self.path,self.editor.project)
        self.assertEqual(self.path.read_bytes(),b"existing user document")
        save_project(self.path,self.editor.project,overwrite=True)
        self.assertEqual(self.path.with_name("project.json.bak").read_bytes(),b"existing user document")

    def test_external_change_and_deletion_are_not_overwritten(self):
        token=save_project(self.path,self.editor.project)
        self.path.write_bytes(b"changed externally")
        with self.assertRaises(SaveConflict):
            save_project(self.path,self.editor.project,expected_token=token)
        self.assertEqual(self.path.read_bytes(),b"changed externally")
        self.path.unlink()
        with self.assertRaises(SaveConflict):
            save_project(self.path,self.editor.project,expected_token=token)
        self.assertFalse(self.path.exists())

    def test_failed_atomic_replace_preserves_original(self):
        token=save_project(self.path,self.editor.project)
        original=self.path.read_bytes()
        self.editor.assign("p2",self.cid)
        import worldforge.storage as storage
        original_replace=storage.os.replace
        def failing_replace(source,destination):
            if Path(destination)==self.path:
                raise PermissionError("simulated replacement failure")
            return original_replace(source,destination)
        with patch.object(storage.os,"replace",side_effect=failing_replace):
            with self.assertRaises(ProjectError):
                save_project(self.path,self.editor.project,expected_token=token)
        self.assertEqual(self.path.read_bytes(),original)
        self.assertFalse(list(Path(self.temporary.name).glob("*.tmp")))

    def test_bad_checksum_truncation_and_duplicate_fields(self):
        original=encode_project(self.editor.project)
        for bad in (original[:30],original.replace(b"#123456",b"#abcdef"),
                    b'{"format":"WorldForgeProject","format":"duplicate"}',b"[]",b"null",b"1e999"):
            with self.subTest(bad=bad[:40]),self.assertRaises(ProjectError):
                decode_project(bad,DatasetRef(),{"p1","p2"})

    def test_dataset_mismatch_and_bad_references(self):
        with self.assertRaises(ProjectError):
            decode_project(encode_project(self.editor.project),replace(DatasetRef(),version="other"),{"p1","p2"})
        for modify in (
            lambda e:e["payload"]["ownership"].update({"missing":"bad"}),
            lambda e:e["payload"]["ownership"].update({"missing":self.cid}),
            lambda e:e["payload"].update({"current_country_id":"bad"}),
            lambda e:e["payload"]["countries"].append(e["payload"]["countries"][0]),
            lambda e:e["payload"]["countries"][0].update({"color":"red"}),
            lambda e:e.update({"schema_version":2})):
            with self.subTest(modify=modify),self.assertRaises(ProjectError):
                decode_project(self.forged(modify),DatasetRef(),{"p1","p2"})

    def test_map_extension_cannot_be_overwritten(self):
        path=self.path.with_suffix(".geojson")
        path.write_bytes(b"original map")
        with self.assertRaises(ProjectError):
            save_project(path,self.editor.project,overwrite=True)
        self.assertEqual(path.read_bytes(),b"original map")


if __name__=="__main__":
    unittest.main()
