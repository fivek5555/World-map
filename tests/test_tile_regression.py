"""Use production threshold, actual view, edit model and tile painter."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication
from worldforge.map_view import MapView
from worldforge.models import MapFeature
from worldforge.project import Editor, Project, TerritoryStyle
from worldforge.tile_engine import TILE_SIZE


class LargeTileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        features = []
        for i in range(216):
            x, y = i % 18, i // 18
            ring = ((x,y),(x+1,y),(x+1,y+1),(x,y+1),(x,y))
            features.append(MapFeature(str(i),str(i),((ring,),),{},1,'Test','TST',str(i)))
        self.ed = Editor(Project(), [f.feature_id for f in features])
        self.cid, _ = self.ed.create_country('Test','#ce3030')
        self.ed.assign('0', self.cid)
        self.v = v = MapView(())
        self.addCleanup(v.close)
        v.add_layer('ADM1',tuple(features),TerritoryStyle(self.ed))
        v.set_political_project(self.ed.project)
        self.te = v.tile_engine
        self.assertTrue(self.te.active())
        v.resize(640,480)
        v.show()
        v.fitInView(QRectF(-1,-3,4,4), Qt.AspectRatioMode.KeepAspectRatio)
        self.app.processEvents()

    def test_theme_switch_clears_fallback_without_mutating_countries(self):
        from worldforge.interface import ocean
        colors = dict(self.ed.project.countries)
        self.v.viewport().repaint()
        self.assertTrue(self.te.cache)
        for dark, color in [(True,'#33485d'),(False,'#4a627a')]:
            ocean(self.v,dark)
            self.assertFalse(self.te.cache or self.te._coord_fallback or self.te._pending_keys)
            self.assertEqual(self.v.backgroundBrush().color().name(),color)
            self.v.viewport().repaint()
            self.assertEqual(colors,self.ed.project.countries)

    def test_resident_fallback_only_and_small_budget(self):
        te = self.te
        te.clear()
        te.max_bytes = TILE_SIZE**2 * 4 * 2
        prefix = te._state_prefix()
        for i in range(20):
            te._put_tile((*prefix,5,i,0), QPixmap(TILE_SIZE,TILE_SIZE))
            self.assertLessEqual(te.bytes_used,te.max_bytes)
        self.assertEqual(len(te.cache),2)
        te.invalidate_rect(QRectF(-180,-90,360,180))
        self.assertFalse(te._coord_fallback)
        self.assertEqual(te.bytes_used,0)

    def test_fallback_does_not_cross_reference_or_display_state(self):
        te = self.te
        te.clear()
        key = te._state_prefix()
        te._put_tile((*key,1,1,0), QPixmap(512,512))
        te.invalidate_all()
        self.assertIsNotNone(te._find_fallback(te._state_prefix(),2,2,0)[0])
        for i, other in ((2,'other'),(3,not key[3]),(4,not key[4])):
            changed = list(te._state_prefix())
            changed[i] = other
            self.assertIsNone(te._find_fallback(tuple(changed),2,2,0)[0])

    def test_switch_project_close_and_pending(self):
        te = self.te
        old = te.version
        te._enqueue_missing([(*te._state_prefix(),1,1,0)])
        self.v.lod.item('aggregate:stale',13)
        self.v.set_political_project(Project())
        self.assertNotIn('aggregate:stale',self.v.lod.items)
        self.assertGreater(te.version,old)
        self.assertFalse(te._coord_fallback)
        self.assertFalse(te._pending_keys)
        self.v.close()
        self.assertFalse(te._pump_timer.isActive())

    def test_recolor_delete_undo_and_hits(self):
        v = self.v
        point = QPointF(.5,-.5)
        def color():
            v.set_political_project(self.ed.project)
            self.assertEqual(v.feature_at(point).feature_id,'0')
            image = v.viewport().grab().toImage()
            return image.pixelColor(v.mapFromScene(point)*image.devicePixelRatio()).name()
        v.political.set_label_mode('hidden')
        self.assertEqual(color(),'#ce3030')
        self.ed.update_country(self.cid,color='#3060ce')
        self.assertEqual(color(),'#3060ce')
        self.ed.delete_country(self.cid)
        self.assertNotEqual(color(),'#3060ce')
        self.ed.undo()
        self.assertEqual(color(),'#3060ce')
        self.ed.redo()
        self.assertNotEqual(color(),'#3060ce')


    def test_aggregation_preserves_warm_coarse_and_fine_tiles(self):
        te = self.te
        te.clear()
        prefix = te._state_prefix()
        for level in (0,1,2):
            key = (prefix[0],level,*prefix[2:],1,1,0)
            te._put_tile(key,QPixmap(512,512))
            te._enqueue_missing([(*key[:5],2,2,0)])
        te.invalidate_aggregation()
        self.assertEqual({k[1] for k in te.cache},{0,2})
        self.assertEqual({k[1] for k in te._pending_keys},{0,2})
        self.assertEqual(te._coord_fallback[1,1,0][0][1],2)

    def test_zoom_modes_region_and_hidden_sources(self):
        v = self.v
        v.fit_world()
        v.select_feature('0')
        self.assertFalse(v.layers['ADM1'].items['0'][0].isVisible())
        rid,_ = self.ed.create_region('Test',['0','1'])
        v.sync_regions()
        self.assertIn('1',v.lod.grouped)
        self.ed.update_region(rid,members=['0','2'])
        v.sync_regions()
        self.assertNotIn('1',v.lod.grouped)
        for mode in ('political','administrative','automatic')*3:
            v.set_display_mode(mode)
            v.viewport().repaint()
            self.assertEqual(v.feature_at(QPointF(.5,-.5)).feature_id,'0')
            self.assertTrue(self.te.active())
        self.assertLessEqual(self.te.bytes_used,self.te.max_bytes)

    def test_calibrated_reference_stack_and_zoom(self):
        from dataclasses import replace
        import hashlib
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from PySide6.QtGui import QImage, QColor
        from worldforge.georeferencing import ReferenceLayer
        v = self.v
        v.political.set_label_mode('hidden')
        with TemporaryDirectory() as folder:
            path = Path(folder)/'reference.png'
            img = QImage(100,100,QImage.Format.Format_RGB32)
            img.fill(QColor('#11ee88'))
            self.assertTrue(img.save(str(path)))
            ref = ReferenceLayer(str(path),'Test',image_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                width=100,height=100,transform=(.02,0,-.5,0,.02,-1.5),opacity=1.,visible=True)
            for stack,expected in [('above','#11ee88'), ('below','#ce3030'), ('above','#11ee88')]:
                v.references.sync([replace(ref,stack=stack)])
                item = v.references.items[ref.layer_id]
                matrix = item.transform()
                v.scale(1.05,1.05)
                self.app.processEvents()
                self.assertEqual(matrix,item.transform())
                self.assertEqual(self.te._state_prefix()[4],stack=='below')
                grab = v.viewport().grab().toImage()
                point = v.mapFromScene(QPointF(.5,-.5))
                self.assertEqual(grab.pixelColor(point*grab.devicePixelRatio()).name(),expected)
                self.assertEqual(v.feature_at(v.mapToScene(point)).feature_id,'0')

    def test_repeated_invalidation_cannot_accumulate_untracked_pixmaps(self):
        te = self.te
        te.clear()
        te.max_bytes = 8 * TILE_SIZE**2 * 4
        for i in range(512):
            if i % 11 == 0:
                te.invalidate_all()
            pm = QPixmap(TILE_SIZE,TILE_SIZE)
            pm.fill(Qt.GlobalColor.cyan)
            key = (*te._state_prefix(), 5, i%64, (i//64)%32)
            te._put_tile(key,pm)
            if i%3 == 0:
                from worldforge.tile_engine import tile_scene_rect
                te.invalidate_rect(tile_scene_rect(*key[5:]))
            self.assertLessEqual(te.bytes_used,te.max_bytes)
            self.assertEqual(te.bytes_used,len(te.cache)*TILE_SIZE**2*4)
            for old,bitmap in te._coord_fallback.values():
                self.assertIs(bitmap,te.cache[old])
        te.clear()
        self.assertFalse(te.cache or te._coord_fallback)


class VerifiedGeometryTests(unittest.TestCase):
    def test_official_bounds_and_cut_candidates_match_exact_source(self):
        from shapely import STRtree, union_all
        from shapely.geometry import LineString
        from worldforge.cow import BaseMap
        from worldforge.custom_geography import geometry
        from worldforge.freehand import plan_cut
        from worldforge.loader import GeoJSONSource, ADM1_PATH, ADM1_SHA256
        from worldforge.project import DatasetRef
        from types import SimpleNamespace

        features = GeoJSONSource(ADM1_PATH,1,ADM1_SHA256).load()
        base = BaseMap(str(ADM1_PATH),DatasetRef(),features)
        self.assertTrue(base.lazy)
        self.assertEqual(len(base.shape_by_id.cache),0)
        shapes = tuple(geometry(f) for f in features)
        tree = STRtree(shapes)
        self.assertEqual(len(shapes),4596)
        for shape,envelope in zip(shapes,base.tree.geometries,strict=True):
            self.assertEqual(shape.bounds,envelope.bounds)
        saxony = next(i for i,f in enumerate(features) if f.country_name=='Germany' and f.name=='萨克森')
        x0,y0,x1,y1 = shapes[saxony].bounds
        y = (y0+y1)/2
        line = ((x0-.1,y),(x1+.1,y))
        self.assertEqual(set(tree.query(LineString(line))),set(base.tree.query(LineString(line))))
        plan = plan_cut(features,line,SimpleNamespace(dataset_id='user-cow-qa'),base)
        self.assertIn(features[saxony].feature_id,plan.children)
        self.assertLess(len(base.shape_by_id.cache),len(features)//10)
        after = {f.feature_id:f for f in plan.after}
        for parent,children in plan.children.items():
            merged = union_all([geometry(after[fid]) for fid in children])
            source = geometry(base.by_id[parent])
            self.assertEqual(base.shape_by_id[parent].wkb,source.wkb)
            self.assertLess(merged.symmetric_difference(source).area,1e-8)
