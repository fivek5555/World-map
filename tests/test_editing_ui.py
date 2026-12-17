"""Editing UI integration using a small subset of real Natural Earth geometry."""
import hashlib
import os
from pathlib import Path
import tempfile
from time import perf_counter
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtCore import QPoint,QPointF,Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QMessageBox

from worldforge.app import MainWindow
from worldforge.loader import ADM1_PATH,DATA_PATH,load_geojson


class StaticSource:
    def __init__(self,features):
        self.features=features
    def load(self):
        return self.features


class EditingUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        wanted={"Beijing","California","Alaska","Tokyo"}
        cls.features=tuple(f for f in load_geojson(ADM1_PATH,admin_level=1) if f.properties.get("name") in wanted)
        cls.hashes={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in (DATA_PATH,ADM1_PATH)}

    @classmethod
    def tearDownClass(cls):
        for path,digest in cls.hashes.items():
            if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
                raise AssertionError("Original GeoJSON was modified")

    def setUp(self):
        self.window=MainWindow(StaticSource(()),StaticSource(self.features))
        self.window.smoke_test=True
        self.window.show()
        self.window.activateWindow()
        start=perf_counter()
        while not self.window._is_editor_ready() and perf_counter()-start<10:
            self.app.processEvents()
            QTest.qWait(5)
        self.assertTrue(self.window._is_editor_ready())
        self.beijing=next(f for f in self.features if f.properties["name"]=="Beijing")
        self.alaska=next(f for f in self.features if f.properties["name"]=="Alaska")
        self.temp=tempfile.TemporaryDirectory()

    def tearDown(self):
        self.window.editor.mark_saved()
        self.window.close()
        self.app.processEvents()
        self.temp.cleanup()

    def click_beijing(self):
        view=self.window.map_view
        view.fit_world()
        view.scale(18,18)
        view.centerOn(116.4,-39.9)
        self.app.processEvents()
        QTest.mouseClick(view.viewport(),Qt.MouseButton.LeftButton,pos=view.mapFromScene(QPointF(116.4,-39.9)))

    def test_toolbar_search_and_country_recommendation(self):
        from worldforge.interface import PALETTE, suggested_color
        w = self.window
        panel = w.country_panel
        for key in ('select','brush','erase','browse'):
            w.tool_actions[key].trigger()
            self.assertEqual(w.map_view.tool,key)
            self.assertTrue(w.tool_actions[key].isChecked())
        w.create_country('甲',PALETTE[0])
        self.assertNotEqual(suggested_color(w),PALETTE[0])
        panel.search.setText('乙')
        w.create_country('乙',PALETTE[1])
        self.assertTrue(panel.countries.item(0).isHidden())
        self.assertFalse(panel.countries.item(1).isHidden())
        panel.search.clear()
        self.assertFalse(panel.countries.item(0).isHidden())
        panel.toggleViewAction().trigger()
        self.assertFalse(panel.isVisible())
        panel.toggleViewAction().trigger()
        self.assertTrue(panel.isVisible())

    def test_same_selected_region_can_be_transferred_and_cleared(self):
        window=self.window
        first=window.create_country("甲国","#112233")
        second=window.create_country("乙国","#445566")
        ids=tuple(id(i) for items in window.map_view.feature_items.values() for i in items)
        window.editor.set_current(first)
        window.country_panel.mode.setCurrentIndex(1)
        self.click_beijing()
        self.assertEqual(window.editor.project.ownership[self.beijing.feature_id],first)
        window.editor.set_current(second)
        # Same selected ID: selection_changed does not fire again, but click must edit.
        self.click_beijing()
        self.assertEqual(window.editor.project.ownership[self.beijing.feature_id],second)
        self.assertEqual(window.editor.project.counts()[first],0)
        self.assertEqual(window.editor.project.counts()[second],1)
        self.assertIn("乙国",window.statusBar().currentMessage())
        self.assertEqual(window.map_view.selected_id,self.beijing.feature_id)
        window.map_view.select_feature(None)
        self.assertTrue(all(i.brush().color().name()=="#445566" for i in window.map_view.feature_items[self.beijing.feature_id]))
        self.assertEqual(set(ids),{id(i) for items in window.map_view.feature_items.values() for i in items})
        window.country_panel.mode.setCurrentIndex(2)
        self.click_beijing()
        self.assertNotIn(self.beijing.feature_id,window.editor.project.ownership)
        self.assertEqual(window.map_view.selected_id,self.beijing.feature_id)

    def test_multicomponent_color_undo_shortcuts_and_selection(self):
        window=self.window
        cid=window.create_country("海国","#123456")
        window._apply_edit(window.editor.assign(self.alaska.feature_id,cid))
        items=window.map_view.feature_items[self.alaska.feature_id]
        self.assertGreater(len(items),1)
        self.assertTrue(all(i.brush().color().name()=="#123456" for i in items))
        window.map_view.select_feature(self.alaska.feature_id)
        window._apply_edit(window.editor.update_country(cid,color="#fedcba"))
        self.assertTrue(all(i.brush().color().name()=="#e6bc68" for i in items))
        window.map_view.select_feature(None)
        self.assertTrue(all(i.brush().color().name()=="#fedcba" for i in items))
        window.map_view.setFocus()
        QTest.keyClick(window.map_view,Qt.Key.Key_Z,Qt.KeyboardModifier.ControlModifier)
        self.app.processEvents()
        self.assertEqual(window.editor.project.countries[cid].color,"#123456")
        QTest.keyClick(window.map_view,Qt.Key.Key_Y,Qt.KeyboardModifier.ControlModifier)
        self.app.processEvents()
        self.assertEqual(window.editor.project.countries[cid].color,"#fedcba")
        self.assertIn("1 区",window.country_panel.countries.item(0).text())

    def test_country_selection_rename_color_and_default_select_mode(self):
        window=self.window
        cid=window.create_country("原名","#123456")
        with patch("worldforge.editing.QInputDialog.getText",return_value=("新名",True)):
            window._rename_country_dialog()
        with patch("worldforge.editing.QColorDialog.getColor",return_value=QColor("#aabbcc")):
            window._color_country_dialog()
        self.assertEqual(window.editor.project.countries[cid].name,"新名")
        self.assertEqual(window.editor.project.countries[cid].color,"#aabbcc")
        second=window.create_country("另国","#334455")
        window.country_panel.countries.setCurrentRow(0)
        self.assertEqual(window.editor.project.current_country_id,cid)
        self.click_beijing()
        self.assertFalse(window.editor.project.ownership)
        self.assertEqual(window.map_view.selected_id,self.beijing.feature_id)

    def test_round_trip_with_ui_and_file_conflict(self):
        window=self.window
        cid=window.create_country("存档国","#123456")
        window._apply_edit(window.editor.assign(self.beijing.feature_id,cid))
        path=Path(self.temp.name)/"world.json"
        self.assertTrue(window.save_project(path))
        self.assertFalse(window.editor.dirty)
        original=path.read_bytes()
        window._apply_edit(window.editor.assign(self.alaska.feature_id,cid))
        with patch.object(window,"_confirm_unsaved",return_value=True):
            self.assertTrue(window.open_project(path))
        self.assertEqual(window.editor.project.ownership,{self.beijing.feature_id:cid})
        self.assertEqual(window.editor.project.current_country_id,cid)
        self.assertFalse(window.editor.can_undo)
        self.assertTrue(all(i.brush().color().name()=="#a8a092" for i in window.map_view.feature_items[self.alaska.feature_id]))
        window._apply_edit(window.editor.update_country(cid,color="#abcdef"))
        path.write_bytes(b"modified externally")
        with patch("worldforge.editing.QMessageBox.critical") as dialog:
            self.assertFalse(window.save_project())
            dialog.assert_called_once()
        self.assertTrue(window.editor.dirty)
        self.assertEqual(path.read_bytes(),b"modified externally")

    def test_bad_load_and_cancel_do_not_destroy_current_project(self):
        window=self.window
        cid=window.create_country("保留国","#123456")
        old_editor=window.editor
        bad=Path(self.temp.name)/"bad.json"
        bad.write_bytes(b"{broken")
        with patch("worldforge.editing.QMessageBox.critical"):
            self.assertFalse(window.open_project(bad))
        self.assertIs(window.editor,old_editor)
        with patch("worldforge.editing.QMessageBox.question",return_value=QMessageBox.StandardButton.Cancel):
            self.assertFalse(window.new_project())
            window.close()
            self.assertTrue(window.isVisible())
        self.assertIn(cid,window.editor.project.countries)
        with patch.object(window,"_confirm_unsaved",return_value=True):
            self.assertTrue(window.new_project())
        self.assertFalse(window.editor.project.countries)

    def test_open_current_file_after_save_prompt_uses_latest_saved_state(self):
        window=self.window
        cid=window.create_country("存档国","#123456")
        path=Path(self.temp.name)/"current.json"
        self.assertTrue(window.save_project(path))
        window._apply_edit(window.editor.assign(self.beijing.feature_id,cid))
        with patch("worldforge.editing.QMessageBox.question",return_value=QMessageBox.StandardButton.Save):
            self.assertTrue(window.open_project(path))
        self.assertEqual(window.editor.project.ownership[self.beijing.feature_id],cid)
        self.assertTrue(window.save_project())

    def test_overwrite_confirmation_backup_restore_and_source_protection(self):
        window=self.window
        cid=window.create_country("备份国","#123456")
        path=Path(self.temp.name)/"project.json"
        path.write_bytes(b"old unrelated document")
        with patch("worldforge.editing.QMessageBox.question",return_value=QMessageBox.StandardButton.No):
            self.assertFalse(window.save_project(path))
        self.assertEqual(path.read_bytes(),b"old unrelated document")
        with patch("worldforge.editing.QMessageBox.question",return_value=QMessageBox.StandardButton.Yes):
            self.assertTrue(window.save_project(path))
        window._apply_edit(window.editor.assign(self.beijing.feature_id,cid))
        self.assertTrue(window.save_project())
        backup=path.with_name(path.name+".bak")
        self.assertTrue(window.open_project(backup))
        self.assertIsNone(window.project_path)
        self.assertTrue(window.editor.dirty)
        self.assertFalse(window.editor.project.ownership)
        with patch("worldforge.editing.QMessageBox.critical"):
            self.assertFalse(window.save_project(ADM1_PATH))
        self.assertTrue(window.editor.dirty)


if __name__=="__main__":
    unittest.main()
