"""Unified LOD over active history, passive modern/history and raster references."""
from dataclasses import replace
import unittest
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QTransform
from shapely.geometry import Point
from worldforge.map_export import render_map
from worldforge.map_view import polygon_path
import test_historical_selection as fixtures


class HistoricalLODTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.HistoricalSelectionTests.setUpClass.__func__)
    setUp = fixtures.HistoricalSelectionTests.setUp
    tearDown = fixtures.HistoricalSelectionTests.tearDown
    click = fixtures.HistoricalSelectionTests.click

    def manual(self, level):
        self.window.lod_selector.setCurrentIndex(level+1)
        self.app.processEvents()

    def test_actual_scale_hysteresis_and_passive_background(self):
        self.window.lod_selector.setCurrentIndex(0)
        context = self.view.context
        before = (context.geometry_builds,context.region_builds,context.political_builds,self.view.lod.rebuilds)
        home=self.view.transform().m11()/self.view.lod.effective_scale()
        for scale, level in ((1,0),(4.1,1),(3.6,1),(3.1,0),(12.2,2),(10,2),(9.5,1),(1,0)):
            self.view.setTransform(QTransform.fromScale(home*scale,home*scale))
            self.view.lod.scale_changed()
            self.assertEqual(self.view.lod.level,level)
            self.assertEqual(context.level,level)
            self.assertTrue(all(item.isVisible() == (level==2) for item in context.items['modern']))
            self.assertEqual(context.details['modern']['coast'].isVisible(),level<2)
        self.assertEqual(before,(context.geometry_builds,context.region_builds,context.political_builds,self.view.lod.rebuilds))
        self.view.fit_world()
        self.assertEqual(context.level,0)

    def test_manual_levels_and_ungrouped_history_regional_lines(self):
        self.window.label_selector.setCurrentIndex(self.window.label_selector.findData('hidden'))
        source = QRectF(-1,-5,10,6)
        self.window.replace_reference(replace(self.reference,visible=False))
        self.window.context_actions['modern'].setChecked(False)
        self.window._apply_edit(self.window.editor.assign_many(self.ids[:2],self.cid))
        for level in (0,1,2,0):
            self.manual(level)
            self.assertEqual(self.view.lod.items['regions'].isVisible(),level>=1)
            image = render_map(self.view,source,1000)
            edge = image.pixelColor(500,300)
            if level==0: self.assertEqual(edge.name(),'#365e9e')
            else: self.assertNotEqual(edge.name(),'#365e9e')
            self.assertEqual(self.view.feature_at(QPointF(2,-2)).feature_id,self.ids[0])

    def test_mixed_region_political_boundary_and_neutral_fill(self):
        self.window.label_selector.setCurrentIndex(self.window.label_selector.findData('hidden'))
        other = self.window.create_country('另一国','#a64444')
        self.window._apply_edit(self.window.editor.create_region('历史分组',self.ids[:2])[1])
        self.window._apply_edit(self.window.editor.assign(self.ids[0],self.cid))
        self.window._apply_edit(self.window.editor.assign(self.ids[1],other))
        self.window.replace_reference(replace(self.reference,visible=False))
        self.window.context_actions['modern'].setChecked(False)
        for level in range(3):
            self.manual(level)
            self.assertTrue(self.view.political.engine.boundary.covers(Point(4,2)))
            self.assertTrue(any(k.startswith('border:') and i.isVisible() for k,i in self.view.lod.items.items()))
            image = render_map(self.view,QRectF(-1,-5,10,6),1000)
            self.assertEqual(image.pixelColor(300,300).name(),'#365e9e')
            self.assertEqual(image.pixelColor(700,300).name(),'#a64444')
        self.window._apply_edit(self.window.editor.assign(self.ids[1],self.cid))
        self.manual(0)
        self.assertFalse(self.view.political.engine.boundary.covers(Point(4,2)))

    def test_modern_region_and_political_caches_follow_ownership_not_adm0(self):
        context = self.view.context
        self.manual(0)
        engine = context.engines['modern']
        self.assertTrue(engine.boundary.covers(Point(12,2)))
        self.assertFalse(engine.boundary.covers(Point(4,2)))
        self.assertFalse(context.details['modern']['regions'].isVisible())
        self.manual(1)
        self.assertTrue(context.details['modern']['regions'].isVisible())
        self.assertTrue(all(not item.isVisible() for item in context.items['modern']))
        geometry_builds = context.geometry_builds
        self.window.activate_geography('modern')
        self.window._apply_edit(self.window.editor.assign('0',self.cid))
        self.window.activate_geography(self.key)
        self.assertEqual(context.geometry_builds,geometry_builds+1)  # passive history first created
        self.assertTrue(context.engines['modern'].boundary.covers(Point(2,0)))
        self.assertTrue(context.details['modern']['political'].isVisible())

    def test_passive_history_switching_tools_and_display_modes(self):
        self.window._apply_edit(self.window.editor.create_region('历史分组',self.ids[:2])[1])
        for level in range(3):
            self.manual(level)
            tool = self.view.tool
            self.window.activate_geography('modern')
            context = self.view.context
            self.assertEqual(context.level,level)
            history = context.items['historical']
            self.assertEqual(context.details['historical']['coast'].isVisible(),level<2)
            for index,item in enumerate(history):
                expected = level==2 or level==1 and index%2 and item.data(0) not in set(self.ids[:2])
                self.assertEqual(item.isVisible(),bool(expected))
            for mode in ('administrative','political','automatic'):
                self.view.set_display_mode(mode)
                self.assertEqual(context.level,level)
            self.window.activate_geography(self.key)
            self.assertEqual(self.view.lod.level,level)
            self.assertEqual(self.view.tool,tool)

    def test_selection_preview_and_reference_transform_are_independent(self):
        raster = self.view.references.items[self.reference.layer_id]
        transform = raster.transform()
        from PySide6.QtWidgets import QGraphicsPathItem
        preview = QGraphicsPathItem(polygon_path(self.window.editor.project.custom_features[0].polygons[0]))
        preview.setZValue(35)
        self.view.scene().addItem(preview)
        self.addCleanup(lambda:self.view.scene().removeItem(preview))
        for level in range(3):
            self.manual(level)
            self.click(2,2)
            self.click(15,1,Qt.KeyboardModifier.ControlModifier)
            self.assertEqual(self.view.selected_ids,{self.ids[0],self.ids[2]})
            self.assertTrue(all(item.opacity()==1 for fid in self.view.selected_ids for item in self.view.feature_items[fid]))
            self.assertTrue(preview.isVisible())
            self.assertEqual(raster.transform(),transform)
            self.assertTrue(raster.isVisible())
            self.assertEqual(raster.opacity(),1)
            self.assertTrue(self.window.assign_selected())
            self.window._apply_edit(self.window.editor.undo())
            self.assertFalse(self.window.editor.project.ownership)
            self.window._apply_edit(self.window.editor.redo())
            self.assertEqual(len(self.window.editor.project.ownership),2)
            self.window.clear_selected()

    def test_hidden_active_layer_still_updates_passive_lod_and_empty_history(self):
        self.window.context_actions['historical'].setChecked(False)
        for level in range(3):
            self.manual(level)
            self.assertTrue(all(i.isVisible() == (level==2) for i in self.view.context.items['modern']))
            self.assertIsNone(self.view.feature_at(QPointF(2,-2)))
        self.window.context_actions['historical'].setChecked(True)
        self.window._apply_edit(self.window.editor.set_custom_features(()))
        self.window.activate_geography('modern')
        self.assertFalse(self.view.context.items['historical'])

    def test_save_reload_and_png_native_scene_boundary_agreement(self):
        self.window.replace_reference(replace(self.reference,visible=False))
        self.window.context_actions['modern'].setChecked(False)
        self.window._apply_edit(self.window.editor.assign_many(self.ids[:2],self.cid))
        self.window.label_selector.setCurrentIndex(self.window.label_selector.findData('hidden'))
        source = QRectF(-1,-5,10,6)
        for level in range(3):
            self.manual(level)
            self.view.cancel_selection()
            exported = render_map(self.view,source,1000)
            native = QImage(1000,600,QImage.Format.Format_ARGB32)
            native.fill(self.view.backgroundBrush().color())
            painter = QPainter(native)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            self.view.scene().render(painter,QRectF(0,0,1000,600),source,Qt.AspectRatioMode.IgnoreAspectRatio)
            painter.end()
            for x,y in ((300,300),(500,300),(700,300)):
                self.assertEqual(native.pixelColor(x,y),exported.pixelColor(x,y),(level,x,y))
        saved = self.root/'lod-history.json'
        self.assertTrue(self.window.save_project(saved))
        self.manual(0)
        self.assertTrue(self.window.open_project(saved))
        self.assertEqual(self.view.lod.level,0)
        self.assertEqual(len(self.window.editor.feature_ids),4)
        self.assertEqual(len(self.window.editor.project.ownership),2)
        self.view.fit_world()
        self.assertEqual(self.view.lod.level,0)

    def test_passive_boundary_visibility_matches_native_png_with_raster(self):
        self.window.label_selector.setCurrentIndex(self.window.label_selector.findData('hidden'))
        self.window.replace_reference(replace(self.reference,opacity=.7))
        source = QRectF(-1,-13,20,15)
        for editing in ('history','modern'):
            if editing=='modern': self.window.activate_geography('modern')
            for level in range(3):
                self.manual(level)
                self.view.cancel_selection()
                exported = render_map(self.view,source,1000)
                native = QImage(1000,750,QImage.Format.Format_ARGB32)
                native.fill(self.view.backgroundBrush().color())
                painter = QPainter(native)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                self.view.scene().render(painter,QRectF(0,0,1000,750),source,Qt.AspectRatioMode.IgnoreAspectRatio)
                painter.end()
                for x,y in ((250,400),(450,350),(250,550),(150,550)):
                    a,b=native.pixelColor(x,y),exported.pixelColor(x,y)
                    self.assertLessEqual(max(abs(a.red()-b.red()),abs(a.green()-b.green()),abs(a.blue()-b.blue())),2,(editing,level,x,y,a.name(),b.name()))

    def test_label_visibility_independent_of_manual_lod_and_export(self):
        self.window._apply_edit(self.window.editor.update_country(self.cid,name='帝国'))
        self.window._apply_edit(self.window.editor.assign_many(self.ids[:2],self.cid))
        self.window.label_selector.setCurrentIndex(self.window.label_selector.findData('always'))
        self.view.fitInView(QRectF(-3,-10,18,15),Qt.AspectRatioMode.KeepAspectRatio)
        for level in range(3):
            self.manual(level)
            self.view.political.update_labels()
            self.assertTrue(self.view.political.labels_visible())
            self.assertTrue(any(i.isVisible() for i in self.view.political.label_items.values()))
        shown = self.view.render_map_image(800)
        self.window.label_selector.setCurrentIndex(self.window.label_selector.findData('hidden'))
        hidden = self.view.render_map_image(800)
        self.assertNotEqual(shown,hidden)

    def test_same_color_countries_keep_real_passive_political_border(self):
        self.window.activate_geography('modern')
        second = self.window.create_country('同色另一国','#365e9e')
        self.window._apply_edit(self.window.editor.assign('0',self.cid))
        self.window._apply_edit(self.window.editor.assign('1',second))
        self.window.activate_geography(self.key)
        self.manual(0)
        context = self.view.context
        self.assertTrue(context.engines['modern'].boundary.covers(Point(4,2)))
        build = context.geometry_builds
        self.window.activate_geography('modern')
        self.window._apply_edit(self.window.editor.assign('1',self.cid))
        self.window.activate_geography(self.key)
        self.assertFalse(context.engines['modern'].boundary.covers(Point(4,2)))
        self.assertEqual(context.geometry_builds,build)

    def test_real_wheel_and_home_do_not_rebuild_context_geometry(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QWheelEvent
        self.window.lod_selector.setCurrentIndex(0)
        self.view.fit_world()
        context = self.view.context
        before = (context.geometry_builds,context.region_builds,context.political_builds)
        for _ in range(18):
            local = QPointF(self.view.viewport().rect().center())
            event = QWheelEvent(local,local,QPoint(),QPoint(0,120),Qt.MouseButton.NoButton,
                                Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.NoScrollPhase,False)
            self.view.wheelEvent(event)
        self.assertEqual(self.view.lod.level,2)
        self.assertTrue(all(i.isVisible() for i in context.items['modern']))
        self.view.fit_world()
        self.assertEqual(self.view.lod.level,0)
        self.assertFalse(any(i.isVisible() for i in context.items['modern']))
        self.assertEqual(before,(context.geometry_builds,context.region_builds,context.political_builds))

    def test_fresh_window_reopens_history_in_auto_lod_without_dense_background(self):
        from time import perf_counter
        from worldforge.app import MainWindow
        from test_region_mode import Source
        self.window._apply_edit(self.window.editor.assign_many(self.ids[:2],self.cid))
        saved = self.root/'fresh-auto-lod.json'
        self.assertTrue(self.window.save_project(saved))
        modern = self.window.geographies['modern'].features
        fresh = MainWindow(Source(()),Source(modern))
        fresh.smoke_test = True
        fresh.show()
        try:
            started = perf_counter()
            while not fresh._is_editor_ready() and perf_counter()-started<5: self.app.processEvents()
            self.assertTrue(fresh._is_editor_ready())
            self.assertTrue(fresh.open_project(saved))
            fresh.map_view.fit_world()
            self.assertIsNone(fresh.map_view.lod.policy.manual)
            self.assertEqual(fresh.map_view.lod.level,0)
            self.assertFalse(any(i.isVisible() for i in fresh.map_view.context.items['modern']))
            self.assertEqual(len(fresh.editor.feature_ids),4)
            self.assertEqual(len(fresh.editor.project.ownership),2)
            self.assertEqual(fresh.map_view.feature_at(QPointF(2,-2)).feature_id,self.ids[0])
        finally:
            for workspace in fresh.geographies.values(): workspace.editor.mark_saved()
            fresh.close()
            self.app.processEvents()
