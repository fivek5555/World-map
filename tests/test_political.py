"""Political union topology, labels and map-only export regressions."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
from time import perf_counter
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtCore import QPointF,QRectF,Qt
from PySide6.QtGui import QColor,QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from shapely.geometry import LineString,Point,box

from worldforge.app import MainWindow
from worldforge.map_export import render_map
from worldforge.models import MapFeature
from worldforge.political_geometry import PoliticalGeometry
from worldforge.political_view import geometry_path
from worldforge.project import Editor,Project
from worldforge.storage import encode_project


def ring(left,bottom,right,top):
    return ((left,bottom),(right,bottom),(right,top),(left,top),(left,bottom))


def fixtures():
    west=MapFeature('west','fixture west',((ring(0,0,10,10),),),{},1)
    # Extra vertex on a shared edge must not leave a seam in the union.
    east_ring=((10,0),(20,0),(20,10),(10,10),(10,5),(10,0))
    east=MapFeature('east','fixture east',((east_ring,),),{},1)
    other=MapFeature('other','fixture other',((ring(20,0,30,10),),),{},1)
    return west,east,other


class GeometryTests(unittest.TestCase):
    def make_editor(self,features):
        return Editor(Project(),[f.feature_id for f in features])

    def test_adjacent_union_removes_internal_edge_and_keeps_foreign_border(self):
        features=fixtures()
        engine=PoliticalGeometry({f.feature_id:f for f in features})
        editor=self.make_editor(features)
        first,_=editor.create_country('A','#d66b61')
        second,_=editor.create_country('B','#5b9bd5')
        editor.assign_many(['west','east'],first)
        editor.assign('other',second)
        before=encode_project(editor.project)
        engine.sync(editor.project)
        shape=engine.countries[first]
        self.assertAlmostEqual(shape.geometry.area,200)
        self.assertAlmostEqual(shape.geometry.boundary.length,60)
        self.assertAlmostEqual(engine.boundary.intersection(LineString([(10,1),(10,9)])).length,0)
        self.assertAlmostEqual(engine.boundary.intersection(LineString([(20,1),(20,9)])).length,8)
        self.assertEqual(encode_project(editor.project),before)

    def test_holes_enclave_islands_and_exclave_remain_separate(self):
        outer=MapFeature('outer','fixture donut',((ring(0,0,20,20),ring(5,5,10,10)),
                                                (ring(40,0,43,3),)),{},1)
        enclave=MapFeature('enclave','fixture enclave',((ring(5,5,10,10),),),{},1)
        engine=PoliticalGeometry({'outer':outer,'enclave':enclave})
        editor=self.make_editor((outer,enclave))
        a,_=editor.create_country('A','#123456')
        b,_=editor.create_country('B','#abcdef')
        editor.assign('outer',a)
        editor.assign('enclave',b)
        engine.sync(editor.project)
        shape=engine.countries[a]
        self.assertEqual(len(shape.components),2)
        self.assertFalse(shape.geometry.contains(Point(7,7)))
        self.assertTrue(shape.geometry.contains(Point(41,1)))
        self.assertEqual(len(shape.components[0].interiors),1)
        self.assertTrue(shape.components[0].contains(shape.anchor(0)))
        self.assertGreater(engine.boundary.intersection(LineString([(5,5),(5,10)])).length,4.9)

    def test_antimeridian_does_not_create_world_spanning_polygon(self):
        feature=MapFeature('seam','fixture seam',((ring(170,0,180,10),),(ring(-180,0,-170,10),)),{},1)
        editor=self.make_editor((feature,))
        cid,_=editor.create_country('A','#123456')
        editor.assign('seam',cid)
        engine=PoliticalGeometry({'seam':feature})
        engine.sync(editor.project)
        self.assertEqual(len(engine.countries[cid].components),2)
        self.assertFalse(engine.countries[cid].geometry.contains(Point(0,5)))
        path=geometry_path(engine.countries[cid].geometry)
        self.assertFalse(path.contains(QPointF(0,-5)))
        self.assertTrue(path.contains(QPointF(175,-5)))

    def test_metadata_changes_reuse_unions_and_territory_changes_invalidate(self):
        features=fixtures()
        editor=self.make_editor(features)
        cid,_=editor.create_country('A','#123456')
        editor.assign_many(['west','east'],cid)
        engine=PoliticalGeometry({f.feature_id:f for f in features})
        engine.sync(editor.project)
        count=engine.union_count
        shape=engine.countries[cid]
        editor.update_country(cid,name='B',color='#fedcba')
        self.assertFalse(engine.sync(editor.project))
        self.assertIs(engine.countries[cid],shape)
        self.assertEqual(engine.union_count,count)
        editor.assign('east',None)
        engine.sync(editor.project)
        self.assertEqual(engine.union_count,count+1)
        self.assertAlmostEqual(engine.countries[cid].geometry.area,100)
        editor.undo()
        engine.sync(editor.project)
        self.assertAlmostEqual(engine.countries[cid].geometry.area,200)

    def test_invalid_display_geometry_is_repaired_without_changing_source(self):
        bowtie=((0,0),(10,10),(0,10),(10,0),(0,0))
        feature=MapFeature('invalid','fixture invalid',((bowtie,),),{},1)
        editor=self.make_editor((feature,))
        cid,_=editor.create_country('A','#123456')
        editor.assign('invalid',cid)
        engine=PoliticalGeometry({'invalid':feature})
        engine.sync(editor.project)
        self.assertTrue(engine.countries[cid].geometry.is_valid)
        self.assertEqual(feature.polygons,((bowtie,),))
        self.assertIn('invalid',engine.repaired_ids)


class FixtureSource:
    def __init__(self,features): self.features=features
    def load(self): return self.features


class PoliticalUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        self.window=MainWindow(FixtureSource(()),FixtureSource(fixtures()))
        self.window.smoke_test=True
        self.window.show()
        self.window.activateWindow()
        started=perf_counter()
        while not self.window._is_editor_ready() and perf_counter()-started<5:
            self.app.processEvents()
            QTest.qWait(5)
        self.assertTrue(self.window._is_editor_ready())
        self.a=self.window.create_country('青岚国','#d66b61')
        self.b=self.window.create_country('海岳国','#5b9bd5')
        self.window._apply_edit(self.window.editor.assign_many(['west','east'],self.a))
        self.window._apply_edit(self.window.editor.assign('other',self.b))
        self.view=self.window.map_view
        self.view.fit_world()
        self.view.scale(7,7)
        self.view.centerOn(15,-5)
        self.app.processEvents()
        self.window.display_selector.setCurrentIndex(self.window.display_selector.findData('political'))
        self.temporary=tempfile.TemporaryDirectory()

    def tearDown(self):
        self.view.cancel_stroke()
        self.window.editor.mark_saved()
        self.window.close()
        self.app.processEvents()
        self.temporary.cleanup()

    def test_mode_switch_preserves_data_history_selection_and_source_items(self):
        self.view.set_selection({'west','east'})
        data=encode_project(self.window.editor.project)
        history=self.window.editor.history_position
        items={fid:tuple(id(i) for i in value) for fid,value in self.view.feature_items.items()}
        transform=self.view.transform()
        for mode in ('administrative','political','administrative','political'):
            self.assertTrue(self.view.set_display_mode(mode))
            self.assertEqual(self.view.selected_ids,{'west','east'})
            self.assertEqual(encode_project(self.window.editor.project),data)
            self.assertEqual(self.window.editor.history_position,history)
            self.assertEqual(self.view.transform(),transform)
        self.assertEqual(items,{fid:tuple(id(i) for i in value) for fid,value in self.view.feature_items.items()})

    def test_source_province_pens_hidden_but_real_union_border_retained(self):
        self.window.lod_selector.setCurrentIndex(1)  # LOD0 hides fine drawing independently of editing mode.
        self.assertTrue(all(item.opacity()==0 for values in self.view.feature_items.values() for item in values))
        self.assertFalse(self.view.political.border_item.path().isEmpty())
        image=render_map(self.view,QRectF(-1,-11,32,12),960)
        # Same-country shared edge is plain fill; foreign shared edge is dark.
        self.assertEqual(image.pixelColor(330,300).name(),'#d66b61')
        self.assertLess(image.pixelColor(630,300).red(),100)
        self.view.set_display_mode('administrative')
        self.window.lod_selector.setCurrentIndex(3)  # LOD2 restores all fine borders.
        self.assertTrue(all(item.pen().style()!=Qt.PenStyle.NoPen for values in self.view.feature_items.values() for item in values))
        self.assertFalse(self.view.political.border_item.isVisible())

    def test_labels_fit_territory_avoid_collision_and_adapt_to_scale(self):
        overlay=self.view.political
        small=overlay.layout_labels(QRectF(-1,-11,32,12),0.5,16,6)
        self.assertFalse(small)
        large=overlay.layout_labels(QRectF(-1,-11,32,12),30,960,360)
        self.assertEqual(len(large),2)
        for placement in large:
            shape=overlay.engine.countries[placement.country_id]
            self.assertTrue(shape.geometry.contains(Point(placement.anchor.x(),-placement.anchor.y())))
            self.assertGreaterEqual(placement.font_size,9)
            self.assertLessEqual(placement.font_size,56)
        self.assertFalse(large[0].pixel_box.intersects(large[1].pixel_box))
        visible=[item for item in overlay.label_items.values() if item.isVisible()]
        self.assertTrue(visible)
        for item in visible:
            self.assertEqual(item.acceptedMouseButtons(),Qt.MouseButton.NoButton)
            self.assertFalse(item.acceptHoverEvents())

    def test_label_does_not_block_click_or_brush_and_updates_after_undo(self):
        self.window.editor.set_current(self.b)
        label=self.view.political.label_items[self.a]
        point=self.view.mapFromScene(label.pos())
        QTest.mouseClick(self.view.viewport(),Qt.MouseButton.LeftButton,pos=point)
        self.assertIsNotNone(self.view.selected_id)
        self.window.country_panel.mode.setCurrentIndex(self.window.country_panel.mode.findData('brush'))
        QTest.mouseClick(self.view.viewport(),Qt.MouseButton.LeftButton,pos=point)
        self.assertEqual(self.window.editor.project.ownership[self.view.selected_id],self.b)
        self.window.undo_action.trigger()
        self.assertEqual(self.window.editor.project.ownership[self.view.selected_id],self.a)
        self.assertAlmostEqual(self.view.political.engine.countries[self.a].geometry.area,200)

    def test_metadata_and_delete_update_labels_and_overlay(self):
        self.window._apply_edit(self.window.editor.update_country(self.a,name='新国家',color='#abcdef'))
        self.assertEqual(self.view.political.fill_items[self.a].brush().color().name(),'#abcdef')
        self.assertTrue(any(name == '新国家' and 10 <= size <= 56 for name, size, compact in self.view.political.text_paths))
        self.window._apply_edit(self.window.editor.delete_country(self.a))
        self.assertNotIn(self.a,self.view.political.fill_items)
        self.assertNotIn(self.a,self.view.political.label_items)
        self.window.undo_action.trigger()
        self.assertIn(self.a,self.view.political.fill_items)

    def test_map_png_excludes_controls_and_highlight_without_state_changes(self):
        self.view.select_feature('west')
        data=encode_project(self.window.editor.project)
        history=self.window.editor.history_position
        path=Path(self.temporary.name)/'map.png'
        with (patch.object(self.window,'grab',side_effect=AssertionError('Do not grab UI')),
              patch.object(self.view,'grab',side_effect=AssertionError('Do not grab view'))):
            size=self.view.export_png(path,1000,'world')
        self.assertEqual((size.width(),size.height()),(1000,500))
        self.assertEqual(QImage(str(path)).size(),size)
        self.assertEqual(self.view.selected_ids,{'west'})
        self.assertEqual(encode_project(self.window.editor.project),data)
        self.assertEqual(self.window.editor.history_position,history)
        image=render_map(self.view,QRectF(-1,-11,32,12),960)
        self.assertEqual(image.pixelColor(60,300).name(),'#d66b61') # no amber highlight
        original=path.read_bytes()
        with self.assertRaises(ValueError): self.view.export_png(path,1000,'world')
        self.assertEqual(path.read_bytes(),original)

    def test_layer_visibility_and_export_failures_do_not_mutate_data(self):
        data=encode_project(self.window.editor.project)
        self.view.set_layer_visible('ADM1',False)
        self.assertFalse(self.view.political.border_item.isVisible())
        self.assertTrue(all(not item.isVisible() for item in self.view.political.label_items.values()))
        image=self.view.render_map_image(360,'world')
        self.assertEqual(image.pixelColor(190,85).name(),'#c3dce7')
        self.view.set_layer_visible('ADM1',True)
        self.assertTrue(any(k.startswith('border:') and item.isVisible() for k,item in self.view.lod.items.items()) if self.view.lod.active() else self.view.political.border_item.isVisible())
        with self.assertRaises(ValueError): self.view.export_png(Path(self.temporary.name)/'bad.json',500,'world')
        self.assertEqual(encode_project(self.window.editor.project),data)

    def test_visible_dateline_component_gets_label_without_ocean_anchor(self):
        from worldforge.map_view import MapView
        seam=MapFeature('seam','fixture seam',((ring(170,0,180,10),),(ring(-180,0,-170,10),)),{},1)
        editor=Editor(Project(),['seam'])
        cid,_=editor.create_country('岛国','#123456')
        editor.assign('seam',cid)
        view=MapView(())
        view.add_layer('ADM1',(seam,))
        view.set_political_project(editor.project)
        view.set_display_mode('political')
        labels=view.political.layout_labels(QRectF(169,-11,12,12),50,600,600)
        self.assertEqual(len(labels),1)
        self.assertGreater(labels[0].anchor.x(),170)
        self.assertLess(labels[0].anchor.x(),180)
        view.close()

    def test_display_switch_commits_inflight_stroke_without_losing_edit(self):
        self.window.editor.set_current(self.b)
        self.window.country_panel.mode.setCurrentIndex(self.window.country_panel.mode.findData('brush'))
        point=self.view.mapFromScene(QPointF(2,-2))
        position=self.window.editor.history_position
        QTest.mousePress(self.view.viewport(),Qt.MouseButton.LeftButton,pos=point)
        self.assertTrue(self.window.editor.stroke_active)
        self.view.set_display_mode('administrative')
        self.assertFalse(self.window.editor.stroke_active)
        self.assertEqual(self.window.editor.project.ownership['west'],self.b)
        self.assertEqual(self.window.editor.history_position,position+1)
        self.assertEqual(self.window.display_selector.currentData(),'administrative')
        QTest.mouseRelease(self.view.viewport(),Qt.MouseButton.LeftButton,pos=point)
        self.window.undo_action.trigger()
        self.assertEqual(self.window.editor.project.ownership['west'],self.a)

    def test_export_failure_preserves_existing_png_and_project(self):
        path=Path(self.temporary.name)/'map.png'
        self.view.export_png(path,500,'world')
        original=path.read_bytes()
        data=encode_project(self.window.editor.project)
        with patch('worldforge.map_export.os.replace',side_effect=PermissionError('test failure')):
            with self.assertRaises(OSError):
                self.view.export_png(path,500,'world',overwrite=True)
        self.assertEqual(path.read_bytes(),original)
        self.assertEqual(encode_project(self.window.editor.project),data)
        self.assertEqual(list(Path(self.temporary.name).iterdir()),[path])

    def test_export_during_stroke_is_rejected_without_committing_or_canceling(self):
        self.window.editor.set_current(self.b)
        self.window.country_panel.mode.setCurrentIndex(self.window.country_panel.mode.findData('brush'))
        point=self.view.mapFromScene(QPointF(2,-2))
        position=self.window.editor.history_position
        QTest.mousePress(self.view.viewport(),Qt.MouseButton.LeftButton,pos=point)
        data=encode_project(self.window.editor.project)
        with self.assertRaises(ValueError):
            self.view.export_png(Path(self.temporary.name)/'pending.png',500,'world')
        self.assertTrue(self.window.editor.stroke_active)
        self.assertEqual(self.window.editor.history_position,position)
        self.assertEqual(encode_project(self.window.editor.project),data)
        QTest.mouseRelease(self.view.viewport(),Qt.MouseButton.LeftButton,pos=point)

    def test_zoom_relayouts_labels_and_small_scale_hides_them(self):
        self.view.scale(0.01,0.01)
        self.view.centerOn(15,-5)
        self.assertTrue(all(not item.isVisible() for item in self.view.political.label_items.values()))
        self.view.scale(100,100)
        self.view.centerOn(15,-5)
        self.assertTrue(any(item.isVisible() for item in self.view.political.label_items.values()))

    def test_cjk_glyph_fill_remains_visible_above_white_halo(self):
        source=QRectF(-1,-11,32,12)
        image=render_map(self.view,source,960)
        placements=self.view.political.layout_labels(source,30,960,360)
        for placement in placements:
            rect=placement.pixel_box.toAlignedRect().intersected(image.rect())
            dark=white=0
            for y in range(rect.top(),rect.bottom()+1):
                for x in range(rect.left(),rect.right()+1):
                    color=image.pixelColor(x,y)
                    dark+=color.red()<60 and color.green()<75 and color.blue()<90
                    white+=color.red()>235 and color.green()>235 and color.blue()>230
            self.assertGreater(dark,rect.width()*rect.height()*0.12)
            self.assertGreater(white,20)


if __name__=='__main__':
    unittest.main()
