"""Repeatable real-data Qt CPU benchmark; personal projects are never opened or saved."""
import argparse
import ctypes
import gc
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import statistics
import sys
import tempfile
from time import perf_counter

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--backend', choices=('offscreen', 'windows'), default='offscreen')
parser.add_argument('--events', type=int, default=8)
parser.add_argument('--stress-cycles', type=int, default=8)
parser.add_argument('--stress-only', action='store_true')
parser.add_argument('--implementation-root', type=Path, help='Optional isolated source checkout to measure')
parser.add_argument('--adm0-data', type=Path)
parser.add_argument('--adm1-data', type=Path)
parser.add_argument('--case', choices=tuple(f'{mode}:{unit}:{extent}'
                    for mode in ('administrative', 'political') for unit in ('fine', 'region')
                    for extent in ('world', 'europe', 'close')), help='Measure one isolated scene')
args = parser.parse_args()
if args.events < 2 or args.stress_cycles < 0:
    parser.error('events >= 2 and stress-cycles >= 0 required')
os.environ['QT_QPA_PLATFORM'] = args.backend
sys.path.insert(0, str((args.implementation_root or Path(__file__).resolve().parents[1]).resolve()))

from PySide6 import __version__ as qt_version
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QFont, QFontDatabase, QImage, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from worldforge.app import MainWindow
from worldforge.loader import ADM1_PATH, DATA_PATH, GeoJSONSource
from worldforge.project import Change, Editor


def memory():
    class Counters(ctypes.Structure):
        _fields_ = [('cb', ctypes.c_ulong), ('faults', ctypes.c_ulong)] + [
            (key, ctypes.c_size_t) for key in ('peak_ws', 'ws', 'peak_paged', 'paged',
            'peak_nonpaged', 'nonpaged', 'pagefile', 'peak_pagefile', 'private')]
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    fn = ctypes.windll.psapi.GetProcessMemoryInfo
    fn.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_ulong]
    if not fn(ctypes.c_void_p(-1), ctypes.byref(counters), counters.cb):
        raise ctypes.WinError()
    return {'working_set_mb': round(counters.ws / 1048576, 2),
            'private_mb': round(counters.private / 1048576, 2)}


def timed(call):
    start = perf_counter()
    result = call()
    return round((perf_counter() - start) * 1000, 3), result


def summary(values):
    ordered = sorted(values)
    return {'median_ms': round(statistics.median(values), 3),
            'p95_ms': round(ordered[math.ceil(len(ordered) * .95) - 1], 3)}


app = QApplication([])
adm0_path, adm1_path = args.adm0_data or DATA_PATH, args.adm1_data or ADM1_PATH
QFontDatabase.addApplicationFont('C:/Windows/Fonts/msyh.ttc')
app.setFont(QFont('Microsoft YaHei', 9))
result = {'method': 'Qt CPU dispatch, processEvents, viewport.render(QImage), PNG encode/write; not screen FPS',
          'backend': args.backend, 'python': platform.python_version(), 'pyside': qt_version,
          'events': args.events, 'case_filter': args.case, 'memory_before': memory(), 'cases': [],
          'adm1_sha256': hashlib.sha256(adm1_path.read_bytes()).hexdigest()}
start = perf_counter()
window = MainWindow(GeoJSONSource(adm0_path), GeoJSONSource(adm1_path, 1))
window.smoke_test = True
window.resize(1500, 920)
window.show()
while not window._is_editor_ready() and perf_counter() - start < 90:
    app.processEvents()
assert window._is_editor_ready()
view = window.map_view
for _ in range(5):
    app.processEvents()
    dx, dy = 800 - view.viewport().width(), 800 - view.viewport().height()
    if not (dx or dy): break
    window.resize(window.width() + dx, window.height() + dy)
assert view.viewport().size().width() == view.viewport().size().height() == 800
result.update(cold_load_ms=round((perf_counter() - start) * 1000, 3),
              feature_count=len(view.layers['ADM1'].features),
              source_items=sum(len(items) for layer in view.layers.values() for items in layer.items.values()),
              viewport=[800, 800], memory_loaded=memory())
features = view.layers['ADM1'].features
countries = []
for code, name in [('DEU', '大德意志帝国'), ('FRA', 'France'), ('POL', 'Poland'),
                   ('USA', 'United States'), ('CHN', '中国'), ('JPN', '日本')]:
    cid, _ = window.editor.create_country(name, '#638cad')
    members = sorted(fid for fid, feature in features.items() if feature.country_code == code)
    window.editor.assign_many(members, cid)
    countries.append(cid)
    for offset in range(0, len(members), 10):
        window.editor.create_region('Benchmark Region', members[offset:offset + 10])
window._apply_edit(Change(frozenset(features), True))
viewports = [('world', None), ('europe', QRectF(-10, -65, 50, 32)),
             ('close', QRectF(8, -53, 5, 5))]
with tempfile.TemporaryDirectory(prefix='worldforge-benchmark-') as temporary:
    for display in (() if args.stress_only else ('administrative', 'political')):
        for region in (False, True):
            unit = 'region' if region else 'fine'
            if args.case and not args.case.startswith(f'{display}:{unit}:'): continue
            view.set_display_mode(display)
            view.set_region_mode(region)
            for extent, rect in viewports:
                if args.case and args.case != f'{display}:{unit}:{extent}': continue
                if rect is None: view.fit_world()
                else: view.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
                app.processEvents()
                QTest.qWait(100)
                image = QImage(view.viewport().size(), QImage.Format.Format_ARGB32)
                cold_render, _ = timed(lambda: view.viewport().render(image))
                source = view.mapToScene(view.viewport().rect()).boundingRect()
                overlay = view.political
                overlay.layout_cache.clear()
                overlay.territory_routes.clear()
                overlay.text_paths.clear()
                overlay.glyph_paths.clear()
                overlay.word_paths.clear()
                band = overlay.label_policy.visible_band()
                layout = lambda: overlay.layout_labels(source, view.transform().m11(), 800, 800, band=band or 'close')
                cold_label, placements = timed(layout)
                warm_labels = [timed(layout)[0] for _ in range(5)]
                handlers, refreshes, paints, pans = [], [], [], []
                for index in range(args.events):
                    point = QPointF(view.viewport().rect().center())
                    event = QWheelEvent(point, point, QPoint(), QPoint(0, 120 if index % 2 == 0 else -120),
                                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                        Qt.ScrollPhase.NoScrollPhase, False)
                    handlers.append(timed(lambda: app.sendEvent(view.viewport(), event))[0])
                    refreshes.append(timed(app.processEvents)[0])
                    paints.append(timed(lambda: view.viewport().render(image))[0])
                    bar = view.horizontalScrollBar()
                    def pan():
                        bar.setValue(bar.value() + (10 if index % 2 == 0 else -10))
                        app.processEvents()
                    pans.append(timed(pan)[0])
                QTest.qWait(120)
                output = Path(temporary) / 'map.png'
                png_cold, _ = timed(lambda: view.export_png(output, 1200, 'viewport', overwrite=True))
                png_warm = [timed(lambda: view.export_png(output, 1200, 'viewport', overwrite=True))[0] for _ in range(2)]
                case = {'display': display, 'region': region, 'extent': extent,
                        'scale': round(view.transform().m11(), 6), 'lod': view.lod.level,
                        'wheel': summary(handlers), 'event_refresh': summary(refreshes),
                        'draw': summary(paints), 'pan_refresh': summary(pans),
                        'cold_draw_ms': cold_render, 'cold_label_ms': cold_label,
                        'warm_label': summary(warm_labels), 'labels': len(placements),
                        'png_cold_ms': png_cold, 'png_warm': summary(png_warm), 'memory': memory()}
                result['cases'].append(case)
                print(json.dumps(case), flush=True)
    snapshots = []
    view.fitInView(QRectF(-10, -65, 50, 32), Qt.AspectRatioMode.KeepAspectRatio)
    for cycle in range(args.stress_cycles + 1):
        snapshots.append({'cycle': cycle, 'memory': memory(),
                          'scene_items': len(view.scene().items()),
                          'text_paths': len(view.political.text_paths),
                          'glyph_paths': len(view.political.glyph_paths),
                          'word_paths': len(view.political.word_paths),
                          'layouts': len(view.political.layout_cache),
                          'region_cache': len(view.region_overlay.cache)})
        print(json.dumps({'stress': snapshots[-1]}), flush=True)
        if cycle == args.stress_cycles: break
        for index in range(12):
            window._apply_edit(window.editor.update_country(countries[0], name=f'帝国 {cycle}-{index}'))
            view.scale(1.02, 1.02)
            view.scale(1 / 1.02, 1 / 1.02)
            app.processEvents()
        fid = next(iter(features))
        window._apply_edit(window.editor.assign(fid, countries[0]))
        window._apply_edit(window.editor.undo())
        project = window.editor.project
        window._replace_editor(Editor(project, window.editor.feature_ids))
        gc.collect()
    result['stress'] = snapshots
result['memory_final'] = memory()
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
window.editor.mark_saved()
window.close()
app.processEvents()
print('BENCHMARK COMPLETE', flush=True)
