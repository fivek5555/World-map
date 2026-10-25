"""Political LOD appearance and viewport-aware cached country label regression."""
import unittest
from PySide6.QtCore import QRectF, Qt
from shapely.geometry import box
from worldforge.map_export import render_map
from worldforge.models import MapFeature
from worldforge.political_geometry import PoliticalGeometry
from worldforge.project import Editor, Project
import test_region_mode as fixtures


class LODLabelTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.RegionModeTests.setUpClass.__func__)
    setUp = fixtures.RegionModeTests.setUp
    tearDown = fixtures.RegionModeTests.tearDown

    def country(self):
        cid = self.window.create_country('A', '#e03040')
        self.window._apply_edit(self.window.editor.assign_many(['0','1','2','3'], cid))
        return cid

    def manual(self, level):
        self.window.lod_selector.setCurrentIndex(level+1)

    def labels(self):
        return {cid for cid,item in self.view.political.label_items.items() if item.isVisible()}

    def test_auto_and_manual_zero_show_political_without_changing_tools(self):
        cid = self.country()
        self.assertEqual(self.view.display_mode, 'automatic')
        tools = self.view.tool, self.view.region_mode
        for level in (0,1,2,0):
            self.manual(level)
            self.assertTrue(self.view.political.labels_visible())
            self.assertIn(cid,self.labels())
        self.window.lod_selector.setCurrentIndex(0)
        self.view.fit_world()
        self.assertEqual(self.view.lod.level,0)
        self.assertTrue(self.view.political_appearance())
        self.assertEqual((self.view.tool,self.view.region_mode),tools)

    def test_explicit_display_override_survives_lod_and_region_switch(self):
        cid = self.country()
        for preference in ('administrative','political'):
            self.window.display_selector.setCurrentIndex(self.window.display_selector.findData(preference))
            for level in (0,1,2,0):
                self.manual(level)
                self.view.set_region_mode(not self.view.region_mode)
                self.assertEqual(self.view.display_mode,preference)
                self.assertIn(cid,self.labels())
        self.view.set_display_mode('automatic')
        self.assertIn(cid,self.labels())

    def test_cached_layout_reused_and_rename_invalidates_without_geometry_rebuild(self):
        cid = self.country()
        self.manual(0)
        overlay = self.view.political
        source = QRectF(-2,-10,20,14)
        first = overlay.layout_labels(source,30,600,420)
        count, unions = overlay.layout_computations, overlay.engine.union_count
        for _ in range(30):
            self.assertIs(overlay.layout_labels(source,30,600,420),first)
        self.assertEqual(overlay.layout_computations,count)
        self.window._apply_edit(self.window.editor.update_country(cid,name='B'))
        self.assertIsNot(overlay.layout_labels(source,30,600,420),first)
        self.assertEqual(overlay.engine.union_count,unions)
        for i in range(20): overlay.layout_labels(QRectF(-2+i*.01,-10,20,14),30,600,420)
        self.assertLessEqual(len(overlay.layout_cache),16)

    def test_png_labels_survive_all_display_modes(self):
        self.country()
        self.manual(0)
        source = QRectF(-2,-10,20,14)
        auto = render_map(self.view,source,600)
        self.view.set_display_mode('political')
        self.assertEqual(auto,render_map(self.view,source,600))
        self.view.set_display_mode('administrative')
        admin = render_map(self.view,source,600)
        self.assertEqual(auto,admin)
        # Unowned cell remains neutral and never acquires a country label.
        self.assertEqual(admin.pixelColor(465,240).name(),'#c9d4b4')
        self.assertEqual(len(self.view.political.engine.countries),1)
        self.assertTrue(all(item.acceptedMouseButtons()==Qt.MouseButton.NoButton
                            for item in self.view.political.label_items.values()))

    def test_visible_component_anchor_handles_clipped_mainland_islands_and_holes(self):
        from test_political import ring
        feature = MapFeature('land','fixture',((ring(0,0,100,40),ring(60,10,65,15)),
                                               (ring(130,0,150,20),)),{},1)
        overlay = self.view.political
        overlay.engine = PoliticalGeometry({'land':feature})
        editor = Editor(Project(),['land'])
        cid,_ = editor.create_country('A','#123456')
        editor.assign('land',cid)
        overlay.project = editor.project
        overlay.engine.sync(editor.project)
        for source in (QRectF(80,-35,20,30),QRectF(125,-25,30,30),QRectF(55,-20,20,20)):
            placements=overlay.layout_labels(source,20,int(source.width()*20),int(source.height()*20))
            self.assertEqual(len(placements),1)
            place=placements[0]
            self.assertEqual(place.country_id,cid)
            self.assertTrue(overlay.engine.countries[cid].geometry.covers(box(
                source.left()+place.pixel_box.left()/20,-source.top()-place.pixel_box.bottom()/20,
                source.left()+place.pixel_box.right()/20,-source.top()-place.pixel_box.top()/20)))

    def test_sizes_and_collisions_follow_visible_land_area(self):
        from test_political import ring
        features=[MapFeature(str(i),'fixture',((ring(x,0,x+w,h),),),{},1)
                  for i,(x,w,h) in enumerate(((0,40,40),(42,8,8),(51,2,2)))]
        overlay=self.view.political
        overlay.engine=PoliticalGeometry({f.feature_id:f for f in features})
        editor=Editor(Project(),[f.feature_id for f in features])
        for i in range(3):
            cid,_=editor.create_country(chr(65+i),'#123456')
            editor.assign(str(i),cid)
        overlay.project=editor.project
        overlay.engine.sync(editor.project)
        placements=overlay.layout_labels(QRectF(-1,-41,55,43),4,220,172)
        self.assertGreaterEqual(len(placements),2)
        self.assertGreater(placements[0].font_size,placements[1].font_size)
        for i,a in enumerate(placements):
            for b in placements[i+1:]: self.assertFalse(a.pixel_box.intersects(b.pixel_box))
