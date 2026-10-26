"""Native Qt acceptance of the local raster extraction workflow.

Read-only inputs; creates a separate demo project/screenshots in a new directory.
"""
import argparse
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import sys
from time import perf_counter

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--project', type=Path, required=True)
parser.add_argument('--reference-project', type=Path, required=True)
parser.add_argument('--output-dir', type=Path, required=True)
parser.add_argument('--backend', choices=('windows', 'offscreen'), default='windows')
args = parser.parse_args()
os.environ['QT_QPA_PLATFORM'] = args.backend
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from worldforge.app import MainWindow
from worldforge.boundary_extraction import extract_boundary
from worldforge.extraction_ui import effective_coefficients
from worldforge.loader import ADM1_PATH, GeoJSONSource
from worldforge.project import Editor
from worldforge.reference_view import reference_transform
from worldforge.storage import load_project

args.output_dir.mkdir(parents=True, exist_ok=False)
app = QApplication([])
window = MainWindow(GeoJSONSource(), GeoJSONSource(ADM1_PATH, 1))
window.smoke_test = True
window.resize(1900, 1000)
window.show()
started = perf_counter()
while not window._is_editor_ready() and perf_counter() - started < 90: app.processEvents()
assert window._is_editor_ready()
source_hashes = {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
                 for path in (args.project, args.reference_project)}
project, _ = load_project(args.project, window.editor.project.dataset, window.editor.feature_ids)
reference_project, _ = load_project(args.reference_project, project.dataset, window.editor.feature_ids)
reference = reference_project.reference_layers[0]
source_hashes[reference.image_path] = hashlib.sha256(Path(reference.image_path).read_bytes()).hexdigest()
assert source_hashes[reference.image_path] == reference.image_sha256
reference = replace(reference, name='1914年用户参考图（来源及边界待核验）', opacity=.6, visible=True)
project.reference_layers = [reference]
window._replace_editor(Editor(project, window.editor.feature_ids))
window.reference_list.setCurrentRow(0)
modern_editor = window.editor
modern_ownership = dict(project.ownership)
view = window.map_view
view.fitInView(view.references.items[reference.layer_id].sceneBoundingRect().adjusted(-1, -1, 1, 1),
               Qt.AspectRatioMode.KeepAspectRatio)
dialog = window.open_extraction_dialog()
assert dialog
dialog.name.setText('东部绿色封闭区域（人工提取，待核验）')
dialog.radius.setValue(700)
dialog.closing.setValue(1)
dialog.holes.setValue(10000)
app.processEvents()
failed = []
for seed in ((800, 450), (1000, 520)):
    try:
        extract_boundary(dialog.rgb, [seed], dialog.coefficients, dialog.options())
    except ValueError as exc:
        failed.append({'seed': seed, 'reason': str(exc)})
point = reference_transform(reference).map(QPointF(1300, 230))
QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=view.mapFromScene(point))
assert dialog.candidate is not None, dialog.status.text()
candidate = dialog.candidate
assert modern_editor.project.ownership == modern_ownership
assert window.grab().save(str(args.output_dir / 'candidate-preview.png'))
assert dialog.grab().save(str(args.output_dir / 'parameters.png'))
dialog.commit()
assert window.extraction_dialog is None
fid = window.last_extracted_id
assert set(view.layers['ADM1'].features) == {fid}
QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton,
                 Qt.KeyboardModifier.ControlModifier, view.mapFromScene(point))
assert not view.selected_ids
QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton,
                 Qt.KeyboardModifier.ShiftModifier, view.mapFromScene(point))
assert view.selected_ids == {fid}
window._historical_pointer(point)
assert '已创建历史矢量' in window.historical_hover_info.text()
cid = next(iter(window.editor.project.countries)) if window.editor.project.countries else window.create_country('示例架空国家', '#567e9a')
window._apply_edit(window.editor.assign(fid, cid))
window._apply_edit(window.editor.undo())
assert fid not in window.editor.project.ownership
window._apply_edit(window.editor.redo())
window.rename_custom_feature(fid, '用户提取东部区域（待核验）')
window._apply_edit(window.editor.create_region('用户历史地区示例', [fid])[1])
view.set_display_mode('political')
assert any(i.isVisible() for i in [*view.context.items['modern'],*view.context.details['modern'].values()])
assert len(window.geographies['modern'].features) == 4596
assert view.references.items[reference.layer_id].isVisible()
assert view.references.items[reference.layer_id].zValue() < view.layers['ADM1'].items[fid][0].zValue()
for level in (0, 1, 2):
    window.lod_selector.setCurrentIndex(level+1)
    view.lod.scale_changed()
    view.lod.sync()
    assert all(i.isVisible() == (level == 2) and i.opacity() == 1 for i in view.context.items['modern'])
    assert view.feature_at(point).feature_id == fid
    app.processEvents()
    assert window.grab().save(str(args.output_dir / f'historical-lod-{level}.png'))
assert window.grab().save(str(args.output_dir / 'editable-feature.png'))
window.geography_dock.raise_()
app.processEvents()
assert window.grab().save(str(args.output_dir / 'layer-controls.png'))
window.country_panel.raise_()
saved = args.output_dir / 'extracted-demo-project.json'
assert window.save_project(saved)
modern_editor.mark_saved()  # Only an in-memory copy was edited; never save to source.
window.activate_geography('modern')
assert window.editor.project.ownership == modern_ownership
assert len(view.layers['ADM1'].features) == 4596
assert all(i.isVisible() for i in view.context.items['historical'])
app.processEvents()
assert window.grab().save(str(args.output_dir / 'modern-edit-historical-reference.png'))
assert window.open_project(saved)
assert window.editor.project.ownership[fid] == cid
assert len(view.layers['ADM1'].features) == 1
assert view.feature_at(point).feature_id == fid
view.export_png(args.output_dir / 'extracted-map.png', 1600, 'viewport')
assert window.grab().save(str(args.output_dir / 'reopened-project.png'))
for path, digest in source_hashes.items(): assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == digest
report = {'backend': args.backend, 'feature_id': fid, 'dataset_id': window.active_geography,
          'pixel_count': candidate.pixel_count, 'parts': candidate.components,
          'holes_filled': candidate.filled_holes, 'geographic_bounds': candidate.geography.bounds,
          'effective_transform': effective_coefficients(reference), 'failed_candidates': failed,
          'preview_confirm_assign_undo_redo_save_reopen': True, 'modern_ownership_unchanged': True,
          'source_files_unchanged': True, 'readonly_modern_adm1_count': 4596,
          'three_layers_and_lod_verified': True, 'modern_switch_preserves_historical_overlay': True, 'historical_accuracy': 'User map not authenticated; not an official 1914 GIS boundary'}
(args.output_dir / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(report, ensure_ascii=False), flush=True)
for workspace in window.geographies.values(): workspace.editor.mark_saved()
window.editor.mark_saved()
window.close()
