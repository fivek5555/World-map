"""Synthetic adjacent cells are UI fixtures only, never historical product data."""
import os
import tempfile
import unittest
from pathlib import Path
from time import perf_counter
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QPointF, Qt, QRectF
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from worldforge.app import MainWindow
from worldforge.models import MapFeature
from worldforge.map_export import render_map


def ring(x, y, size=4):
    return ((x,y),(x+size,y),(x+size,y+size),(x,y+size),(x,y))


class Source:
    def __init__(self, features): self.features = features
    def load(self): return self.features


class RegionModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        features = tuple(MapFeature(str(i), 'Test cell', ((ring(x,y),),), {}, 1)
                         for i,(x,y) in enumerate(((0,0),(4,0),(0,4),(4,4),(12,0))))
        self.window = MainWindow(Source(()), Source(features))
        self.window.show()
        start = perf_counter()
        while not self.window._is_editor_ready() and perf_counter()-start < 5:
            self.app.processEvents()
        self.view = self.window.map_view
        self.key, event = self.window.editor.create_region('Four cells', ('0','1','2','3'))
        self.window._apply_edit(event)
        self.view.fitInView(QRectF(-2,-10,20,14), Qt.AspectRatioMode.KeepAspectRatio)
        self.window.region_mode_selector.setCurrentIndex(1)
        self.window.activateWindow()
        self.view.setFocus()
        self.app.processEvents()

    def tearDown(self):
        self.view.cancel_stroke()
        self.window.editor.mark_saved()
        self.window.close()
        self.app.processEvents()

    def click(self, x, y=2, ctrl=False):
        QTest.mouseClick(self.view.viewport(), Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.ControlModifier if ctrl else Qt.KeyboardModifier.NoModifier,
                        self.view.mapFromScene(QPointF(x,-y)))

    def test_real_union_no_interior_edge_and_group_selection(self):
        overlay = self.view.region_overlay
        geometry = overlay.cache[self.key][2]
        self.assertEqual(geometry.area,64)
        self.assertEqual(geometry.boundary.length,32)
        self.click(2)
        self.assertEqual(self.view.selected_ids, {'0','1','2','3'})
        self.assertEqual(overlay.items[self.key].brush().color().name(), '#e6bc68')
        self.assertTrue(all((item.pen().style()!=Qt.PenStyle.NoPen if self.view.lod.level==2 else item.pen().style()==Qt.PenStyle.NoPen) for fid in ('0','1','2','3') for item in self.view.feature_items[fid]))
        self.window.country_panel.mode.setCurrentIndex(self.window.country_panel.mode.findData('select'))
        self.click(6, ctrl=True)
        self.assertFalse(self.view.selected_ids)
        self.click(13)
        self.assertEqual(self.view.selected_ids, {'4'})

    def test_click_brush_erase_undo_and_fine_mode(self):
        cid = self.window.create_country('Test', '#123456')
        self.click(2)
        self.assertEqual(self.window.editor.project.counts()[cid],4)
        self.window._apply_edit(self.window.editor.undo())
        self.assertFalse(self.window.editor.project.ownership)
        self.window._apply_edit(self.window.editor.redo())
        self.window.country_panel.mode.setCurrentIndex(self.window.country_panel.mode.findData('erase'))
        self.click(6)
        self.assertFalse(self.window.editor.project.ownership)
        self.window._apply_edit(self.window.editor.undo())
        self.assertEqual(self.window.editor.project.counts()[cid],4)
        self.window.region_mode_selector.setCurrentIndex(0)
        self.assertEqual(self.window.editor.project.counts()[cid],4)
        self.click(2)
        self.assertEqual(self.window.editor.project.counts()[cid],3)
        self.assertEqual(self.view.selected_ids, {'0'})
        self.assertFalse(self.view.region_overlay.items[self.key].isVisible())

    def test_save_switch_export_and_deleted_region_restores_pens(self):
        cid = self.window.create_country('Test', '#123456')
        self.click(2)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'test.json'
            self.assertTrue(self.window.save_project(path))
            self.assertTrue(self.window.open_project(path))
            self.assertEqual(self.window.editor.project.counts()[cid],4)
            image = render_map(self.view, QRectF(-2,-10,20,14), 800)
            self.assertFalse(image.isNull())
        self.window._apply_edit(self.window.editor.delete_region(self.key))
        self.assertTrue(all(item.pen().style()!=Qt.PenStyle.NoPen for fid in ('0','1','2','3') for item in self.view.feature_items[fid]))

    def test_union_retains_hole_and_exclave(self):
        feature = MapFeature('islands', 'Test fixture', ((ring(0,0,10),ring(2,2,2)),(ring(20,0,2),)),{},1)
        self.view.set_region_mode(False)
        from worldforge.project import Editor, Project, TerritoryStyle
        self.window.editor = Editor(Project(), ['islands'])
        key, _ = self.window.editor.create_region('Fixture', ['islands'])
        self.view.add_layer('ADM1', (feature,), TerritoryStyle(self.window.editor))
        self.view.set_political_project(self.window.editor.project)
        self.view.set_region_mode(True)
        geometry = self.view.region_overlay.cache[key][2]
        self.assertEqual(len(geometry.geoms),2)
        self.assertEqual(sum(len(p.interiors) for p in geometry.geoms),1)
        self.assertIsNone(self.view.feature_at(QPointF(3,-3)))
