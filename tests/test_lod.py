"""LOD display tests over exact synthetic UI fixtures; no product data written."""
import unittest
from pathlib import Path
import tempfile
from PySide6.QtCore import QPointF, QRectF, Qt
from shapely.geometry import Point
from worldforge.lod import DetailPolicy
from worldforge.map_export import render_map
import test_region_mode as fixtures


class PolicyTests(unittest.TestCase):
    def test_hysteresis_and_manual(self):
        p = DetailPolicy()
        for scale, expected in [(1,0),(4,1),(3.5,1),(3.19,0),(12,2),(10,2),(9.59,1),(2,0)]:
            self.assertEqual(p.update(scale),expected)
        p.manual = 2
        self.assertEqual(p.update(.1),2)
        p.manual = None
        self.assertEqual(p.update(.1),0)


class LODUITests(unittest.TestCase):
    setUpClass = classmethod(fixtures.RegionModeTests.setUpClass.__func__)
    setUp = fixtures.RegionModeTests.setUp
    tearDown = fixtures.RegionModeTests.tearDown
    click = fixtures.RegionModeTests.click

    def manual(self, level):
        self.window.lod_selector.setCurrentIndex(level+1)

    def test_actual_fit_scale_and_editing_independence(self):
        mode, tool = self.view.region_mode, self.view.tool
        self.view.fit_world()
        self.assertEqual(self.view.lod.level,0)
        self.view.fitInView(QRectF(0,-8,8,8),Qt.AspectRatioMode.KeepAspectRatio)
        self.assertEqual(self.view.lod.level,2)
        self.manual(1)
        self.view.fit_world()
        self.assertEqual(self.view.lod.level,1)
        self.assertEqual((self.view.region_mode,self.view.tool),(mode,tool))

    def test_region_and_fine_visibility(self):
        for level in range(3):
            self.manual(level)
            self.assertEqual(self.view.lod.items['fine'].isVisible(),level==2)
            self.assertEqual(self.view.lod.items['regions'].isVisible(),level>=1)
        self.assertEqual(self.view.lod.region_cache[self.key][1].boundingRect(),QRectF(0,-8,8,8))

    def test_mixed_ownership_boundary_retained_in_region_editing(self):
        a = self.window.create_country('A','#ff0000')
        b = self.window.create_country('B','#0000ff')
        self.window._apply_edit(self.window.editor.assign_many(['0','2'],a))
        self.window._apply_edit(self.window.editor.assign_many(['1','3'],b))
        for level in range(3):
            self.manual(level)
            boundary = self.view.political.engine.boundary
            self.assertTrue(boundary.covers(Point(4,2)))
            self.assertTrue(any(k.startswith('border:') and item.isVisible() and not item.path().isEmpty() for k,item in self.view.lod.items.items()))
            image = render_map(self.view,QRectF(-1,-9,10,10),1000)
            color = image.pixelColor(500,700)
            self.assertLess(color.red(),100)
            self.assertLess(color.blue(),150)
            self.assertEqual(self.window.editor.project.ownership,{'0':a,'2':a,'1':b,'3':b})

    def test_hidden_precise_hits_selection_and_atomic_brush(self):
        cid = self.window.create_country('Test','#123456')
        self.manual(0)
        self.assertEqual(self.view.feature_at(QPointF(2,-2)).feature_id,'0')
        self.click(2)
        self.assertEqual(self.window.editor.project.counts()[cid],4)
        self.window._apply_edit(self.window.editor.undo())
        self.assertFalse(self.window.editor.project.ownership)
        self.window.region_mode_selector.setCurrentIndex(0)
        self.window.country_panel.mode.setCurrentIndex(self.window.country_panel.mode.findData('brush'))
        self.click(2)
        self.assertEqual(self.window.editor.project.counts()[cid],1)

    def test_zoom_only_reuses_geometry_and_updates_dataset(self):
        self.manual(0)
        path = self.view.lod.region_cache[self.key][1]
        count = self.view.lod.rebuilds
        for level in (1,2,0,2):
            self.manual(level)
            self.view.scale(1.01,1.01)
        self.assertIs(self.view.lod.region_cache[self.key][1],path)
        self.assertEqual(self.view.lod.rebuilds,count)
        self.window._apply_edit(self.window.editor.update_region(self.key,members=['0','1']))
        self.assertIsNot(self.view.lod.region_cache[self.key][1],path)

    def test_png_respects_level_and_project_roundtrip(self):
        images = []
        for level in (0,1,2):
            self.manual(level)
            images.append(render_map(self.view,QRectF(-1,-9,10,10),500))
        self.assertNotEqual(images[0],images[1])
        self.assertNotEqual(images[1],images[2])
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp)/'lod-test.json'
            self.assertTrue(self.window.save_project(file))
            self.assertTrue(self.window.open_project(file))
            self.assertEqual(len(self.window.editor.project.regions),1)
            self.assertNotIn('lod',file.read_text())


    def test_reference_transform_and_visibility_survive_lod(self):
        from dataclasses import replace
        from PySide6.QtGui import QImage, QColor
        from worldforge.georeferencing import ControlPoint, fit_affine
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'test-only.png'
            image = QImage(100,100,QImage.Format.Format_RGB32)
            image.fill(QColor('red'))
            image.save(str(path))
            from legacy_maps import install_reference
            layer = install_reference(self.window, path)
            points = (ControlPoint(0,0,0,8),ControlPoint(100,0,8,8),ControlPoint(0,100,0,0))
            layer = replace(layer,control_points=points,transform=fit_affine(points).coefficients,adjustment=(.1,.2,.1,1.01),opacity=.4)
            self.window.replace_reference(layer)
            item = self.view.references.items[layer.layer_id]
            transform = item.transform()
            for level in (0,1,2,0):
                self.manual(level)
                self.assertEqual(item.transform(),transform)
                self.assertTrue(item.isVisible())
                self.assertEqual(item.opacity(),.4)

    def test_clearing_last_territory_removes_derived_fill(self):
        cid = self.window.create_country('Test','#123456')
        self.window._apply_edit(self.window.editor.assign('0',cid))
        self.assertTrue(any(k.startswith('country:') for k in self.view.lod.items))
        self.window._apply_edit(self.window.editor.assign('0',None))
        self.assertFalse(any(k.startswith('country:') for k in self.view.lod.items))
        self.window._apply_edit(self.window.editor.undo())
        self.assertTrue(any(k.startswith('country:') for k in self.view.lod.items))

    def test_real_wheel_home_and_no_geometry_rebuild(self):
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtCore import QPoint
        self.window.lod_selector.setCurrentIndex(0)
        self.view.fit_world()
        count = self.view.lod.rebuilds
        editing = (self.view.tool,self.view.region_mode)
        for _ in range(16):
            point = QPointF(self.view.viewport().rect().center())
            event = QWheelEvent(point,point,QPoint(),QPoint(0,120),Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.NoScrollPhase,False)
            self.view.wheelEvent(event)
        self.assertEqual(self.view.lod.level,2)
        self.assertEqual(self.view.lod.rebuilds,count)
        self.view.fit_world()
        self.assertEqual(self.view.lod.level,0)
        self.assertEqual((self.view.tool,self.view.region_mode),editing)

    def test_coast_union_does_not_invent_adm0_political_boundary(self):
        from worldforge.models import MapFeature
        first = MapFeature('coast-a','Fixture',((fixtures.ring(0,0),),),{},0)
        second = MapFeature('coast-b','Fixture',((fixtures.ring(4,0),),),{},0)
        self.view.add_layer('ADM0',(first,second))
        self.view.lod.sync()
        self.manual(0)
        image = render_map(self.view,QRectF(-1,-5,10,6),1000)
        color = image.pixelColor(500,300)
        self.assertGreater(color.red(),150)
        self.assertGreater(color.green(),150)
