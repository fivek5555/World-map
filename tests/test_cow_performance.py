"""Structural regressions, not machine-speed assertions."""
import unittest
from unittest.mock import patch
from pathlib import Path
from PySide6.QtCore import QPointF
import test_freehand_ui as fixture
from worldforge.freehand import plan_cut,commit_cut
from worldforge.storage import encode_project,decode_project,ProjectError

class IncrementalTests(unittest.TestCase):
    setUpClass=classmethod(fixture.FreehandUI.setUpClass.__func__)
    setUp=fixture.FreehandUI.setUp
    tearDown=fixture.FreehandUI.tearDown
    def test_local_cut_preserves_unaffected_items_and_index(self):
        e=self.w.editor;layer=self.v.layers['ADM1'];self.v.ensure_hit_index(layer)
        items=tuple(layer.items['ne:adm1:2']);index=layer.hit_index
        other=self.w.create_country('不变国家','#bc4433');self.w._apply_edit(e.assign('ne:adm1:2',other))
        country=self.v.political.engine.countries[other]
        p=plan_cut(e.project.custom_features,((-1,2),(4,2)),e.project.dataset,e.project.cow)
        self.w._apply_edit(commit_cut(e,p))
        self.assertEqual(tuple(layer.items['ne:adm1:2']),items);self.assertIs(layer.hit_index,index)
        self.assertIs(self.v.political.engine.countries[other],country)
        self.assertNotIn('ne:adm1:0',e.feature_ids)
        self.assertIsNotNone(self.v.feature_at(QPointF(1,-1)))
        self.w._apply_edit(e.undo());self.assertEqual(self.v.feature_at(QPointF(1,-1)).feature_id,'ne:adm1:0')
        self.w._apply_edit(e.redo());self.assertNotEqual(self.v.feature_at(QPointF(1,-1)).feature_id,'ne:adm1:0')
    def test_index_delta_compaction_keeps_exact_hits(self):
        self.d.close();e=self.w.editor
        for i in range(45):
            y=4*(i+1)/47
            p=plan_cut(e.project.custom_features,((-1,y),(9,y)),e.project.dataset,e.project.cow)
            self.w._apply_edit(commit_cut(e,p))
            self.assertIsNotNone(self.v.feature_at(QPointF(2,-(y+.01))))
            self.assertLessEqual(self.v.layers['ADM1'].hit_dirty,128)
        self.assertEqual(self.v.feature_at(QPointF(13,-2)).feature_id,'ne:adm1:2')
    def test_verified_base_cache_rechecks_bytes_not_timestamps(self):
        import os
        from worldforge import cow
        data=encode_project(self.w.editor.project)
        with patch('worldforge.cow.load_geojson',wraps=cow.load_geojson) as loader:
            decode_project(data);decode_project(data);self.assertEqual(loader.call_count,0)
        p=Path(self.w.editor.project.cow.path);original=p.read_bytes();stat=p.stat()
        try:
            p.write_bytes(original.replace(b'FeatureCollection',b'FeatureCollectioX'));os.utime(p,ns=(stat.st_atime_ns,stat.st_mtime_ns))
            with self.assertRaises(ProjectError):decode_project(data)
        finally:p.write_bytes(original)
    def test_reused_paths_restore_active_project_colors(self):
        self.d.close();self.v.cancel_selection()
        self.w.activate_geography('modern')
        self.w._apply_edit(self.original.update_country(self.cid,color='#ff0000'));self.original.mark_saved()
        self.w.activate_geography(next(k for k in self.w.geographies if k.startswith('user-cow-')))
        self.assertTrue(all(i.brush().color().name()=='#3344aa' for i in self.v.feature_items['ne:adm1:0']))
    def test_first_cow_reuses_only_verified_source_objects(self):
        from worldforge import cow
        source=self.w.worker.source;token=source.verified_load
        ref=self.original.project.dataset;key=(str(source.path.resolve()),ref)
        cow._BASE_CACHE.pop(key,None)
        with patch('worldforge.cow.load_geojson',side_effect=AssertionError('duplicate parse')):
            base=cow.verified_base(source.path,ref,token.features,token)
        self.assertIs(base.features,token.features)
        cow._BASE_CACHE.pop(key,None)
        with patch('worldforge.cow.load_geojson',side_effect=AssertionError('cold open duplicate parse')):
            restored=decode_project(encode_project(self.w.editor.project))
        self.assertIs(restored.cow.features,token.features)
        original=source.path.read_bytes()
        try:
            source.path.write_bytes(original+b' ')
            with self.assertRaises(ValueError):cow.verified_base(source.path,ref,token.features,token)
        finally:source.path.write_bytes(original)
