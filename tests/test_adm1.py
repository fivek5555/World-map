"""ADM1 data, interaction and loading regressions using real Natural Earth data."""
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from collections import Counter
from pathlib import Path
from time import perf_counter

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from worldforge.app import MainWindow
from worldforge.loader import ADM1_PATH, ADM1_SHA256, GeoJSONSource, MapDataError, load_geojson
from worldforge.map_view import BaseStyle, MapView
from worldforge.models import MapFeature


def rectangle(x, y, size=10):
    return ((x, y), (x+size, y), (x+size, y+size), (x, y+size), (x, y))


class ADM1Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.features = GeoJSONSource(ADM1_PATH, 1, ADM1_SHA256).load()
        cls.view = MapView(())
        started = perf_counter()
        cls.view.add_layer("ADM1", cls.features)
        cls.view.resize(1000, 600)
        cls.view.show()
        cls.app.processEvents()
        cls.build_seconds = perf_counter() - started

    @classmethod
    def tearDownClass(cls):
        cls.view.close()

    def tearDown(self):
        self.view.set_layer_visible("ADM1", True)
        self.view.select_feature(None)
        self.view.fit_world()

    def wait_for(self, predicate, timeout=60):
        # Polling while painting two full scenes can exceed 20s on Windows offscreen.
        start = perf_counter()
        while not predicate() and perf_counter()-start < timeout:
            self.app.processEvents()
            QTest.qWait(5)
        self.assertTrue(predicate(), "Asynchronous operation timed out")

    def test_coverage_and_stable_ids(self):
        counts = Counter(f.country_code for f in self.features)
        self.assertEqual(len(self.features), 4596)
        self.assertEqual({key: counts[key] for key in ("CHN", "USA", "JPN")},
                         {"CHN": 32, "USA": 51, "JPN": 47})
        self.assertEqual(len({f.feature_id for f in self.features}), len(self.features))
        china_names = {f.properties["name"] for f in self.features if f.country_code == "CHN"}
        mainland = {"Xinjiang", "Xizang", "Inner Mongol", "Gansu", "Yunnan", "Heilongjiang",
                    "Jilin", "Liaoning", "Guangxi", "Guangdong", "Hainan", "Fujian", "Zhejiang",
                    "Shanghai", "Jiangsu", "Shandong", "Hebei", "Tianjin", "Beijing", "Sichuan",
                    "Chongqing", "Guizhou", "Hunan", "Ningxia", "Shaanxi", "Qinghai", "Shanxi",
                    "Jiangxi", "Henan", "Hubei", "Anhui"}
        self.assertTrue(mainland.issubset(china_names))
        self.assertEqual(china_names - mainland, {"Paracel Islands"})
        for code, expected in (("USA",51),("JPN",47)):
            self.assertEqual(len({f.properties["name"] for f in self.features if f.country_code==code}), expected)
        loaded = load_geojson(ADM1_PATH, admin_level=1)
        self.assertEqual([f.feature_id for f in loaded], [f.feature_id for f in self.features])
        # Reordering a file must not affect identity.
        raw = json.loads(ADM1_PATH.read_text(encoding="utf-8"))
        raw["features"] = list(reversed(raw["features"][:4]))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"reordered.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            self.assertEqual({f.feature_id for f in load_geojson(path, admin_level=1)},
                             {f.feature_id for f in self.features[:4]})
        for feature in self.features:
            for polygon in feature.polygons:
                for ring in polygon:
                    self.assertTrue(all(abs(a[0]-b[0]) <= 180 for a,b in zip(ring,ring[1:])), feature.feature_id)

    def test_real_country_hit_testing(self):
        for lon, lat, country, english_name in ((116.4,39.9,"CHN","Beijing"),
                (-120,37,"USA","California"), (139.7,35.68,"JPN","Tokyo")):
            feature = self.view.feature_at(QPointF(lon,-lat))
            self.assertIsNotNone(feature)
            self.assertEqual((feature.country_code,feature.properties["name"]),(country,english_name))

    def test_click_highlight_escape_and_drag(self):
        view = self.view
        # Earlier window tests may leave the shared view inactive on offscreen Qt.
        view.activateWindow()
        view.setFocus()
        view.scale(12,12)
        view.centerOn(116.4,-39.9)
        self.app.processEvents()
        point = view.mapFromScene(QPointF(116.4,-39.9))
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=point)
        self.assertIsNotNone(view.selected_id)
        selected = view.selected_id
        self.assertTrue(all(item.brush().color().name() == "#f4bc58" for item in view.feature_items[selected]))
        QTest.keyClick(view, Qt.Key.Key_Escape)
        self.assertIsNone(view.selected_id)
        QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=point)
        QTest.mouseMove(view.viewport(), point+QPoint(70,40), 20)
        QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=point+QPoint(70,40))
        self.assertIsNone(view.selected_id)
        view.select_feature(selected)
        view.fit_world()
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton,
                         pos=view.mapFromScene(QPointF(0,0)))
        self.assertIsNone(view.selected_id)

    def test_real_multipart_selection(self):
        alaska = next(f for f in self.features if f.country_code == "USA" and f.properties["name"] == "Alaska")
        self.assertGreater(len(alaska.polygons), 1)
        self.view.select_feature(alaska.feature_id)
        self.assertEqual(len(self.view.feature_items[alaska.feature_id]),len(alaska.polygons))
        self.assertTrue(all(i.brush().color().name()=="#f4bc58" for i in self.view.feature_items[alaska.feature_id]))

    def test_independent_layers_and_visibility(self):
        view = self.view
        view.add_layer("ADM0", GeoJSONSource().load())
        view.scale(2,2)
        transform = view.transform()
        center = view.mapToScene(view.viewport().rect().center())
        feature = view.feature_at(QPointF(-120,-37))
        view.select_feature(feature.feature_id)
        view.set_layer_visible("ADM0",False)
        self.assertEqual(view.selected_id,feature.feature_id)
        view.set_layer_visible("ADM1",False)
        self.assertIsNone(view.selected_id)
        self.assertIsNone(view.feature_at(QPointF(-120,-37)))
        self.assertEqual(view.transform(),transform)
        self.assertEqual(view.mapToScene(view.viewport().rect().center()),center)
        view.set_layer_visible("ADM0",True)
        view.set_layer_visible("ADM1",True)

    def test_holes_multipart_and_antimeridian(self):
        feature = MapFeature("test:adm1:multipart", "fixture", ((rectangle(0,0),rectangle(2,2,3)),
            (rectangle(20,0),)), {}, 1, "fixture country", "TST", "multipart")
        seam = MapFeature("test:adm1:seam", "seam fixture", ((rectangle(170,0),),
            (rectangle(-180,0),)), {}, 1)
        view = MapView(())
        view.add_layer("ADM1",(feature,seam))
        self.assertEqual(view.feature_at(QPointF(1,-1)).feature_id,feature.feature_id)
        self.assertIsNone(view.feature_at(QPointF(3,-3)))
        self.assertEqual(view.feature_at(QPointF(21,-1)).feature_id,feature.feature_id)
        self.assertIsNone(view.feature_at(QPointF(0,-20)))
        for x in (175,-175):
            self.assertEqual(view.feature_at(QPointF(x,-5)).feature_id,seam.feature_id)
        view.select_feature(feature.feature_id)
        self.assertEqual(len(view.feature_items[feature.feature_id]),2)
        self.assertTrue(all(i.brush().color().name()=="#f4bc58" for i in view.feature_items[feature.feature_id]))
        class BlueStyle:
            def fill_color(self, feature):
                return "#123456"
        view.refresh_layer_style("ADM1",BlueStyle())
        view.select_feature(None)
        self.assertTrue(all(i.brush().color().name()=="#123456" for i in view.feature_items[feature.feature_id]))
        view.add_layer("ADM1",(seam,))
        self.assertNotIn(feature.feature_id,view.feature_items)
        view.close()

    def test_async_layer_build_and_status(self):
        window = MainWindow(GeoJSONSource(),GeoJSONSource(ADM1_PATH,1,ADM1_SHA256))
        window.smoke_test = True
        window.show()
        ticks = []
        from PySide6.QtCore import QTimer
        timer = QTimer()
        timer.timeout.connect(lambda: ticks.append(1))
        timer.start(10)
        self.wait_for(lambda: "ADM1" in window.map_view.layers and window.map_view.layers["ADM1"].ready)
        timer.stop()
        self.assertGreater(len(ticks),5)
        feature = window.map_view.feature_at(QPointF(116.4,-39.9))
        window.map_view.select_feature(feature.feature_id)
        self.assertIn(feature.name,window.statusBar().currentMessage())
        self.assertIn(feature.country_name,window.statusBar().currentMessage())
        self.assertIn(feature.feature_id,window.statusBar().currentMessage())
        window.layer_actions["ADM1"].setChecked(False)
        self.assertIsNone(window.map_view.selected_id)
        self.assertFalse(window.map_view.layers["ADM1"].visible)
        QTest.keyClick(window.map_view,Qt.Key.Key_Home)
        self.assertEqual(window.map_view._zoom,1)
        window.close()
        self.wait_for(lambda: not window.worker.isRunning())

    def test_hash_mismatch(self):
        with self.assertRaises(MapDataError):
            GeoJSONSource(ADM1_PATH,1,"0"*64).load()

    def test_missing_adm1_keeps_adm0(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stderr(StringIO()):
            window = MainWindow(GeoJSONSource(),GeoJSONSource(Path(folder)/"missing.json",1))
            window.smoke_test = True
            self.wait_for(lambda: window.adm1_error is not None)
            self.assertNotIn("ADM1",window.map_view.layers)
            self.assertTrue(window.map_view.layers["ADM0"].ready)
            self.assertFalse(window.layer_actions["ADM1"].isChecked())
            window.close()
            self.wait_for(lambda: not window.worker.isRunning())

    def test_close_while_reading(self):
        window = MainWindow(GeoJSONSource(),GeoJSONSource(ADM1_PATH,1,ADM1_SHA256))
        window.smoke_test = True
        window.show()
        window.close()
        self.wait_for(lambda: not window.worker.isRunning())
        self.app.processEvents()
        self.assertFalse(window.isVisible())

    def test_incremental_replacement_cancels_old_batches(self):
        view = MapView(())
        view.add_layer("ADM1",self.features,incremental=True)
        view.add_layer("ADM1",(self.features[0],))
        self.app.processEvents()
        self.assertEqual(set(view.feature_items),{self.features[0].feature_id})
        self.assertTrue(view.layers["ADM1"].ready)
        view.close()

    def test_click_performance(self):
        durations = []
        for _ in range(100):
            start = perf_counter()
            feature = self.view.feature_at(QPointF(116.4,-39.9))
            self.view.select_feature(feature.feature_id)
            self.view.select_feature(None)
            durations.append((perf_counter()-start)*1000)
        p95 = sorted(durations)[94]
        print(f"ADM1 benchmark: build={self.build_seconds:.3f}s; hit+highlight+clear P95={p95:.3f}ms")
        self.assertLess(p95,100)


if __name__ == "__main__":
    unittest.main()
