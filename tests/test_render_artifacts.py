"""Source holes and background invariants; never change source geography."""
import unittest
from PySide6.QtCore import QPointF,Qt
from PySide6.QtWidgets import QApplication
from shapely import union_all
from shapely.geometry import Point
from worldforge.loader import load_geojson,ADM1_PATH
from worldforge.custom_geography import geometry
from worldforge.map_view import MapView,polygon_path
from worldforge.political_view import geometry_path

class SourceHoleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.features={f.feature_id:f for f in load_geojson(ADM1_PATH,admin_level=1) if f.feature_id in ('ne:adm1:KAZ-3197','ne:adm1:KAB+00?')}
    def test_qyzylorda_circle_is_source_interior_with_independent_enclave(self):
        outer=self.features['ne:adm1:KAZ-3197'];inside=self.features['ne:adm1:KAB+00?']
        self.assertTrue(any(len(ring)==65 for part in outer.polygons for ring in part[1:]))
        point=Point(63.383888,45.9783315)
        self.assertFalse(geometry(outer).covers(point));self.assertTrue(geometry(inside).covers(point))
        scene=QPointF(point.x,-point.y)
        self.assertFalse(any(polygon_path(part).contains(scene) for part in outer.polygons))
        self.assertTrue(any(polygon_path(part).contains(scene) for part in inside.polygons))
    def test_fine_and_derived_paths_agree_for_holes_both_ring_directions(self):
        f=self.features['ne:adm1:KAZ-3197'];p=QPointF(63.383888,-45.9783315)
        for reverse in (False,True):
            parts=[tuple(tuple(reversed(r)) for r in rings) if reverse else rings for rings in f.polygons]
            self.assertFalse(any(polygon_path(part).contains(p) for part in parts))
        self.assertFalse(geometry_path(geometry(f)).contains(p))
        together=union_all([geometry(f) for f in self.features.values()])
        self.assertTrue(geometry_path(together).contains(p))
    def test_background_png_and_fresh_viewport_pan_resize_no_white_stripe(self):
        import numpy as np
        from PySide6.QtGui import QImage
        v=MapView(tuple(self.features.values()));v.resize(720,480);v.show();self.app.processEvents()
        try:
            for i in range(8):
                v.resize(720+i*3,480+i*2);v.scale(1.03,1.03)
                v.horizontalScrollBar().setValue(v.horizontalScrollBar().value()+7);self.app.processEvents()
                for image in (v.viewport().grab().toImage(),v.render_map_image(400)):
                    image=image.convertToFormat(QImage.Format.Format_RGBA8888)
                    pixels=np.frombuffer(image.bits(),np.uint8).reshape(image.height(),image.bytesPerLine())[:,:image.width()*4].reshape(image.height(),image.width(),4)
                    self.assertFalse(np.all(pixels[:,:,:3]==255,axis=2).any())
        finally:v.close();self.app.processEvents()

    def test_schema7_roundtrip_does_not_create_or_remove_source_holes(self):
        import tempfile,json,hashlib
        from pathlib import Path
        from dataclasses import replace
        from worldforge.project import Project,DatasetRef
        from worldforge.cow import new_project
        from worldforge.loader import load_geojson
        from worldforge.storage import encode_project,decode_project
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'source.geojson'
            raw={'type':'FeatureCollection','features':[{'type':'Feature','properties':{'adm1_code':f.feature_id.removeprefix('ne:adm1:'),'name':f.name},'geometry':{'type':'MultiPolygon','coordinates':f.polygons}} for f in self.features.values()]}
            path.write_text(json.dumps(raw),encoding='utf-8');digest=hashlib.sha256(path.read_bytes()).hexdigest()
            features=load_geojson(path,admin_level=1);source=Project(replace(DatasetRef(),sha256=digest))
            project=new_project(source,features,path);restored=decode_project(encode_project(project))
            for before,after in zip(project.custom_features,restored.custom_features):
                self.assertEqual(before.polygons,after.polygons)
                self.assertEqual(geometry(before).wkb,geometry(after).wkb)
            self.assertEqual(path.read_text(encoding='utf-8'),json.dumps(raw))
