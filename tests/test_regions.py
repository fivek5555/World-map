"""Region domain, compatibility and atomic history tests; no user saves touched."""
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest

from worldforge.project import Editor, Project
from worldforge.regions import ownership_status, validate_regions
from worldforge.storage import encode_project, decode_project, load_project, save_project, ProjectError
from test_georeferencing import reference


class RegionTests(unittest.TestCase):
    def setUp(self):
        self.editor = Editor(Project(), {'a', 'b', 'c'})

    def create(self):
        key, _ = self.editor.create_region('地区', ['a', 'b'])
        return key

    def test_create_rename_description_and_members_history(self):
        key = self.create()
        self.editor.update_region(key, name='新名', members=['a', 'c'], description='用户分组')
        self.assertEqual(self.editor.project.regions[key].member_feature_ids, ('a', 'c'))
        self.editor.undo()
        self.assertEqual(self.editor.project.regions[key].name, '地区')
        self.editor.undo()
        self.assertFalse(self.editor.project.regions)
        self.editor.redo()
        self.editor.redo()
        self.assertEqual(self.editor.project.regions[key].description, '用户分组')

    def test_conflicts_missing_empty_members_reject_without_changes(self):
        key = self.create()
        before = encode_project(self.editor.project)
        position = self.editor.history_position
        for members in (['b', 'c'], ['missing'], []):
            with self.assertRaises(ValueError):
                self.editor.create_region('冲突', members)
        with self.assertRaises(ValueError):
            self.editor.update_region(key, members=[])
        self.assertEqual(encode_project(self.editor.project), before)
        self.assertEqual(self.editor.history_position, position)

    def test_cross_dataset_refused(self):
        key = self.create()
        region = self.editor.project.regions[key]
        with self.assertRaises(ValueError):
            validate_regions([replace(region, dataset_id='other')], self.editor.project.dataset, self.editor.feature_ids)
        foreign = replace(self.editor.project.dataset, version='other')
        with self.assertRaises(ValueError):
            validate_regions([region], foreign, self.editor.feature_ids)

    def test_mixed_owner_atomic_assign_clear_and_counts(self):
        key = self.create()
        first, _ = self.editor.create_country('甲', '#123456')
        second, _ = self.editor.create_country('乙', '#654321')
        self.editor.assign('a', first)
        region = self.editor.project.regions[key]
        self.assertEqual(ownership_status(region, self.editor.project), '混合归属')
        position = self.editor.history_position
        self.editor.assign_region(key, second)
        self.assertEqual(self.editor.history_position, position+1)
        self.assertEqual(self.editor.project.counts()[second], 2)
        self.assertEqual(ownership_status(region, self.editor.project), '乙')
        self.editor.undo()
        self.assertEqual(self.editor.project.ownership, {'a': first})
        self.editor.redo()
        self.editor.assign_region(key, None)
        self.assertFalse(self.editor.project.ownership)
        self.editor.undo()
        self.assertEqual(self.editor.project.counts()[second], 2)

    def test_delete_keeps_ownership_and_features(self):
        key = self.create()
        cid, _ = self.editor.create_country('甲', '#123456')
        self.editor.assign_region(key, cid)
        self.editor.delete_region(key)
        self.assertEqual(self.editor.project.ownership, {'a': cid, 'b': cid})
        self.assertEqual(self.editor.feature_ids, {'a', 'b', 'c'})
        self.editor.undo()
        self.assertIn(key, self.editor.project.regions)

    def test_failed_assignment_atomic(self):
        key = self.create()
        with self.assertRaises(ValueError):
            self.editor.assign_region(key, 'missing-country')
        self.assertFalse(self.editor.project.ownership)
        self.editor.feature_ids = frozenset({'a'})
        with self.assertRaises(ValueError):
            self.editor.assign_region(key, None)

    def test_schema5_roundtrip_preserves_v07_reference_adjustment(self):
        key = self.create()
        self.editor.set_reference_layers([replace(reference(), adjustment=(1, 2, .3, 1.1))])
        encoded = encode_project(self.editor.project)
        self.assertEqual(json.loads(encoded)['schema_version'], 5)
        self.assertEqual(decode_project(encoded), self.editor.project)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'region-project.json'
            save_project(path, self.editor.project)
            restored, _ = load_project(path, self.editor.project.dataset, self.editor.feature_ids)
            self.assertEqual(restored.regions, self.editor.project.regions)
            self.assertEqual(restored.reference_layers[0].adjustment, (1, 2, .3, 1.1))
        with self.assertRaises(ProjectError):
            decode_project(encoded, feature_ids={'a'})

    def test_duplicate_member_records_rejected(self):
        key = self.create()
        r = self.editor.project.regions[key]
        with self.assertRaises(ValueError):
            validate_regions([replace(r, member_feature_ids=('a', 'a'))], self.editor.project.dataset)

    def test_v07_and_v03_unchanged(self):
        project = Project(reference_layers=[reference()])
        self.assertEqual(json.loads(encode_project(project))['schema_version'], 4)
        self.assertEqual(decode_project(encode_project(project)), project)
        old = decode_project((Path(__file__).parent/'fixtures/v03-project.json').read_bytes())
        self.assertFalse(old.regions)

    def test_historical_dataset_roundtrip_and_cross_members_rejected(self):
        from worldforge.historical_registry import HistoricalRegistry
        dataset = HistoricalRegistry.load().load_dataset('histogis-1914-provinces')
        ids = tuple(f.feature_id for f in dataset.features)
        editor = Editor(Project(dataset.reference, geography_metadata=dataset.metadata), ids)
        key, _ = editor.create_region('历史数据用户分组', ids[:2])
        self.assertEqual(decode_project(encode_project(editor.project)), editor.project)
        with self.assertRaises(ValueError):
            editor.update_region(key, members=[ids[0], 'hist:other-dataset:x'])

    def test_member_update_conflict_is_atomic(self):
        key = self.create()
        second, _ = self.editor.create_region('第二地区', ['c'])
        before = encode_project(self.editor.project)
        with self.assertRaises(ValueError):
            self.editor.update_region(second, members=['b', 'c'])
        self.assertEqual(encode_project(self.editor.project), before)


if __name__ == '__main__':
    unittest.main()
