"""Synthetic geometry is used ONLY for importer tests, never as a product map."""
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pyproj import CRS, Transformer
from shapely.geometry import Point, Polygon, mapping
from shapely.ops import transform
import shapefile

from worldforge.historical import (coverage_report, feature_geometry, load_historical,
                                  source_digest)
from worldforge.loader import MapDataError
from worldforge.project import Editor, Project
from worldforge.storage import decode_project, encode_project, ProjectError, save_project, load_project


def rectangle(x=0, y=0, size=2):
    return [[x,y],[x+size,y],[x+size,y+size],[x,y+size],[x,y]]


class HistoricalFixture:
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.raw = {'type':'FeatureCollection', 'features':[
            {'type':'Feature', 'id':'a', 'properties':{'name':'测试多岛'},
             'geometry':{'type':'MultiPolygon', 'coordinates':[
                 [rectangle(), rectangle(.5,.5,.5)], [rectangle(5,0,1)]]}},
            {'type':'Feature', 'id':'b', 'properties':{'name':'测试相邻区域'},
             'geometry':{'type':'Polygon', 'coordinates':[rectangle(2,0)]}}]}
        self.metadata = dict(dataset_id='test-1914-states', name='纯测试几何，非历史地图',
            year=1914, source='unittest-generated-only', license='CC0 test fixture', version='1',
            file='test.geojson', id_field='$id', name_field='name', level='state',
            display_name='Explicit test states', geographic_scope='test-region', admin_level='states', editable=True)
        self.manifest = self.root/'manifest.json'
        self.write()

    def write(self):
        (self.root/'test.geojson').write_text(json.dumps(self.raw), encoding='utf8')
        self.metadata['sha256'] = source_digest(self.root/self.metadata['file'])
        self.manifest.write_text(json.dumps(self.metadata), encoding='utf8')


class HistoricalTests(HistoricalFixture, unittest.TestCase):

    def test_ids_stable_namespaced_reordered_and_source_unchanged(self):
        before = (self.root/'test.geojson').read_bytes()
        dataset = load_historical(self.manifest)
        self.assertEqual(dataset, load_historical(self.manifest))
        self.assertEqual(before, (self.root/'test.geojson').read_bytes())
        self.raw['features'].reverse()
        self.write()
        again = load_historical(self.manifest)
        self.assertEqual({f.feature_id for f in dataset.features}, {f.feature_id for f in again.features})
        self.metadata['dataset_id'] = 'another-era'
        self.write()
        other = load_historical(self.manifest)
        self.assertFalse({f.feature_id for f in dataset.features} & {f.feature_id for f in other.features})

    def test_multipolygon_hole_and_exclave(self):
        feature = load_historical(self.manifest).features[0]
        geom = feature_geometry(feature)
        self.assertEqual(len(feature.polygons), 2)
        self.assertFalse(geom.contains(Point(.75,.75)))
        self.assertTrue(geom.contains(Point(5.5,.5)))
        self.assertAlmostEqual(geom.area, 4.75)

    def test_hash_missing_provenance_duplicate_and_invalid_geometry(self):
        self.metadata['sha256'] = '0'*64
        self.manifest.write_text(json.dumps(self.metadata))
        with self.assertRaisesRegex(MapDataError, 'SHA256'): load_historical(self.manifest)
        self.metadata['license'] = ''
        self.write()
        with self.assertRaises(MapDataError): load_historical(self.manifest)
        self.metadata['license'] = 'CC0'
        self.raw['features'][1]['id'] = 'a'
        self.write()
        with self.assertRaisesRegex(MapDataError, '重复'): load_historical(self.manifest)
        self.raw['features'][1]['id'] = 'b'
        self.raw['features'][1]['geometry']['coordinates'] = [[[0,0],[2,2],[0,2],[2,0],[0,0]]]
        self.write()
        with self.assertRaisesRegex(MapDataError, '拓扑'): load_historical(self.manifest)

    def test_geojson_crs_transform_and_validation(self):
        project = Transformer.from_crs(4326,3857,always_xy=True).transform
        self.raw['features'] = [self.raw['features'][1]]
        self.raw['features'][0]['geometry'] = mapping(transform(project, Polygon(rectangle(10,50))))
        self.raw['crs'] = {'type':'name','properties':{'name':'EPSG:3857'}}
        self.metadata['crs'] = 'EPSG:3857'
        self.write()
        feature = load_historical(self.manifest).features[0]
        self.assertAlmostEqual(feature_geometry(feature).bounds[0],10)
        self.assertAlmostEqual(feature_geometry(feature).bounds[1],50)
        self.metadata['crs'] = 'EPSG:4326'
        self.write()
        with self.assertRaisesRegex(MapDataError,'CRS'): load_historical(self.manifest)
        self.metadata['crs'] = 'EPSG:0'
        self.write()
        with self.assertRaises(MapDataError): load_historical(self.manifest)

    def test_shapefile_projected_crs_components_and_integrity(self):
        path = self.root/'test.shp'
        converter = Transformer.from_crs(4326,32633,always_xy=True).transform
        polygon = transform(converter,Polygon(rectangle(13,51)))
        with shapefile.Writer(str(path)) as writer:
            writer.field('ID','C'); writer.field('NAME','C')
            writer.poly([list(reversed(polygon.exterior.coords))]); writer.record('p1','Test')
        path.with_suffix('.prj').write_text(CRS(32633).to_wkt(), encoding='utf8')
        self.metadata.update(file='test.shp', id_field='ID', name_field='NAME', crs='EPSG:32633')
        self.write()
        dataset = load_historical(self.manifest)
        self.assertAlmostEqual(dataset.reference.bounds[0],13)
        self.assertAlmostEqual(dataset.reference.bounds[1],51)
        self.assertEqual(len(dataset.source_paths),4)
        path.with_suffix('.dbf').write_bytes(path.with_suffix('.dbf').read_bytes()+b'x')
        with self.assertRaisesRegex(MapDataError,'SHA256'): load_historical(self.manifest)
        path.with_suffix('.prj').unlink()
        with self.assertRaisesRegex(MapDataError,'prj'): load_historical(self.manifest)

    def test_dateline_cut_retains_small_area_and_holes(self):
        self.raw['features'] = [self.raw['features'][0]]
        self.raw['features'][0]['geometry'] = {'type':'Polygon','coordinates':[
            [[179,0],[-179,0],[-179,4],[179,4],[179,0]],
            [[179.5,1],[-179.5,1],[-179.5,2],[179.5,2],[179.5,1]]]}
        self.write()
        geom = feature_geometry(load_historical(self.manifest).features[0])
        self.assertAlmostEqual(geom.area,7)
        self.assertFalse(geom.contains(Point(0,1)))
        self.assertFalse(geom.contains(Point(179.75,1.5)))
        self.assertTrue(geom.contains(Point(-179.5,3)))

    def test_overlap_and_era_comparison_reports_without_gap_invention(self):
        self.raw['features'][1]['geometry']['coordinates'] = [rectangle(1,0)]
        self.write()
        dataset = load_historical(self.manifest)
        self.assertEqual(len(dataset.report['overlaps']),1)
        report = coverage_report(dataset.features, dataset.features[:1])
        self.assertIn('未知',report['gap_status'])
        self.assertGreater(report['comparison']['dataset_only_deg2'],0)

    def test_history_storage_and_atomic_edits(self):
        dataset = load_historical(self.manifest)
        ids = [f.feature_id for f in dataset.features]
        editor = Editor(Project(dataset.reference),ids)
        cid,_ = editor.create_country('德意志帝国（测试）','#445566')
        editor.begin_stroke(cid)
        for fid in ids*3: editor.paint(fid)
        editor.commit_stroke()
        self.assertEqual(editor.project.ownership,dict.fromkeys(ids,cid))
        editor.undo(); self.assertFalse(editor.project.ownership)
        editor.redo()
        data = encode_project(editor.project)
        self.assertEqual(json.loads(data)['schema_version'],2)
        self.assertEqual(decode_project(data,dataset.reference,ids),editor.project)
        with self.assertRaises(ProjectError): decode_project(data,replace(dataset.reference,version='2'),ids)
        with self.assertRaises(ProjectError): decode_project(data,dataset.reference,())
        path = self.root/'project.json'
        token = save_project(path,editor.project)
        self.assertEqual(load_project(path,dataset.reference,ids)[1],token)
        editor.assign_many(ids,None); editor.undo()
        self.assertEqual(len(editor.project.ownership),2)
        editor.delete_country(cid); self.assertFalse(editor.project.ownership)
        editor.undo(); self.assertEqual(len(editor.project.ownership),2)

    def test_reject_modern_ids_in_historical_project(self):
        dataset = load_historical(self.manifest)
        editor = Editor(Project(dataset.reference),['ne:adm1:DEU'])
        cid,_ = editor.create_country('Test','#112233')
        editor.assign('ne:adm1:DEU',cid)
        with self.assertRaisesRegex(ProjectError,'其他数据集'): encode_project(editor.project)

    def test_legacy_v03_fixture_stays_modern(self):
        path = Path(__file__).parent/'fixtures'/'v03-project.json'
        project = decode_project(path.read_bytes())
        self.assertFalse(hasattr(project.dataset,'dataset_id'))
        self.assertTrue(all(fid.startswith('ne:adm1:') for fid in project.ownership))
        self.assertEqual(decode_project(encode_project(project)),project)

    def test_repairs_require_explicit_policy_and_are_reported(self):
        self.raw['features'] = [self.raw['features'][0]]
        self.raw['features'][0]['geometry'] = {'type':'Polygon','coordinates':[
            [[0,0],[2,2],[0,2],[2,0],[0,0]]]}
        self.metadata['geometry_policy'] = 'make_valid'
        self.write()
        before = (self.root/'test.geojson').read_bytes()
        dataset = load_historical(self.manifest)
        self.assertEqual(dataset.report['repaired_feature_ids'],[dataset.features[0].feature_id])
        self.assertTrue(feature_geometry(dataset.features[0]).is_valid)
        self.assertEqual(dataset.reference.geometry_policy,'make_valid')
        self.assertEqual(before,(self.root/'test.geojson').read_bytes())

    def test_unusable_geometry_and_3d_crs_fail_closed(self):
        self.raw['features'][0]['geometry']['type'] = 'Point'
        self.raw['features'][0]['geometry']['coordinates'] = [0,0]
        self.write()
        with self.assertRaises(MapDataError): load_historical(self.manifest)
        self.metadata['crs'] = 'EPSG:4979'
        self.write()
        with self.assertRaisesRegex(MapDataError,'二维'): load_historical(self.manifest)

    def test_mapping_changes_cannot_silently_reinterpret_saved_ids(self):
        first = load_historical(self.manifest)
        self.metadata['parent_field'] = 'different_parent'
        self.manifest.write_text(json.dumps(self.metadata))
        second = load_historical(self.manifest)
        self.assertNotEqual(first.reference.mapping_sha256,second.reference.mapping_sha256)
        self.assertEqual(first.reference.sha256,second.reference.sha256)
        with self.assertRaises(ProjectError):
            decode_project(encode_project(Project(first.reference)),second.reference)


class HistoricalUITests(HistoricalFixture, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def make_window(self):
        from worldforge.app import MainWindow
        from test_editing_ui import StaticSource
        from time import perf_counter
        from PySide6.QtTest import QTest
        dataset = load_historical(self.manifest)
        # Modern test source has the same location, but deliberately distinct IDs.
        modern = tuple(replace(f,feature_id=f'ne:adm1:{i}') for i,f in enumerate(dataset.features))
        window = MainWindow(StaticSource(()),StaticSource(modern))
        window.smoke_test = True
        window.show()
        started = perf_counter()
        while not window._is_editor_ready() and perf_counter()-started<10:
            self.app.processEvents(); QTest.qWait(5)
        self.assertTrue(window._is_editor_ready())
        def cleanup():
            window.editor.mark_saved()
            for w in window.geographies.values(): w.editor.mark_saved()
            window.close(); self.app.processEvents()
        self.addCleanup(cleanup)
        return window

    def test_switch_only_one_editable_source_preserves_history_and_project_paths(self):
        from PySide6.QtCore import QPointF
        window = self.make_window()
        cid = window.create_country('德国测试','#123456')
        window.editor.assign('ne:adm1:0',cid)
        modern_editor = window.editor
        modern_history = modern_editor.history_position
        dataset = window.load_historical_dataset(self.manifest, activate=True, enable_editing=True)
        view = window.map_view
        self.assertEqual(view.feature_at(QPointF(.25,-.25)).feature_id,dataset.features[0].feature_id)
        self.assertNotIn('ne:adm1:0',view.feature_items)
        self.assertFalse(window.editor.project.ownership)
        self.assertFalse(window.editor.project.countries)
        cid = window.create_country('历史测试国家','#123456')
        view.select_feature(dataset.features[0].feature_id)
        window.assign_selected()
        historical_editor = window.editor
        window.activate_geography('modern')
        self.assertIs(window.editor,modern_editor)
        self.assertEqual(window.editor.history_position,modern_history)
        self.assertEqual(view.feature_at(QPointF(.25,-.25)).feature_id,'ne:adm1:0')
        window.activate_geography(dataset.reference.dataset_id)
        self.assertIs(window.editor,historical_editor)
        self.assertEqual(len(window.editor.project.ownership),1)
        window._apply_edit(window.editor.undo())
        self.assertFalse(window.editor.project.ownership)

    def test_historical_click_brush_multiselect_erase_politics_png_and_save(self):
        from PySide6.QtCore import QPointF,Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QMessageBox
        window = self.make_window()
        dataset = window.load_historical_dataset(self.manifest, activate=True, enable_editing=True)
        cid = window.create_country('德意志帝国（纯测试几何）','#aabbcc')
        view = window.map_view
        view.scale(25,25); view.centerOn(3,-1)
        self.app.processEvents()
        def at(x,y): return view.mapFromScene(QPointF(x,-y))
        QTest.mouseClick(view.viewport(),Qt.MouseButton.LeftButton,pos=at(.25,.25))
        self.assertEqual(view.selected_id,dataset.features[0].feature_id)
        self.assertIn('hist:',window.statusBar().currentMessage())
        window.country_panel.mode.setCurrentIndex(1)
        QTest.mousePress(view.viewport(),Qt.MouseButton.LeftButton,pos=at(.25,.25))
        QTest.mouseMove(view.viewport(),at(3,1),20)
        QTest.mouseRelease(view.viewport(),Qt.MouseButton.LeftButton,pos=at(3,1))
        self.assertEqual(len(window.editor.project.ownership),2)
        window._apply_edit(window.editor.undo()); self.assertFalse(window.editor.project.ownership)
        window._apply_edit(window.editor.redo())
        window.country_panel.mode.setCurrentIndex(3)
        QTest.mouseClick(view.viewport(),Qt.MouseButton.LeftButton,pos=at(.25,.25))
        QTest.mouseClick(view.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ControlModifier,pos=at(3,1))
        self.assertEqual(len(view.selected_ids),2)
        window.clear_selected(); self.assertFalse(window.editor.project.ownership)
        window.assign_selected()
        self.assertTrue(view.set_display_mode('political'))
        self.assertEqual(view.political.engine.countries[cid].members,frozenset(view.selected_ids))
        path = self.root/'map.png'
        view.export_png(path,640)
        self.assertTrue(path.read_bytes().startswith(b'\x89PNG'))
        from PySide6.QtGui import QImage
        exported = QImage(str(path))
        self.assertIn(dataset.reference.dataset_id, exported.text('WorldForge dataset'))
        self.assertEqual(exported.text('License'), dataset.reference.license)
        saved = self.root/'save.json'
        self.assertTrue(window.save_project(saved))
        window.new_project()
        self.assertTrue(window.open_project(saved))
        self.assertEqual(len(window.editor.project.ownership),2)
        view.set_tool('erase')
        view.centerOn(5.5,-.5)
        self.app.processEvents()
        QTest.mouseClick(view.viewport(),Qt.MouseButton.LeftButton,pos=at(5.5,.5))
        self.assertNotIn(dataset.features[0].feature_id,window.editor.project.ownership)
        window._apply_edit(window.editor.undo())
        self.assertEqual(len(window.editor.project.ownership),2)
        QTest.keyClick(view,Qt.Key.Key_Escape)
        self.assertFalse(view.selected_ids)
        # Missing dataset: open fails with explicit error and active edits stay intact.
        window.activate_geography('modern')
        before = window.editor
        with patch.object(QMessageBox,'critical') as message:
            self.assertFalse(window.open_project(saved))
            self.assertIn('历史项目',message.call_args.args[2])
        self.assertIs(window.editor,before)

    def test_hidden_history_no_hits_and_failed_import_does_not_replace(self):
        from PySide6.QtCore import QPointF
        window = self.make_window()
        dataset = window.load_historical_dataset(self.manifest, activate=True, enable_editing=True)
        window.layer_actions['ADM1'].setChecked(False)
        self.assertIsNone(window.map_view.feature_at(QPointF(.25,-.25)))
        before = window.editor
        self.metadata['sha256'] = '0'*64
        self.manifest.write_text(json.dumps(self.metadata))
        with self.assertRaises(MapDataError): window.load_historical_dataset(self.manifest, activate=True, enable_editing=True)
        self.assertIs(window.editor,before)

    def test_close_checks_inactive_dirty_workspace_and_cancel_keeps_edits(self):
        from PySide6.QtWidgets import QMessageBox
        window = self.make_window()
        dataset = window.load_historical_dataset(self.manifest, activate=True, enable_editing=True)
        window.create_country('unsaved history','#123456')
        dirty_editor = window.editor
        window.activate_geography('modern')
        self.assertFalse(window.editor.dirty)
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Cancel):
            self.assertFalse(window._confirm_geography_workspaces())
        self.assertIsNot(window.editor,dirty_editor)  # Cancelling exit keeps the current scene active.
        self.assertTrue(dirty_editor.dirty)


class RealHistoricalCaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parents[1]/'data'/'historical'
        if not (cls.root/'prussia-1914/provinces/manifest.json').exists():
            raise unittest.SkipTest('Optional real case absent: run scripts/prepare_histogis.py --download')
        cls.provinces = load_historical(cls.root/'prussia-1914/provinces/manifest.json')
        cls.districts = load_historical(cls.root/'prussia-1914/districts/manifest.json')
        cls.outline = load_historical(cls.root/'german-empire-1914/empire-outline/manifest.json')

    def test_real_coverage_and_missing_federated_states_are_explicit(self):
        self.assertEqual(len(self.provinces.features),14)
        names = {f.name for f in self.provinces.features}
        self.assertTrue({'Ostpreußen','Westpreußen','Posen','Schlesien'} <= names)
        self.assertNotIn('Elsaß-Lothringen',names)
        self.assertEqual(len(self.districts.features),37)
        self.assertEqual(len(self.outline.features),1)
        self.assertTrue(all(f.properties['start_date'] <= '1914-07-01' <= f.properties['end_date']
                            for f in (*self.provinces.features,*self.districts.features)))

    def test_real_geometry_repairs_and_conflicts_are_reported(self):
        self.assertEqual(len(self.provinces.report['repaired_feature_ids']),2)
        self.assertEqual(len(self.districts.report['repaired_feature_ids']),3)
        self.assertEqual(len(self.provinces.report['overlaps']),2)
        self.assertTrue(all(feature_geometry(f).is_valid for f in (*self.provinces.features,*self.districts.features)))
        report = coverage_report(self.provinces.features,self.outline.features)
        self.assertGreater(report['comparison']['reference_only_deg2'],1)

    def test_real_country_assignment_atomic_undo_roundtrip(self):
        editor = Editor(Project(self.provinces.reference),[f.feature_id for f in self.provinces.features])
        cid,_ = editor.create_country('德意志帝国','#556677')
        editor.assign_many(editor.feature_ids,cid)
        self.assertEqual(editor.project.counts()[cid],14)
        editor.undo(); self.assertFalse(editor.project.ownership)
        editor.redo()
        self.assertEqual(decode_project(encode_project(editor.project),self.provinces.reference,editor.feature_ids),editor.project)
