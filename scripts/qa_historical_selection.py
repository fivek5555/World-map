"""Native Qt QA of synthetic historical selection; writes only new output files."""
import argparse
import json
import os
from pathlib import Path
import sys
import unittest

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output-dir',type=Path,required=True)
parser.add_argument('--backend',choices=('windows','offscreen'),default='windows')
args = parser.parse_args()
args.output_dir.mkdir(parents=True,exist_ok=False)
os.environ['QT_QPA_PLATFORM'] = args.backend
root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root),str(root/'tests')]
from PySide6.QtCore import QPointF,Qt
from PySide6.QtTest import QTest
from test_historical_selection import HistoricalSelectionTests

HistoricalSelectionTests.setUpClass()
case = HistoricalSelectionTests()
case.setUp()
try:
    case.window.setWindowTitle('WorldForge v0.9.0 · 合成历史选择验收（非真实历史地图）')
    case.window.resize(1700,1000)
    case.app.processEvents()
    case.view.fitInView(case.view.references.items[case.reference.layer_id].sceneBoundingRect(),Qt.AspectRatioMode.KeepAspectRatio)
    case.click(2,2)
    case.click(6,2,Qt.KeyboardModifier.ControlModifier)
    case.click(15,1,Qt.KeyboardModifier.ShiftModifier)
    assert case.view.selected_ids == set(case.ids[:3])
    case.window._historical_pointer(QPointF(15,-1))
    case.app.processEvents()
    assert case.window.grab().save(str(args.output_dir/'three-selected.png'))
    case.window.country_panel.assign_button.click()
    expected = {fid:case.cid for fid in case.ids[:3]}
    assert case.window.editor.project.ownership == expected
    assert case.window.grab().save(str(args.output_dir/'batch-assigned.png'))
    case.window.undo_action.trigger()
    assert not case.window.editor.project.ownership
    case.window.redo_action.trigger()
    assert case.window.editor.project.ownership == expected
    case.click(3,9)
    assert not case.view.selected_ids
    case.click(12,9)
    assert not case.view.selected_ids
    case.window._historical_pointer(QPointF(12,-9))
    case.app.processEvents()
    assert case.window.grab().save(str(args.output_dir/'image-only-no-vector.png'))
    case.click(1,7)
    assert case.view.selected_ids == {case.ids[3]}
    assert case.window.grab().save(str(args.output_dir/'hole-region-selected.png'))
finally:
    case.tearDown()
with (args.output_dir/'native-tests.txt').open('w',encoding='utf-8') as log:
    result = unittest.TextTestRunner(stream=log,verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(HistoricalSelectionTests))
report = {'backend':args.backend,'synthetic_tests':result.testsRun,'success':result.wasSuccessful(),
          'native_mouse_ctrl_shift_batch_undo_redo':True,'image_only_and_hole_not_selected':True,
          'fixture_note':'Synthetic geography only; no personal projects or original maps modified'}
(args.output_dir/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(report,ensure_ascii=False),flush=True)
raise SystemExit(not result.wasSuccessful())
