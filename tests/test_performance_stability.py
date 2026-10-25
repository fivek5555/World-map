"""Resource lifetime and render work checks, independent of machine timing."""
import unittest
from unittest.mock import patch

from PySide6.QtCore import QRectF, Qt
from worldforge.map_export import render_map
import test_region_mode as fixtures


class StabilityTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.RegionModeTests.setUpClass.__func__)
    setUp = fixtures.RegionModeTests.setUp
    tearDown = fixtures.RegionModeTests.tearDown

    def country(self):
        cid = self.window.create_country('帝国', '#737272')
        self.window._apply_edit(self.window.editor.assign_many(['0', '1', '2', '3'], cid))
        return cid

    def test_unchanged_sync_avoids_path_conversion_and_full_viewport_update(self):
        self.country()
        self.view.set_region_mode(False)
        self.view.set_display_mode('political')
        count = self.view.lod.rebuilds
        with patch('worldforge.region_view.geometry_path') as convert, \
                patch.object(self.view.viewport(), 'update') as update:
            for _ in range(10): self.view.sync_regions()
            convert.assert_not_called()
            update.assert_not_called()
        self.assertEqual(self.view.lod.rebuilds, count)
        self.assertFalse(self.view.political.border_item.isVisible())
        self.view.set_display_mode('political')
        if self.view.lod.level == 2:
            self.assertTrue(all(item.pen().style() != Qt.PenStyle.NoPen
                                for items in self.view.layers['ADM1'].items.values() for item in items))

    def test_many_renames_keep_caches_bounded_and_latest_name_visible(self):
        cid = self.country()
        self.view.political.set_label_mode('always')
        original_count = len(self.view.scene().items())
        for index in range(160):
            self.window._apply_edit(self.window.editor.update_country(cid, name=f'帝国{index}'))
        overlay = self.view.political
        for cache in (overlay.text_paths, overlay.glyph_paths, overlay.word_paths):
            self.assertLessEqual(len(cache), cache.limit)
        self.assertLessEqual(len(overlay.layout_cache), 16)
        self.assertEqual(len(self.view.scene().items()), original_count)
        self.assertTrue(overlay.label_items[cid].isVisible())
        self.assertEqual(self.window.editor.project.countries[cid].name, '帝国159')

    def test_dataset_removal_releases_derived_items_and_geometry(self):
        self.country()
        self.assertTrue(self.view.lod._hit_items)
        self.assertTrue(self.view.region_overlay.cache)
        self.view.remove_layer('ADM1')
        self.assertFalse(self.view.lod.items)
        self.assertFalse(self.view.lod.country_cache)
        self.assertFalse(self.view.lod.coast_cache)
        self.assertFalse(self.view.lod._hit_items)
        self.assertFalse(hasattr(self.view.lod, 'hit_index'))
        self.assertIsNone(self.view.region_overlay.engine)
        self.assertIsNone(self.view.region_overlay.features)
        self.assertFalse(self.view.region_overlay.items)
        self.assertFalse(self.view.political.text_paths)
        self.assertFalse(any(item.data(1) in {'LOD', 'REGION'} for item in self.view.scene().items()))

    def test_region_union_shares_feature_geometry_with_political_engine(self):
        self.country()
        self.assertIs(self.view.region_overlay.engine, self.view.political.engine)
        self.window._apply_edit(self.window.editor.update_region(self.key, members=['0', '1']))
        self.assertIs(self.view.lod.region_cache[self.key][1], self.view.region_overlay.cache[self.key][1])

    def test_all_region_outlines_retained_without_mutating_shared_paths(self):
        self.country()
        original = self.view.region_overlay.cache[self.key][1].elementCount()
        second, event = self.window.editor.create_region('Separate region', ['4'])
        self.window._apply_edit(event)
        self.window.lod_selector.setCurrentIndex(2)
        cache = self.view.lod.region_cache
        self.assertEqual(cache[self.key][1].elementCount(), original)
        self.assertEqual(cache[second][1].elementCount(), 5)
        outlines = self.view.lod.items['regions'].path()
        self.assertEqual(outlines.elementCount(), original + 5)
        self.assertTrue(outlines.boundingRect().contains(QRectF(0, -4, 16, 4)))

    def test_viewport_export_matches_crop_at_same_scale(self):
        self.country()
        self.view.political.set_label_mode('hidden')
        for level in (0, 1, 2):
            self.window.lod_selector.setCurrentIndex(level + 1)
            source = QRectF(1, -7, 6, 6)
            image = render_map(self.view, source, 300)
            expanded = render_map(self.view, QRectF(0, -8, 8, 8), 400).copy(50, 50, 300, 300)
            self.assertEqual(image.copy(2, 2, 296, 296), expanded.copy(2, 2, 296, 296), level)
