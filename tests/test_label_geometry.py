"""Country territory axis, gentle curved type, and conservative fallbacks."""
import unittest
from math import atan2,degrees

from PySide6.QtCore import QRectF
from shapely.affinity import rotate
from shapely.geometry import LineString, Point, box
from worldforge.label_geometry import analyze_component
from worldforge.models import MapFeature
from worldforge.political_geometry import PoliticalGeometry
from worldforge.project import Editor, Project
import test_region_mode as fixtures


def feature(fid, polygon):
    return MapFeature(fid,'test shape',((tuple(polygon.exterior.coords),
           *(tuple(ring.coords) for ring in polygon.interiors)),),{},1)


class RouteGeometryTests(unittest.TestCase):
    def test_horizontal_vertical_and_diagonal_axes(self):
        for polygon,direction in [(box(-25,-4,25,4),'horizontal'),
                                  (box(-4,-25,4,25),'vertical'),
                                  (rotate(box(-25,-4,25,4),30),'diagonal')]:
            route=analyze_component(polygon)
            self.assertIsNotNone(route)
            x,y=route.axis
            if direction=='horizontal': self.assertGreater(abs(x),.95)
            elif direction=='vertical': self.assertGreater(abs(y),.95)
            else:
                self.assertGreater(abs(x),.7)
                self.assertGreater(abs(y),.35)
            self.assertGreater(route.span,38)

    def test_bent_corridor_detected_without_extreme_glyph_tilt(self):
        region=LineString([(-30,-6),(-18,-6),(-4,-2),(12,6),(28,7)]).buffer(5)
        route=analyze_component(region)
        self.assertTrue(route.curved)
        self.assertGreater(route.span,45)


class RouteLayoutTests(unittest.TestCase):
    setUpClass=classmethod(fixtures.RegionModeTests.setUpClass.__func__)
    setUp=fixtures.RegionModeTests.setUp
    tearDown=fixtures.RegionModeTests.tearDown

    def layout(self,regions,name,source,scale=10):
        features=[feature(str(i),part) for i,part in enumerate(regions)]
        engine=PoliticalGeometry({f.feature_id:f for f in features})
        project=Editor(Project(),[f.feature_id for f in features])
        cid,_=project.create_country(name,'#8899aa')
        project.assign_many([f.feature_id for f in features],cid)
        overlay=self.view.political
        overlay.engine=engine
        overlay.project=project.project
        engine.sync(project.project)
        placements=overlay.layout_labels(source,scale,round(source.width()*scale),
                                         round(source.height()*scale),band='strategy')
        self.assertEqual(len(placements),1)
        return placements[0],engine.countries[cid].components[0]

    def test_vertical_diagonal_and_english_placement(self):
        source=QRectF(-50,-50,100,100)
        vertical,land=self.layout([box(-4,-25,4,25)],'南北王国',source)
        self.assertEqual(vertical.layout_kind,'axis')
        xs=[point[0] for point in vertical.glyph_centers]
        ys=[point[1] for point in vertical.glyph_centers]
        self.assertGreater(max(ys)-min(ys),3*(max(xs)-min(xs)))
        self.assertTrue(all(abs(angle)<=25 for angle in vertical.glyph_angles))
        diagonal,land=self.layout([rotate(box(-25,-5,25,5),30)],'THE EMPIRE',source)
        xs=[point[0] for point in diagonal.glyph_centers]
        ys=[point[1] for point in diagonal.glyph_centers]
        self.assertGreater(max(xs)-min(xs),15)
        self.assertGreater(max(ys)-min(ys),5)
        self.assertTrue(all(land.covers(Point(x,y)) for x,y in diagonal.glyph_centers))

    def test_curved_mainland_or_safe_axis_fallback(self):
        region=LineString([(-30,-6),(-18,-6),(-4,-2),(12,6),(28,7)]).buffer(5)
        placement,land=self.layout([region],'新月王国',QRectF(-45,-25,90,50),12)
        self.assertEqual(placement.layout_kind,'curve',placement.font_size)
        self.assertGreater(len(placement.glyph_centers),2)
        self.assertTrue(all(land.covers(Point(x,y)) for x,y in placement.glyph_centers))
        self.assertLessEqual(max(placement.glyph_angles)-min(placement.glyph_angles),30)

    def test_disjoint_land_prefers_largest_contiguous_component(self):
        placement,land=self.layout([box(-25,-10,25,10),box(80,0,86,5)],
                                   'THE WIDE EMPIRE',QRectF(-40,-25,140,50),10)
        self.assertLess(placement.anchor.x(),30)
        self.assertTrue(all(land.covers(Point(x,y)) for x,y in placement.glyph_centers))

    def test_hole_never_receives_glyph_centers(self):
        donut=box(-30,-12,30,12).difference(box(-4,-5,4,5))
        placement,land=self.layout([donut],'环海联邦',QRectF(-40,-25,80,50),10)
        self.assertTrue(all(land.covers(Point(x,y)) for x,y in placement.glyph_centers))

    def test_neighboring_nations_fit_without_label_overlap_or_border_crossing(self):
        regions=[box(-30,-8,0,8),box(0,-8,30,8)]
        features=[feature(str(i),part) for i,part in enumerate(regions)]
        engine=PoliticalGeometry({f.feature_id:f for f in features})
        editor=Editor(Project(),[f.feature_id for f in features])
        ids=[]
        for index,name in enumerate(('西方联邦','东方王国')):
            cid,_=editor.create_country(name,'#8899aa')
            editor.assign(str(index),cid)
            ids.append(cid)
        overlay=self.view.political
        overlay.engine=engine
        overlay.project=editor.project
        engine.sync(editor.project)
        placements=overlay.layout_labels(QRectF(-40,-15,80,30),10,800,300,band='strategy')
        self.assertEqual({placement.country_id for placement in placements},set(ids))
        self.assertFalse(placements[0].pixel_box.intersects(placements[1].pixel_box))
        for placement in placements:
            land=engine.countries[placement.country_id].geometry
            self.assertTrue(placement.glyph_centers)
            self.assertTrue(all(land.covers(Point(x,y)) for x,y in placement.glyph_centers))
