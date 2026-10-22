"""Tool event integration. Synthetic geometry is used only as a test fixture."""
import os
from time import perf_counter
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtCore import QPoint,QPointF,Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QMessageBox

from worldforge.app import MainWindow
from worldforge.models import MapFeature


def ring(x,y,w=8):
    return ((x,y),(x+w,y),(x+w,y+w),(x,y+w),(x,y))


class FixtureSource:
    def __init__(self,features): self.features=features
    def load(self): return self.features


class BatchUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        features=(MapFeature('fixture:1','fixture one',((ring(0,0),ring(4,4,2)),),{},1),
                  MapFeature('fixture:2','fixture multipart',((ring(10,0),),(ring(12,12,6),)),{},1),
                  MapFeature('fixture:3','fixture three',((ring(20,0),),),{},1))
        self.window=MainWindow(FixtureSource(()),FixtureSource(features))
        self.window.smoke_test=True
        self.window.show()
        self.window.activateWindow()
        start=perf_counter()
        while not self.window._is_editor_ready() and perf_counter()-start<5:
            self.app.processEvents()
            QTest.qWait(5)
        self.assertTrue(self.window._is_editor_ready())
        self.view=self.window.map_view
        self.view.fit_world()
        self.view.scale(8,8)
        self.view.centerOn(14,-4)
        self.app.processEvents()
        self.country=self.window.create_country('画笔国','#123456')
        self.view.setFocus()

    def tearDown(self):
        self.view.cancel_stroke()
        self.window.editor.cancel_stroke()
        self.window.editor.mark_saved()
        self.window.close()
        self.app.processEvents()

    def tool(self,name):
        self.window.country_panel.mode.setCurrentIndex(self.window.country_panel.mode.findData(name))
        self.view.setFocus()
        self.app.processEvents()

    def point(self,x,y=1):
        return self.view.mapFromScene(QPointF(x,-y))

    def click(self,x,ctrl=False,y=1):
        QTest.mouseClick(self.view.viewport(),Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.ControlModifier if ctrl else Qt.KeyboardModifier.NoModifier,self.point(x,y))

    def stroke(self,positions,button=Qt.MouseButton.LeftButton):
        QTest.mousePress(self.view.viewport(),button,pos=self.point(*positions[0]))
        for position in positions[1:]:
            QTest.mouseMove(self.view.viewport(),self.point(*position),5)
        QTest.mouseRelease(self.view.viewport(),button,pos=self.point(*positions[-1]))

    def test_brush_sparse_motion_crosses_regions_once_and_one_undo(self):
        self.tool('brush')
        editor=self.window.editor
        position=editor.history_position
        items={fid:tuple(id(i) for i in value) for fid,value in self.view.feature_items.items()}
        visited=[]
        self.view.stroke_feature.connect(lambda feature:visited.append(feature.feature_id))
        QTest.mousePress(self.view.viewport(),Qt.MouseButton.LeftButton,pos=self.point(1))
        self.assertTrue(editor.stroke_active)
        QTest.mouseMove(self.view.viewport(),self.point(27),5)
        QTest.mouseMove(self.view.viewport(),self.point(1),5)
        self.assertEqual(editor.history_position,position)
        QTest.mouseRelease(self.view.viewport(),Qt.MouseButton.LeftButton,pos=self.point(27))
        self.assertEqual(sorted(visited),['fixture:1','fixture:2','fixture:3'])
        self.assertEqual(editor.history_position,position+1)
        self.assertEqual(editor.project.counts()[self.country],3)
        self.view.cancel_selection()
        self.assertTrue(all(item.brush().color().name()=='#123456' for values in self.view.feature_items.values() for item in values))
        self.assertEqual(items,{fid:tuple(id(i) for i in value) for fid,value in self.view.feature_items.items()})
        self.window.undo_action.trigger()
        self.assertFalse(editor.project.ownership)
        self.window.redo_action.trigger()
        self.assertEqual(len(editor.project.ownership),3)

    def test_eraser_stroke_clears_and_restores_whole_operation(self):
        self.window._apply_edit(self.window.editor.assign_many(self.window.editor.feature_ids,self.country))
        self.tool('erase')
        position=self.window.editor.history_position
        self.stroke([(1,1),(27,1)])
        self.assertFalse(self.window.editor.project.ownership)
        self.assertEqual(self.window.editor.history_position,position+1)
        self.window.undo_action.trigger()
        self.assertEqual(len(self.window.editor.project.ownership),3)
        self.window.redo_action.trigger()
        self.assertFalse(self.window.editor.project.ownership)

    def test_multiple_islands_of_same_region_are_processed_once(self):
        self.tool('brush')
        visited=[]
        self.view.stroke_feature.connect(lambda feature:visited.append(feature.feature_id))
        position=self.window.editor.history_position
        self.stroke([(11,1),(13,13),(11,1)])
        self.assertEqual(visited,['fixture:2'])
        self.assertEqual(self.window.editor.history_position,position+1)
        self.assertEqual(self.window.editor.project.counts()[self.country],1)

    def test_focus_loss_rolls_back_pending_stroke(self):
        self.tool('brush')
        position=self.window.editor.history_position
        QTest.mousePress(self.view.viewport(),Qt.MouseButton.LeftButton,pos=self.point(1))
        self.window.country_panel.summary.setFocus()
        self.app.processEvents()
        self.assertFalse(self.window.editor.stroke_active)
        self.assertFalse(self.window.editor.project.ownership)
        QTest.mouseRelease(self.view.viewport(),Qt.MouseButton.LeftButton,pos=self.point(27))
        self.assertEqual(self.window.editor.history_position,position)

    def test_ctrl_multiselect_batch_assign_clear_and_highlight(self):
        self.tool('select')
        self.click(1)
        self.click(11,True)
        self.click(21,True)
        self.click(11,True)
        self.assertEqual(self.view.selected_ids,{'fixture:1','fixture:3'})
        self.assertIn('已选 2',self.window.country_panel.tool_status.text())
        position=self.window.editor.history_position
        QTest.mouseClick(self.window.country_panel.assign_button,Qt.MouseButton.LeftButton)
        self.assertEqual(self.window.editor.history_position,position+1)
        self.assertEqual(set(self.window.editor.project.ownership),self.view.selected_ids)
        self.assertTrue(all(item.brush().color().name()=='#f4bc58' for fid in self.view.selected_ids for item in self.view.feature_items[fid]))
        QTest.mouseClick(self.window.country_panel.clear_button,Qt.MouseButton.LeftButton)
        self.assertFalse(self.window.editor.project.ownership)
        self.window.undo_action.trigger()
        self.assertEqual(len(self.window.editor.project.ownership),2)
        QTest.keyClick(self.view,Qt.Key.Key_Escape)
        self.assertFalse(self.view.selected_ids)
        self.assertFalse(self.window.country_panel.assign_button.isEnabled())

    def test_click_replaces_selection_hole_and_blank_do_not_select(self):
        self.tool('select')
        self.click(1)
        self.click(11,True)
        self.click(21)
        self.assertEqual(self.view.selected_ids,{'fixture:3'})
        self.click(5,y=5) # interior hole
        self.assertFalse(self.view.selected_ids)
        self.click(11)
        self.click(27,y=25) # ocean
        self.assertFalse(self.view.selected_ids)

    def test_delete_country_confirmation_and_atomic_undo_redo(self):
        editor=self.window.editor
        self.window._apply_edit(editor.assign_many(editor.feature_ids,self.country))
        self.view.set_selection({'fixture:1','fixture:2'})
        position=editor.history_position
        with patch('worldforge.editing.QMessageBox.question',return_value=QMessageBox.StandardButton.No):
            self.assertFalse(self.window.delete_current_country())
        self.assertEqual(editor.history_position,position)
        with patch('worldforge.editing.QMessageBox.question',return_value=QMessageBox.StandardButton.Yes):
            self.assertTrue(self.window.delete_current_country())
        self.assertFalse(editor.project.countries)
        self.assertFalse(editor.project.ownership)
        self.assertEqual(self.view.selected_ids,{'fixture:1','fixture:2'})
        editor_state=self.window.editor
        self.window.undo_action.trigger()
        self.assertIn(self.country,editor_state.project.countries)
        self.assertEqual(len(editor_state.project.ownership),3)
        self.assertEqual(editor_state.project.current_country_id,self.country)
        self.window.redo_action.trigger()
        self.assertNotIn(self.country,editor_state.project.countries)

    def test_escape_cancels_unfinished_stroke_without_history(self):
        self.tool('brush')
        editor=self.window.editor
        editor.mark_saved()
        position=editor.history_position
        QTest.mousePress(self.view.viewport(),Qt.MouseButton.LeftButton,pos=self.point(1))
        QTest.mouseMove(self.view.viewport(),self.point(27),5)
        self.assertEqual(len(editor.project.ownership),3)
        QTest.keyClick(self.view,Qt.Key.Key_Escape)
        self.assertFalse(editor.stroke_active)
        self.assertFalse(editor.project.ownership)
        self.assertFalse(editor.dirty)
        self.assertFalse(self.view.selected_ids)
        QTest.mouseRelease(self.view.viewport(),Qt.MouseButton.LeftButton,pos=self.point(27))
        self.assertEqual(editor.history_position,position)

    def test_mode_switch_and_layer_hide_cancel_partial_stroke(self):
        for cancel in (lambda:self.tool('browse'),lambda:self.view.set_layer_visible('ADM1',False)):
            self.view.set_layer_visible('ADM1',True)
            self.tool('brush')
            position=self.window.editor.history_position
            QTest.mousePress(self.view.viewport(),Qt.MouseButton.LeftButton,pos=self.point(1))
            cancel()
            QTest.mouseRelease(self.view.viewport(),Qt.MouseButton.LeftButton,pos=self.point(27))
            self.assertFalse(self.window.editor.project.ownership)
            self.assertEqual(self.window.editor.history_position,position)

    def test_middle_and_space_pan_in_every_tool_do_not_edit(self):
        for tool in ('browse','brush','select','erase'):
            for use_space in (False,True):
                self.tool(tool)
                self.view.centerOn(14,-4)
                center=self.view.mapToScene(self.view.viewport().rect().center())
                position=self.window.editor.history_position
                start=self.view.viewport().rect().center()
                if use_space:
                    QTest.keyPress(self.view,Qt.Key.Key_Space)
                button=Qt.MouseButton.LeftButton if use_space else Qt.MouseButton.MiddleButton
                QTest.mousePress(self.view.viewport(),button,pos=start)
                QTest.mouseMove(self.view.viewport(),start+QPoint(60,30),5)
                QTest.mouseRelease(self.view.viewport(),button,pos=start+QPoint(60,30))
                if use_space:
                    QTest.keyRelease(self.view,Qt.Key.Key_Space)
                self.assertNotEqual(center,self.view.mapToScene(self.view.viewport().rect().center()),tool)
                self.assertFalse(self.window.editor.project.ownership)
                self.assertEqual(self.window.editor.history_position,position)

    def test_brush_without_current_country_never_edits(self):
        self.window.editor.set_current(None)
        self.window._refresh_editor_ui()
        self.tool('brush')
        self.stroke([(1,1),(27,1)])
        self.assertFalse(self.window.editor.project.ownership)
        self.assertFalse(self.window.editor.stroke_active)
        self.assertIn('选择国家',self.window.statusBar().currentMessage())


if __name__=='__main__':
    unittest.main()
