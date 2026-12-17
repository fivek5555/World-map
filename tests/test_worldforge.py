"""Minimal loader, geometry, navigation, and window regression tests."""
import hashlib
from contextlib import redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from worldforge.app import MainWindow, main
from worldforge.loader import DATA_PATH, GeoJSONSource, MapDataError, load_geojson
from worldforge.map_view import MapView, polygon_path
from worldforge.projection import project

OUTER = ((0., 0.), (10., 0.), (10., 10.), (0., 10.), (0., 0.))
HOLE = ((2., 2.), (8., 2.), (8., 8.), (2., 8.), (2., 2.))


class WorldForgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_projection(self):
        self.assertEqual(project(120, 30), (120, -30))
        self.assertEqual(project(-180, -90), (-180, 90))
        for coordinates in ((181, 0), (0, 91), (float("nan"), 0)):
            with self.assertRaises(ValueError):
                project(*coordinates)

    def test_real_dataset_and_hash(self):
        self.assertEqual(hashlib.sha256(DATA_PATH.read_bytes()).hexdigest(),
                         "6866c877d39cba9c357620878839b336d569f8c662d3cfab4cb1dbe2d39c977f")
        features = load_geojson()
        self.assertEqual(len(features), 177)
        self.assertTrue(any(len(f.polygons) > 1 for f in features))
        self.assertTrue(any(len(p) > 1 for f in features for p in f.polygons))
        self.assertTrue(any(f.feature_id == "CHN" and f.properties["NAME"] == "China" for f in features))

    def test_multipolygon_and_holes(self):
        second = [[list(p) for p in ((20, 0), (21, 0), (21, 1), (20, 0))]]
        fixture = {"type": "FeatureCollection", "features": [{"type": "Feature", "id": "test",
            "properties": {"name": "Synthetic geometry unit fixture"},
            "geometry": {"type": "MultiPolygon", "coordinates": [[OUTER, HOLE], second]}}]}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fixture.geojson"
            path.write_text(json.dumps(fixture), encoding="utf-8")
            feature, = load_geojson(path)
        self.assertEqual(len(feature.polygons), 2)
        for hole in (HOLE, tuple(reversed(HOLE))):
            path = polygon_path((OUTER, hole))
            self.assertTrue(path.contains(QPointF(1, -1)))
            self.assertFalse(path.contains(QPointF(5, -5)))
        view = MapView((feature,))
        self.assertEqual(len(view.feature_items["test"]), 2)
        view.close()

    def test_bad_data(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "invalid.geojson"
            for content in ("{", '{}', '{"type":"FeatureCollection","features":[]}'):
                path.write_text(content, encoding="utf-8")
                with self.assertRaises(MapDataError):
                    load_geojson(path)
            with redirect_stderr(StringIO()):
                self.assertEqual(main(["--smoke-test", "--data", str(Path(folder) / "absent")]), 1)

    def test_render_zoom_pan_and_reset(self):
        window = MainWindow(GeoJSONSource())
        window.show()
        self.app.processEvents()
        self.assertEqual(window.windowTitle(), "WorldForge v0.12.1")
        view = window.map_view
        initial = view.transform().m11()
        position = QPointF(view.viewport().rect().center())
        def wheel(delta):
            event = QWheelEvent(position, QPointF(view.viewport().mapToGlobal(position.toPoint())),
                QPoint(), QPoint(0, delta), Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
            QApplication.sendEvent(view.viewport(), event)
        wheel(120)
        self.assertGreater(view.transform().m11(), initial)
        for _ in range(25):
            wheel(120)
        center = view.mapToScene(view.viewport().rect().center())
        start = view.viewport().rect().center()
        QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(view.viewport(), start + QPoint(80, 40), 20)
        QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=start + QPoint(80, 40))
        self.assertNotEqual(view.mapToScene(start), center)
        for _ in range(50):
            wheel(-120)
        self.assertEqual(view._zoom, 0.5)
        view.fit_world()
        self.assertAlmostEqual(view.transform().m11(), initial)
        image = QImage(800, 400, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        view.scene().render(painter, QRectF(0, 0, 800, 400), QRectF(-180, -90, 360, 180))
        painter.end()
        self.assertFalse(image.isNull())
        # (100 E, 30 N) is land; (0 E, 0 N) is transparent ocean in the scene.
        self.assertGreater(image.pixelColor(622, 133).alpha(), 0)
        self.assertEqual(image.pixelColor(400, 200).alpha(), 0)
        window.close()


if __name__ == "__main__":
    unittest.main()
