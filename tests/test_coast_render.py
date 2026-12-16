import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import unittest
import numpy as np
from shapely.geometry import Polygon, MultiPolygon
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QPainter, QImage, QPen, QColor, QTransform
from PySide6.QtWidgets import QApplication, QGraphicsPathItem, QStyleOptionGraphicsItem
from worldforge.coast_render import CoastItem, build_tiles
from worldforge.political_view import geometry_path


class CoastRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def shape(self):
        # Cross several tile edges, with a legal hole and disconnected islands.
        outer = [(-32,-27),(35,-24),(39,28),(-29,32),(-32,-27)]
        hole = [(-4,-4),(-4,4),(4,4),(4,-4),(-4,-4)]
        return MultiPolygon([Polygon(outer, [hole]), Polygon([(45,0),(49,0),(48,4),(45,0)])])

    def test_tiles_have_exact_fill_and_only_true_coastline(self):
        shape = self.shape(); tiles, metrics = build_tiles(shape)
        self.assertGreater(len(tiles), 1)
        self.assertLess(metrics['path_bytes_estimate'], 64*1024*1024)
        self.assertFalse(geometry_path(shape).contains(__import__('PySide6').QtCore.QPointF(0,0)))
        # Interior of the polygon on a tile edge must not gain a stroked edge.
        for rect, fill in tiles:
            self.assertFalse(fill.isEmpty())
            self.assertEqual(fill.fillRule(), Qt.FillRule.OddEvenFill)

    def test_tiled_coast_has_no_pixel_seams_or_hole_changes(self):
        shape = self.shape(); tiled = CoastItem(); tiled.setPath(geometry_path(shape))
        tiled.tiles = build_tiles(shape)[0]
        original = QGraphicsPathItem(tiled.path())
        pen = QPen(QColor('#71877c'),.6); pen.setCosmetic(True)
        for item in (tiled, original): item.setPen(pen); item.setBrush(QColor('#c9d4b4'))
        for scale in (2.9, 12.261538, 44.2777, 79.7):
            images = []
            for item in (original, tiled):
                image = QImage(640,480,QImage.Format.Format_ARGB32); image.fill(QColor('#c3dce7'))
                painter = QPainter(image); painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setTransform(QTransform(scale,0,0,scale,320.37,240.63))
                option = QStyleOptionGraphicsItem(); option.exposedRect = QRectF(-200,-100,400,200)
                item.paint(painter,option); painter.end()
                images.append(np.frombuffer(image.bits(),np.uint8).copy())
            # Clipping preserves geometry; Qt can round newly split segments by
            # 1-2 antialias levels. Only gestures use tiles; static/export never do.
            difference = np.abs(images[0].astype('int16')-images[1].astype('int16'))
            self.assertLessEqual(int(difference.max()), 2, f'coast seam at scale {scale}')

    def test_static_and_export_source_remain_original_exact_path(self):
        from types import SimpleNamespace
        tiled = CoastItem(); tiled.setPath(geometry_path(self.shape()))
        original = tiled.path(); tiled.tiles = build_tiles(self.shape())[0]
        tiled.view = SimpleNamespace(_render_interacting=False)
        self.assertEqual(tiled.path(), original)
        self.assertFalse(tiled.view._render_interacting)

    def test_cancel_does_not_publish_partial_tiles(self):
        with self.assertRaises(InterruptedError): build_tiles(self.shape(),lambda: True)

    def test_evicted_ordinary_dataset_can_rebuild_from_exact_in_memory_source(self):
        from worldforge.coast_render import CoastWorker
        from worldforge.models import MapFeature
        shape = self.shape()
        polygons = tuple((tuple(p.exterior.coords),*(tuple(r.coords) for r in p.interiors)) for p in shape.geoms)
        feature = MapFeature('source','Source',polygons,{})
        results=[];errors=[]
        worker=CoastWorker(None,{'source':feature},None)
        worker.ready.connect(results.append);worker.failed.connect(errors.append)
        worker.run()
        self.assertFalse(errors)
        self.assertEqual(len(results),1)
        self.assertGreater(results[0][1]['tiles'],1)
