"""Native Windows Qt acceptance run. Input projects/images are read-only.

All editing uses in-memory copies; saves use an isolated TemporaryDirectory.
"""
import argparse
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from time import perf_counter

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--project', type=Path, required=True)
parser.add_argument('--reference-project', type=Path, required=True)
parser.add_argument('--reference-image', type=Path, required=True)
parser.add_argument('--output-dir', type=Path, required=True)
args = parser.parse_args()
os.environ['QT_QPA_PLATFORM'] = 'windows'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from worldforge.app import MainWindow
from worldforge.loader import GeoJSONSource, ADM1_PATH
from worldforge.project import Editor
from worldforge.storage import load_project

inputs = [args.project, args.reference_project, args.reference_image]
digests = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in inputs}
args.output_dir.mkdir(parents=True, exist_ok=False)
app = QApplication([])
window = MainWindow(GeoJSONSource(), GeoJSONSource(ADM1_PATH, 1))
window.smoke_test = True
window.resize(1900, 1000)
window.show()
started = perf_counter()
while not window._is_editor_ready() and perf_counter() - started < 90: app.processEvents()
assert window._is_editor_ready()
view = window.map_view
dataset, ids = window.editor.project.dataset, window.editor.feature_ids
project, _ = load_project(args.project, dataset, ids)
window._replace_editor(Editor(project, ids))
view.fitInView(QRectF(-10, -65, 50, 32), Qt.AspectRatioMode.KeepAspectRatio)
view.set_display_mode('political')
cid = next(iter(project.countries))
window.editor.project.current_country_id = cid
for index in range(24):
    point = QPointF(view.viewport().rect().center())
    event = QWheelEvent(point, point, QPoint(), QPoint(0, 120 if index % 2 == 0 else -120),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                        Qt.ScrollPhase.NoScrollPhase, False)
    app.sendEvent(view.viewport(), event)
    app.processEvents()
start = view.mapToScene(view.viewport().rect().center())
point = view.viewport().rect().center()
QTest.mousePress(view.viewport(), Qt.MouseButton.MiddleButton, pos=point)
QTest.mouseMove(view.viewport(), point + QPoint(40, 25), 30)
QTest.mouseRelease(view.viewport(), Qt.MouseButton.MiddleButton, pos=point + QPoint(40, 25))
assert view.mapToScene(view.viewport().rect().center()) != start
view.fitInView(QRectF(-10, -65, 50, 32), Qt.AspectRatioMode.KeepAspectRatio)
QTest.qWait(120)
assert any(item.isVisible() for item in view.political.label_items.values())
assert window.grab().save(str(args.output_dir / 'europe-political.png'))

features = view.layers['ADM1'].features
positions = []
for fid in sorted(features):
    if project.ownership.get(fid) == cid: continue
    land = view.political.engine.feature_geometry(fid)
    point = land.representative_point()
    pixel = view.mapFromScene(QPointF(point.x, -point.y))
    if view.viewport().rect().adjusted(10, 10, -10, -10).contains(pixel): positions.append(pixel)
    if len(positions) == 12: break
assert positions
window.country_panel.mode.setCurrentIndex(window.country_panel.mode.findData('brush'))
history = window.editor.history_position
QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=positions[0])
for position in positions[1:]: QTest.mouseMove(view.viewport(), position, 10)
QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=positions[-1])
assert window.editor.history_position == history + 1
window._apply_edit(window.editor.undo())
window._apply_edit(window.editor.redo())
window.country_panel.mode.setCurrentIndex(window.country_panel.mode.findData('browse'))
window._apply_edit(window.editor.assign_many(sorted(features)[:300], cid))
batch = dict(window.editor.project.ownership)
window._apply_edit(window.editor.undo())
window._apply_edit(window.editor.redo())
assert window.editor.project.ownership == batch

reference_project, _ = load_project(args.reference_project, dataset, ids)
layer = reference_project.reference_layers[0]
assert layer.image_sha256 == digests[str(args.reference_image)]
layer = replace(layer, image_path=str(args.reference_image.resolve()), name='历史参考图验收副本', opacity=.35)
window._apply_edit(window.editor.set_reference_layers((layer,)))
window.reference_list.setCurrentRow(0)
assert view.references.items[layer.layer_id].isVisible()
window.reference_move.setChecked(True)
original_adjustment = window.selected_reference().adjustment
QTest.keyClick(view.viewport(), Qt.Key.Key_Right)
assert window.selected_reference().adjustment != original_adjustment
window.reference_move.setChecked(False)
assert window.grab().save(str(args.output_dir / 'reference-overlay.png'))

with tempfile.TemporaryDirectory(prefix='worldforge-gui-qa-') as temporary:
    output = Path(temporary) / 'project.json'
    assert window.save_project(output)
    expected = window.editor.project
    assert window.open_project(output)
    assert window.editor.project.ownership == expected.ownership
    assert window.editor.project.reference_layers == expected.reference_layers
    window.map_view.export_png(Path(temporary) / 'map.png', 1200, 'viewport')
    window.activate_registered_dataset('histogis-1914-provinces')
    assert len(view.layers['ADM1'].features) == 14
    assert window.grab().save(str(args.output_dir / 'historical-prussia.png'))
    window.activate_geography('modern')
    assert len(view.layers['ADM1'].features) == 4596
    assert window.editor.project.ownership == expected.ownership
    assert view.references.items
    assert window.grab().save(str(args.output_dir / 'restored-modern.png'))
    # Release the temporary save path from the workspace before its directory exits.
    window.project_path = None
    window.geographies['modern'].path = None

for path in inputs: assert hashlib.sha256(path.read_bytes()).hexdigest() == digests[str(path)]
for workspace in window.geographies.values(): workspace.editor.mark_saved()
window.editor.mark_saved()
report = {'backend': 'Windows native Qt widgets with QTest input; no FPS claim',
          'wheel_events': 24, 'brush_atomic_undo': True, 'batch_features': 300,
          'reference_verified': True, 'temporary_save_roundtrip': True,
          'historical_features': 14, 'restored_features': 4596, 'inputs_unchanged': True}
(args.output_dir / 'result.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
print(json.dumps(report), flush=True)
window.close()
