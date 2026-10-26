"""Synthetic raster fixtures validate extraction, never substitute product GIS."""
from dataclasses import replace
import json
import unittest

import numpy as np
from shapely.geometry import Point
from worldforge.boundary_extraction import ExtractionOptions, extract_boundary
from worldforge.custom_geography import feature_from_candidate, geometry, new_custom_project
from worldforge.georeferencing import ReferenceLayer
from worldforge.project import Editor
from worldforge.storage import decode_project, encode_project, ProjectError


TRANSFORM = (.1, 0, 0, 0, .1, -60)


def raster():
    image = np.full((240, 300, 3), 245, np.uint8)
    image[30:180, 30:140] = (100, 170, 90)
    return image


class ExtractionTests(unittest.TestCase):
    def extract(self, image, seeds=((60, 80),), **values):
        return extract_boundary(image, seeds, TRANSFORM, ExtractionOptions(radius=250, closing=0, **values))

    def test_closed_region_and_adjacent_different_color(self):
        image = raster()
        image[30:180, 140:250] = (200, 120, 80)
        result = self.extract(image)
        self.assertEqual(result.components, 1)
        self.assertLess(result.pixel_geometry.bounds[2], 141)
        self.assertTrue(result.geography.contains(Point(6, 52)))

    def test_disconnected_same_color_requires_explicit_island_seed(self):
        image = raster()
        image[50:90, 200:240] = (100, 170, 90)
        self.assertEqual(self.extract(image).geography.geom_type, 'Polygon')
        result = self.extract(image, ((60, 80), (220, 70)))
        self.assertEqual(result.geography.geom_type, 'MultiPolygon')
        self.assertEqual(len(result.geography.geoms), 2)

    def test_small_text_holes_fill_but_large_inner_ring_remains(self):
        image = raster()
        image[70:75, 70:73] = 0
        image[110:140, 70:100] = 245
        result = self.extract(image, text_hole_area=30)
        self.assertEqual(result.filled_holes, 1)
        self.assertEqual(len(result.pixel_geometry.interiors), 1)
        self.assertTrue(result.pixel_geometry.contains(Point(71, 72)))
        self.assertFalse(result.pixel_geometry.contains(Point(80, 120)))

    def test_background_leak_and_invalid_parameters_are_not_candidates(self):
        with self.assertRaisesRegex(ValueError, '边缘'):
            self.extract(raster(), ((1, 1),))
        with self.assertRaises(ValueError): self.extract(raster(), tolerance=-1)
        with self.assertRaises(ValueError): self.extract(raster(), ((900, 0),))

    def test_tolerance_and_simplification_are_explicit(self):
        image = raster()
        image[60:120, 80:100] = (107, 175, 94)
        narrow = self.extract(image, tolerance=0, text_hole_area=0, simplify=0)
        wider = self.extract(image, tolerance=25, text_hole_area=0, simplify=1)
        self.assertLess(narrow.pixel_count, wider.pixel_count)
        self.assertTrue(wider.geography.is_valid)

    def test_same_color_connected_neighbors_are_ambiguous_not_automatically_saved(self):
        image = raster()
        image[30:180, 140:210] = (100, 170, 90)
        result = self.extract(image)
        self.assertGreater(result.pixel_geometry.bounds[2], 200)
        self.assertTrue(any('人工检查' in note for note in result.warnings))


class CustomGeographyTests(unittest.TestCase):
    def setUp(self):
        self.project = new_custom_project('用户历史层', 1914)
        self.editor = Editor(self.project, ())
        self.layer = ReferenceLayer('地图.png', '真实来源待用户核实', image_sha256='a' * 64, width=300, height=240)
        self.candidate = extract_boundary(raster(), [(60, 80)], TRANSFORM,
                                           ExtractionOptions(radius=250, closing=0))
        self.feature = feature_from_candidate(self.candidate, self.project.dataset, self.layer,
                        [(60, 80)], ExtractionOptions(), TRANSFORM, '测试地区')

    def test_create_assign_rename_undo_redo_and_stable_ids(self):
        self.editor.set_custom_features((self.feature,))
        cid, _ = self.editor.create_country('架空国', '#224466')
        self.editor.assign(self.feature.feature_id, cid)
        self.editor.set_custom_features((replace(self.feature, name='新名称'),))
        self.editor.undo()
        self.assertEqual(self.project.custom_features[0].name, '测试地区')
        self.editor.redo()
        self.assertEqual(self.project.custom_features[0].feature_id, self.feature.feature_id)
        self.assertEqual(self.project.ownership[self.feature.feature_id], cid)

    def test_embedded_save_roundtrip_and_cross_dataset_rejection(self):
        self.editor.set_custom_features((self.feature,))
        cid, _ = self.editor.create_country('架空国', '#224466')
        self.editor.assign(self.feature.feature_id, cid)
        self.editor.create_region('地区分组', [self.feature.feature_id])
        raw = encode_project(self.project)
        self.assertEqual(json.loads(raw)['schema_version'], 6)
        restored = decode_project(raw)
        self.assertEqual(restored, self.project)
        self.assertTrue(geometry(restored.custom_features[0]).is_valid)
        other = new_custom_project('另一图层', 1914)
        with self.assertRaises(ValueError): Editor(other, ()).set_custom_features((self.feature,))

    def test_creation_undo_removes_only_custom_geometry(self):
        before = self.project.dataset
        self.editor.set_custom_features((self.feature,))
        self.editor.undo()
        self.assertFalse(self.editor.feature_ids)
        self.assertEqual(self.project.dataset, before)
        self.editor.redo()
        self.assertIn(self.feature.feature_id, self.editor.feature_ids)

    def test_overlap_and_corrupt_embedded_geometry_rejected(self):
        self.editor.set_custom_features((self.feature,))
        duplicate = replace(self.feature, feature_id=self.feature.feature_id[:-1] + ('a' if self.feature.feature_id[-1] != 'a' else 'b'))
        with self.assertRaisesRegex(ValueError, '重叠'):
            self.editor.set_custom_features((self.feature, duplicate))
        raw = encode_project(self.project).replace(b'"manual_extraction": true', b'"manual_extraction": false')
        with self.assertRaises(ProjectError): decode_project(raw)
