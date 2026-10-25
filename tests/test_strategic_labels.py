"""Independent strategic labels: real transform, long CJK names and wheel bursts."""
import unittest
from unittest.mock import patch
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from worldforge.country_labels import CountryLabelPolicy
from worldforge.map_export import render_map
from worldforge.models import MapFeature
from worldforge.political_geometry import PoliticalGeometry
from worldforge.project import Editor, Project
import test_region_mode as fixtures

class PolicyTests(unittest.TestCase):
    def test_continental_and_close_hysteresis(self):
        p=CountryLabelPolicy()
        for scale,band in [(2.25,'world'),(6.5,'strategy'),(6,'strategy'),(5.49,'world'),
                           (17.28,'strategy'),(63,'strategy'),(64,'close'),(60,'close'),
                           (52.01,'close'),(52,'strategy'),(17.28,'strategy')]:
            self.assertEqual(p.update(scale),band)

    def test_manual_display_modes_keep_scale_policy_independent(self):
        p=CountryLabelPolicy()
        p.update(80)
        self.assertIsNone(p.visible_band())
        p.set_mode('always')
        self.assertEqual(p.visible_band(),'strategy')
        p.set_mode('hidden')
        self.assertIsNone(p.visible_band())
        p.set_mode('automatic')
        self.assertIsNone(p.visible_band())
        p.update(50)
        self.assertEqual(p.visible_band(),'strategy')
        with self.assertRaises(ValueError): p.set_mode('invalid')

class StrategicLabelTests(unittest.TestCase):
    setUpClass=classmethod(fixtures.RegionModeTests.setUpClass.__func__)
    setUp=fixtures.RegionModeTests.setUp
    tearDown=fixtures.RegionModeTests.tearDown

    def country(self):
        cid=self.window.create_country('大德意志帝国','#737272')
        self.window._apply_edit(self.window.editor.assign_many(['0','1','2','3'],cid))
        return cid

    def scale_to(self,scale):
        self.view.scale(scale/self.view.transform().m11(),scale/self.view.transform().m11())
        self.view.centerOn(4,-4)
        self.view.political.update_labels()

    def visible(self,cid):
        item=self.view.political.label_items.get(cid)
        return bool(item and item.isVisible())

    def test_real_scale_long_name_world_continent_near_in_all_modes_and_lods(self):
        cid=self.country()
        for mode in ('automatic','administrative','political'):
            self.view.set_display_mode(mode)
            for manual in (0,1,2,None):
                self.view.lod.policy.manual=manual
                for scale,shown in ((2.25,True),(17.28,True),(80,False),(60,False),(50,True)):
                    self.scale_to(scale)
                    self.assertEqual(self.visible(cid),shown,(mode,manual,scale))
                self.assertEqual(len(self.view.political.label_items),1)

    def test_fast_wheel_burst_defers_expensive_layout_once_and_keeps_exact_geometry(self):
        cid=self.country()
        self.scale_to(2.25)
        overlay=self.view.political
        before=overlay.layout_computations
        unions=overlay.engine.union_count
        for _ in range(6):
            point=QPointF(self.view.viewport().rect().center())
            event=QWheelEvent(point,point,QPoint(),QPoint(0,120),Qt.MouseButton.NoButton,
                 Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.NoScrollPhase,False)
            self.view.wheelEvent(event)
        self.assertEqual(overlay.layout_computations,before)
        QTest.qWait(150)
        self.assertLessEqual(overlay.layout_computations-before,1)
        self.assertTrue(self.visible(cid))
        self.assertEqual(overlay.engine.union_count,unions)

    def test_png_uses_view_visibility_not_output_resolution_or_map_mode(self):
        cid=self.country()
        self.view.set_display_mode('administrative')
        overlay=self.view.political
        source=QRectF(-2,-10,20,14)
        self.scale_to(17.28)
        with patch.object(overlay,'layout_labels',wraps=overlay.layout_labels) as labels:
            render_map(self.view,source,1200)
            self.assertTrue(labels.called)
        self.scale_to(80)
        with patch.object(overlay,'layout_labels',wraps=overlay.layout_labels) as labels:
            render_map(self.view,source,1200)
            self.assertFalse(labels.called)
        self.assertFalse(self.visible(cid))

    def test_toolbar_mode_overrides_close_and_png_without_lod_change(self):
        cid=self.country()
        self.view.set_display_mode('administrative')
        self.view.lod.policy.manual=2
        self.scale_to(80)
        self.assertFalse(self.visible(cid))
        self.window.label_selector.setCurrentIndex(
            self.window.label_selector.findData('always'))
        self.assertEqual(self.view.lod.level,2)
        self.assertEqual(self.view.political.label_policy.band,'close')
        self.assertTrue(self.view.political.labels_visible())
        self.assertTrue(self.visible(cid))
        source=QRectF(-2,-10,20,14)
        shown=render_map(self.view,source,600)
        self.window.label_selector.setCurrentIndex(
            self.window.label_selector.findData('hidden'))
        self.assertFalse(self.visible(cid))
        self.assertFalse(self.view.political.labels_visible())
        self.assertNotEqual(shown,render_map(self.view,source,600))
        self.window.label_selector.setCurrentIndex(
            self.window.label_selector.findData('automatic'))
        self.assertFalse(self.visible(cid))

    def test_resize_rename_project_switch_and_pending_timer(self):
        cid=self.country();self.scale_to(17.28)
        overlay=self.view.political
        count=overlay.layout_computations
        self.window.resize(self.window.width()+100,self.window.height()+30)
        self.app.processEvents()
        self.assertGreater(overlay.layout_computations,count)
        self.window._apply_edit(self.window.editor.update_country(cid,name='德意志联邦'))
        self.assertTrue(any(k[0]=='德意志联邦' for k in overlay.text_paths))
        overlay.update_labels(defer=True)
        self.window._replace_editor(Editor(Project(),self.window.editor.feature_ids))
        QTest.qWait(100)
        self.assertFalse(overlay.label_items)

    def test_compact_world_annotation_never_overlaps_foreign_owned_land(self):
        from test_political import ring
        a=MapFeature('a','fixture',((ring(0,0,2,2),),),{},1)
        b=MapFeature('b','fixture',((ring(-20,-20,20,20),ring(0,0,2,2)),),{},1)
        overlay=self.view.political
        overlay.engine=PoliticalGeometry({'a':a,'b':b})
        e=Editor(Project(),['a','b'])
        cid,_=e.create_country('大德意志帝国','#123456')
        other,_=e.create_country('B','#abcdef')
        e.assign('a',cid);e.assign('b',other)
        overlay.project=e.project;overlay.engine.sync(e.project)
        source=QRectF(-50,-50,100,100)
        self.assertNotIn(cid,{p.country_id for p in overlay.layout_labels(source,2.25,225,225)})
        e.assign('b',None);overlay.engine.sync(e.project)
        self.assertIn(cid,{p.country_id for p in overlay.layout_labels(source,2.25,225,225)})

    def test_country_labels_work_without_lod_controller_rendering(self):
        cid=self.country()
        self.view.lod.enabled=False
        self.view.set_display_mode('administrative')
        self.scale_to(17.28)
        self.assertTrue(self.visible(cid))
        self.assertEqual(self.view.political.label_items[cid].zValue(),40)
        self.assertEqual(self.view.political.label_items[cid].acceptedMouseButtons(),Qt.MouseButton.NoButton)

    def test_route_cache_changes_only_with_owned_geometry(self):
        cid=self.country()
        overlay=self.view.political
        self.scale_to(17.28)
        analyzed=overlay.route_analyses
        self.assertGreater(analyzed,0)
        for scale in (19,23,17.28): self.scale_to(scale)
        self.assertEqual(overlay.route_analyses,analyzed)
        source=QRectF(-2,-10,20,14)
        original_png=render_map(self.view,source,600)
        self.window._apply_edit(self.window.editor.update_country(cid,name='德意志联邦'))
        self.assertEqual(overlay.route_analyses,analyzed)
        self.assertNotEqual(original_png,render_map(self.view,source,600))
        self.window._apply_edit(self.window.editor.assign('4',cid))
        self.assertGreater(overlay.route_analyses,analyzed)
        newest=overlay.route_analyses
        self.window._apply_edit(self.window.editor.undo())
        self.assertNotIn('4',overlay.engine.countries[cid].members)
        # Deferred view updates need not run until Qt processes events; request
        # a concrete layout to verify that restored geometry invalidates it.
        overlay.layout_labels(source,17.28,600,420)
        self.assertGreater(overlay.route_analyses,newest)
