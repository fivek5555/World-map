"""2D 多级光栅瓦片金字塔引擎正确性、局部失效、内存上限与导出独立性测试。"""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import unittest
import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from worldforge.map_view import MapView
from worldforge.models import MapFeature
from worldforge.project import Editor, Project, TerritoryStyle
from worldforge.tile_engine import (
    TILE_SIZE,
    choose_zoom_level,
    tile_degrees,
    tile_grid_size,
    tile_scene_rect,
)


def rect_ring(x0, y0, x1, y1):
    return ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))


def grab_rgb(widget):
    img = widget.grab().toImage().convertToFormat(widget.grab().toImage().Format.Format_RGBA8888)
    arr = np.frombuffer(img.bits(), np.uint8).reshape(img.height(), img.bytesPerLine())[:, :img.width() * 4].copy()
    return arr.reshape(img.height(), img.width(), 4)


class TileEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        # 带合法内环的西欧/东欧两块地，外加一块远东地块用于测试局部脏区失效
        west = MapFeature('w', 'West', ((rect_ring(0, 10, 20, 30), rect_ring(6, 16, 14, 24)),), {}, 1, 'W', 'WWW', 'w')
        east = MapFeature('e', 'East', ((rect_ring(20, 10, 40, 30),),), {}, 1, 'E', 'EEE', 'e')
        far = MapFeature('f', 'Far', ((rect_ring(120, 10, 140, 30),),), {}, 1, 'F', 'FFF', 'f')
        self.features = (west, east, far)
        self.editor = Editor(Project(), ('w', 'e', 'f'))
        self.cid_a, _ = self.editor.create_country('甲国', '#cc4444')
        self.cid_b, _ = self.editor.create_country('乙国', '#3366bb')
        self.editor.assign('w', self.cid_a)
        self.editor.assign('e', self.cid_b)

        self.view = MapView(())
        self.view.tile_engine.min_features = 1  # 在小测试集上显式开启瓦片引擎
        self.view.add_layer('ADM1', self.features, TerritoryStyle(self.editor))
        self.view.set_political_project(self.editor.project)
        self.view.resize(640, 480)
        self.view.show()
        self.app.processEvents()

    def tearDown(self):
        self.view.tile_engine.clear()
        self.view.close()
        self.app.processEvents()

    def test_grid_and_zoom_math(self):
        self.assertEqual(tile_grid_size(0), (2, 1))
        self.assertEqual(tile_grid_size(1), (4, 2))
        self.assertEqual(tile_degrees(0), 180.0)
        self.assertEqual(tile_degrees(2), 45.0)
        self.assertEqual(tile_scene_rect(1, 0, 0), QRectF(-180.0, -90.0, 90.0, 90.0))
        self.assertEqual(tile_scene_rect(1, 3, 1), QRectF(90.0, 0.0, 90.0, 90.0))
        self.assertEqual(choose_zoom_level(2.0), 0)
        self.assertGreaterEqual(choose_zoom_level(20.0), 3)
        self.assertEqual(choose_zoom_level(99999.0), 8)

    def test_tile_render_preserves_colors_holes_highlight_and_exact_hits(self):
        v = self.view
        self.assertTrue(v.tile_engine.active())
        v.fitInView(QRectF(-2, -32, 44, 24), Qt.AspectRatioMode.KeepAspectRatio)
        self.app.processEvents()
        QTest.qWait(30)
        self.app.processEvents()

        img = v.viewport().grab().toImage()
        # 西块内部应为甲国红 #cc4444
        p_west = v.mapFromScene(QPointF(3, -20))
        c_west = img.pixelColor(p_west)
        self.assertGreater(c_west.red(), 170)
        self.assertLess(c_west.blue(), 100)
        # 西块内环中心 (10, -20) 应为海洋底色 #4a627a（保留合法内环！）
        p_hole = v.mapFromScene(QPointF(10, -20))
        c_hole = img.pixelColor(p_hole)
        self.assertEqual(c_hole.name(), '#4a627a')
        # 东块内部应为乙国蓝 #3366bb
        p_east = v.mapFromScene(QPointF(30, -20))
        c_east = img.pixelColor(p_east)
        self.assertGreater(c_east.blue(), 160)
        self.assertLess(c_east.red(), 90)
        # 鼠标精确命中不受瓦片化影响
        self.assertEqual(v.feature_at(QPointF(3, -20)).feature_id, 'w')
        self.assertIsNone(v.feature_at(QPointF(10, -20)))

        # 选中高亮不失效底图瓦片，但立刻在屏幕上显示琥珀黄
        renders_before = v.tile_engine.stats['renders']
        v.select_feature('e')
        self.app.processEvents()
        img_sel = v.viewport().grab().toImage()
        c_sel = img_sel.pixelColor(p_east)
        self.assertGreater(c_sel.red(), 210)
        self.assertGreater(c_sel.green(), 160)
        self.assertEqual(v.tile_engine.stats['renders'], renders_before)

    def test_rect_invalidation_preserves_unrelated_tiles_and_lru_bound(self):
        v = self.view
        te = v.tile_engine
        v.fitInView(QRectF(115, -35, 30, 30), Qt.AspectRatioMode.KeepAspectRatio)
        self.app.processEvents()
        v.viewport().repaint()
        far_rect = QRectF(120, -30, 20, 20)
        far_keys = {k for k in te.cache if tile_scene_rect(k[5], k[6], k[7]).intersects(far_rect) and tile_scene_rect(k[5], k[6], k[7]).left() >= 90}
        self.assertTrue(far_keys)

        # 只作废西欧区域 (0..20)，远东 (120..140) 瓦片应完整保留
        te.invalidate_rect(QRectF(0, -30, 20, 20))
        self.assertTrue(far_keys.issubset(te.cache.keys()))

        # 作废远东区域后，对应瓦片应被移除
        te.invalidate_rect(far_rect)
        self.assertFalse(far_keys & set(te.cache.keys()))

        # 内存上限裁剪生效
        te.max_bytes = TILE_SIZE * TILE_SIZE * 4 * 20
        v.fit_world()
        v.viewport().repaint()
        self.assertLessEqual(te.bytes_used, max(te.max_bytes, TILE_SIZE * TILE_SIZE * 4 * 16))

    def test_png_export_identical_with_or_without_tiles(self):
        v = self.view
        v.tile_engine.enabled = True
        img_tiled = v.render_map_image(400, 'world')
        v.tile_engine.enabled = False
        img_vec = v.render_map_image(400, 'world')
        self.assertEqual(img_tiled, img_vec)


if __name__ == '__main__':
    unittest.main()
