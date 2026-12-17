"""HOI4 风格地理坐标固定国名专项回归测试。"""
import unittest
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QTransform
from PySide6.QtWidgets import QGraphicsItem

from worldforge.country_labels import CountryLabelPolicy
from worldforge.map_export import render_map
from worldforge.political_view import FixedGeoLabelItem, paint_fixed_label
import test_region_mode as fixtures


class FixedGeoLabelTests(unittest.TestCase):
    setUpClass = classmethod(fixtures.RegionModeTests.setUpClass.__func__)
    setUp = fixtures.RegionModeTests.setUp
    tearDown = fixtures.RegionModeTests.tearDown

    def set_fixed_mode(self):
        idx = self.window.label_selector.findData('fixed')
        self.assertGreaterEqual(idx, 0)
        self.window.label_selector.setCurrentIndex(idx)

    def create_two_countries(self):
        c1 = self.window.create_country('大德意志帝国', '#737272')
        self.window._apply_edit(self.window.editor.assign_many(['0', '1', '2'], c1))
        c2 = self.window.create_country('法兰西公社', '#4f6d9a')
        self.window._apply_edit(self.window.editor.assign('4', c2))
        return c1, c2

    def test_policy_and_menu_sync(self):
        policy = CountryLabelPolicy()
        policy.set_mode('fixed')
        self.assertEqual(policy.visible_band(), 'fixed')
        policy.update(120.0)
        self.assertEqual(policy.visible_band(), 'fixed')

        self.set_fixed_mode()
        self.assertEqual(self.view.political.label_policy.mode, 'fixed')
        self.assertTrue(self.window.label_mode_actions['fixed'].isChecked())

        self.window.label_mode_actions['hidden'].trigger()
        self.assertEqual(self.window.label_selector.currentData(), 'hidden')
        self.assertEqual(self.view.political.label_policy.mode, 'hidden')

        self.window.label_mode_actions['fixed'].trigger()
        self.assertEqual(self.window.label_selector.currentData(), 'fixed')
        self.assertEqual(self.view.political.label_policy.mode, 'fixed')

    def test_fixed_label_anchored_in_geo_coords_and_zero_reflow_on_camera_move(self):
        c1, c2 = self.create_two_countries()
        self.set_fixed_mode()
        overlay = self.view.political
        self.assertIn(c1, overlay.fixed_label_items)
        self.assertIn(c2, overlay.fixed_label_items)

        item1 = overlay.fixed_label_items[c1]
        self.assertIsInstance(item1, FixedGeoLabelItem)
        self.assertTrue(item1.isVisible())
        self.assertFalse(bool(item1.flags() & QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations))
        self.assertEqual(item1.acceptedMouseButtons(), Qt.MouseButton.NoButton)
        self.assertEqual(item1.zValue(), 40)
        self.assertEqual(item1.data(1), 'POLITICAL')
        self.assertTrue(all(not it.isVisible() for it in overlay.label_items.values()))

        anchor_before = item1.pos()
        rect_before = item1.path().boundingRect()
        computations_before = overlay.fixed_computations
        layout_before = overlay.layout_computations

        # 平移、大幅缩放与调整窗口大小均不应触发固定国名重排或位置漂移
        for scale in (4.0, 18.0, 95.0, 12.0):
            self.view.scale(scale / self.view.transform().m11(), scale / self.view.transform().m11())
            self.view.centerOn(2.0 + scale * 0.05, -4.0)
            self.app.processEvents()
        self.window.resize(self.window.width() + 80, self.window.height() + 40)
        self.app.processEvents()

        self.assertEqual(overlay.fixed_computations, computations_before)
        self.assertEqual(overlay.layout_computations, layout_before)
        self.assertEqual(item1.pos(), anchor_before)
        self.assertEqual(item1.path().boundingRect(), rect_before)

    def test_incremental_update_on_rename_territory_change_and_undo(self):
        c1, c2 = self.create_two_countries()
        self.set_fixed_mode()
        overlay = self.view.political
        before_comp = overlay.fixed_computations
        before_unions = overlay.engine.union_count
        c2_entry = overlay.fixed_geo_cache[c2]

        # 仅改名 c1：只增量重算 c1（+1），不重建几何，不影响 c2
        self.window._apply_edit(self.window.editor.update_country(c1, name='德意志联邦'))
        self.assertEqual(overlay.fixed_computations, before_comp + 1)
        self.assertEqual(overlay.engine.union_count, before_unions)
        self.assertIs(overlay.fixed_geo_cache[c2], c2_entry)

        # 变更 c1 领土（从空白地块分配），同样不影响 c2
        before_comp = overlay.fixed_computations
        self.window._apply_edit(self.window.editor.assign('3', c1))
        self.assertEqual(overlay.fixed_computations, before_comp + 1)
        self.assertIs(overlay.fixed_geo_cache[c2], c2_entry)

        # 撤销领土分配，再删除国家 c2 后其固定国名随之消失，撤销后恢复
        self.window._apply_edit(self.window.editor.undo())
        self.window._apply_edit(self.window.editor.delete_country(c2))
        self.assertNotIn(c2, overlay.fixed_label_items)
        self.assertNotIn(c2, overlay.fixed_geo_cache)
        self.window._apply_edit(self.window.editor.undo())
        self.assertIn(c2, overlay.fixed_label_items)
        self.assertTrue(overlay.fixed_label_items[c2].isVisible())

    def test_scale_adaptive_fade_skip_tiny_and_fade_close(self):
        c1, _ = self.create_two_countries()
        self.set_fixed_mode()
        label = self.view.political.fixed_geo_cache[c1][2]

        def render_alpha(scale):
            img = QImage(220, 120, QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.transparent)
            p = QPainter(img)
            p.setTransform(QTransform(scale, 0, 0, scale, 110.0, 60.0))
            paint_fixed_label(p, label.path, label.geo_height, scale, for_export=False)
            p.end()
            max_alpha = 0
            for y in range(0, img.height(), 2):
                for x in range(0, img.width(), 2):
                    a = img.pixelColor(x, y).alpha()
                    if a > max_alpha:
                        max_alpha = a
            return max_alpha

        # 远景字高 < 5px 自动跳过不糊黑点
        tiny_scale = 3.0 / label.geo_height
        self.assertEqual(render_alpha(tiny_scale), 0)
        # 中景清晰醒目
        mid_scale = 36.0 / label.geo_height
        mid_alpha = render_alpha(mid_scale)
        self.assertGreater(mid_alpha, 200)
        # 极近景平滑半透明淡化不遮省界
        close_scale = 260.0 / label.geo_height
        close_alpha = render_alpha(close_scale)
        self.assertGreater(close_alpha, 20)
        self.assertLess(close_alpha, 95)

    def test_mode_switch_cleanup_and_png_export(self):
        c1, _ = self.create_two_countries()
        self.set_fixed_mode()
        source = QRectF(-2, -10, 20, 14)
        fixed_png = render_map(self.view, source, 800)

        self.window.label_selector.setCurrentIndex(self.window.label_selector.findData('hidden'))
        self.assertTrue(all(not it.isVisible() for it in self.view.political.fixed_label_items.values()))
        self.assertTrue(all(not it.isVisible() for it in self.view.political.label_items.values()))
        hidden_png = render_map(self.view, source, 800)
        self.assertNotEqual(fixed_png, hidden_png)

        self.window.label_selector.setCurrentIndex(self.window.label_selector.findData('automatic'))
        self.assertTrue(all(not it.isVisible() for it in self.view.political.fixed_label_items.values()))
        self.assertIn(c1, self.view.political.label_items)

    def test_wide_territory_uses_smooth_straight_baseline_without_kink(self):
        from worldforge.models import MapFeature
        from worldforge.political_geometry import PoliticalGeometry
        from worldforge.project import Editor, Project
        # 构造类似俄罗斯横跨大版图（西低、中凹、东高），验证不会出现分段折线上下跳跃
        wide_ring = (
            (20, 46), (55, 44), (80, 52), (115, 50), (145, 56),
            (145, 72), (105, 74), (65, 70), (20, 68), (20, 46),
        )
        feat = MapFeature('wide', 'fixture', ((wide_ring,),), {}, 1)
        overlay = self.view.political
        overlay.engine = PoliticalGeometry({'wide': feat})
        editor = Editor(Project(), ['wide'])
        cid, _ = editor.create_country('俄罗斯国', '#4a6b5d')
        editor.assign('wide', cid)
        overlay.project = editor.project
        overlay.engine.sync(editor.project)
        label = overlay.fixed_labels()[0]
        self.assertEqual(label.layout_kind, 'axis')
        # 整条路径外框纵横比保持横跨扁平，而非被折线抬成大斜角
        bounds = label.path.boundingRect()
        self.assertGreater(bounds.width(), bounds.height() * 2.2)


if __name__ == '__main__':
    unittest.main()
