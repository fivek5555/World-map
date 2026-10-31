"""v0.6.1: trusted registration, unambiguous scope and explicit edit activation."""
from dataclasses import asdict, replace
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from worldforge.historical import load_historical, feature_geometry
from worldforge.historical_registry import HistoricalRegistry, HistoricalMetadata, RegistryEntry, CATALOG_PATH
from worldforge.loader import MapDataError
from worldforge.project import Project
from worldforge.storage import encode_project, decode_project, ProjectError
from test_historical import HistoricalFixture
import test_historical as historical_fixtures


class RegistryTests(HistoricalFixture, unittest.TestCase):
    def test_required_metadata_types_and_partial_metadata_rejected(self):
        metadata = load_historical(self.manifest).metadata
        for patch_data in ({'editable':'true'}, {'year':'1914'}, {'admin_level':'ADM1'}, {'geographic_scope':''}):
            raw = dict(asdict(metadata), **patch_data)
            with self.assertRaises(MapDataError): HistoricalMetadata.from_dict(raw)
        self.metadata.pop('geographic_scope')
        self.write()
        with self.assertRaises(MapDataError): load_historical(self.manifest)

    def test_context_and_year_hierarchy_not_polygon_substitution(self):
        registry = HistoricalRegistry.load()
        path = registry.lineage('histogis-1914-provinces')
        self.assertEqual([m.dataset_id for m in path],['german-empire-1914','german-empire-1914-states','prussia-1914','histogis-1914-provinces'])
        self.assertEqual(path[-1].geographic_scope,'prussia')
        with self.assertRaisesRegex(MapDataError,'子层顶替'): registry.load_dataset('german-empire-1914-states')
        with self.assertRaises(MapDataError): registry.load_dataset('north-german-confederation-1871-states')
        with self.assertRaises(MapDataError): registry.load_dataset('unknown-layer')
        self.assertIsNone(registry.entries['german-empire-1914-states'].manifest)

    def test_cycles_different_year_and_scope_fail_closed(self):
        base = load_historical(self.manifest).metadata
        root = replace(base,dataset_id='root',admin_level='entity',editable=False,parent_id=None)
        child = replace(base,dataset_id='child',admin_level='provinces',parent_id='root')
        for parent,leaf in [(replace(root,parent_id='child'),child),
                            (root,replace(child,year=1871)),
                            (root,replace(child,geographic_scope='another-country'))]:
            with self.assertRaises(MapDataError): HistoricalRegistry([RegistryEntry(parent,None),RegistryEntry(leaf,None)])

    def test_catalogue_never_scans_root_or_imports(self):
        fake = self.root/'North German Confederation 1871.geojson'
        fake.write_text(json.dumps(self.raw))
        raw = {'format':'WorldForgeHistoricalRegistry','version':1,'entries':[]}
        path = self.root/'registry.json'
        path.write_text(json.dumps(raw))
        self.assertFalse(HistoricalRegistry.load(path).entries)
        record = asdict(load_historical(self.manifest).metadata)
        record.update(status='enabled',manifest='../imports/bad.json')
        raw['entries'] = [record]
        path.write_text(json.dumps(raw))
        with self.assertRaises(MapDataError): HistoricalRegistry.load(path)

    def test_registry_manifest_scope_mismatch_and_bad_source_do_not_load(self):
        dataset = load_historical(self.manifest)
        wrong = replace(dataset.metadata, geographic_scope='german-empire', status='enabled')
        registry = HistoricalRegistry([RegistryEntry(wrong,self.manifest)])
        with self.assertRaisesRegex(MapDataError,'不一致'): registry.load_dataset(wrong.dataset_id)
        registry = HistoricalRegistry([RegistryEntry(dataset.metadata,self.manifest)])
        with self.assertRaises(MapDataError): registry.load_dataset(dataset.metadata.dataset_id)

    def test_new_save_records_scope_and_legacy_schema2_still_decodes(self):
        dataset = load_historical(self.manifest)
        project = Project(dataset.reference, geography_metadata=dataset.metadata)
        data = encode_project(project)
        self.assertEqual(json.loads(data)['schema_version'],3)
        self.assertEqual(decode_project(data),project)
        old = Project(dataset.reference)
        self.assertEqual(json.loads(encode_project(old))['schema_version'],2)
        self.assertEqual(decode_project(encode_project(old)),old)
        project.geography_metadata = replace(dataset.metadata,year=1871)
        with self.assertRaises(ProjectError): encode_project(project)

    def test_real_focus_regions_are_prussian_subdivisions_not_empire_states(self):
        from shapely.geometry import Point
        dataset = HistoricalRegistry.load().load_dataset('histogis-1914-provinces')
        points = {'Ostpreußen':(20.5,54.71),'Westpreußen':(18.65,54.35),'Posen':(16.93,52.40),'Schlesien':(17.03,51.10)}
        for name,xy in points.items():
            feature = next(f for f in dataset.features if f.name==name)
            self.assertTrue(feature_geometry(feature).covers(Point(*xy)),name)
            self.assertEqual(feature.admin_level,2)
        self.assertFalse(any(feature_geometry(f).covers(Point(7.75,48.58)) for f in dataset.features),
                         'Strasbourg must not be claimed to be a Prussian province')

    def test_launcher_is_entrypoint_not_data_and_does_not_select_prussia(self):
        text = (CATALOG_PATH.parents[2]/'start_worldforge_1914.cmd').read_text()
        self.assertIn('main.py --history-catalog',text)
        self.assertNotIn('--historical-manifest',text)
        self.assertNotIn('provinces.json',text)


class RegistryUITests(HistoricalFixture, unittest.TestCase):
    make_window = historical_fixtures.HistoricalUITests.make_window

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_import_enabled_claim_never_automatically_activates_or_registers(self):
        window = self.make_window()
        self.metadata['status'] = 'enabled'
        self.write()
        before = window.editor
        dataset = window.load_historical_dataset(self.manifest)
        self.assertEqual(window.active_geography,'modern')
        self.assertIs(window.editor,before)
        workspace = window.geographies[dataset.reference.dataset_id]
        self.assertFalse(workspace.enabled)
        self.assertFalse(workspace.formal)
        self.assertEqual(workspace.dataset.metadata.status,'experimental')
        self.assertNotIn(dataset.reference.dataset_id,window.historical_registry.entries)
        window.activate_geography(dataset.reference.dataset_id)
        self.assertIsNone(window.current_editable_dataset)
        self.assertFalse(window._is_editor_ready())
        self.assertTrue(window.export_action.isEnabled())
        self.assertFalse(window.assign_selected())
        window.activate_geography('modern')
        self.assertTrue(window._is_editor_ready())

    def test_history_catalog_missing_states_is_read_only_no_auto_prussia(self):
        window = self.make_window()
        window._load_1914_case()
        self.assertEqual(window.active_geography,'modern')
        self.assertIsNone(window.current_editable_dataset)
        self.assertNotIn('histogis-1914-provinces',window.geographies)
        self.assertIn('1914',window.geography_info.text())
        self.assertIn('german-empire',window.geography_info.text())
        self.assertIn('边界缺失',window.current_geography_label.text())
        before = window.editor
        with self.assertRaises(MapDataError): window.activate_registered_dataset('german-empire-1914-states')
        self.assertIs(window.editor,before)
        window.activate_geography('modern')
        self.assertEqual(window.current_editable_dataset,'modern')
        window.geography_tree.setCurrentItem(window.registry_items['north-german-confederation-1871-states'])
        from PySide6.QtWidgets import QMessageBox
        with patch.object(QMessageBox,'warning'):
            window._activate_selected_registry()
        self.assertIsNone(window.current_editable_dataset)
        self.assertIn('1871',window.current_geography_label.text())
        self.assertNotIn('1914',window.current_geography_label.text())

    def test_parent_child_switch_unique_source_and_retained_history(self):
        window = self.make_window()
        dataset = window.activate_registered_dataset('histogis-1914-provinces')
        self.assertEqual(window.current_editable_dataset,'histogis-1914-provinces')
        self.assertIn('Prussia 1914 - Provinces',window.current_geography_label.text())
        self.assertIn('范围：prussia',window.geography_info.text())
        self.assertIn('German Empire 1914 - States',window.geography_info.text())
        first = dataset.features[0].feature_id
        cid = window.create_country('普鲁士编辑测试','#112233')
        window._apply_edit(window.editor.assign(first,cid))
        editor = window.editor
        view = window.map_view
        self.assertEqual(set(view.layers['ADM1'].features),set(editor.feature_ids))
        window.activate_registered_dataset('histogis-1914-districts')
        self.assertNotIn(first,view.feature_items)
        self.assertFalse(window.editor.project.ownership)
        window.activate_registered_dataset('histogis-1914-empire-outline')
        self.assertIsNone(window.current_editable_dataset)
        self.assertFalse(window._is_editor_ready())
        window.activate_geography('histogis-1914-provinces')
        self.assertIs(window.editor,editor)
        self.assertEqual(editor.project.ownership[first],cid)
        window._apply_edit(editor.undo())
        self.assertFalse(editor.project.ownership)

    def test_dataset_cannot_shadow_official_entry(self):
        window = self.make_window()
        self.metadata['dataset_id'] = 'german-empire-1914-states'
        self.write()
        with self.assertRaisesRegex(ValueError,'正式目录'): window.load_historical_dataset(self.manifest)
        self.assertNotIn('german-empire-1914-states',window.geographies)

    def test_archive_scope_mismatch_does_not_replace_editor(self):
        from worldforge.storage import save_project
        from PySide6.QtWidgets import QMessageBox
        window = self.make_window()
        dataset = window.activate_registered_dataset('histogis-1914-provinces')
        project = Project(dataset.reference, geography_metadata=replace(dataset.metadata,geographic_scope='wrong-country'))
        path = self.root/'wrong-scope.json'
        save_project(path,project)
        before = window.editor
        with patch.object(QMessageBox,'critical') as message:
            self.assertFalse(window.open_project(path))
            self.assertIn('范围',message.call_args.args[2])
        self.assertIs(window.editor,before)

    def test_original_v06_schema2_save_binds_only_to_exact_prussian_ids(self):
        path = CATALOG_PATH.parents[2]/'outputs'/'WorldForge-v0.6-普鲁士行省示例.json'
        if not path.exists():
            # Deterministic format fixture, explicitly NOT a recovered personal save.
            path = Path(__file__).parent/'fixtures'/'prussia-schema2.json'
        original = path.read_bytes()
        old = decode_project(original)
        window = self.make_window()
        window.activate_registered_dataset('histogis-1914-provinces')
        self.assertTrue(window.open_project(path))
        self.assertEqual(window.editor.project.ownership,old.ownership)
        self.assertEqual(window.editor.project.countries,old.countries)
        self.assertEqual(window.editor.project.geography_metadata.geographic_scope,'prussia')
        self.assertEqual(path.read_bytes(),original)
