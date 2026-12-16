"""Visible Windows viewport benchmark; never writes the source project.

Paint durations are CPU wall times, not compositor/presentation FPS. Run before
and after with the same --project and --rounds. WORLDFORGE_CODE_ROOT can select a
frozen code snapshot without changing Git or the user's data.
"""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.environ.get('WORLDFORGE_CODE_ROOT', str(ROOT)))
os.environ['QT_QPA_PLATFORM'] = 'windows'
from PySide6.QtCore import Qt, QRectF, QPoint, QPointF, QEventLoop
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from worldforge.app import MainWindow
from worldforge.loader import GeoJSONSource
from worldforge.historical_registry import HistoricalRegistry
from worldforge.map_view import MapView
from worldforge import land_cache


def distribution(values):
    values = np.array(values, dtype=float) * 1000
    return {'n': len(values), 'median_ms': float(np.median(values)),
            'p95_ms': float(np.percentile(values, 95)), 'max_ms': float(max(values)),
            'over_50ms': int(sum(values > 50)), 'over_100ms': int(sum(values > 100))} if len(values) else {}


def memory():
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('faults', wintypes.DWORD)] + [
            (n, ctypes.c_size_t) for n in ('peak_working', 'working', 'peak_paged',
            'paged', 'peak_nonpaged', 'nonpaged', 'pagefile', 'peak_pagefile', 'private')]
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    psapi = ctypes.windll.psapi
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    c = Counters(); c.cb = ctypes.sizeof(c)
    psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(c), c.cb)
    return {'private_mib': c.private / 1048576, 'working_mib': c.working / 1048576}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--rounds', type=int, default=3)
    parser.add_argument('--steps', type=int, default=32)
    parser.add_argument('--views', default='world,europe,austria,balkans')
    parser.add_argument('--mode', default='administrative,political')
    parser.add_argument('--no-zoom', action='store_true')
    parser.add_argument('--profile-items', action='store_true')
    parser.add_argument('--pixel-tiles', action='store_true')
    parser.add_argument('--trace-zoom', action='store_true')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    raw = args.project.read_bytes()
    copy = args.output / 'project-copy.json'; copy.write_bytes(raw)
    app = QApplication([]); app.setQuitOnLastWindowClosed(False)
    paints = []; trace = []
    original = MapView.paintEvent
    def paint(view, event):
        fast = getattr(view, '_render_interacting', False)
        start = time.perf_counter(); original(view, event)
        paints.append(time.perf_counter() - start)
        if args.trace_zoom: trace.append({'event':'paint','fast':fast,'ms':paints[-1]*1000,'time':start})
    MapView.paintEvent = paint
    stages = {}
    if args.profile_items:
        from PySide6.QtWidgets import QGraphicsPathItem
        from worldforge import lod, context_layers
        class TimedItem(QGraphicsPathItem):
            def paint(self, painter, option, widget=None):
                key = self.data(8) or self.data(1) or 'other-path'
                start = time.perf_counter(); super().paint(painter, option, widget)
                entry = stages.setdefault(str(key), [0, 0.0]); entry[0] += 1; entry[1] += time.perf_counter()-start
        lod.QGraphicsPathItem = TimedItem
        context_layers.QGraphicsPathItem = TimedItem
        old_item = lod.DetailController.item
        def tagged_item(controller, key, z):
            item = old_item(controller, key, z); item.setData(8, key.split(':')[0]); return item
        lod.DetailController.item = tagged_item
    land_cache.ROOT = ROOT / 'work/cache/exact-land-v1'
    w = MainWindow(GeoJSONSource(ROOT/'data/ne_110m_admin_0_countries.geojson'),
                   GeoJSONSource(ROOT/'data/ne_10m_admin_1_states_provinces.geojson', 1),
                   historical_registry=HistoricalRegistry.load(ROOT/'data/historical/registry.json'))
    w.smoke_test = True; w.resize(1600, 900); w.show(); w.raise_(); w.activateWindow()
    while not w._is_editor_ready(): app.processEvents(); QTest.qWait(5)
    start = time.perf_counter(); assert w.open_project(copy)
    opening = time.perf_counter() - start
    v = w.map_view
    if args.trace_zoom:
        v._render_timer.timeout.connect(lambda: trace.append({'event':'idle-restore','time':time.perf_counter()}))
    def settle():
        app.processEvents()
        for overlay in (v.lod.aggregation, getattr(v.lod, 'coast_render', None)):
            while overlay is not None and overlay.worker is not None:
                worker = overlay.worker; loop = QEventLoop()
                worker.finished.connect(loop.quit)
                if worker.isRunning(): loop.exec()
                app.processEvents()
        QTest.qWait(160)
    def screen():
        origin = v.viewport().mapTo(w, QPoint())
        return w.screen().grabWindow(w.winId(), origin.x(), origin.y(),
                v.viewport().width(), v.viewport().height()).toImage()
    def pixels(image):
        image = image.convertToFormat(image.Format.Format_RGBA8888)
        return np.frombuffer(image.bits(), np.uint8).reshape(image.height(), image.bytesPerLine())[:, :image.width()*4].reshape(image.height(), image.width(), 4).copy()
    results = []
    for round_index in range(args.rounds):
        for mode in args.mode.split(','):
            w.display_selector.setCurrentIndex(w.display_selector.findData(mode))
            for name, rect in [('world', v.sceneRect()), ('europe', QRectF(-20, -72, 65, 65)),
                               ('austria', QRectF(9, -51, 10, 10)), ('balkans', QRectF(13, -49, 18, 18))]:
                if name not in args.views.split(','): continue
                v.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio); settle()
                if name == 'world':
                    v.scale(1.5, 1.5); settle()  # fit-world cannot actually scroll
                center = v.viewport().rect().center(); paints.clear(); times = []
                if args.pixel_tiles:
                    images = []
                    for enabled in (False, True):
                        v._render_interacting = enabled
                        v.viewport().repaint(); app.processEvents(); QTest.qWait(50)
                        images.append(pixels(screen()))
                    difference = np.abs(images[0][2:-2,2:-2].astype('int16')-images[1][2:-2,2:-2].astype('int16'))
                    print('static-tiles',name,'pixels',int(np.any(difference,axis=2).sum()),'max',int(difference.max()),flush=True)
                    results.append({'view':name,'tile_pixels_different':int(np.any(difference,axis=2).sum()),'max_difference':int(difference.max())})
                    (args.output/'tile-pixels.json').write_text(json.dumps(results,indent=2))
                    v._render_interacting = False
                    continue
                baseline = memory(); label_count = v.political.layout_computations
                cpu = time.process_time(); start = time.perf_counter()
                QTest.mousePress(v.viewport(), Qt.MouseButton.MiddleButton, pos=center)
                begin = time.perf_counter() - start
                for i in range(args.steps):
                    # Continually expose strips on both axes, not a frozen image.
                    position = center + QPoint((i+1)*4, (i+1)*2)
                    start = time.perf_counter()
                    QTest.mouseMove(v.viewport(), position, delay=0)
                    app.processEvents(); QTest.qWait(1)
                    times.append(time.perf_counter() - start)
                drag_paints = list(paints); paints.clear()
                start = time.perf_counter()
                QTest.mouseRelease(v.viewport(), Qt.MouseButton.MiddleButton, pos=position)
                app.processEvents(); QTest.qWait(1)
                end = time.perf_counter() - start
                cpu = time.process_time() - cpu
                settle()
                restored = screen(); exact_before = pixels(restored)
                v.viewport().repaint(); app.processEvents(); QTest.qWait(50)
                exact_after = pixels(screen())
                # Ignore native one-pixel widget frame; compare the map interior.
                diff = np.any(exact_before[2:-2, 2:-2] != exact_after[2:-2, 2:-2], axis=2)
                pixel_diff = int(diff.sum())
                if round_index == 0:
                    restored.save(str(args.output/f'{mode}-{name}.png'))
                paints.clear(); trace.clear(); zoom_times = []; events = []
                for i in range(0 if args.no_zoom else 8):
                    pos = QPointF(center)
                    event = QWheelEvent(pos, QPointF(v.viewport().mapToGlobal(center)), QPoint(),
                        QPoint(0, 120 if i < 4 else -120), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
                    start = time.perf_counter(); app.sendEvent(v.viewport(), event)
                    events.append(time.perf_counter()-start)
                    app.processEvents(); QTest.qWait(1)
                    zoom_times.append(time.perf_counter()-start)
                settle()
                cache = getattr(v, 'pan_cache', None)
                results.append({'round': round_index+1, 'mode': mode, 'view': name,
                    'viewport': [v.viewport().width(), v.viewport().height()], 'lod': v.lod.level,
                    'effective_features': len(v.layers['ADM1'].features),
                    'scale': v.transform().m11(), 'drag_start_ms': begin*1000,
                    'drag_event_to_refresh': distribution(times), 'drag_paint': distribution(drag_paints),
                    'drag_end_ms': end*1000, 'drag_cpu_s': cpu,
                    'zoom_event': distribution(events), 'zoom_event_to_refresh': distribution(zoom_times),
                    'zoom_paint': distribution(paints), 'restored_pixel_diff': pixel_diff,
                    'label_layouts': v.political.layout_computations-label_count,
                    'memory_before': baseline, 'memory_after': memory(),
                    'pan_cache': dict(cache.stats) if cache else None})
                coast = getattr(v.lod, 'coast_render', None)
                results[-1]['coast_cache'] = dict(coast.metrics) if coast else None
                if args.trace_zoom: results[-1]['zoom_trace'] = list(trace)
                results[-1]['drag_samples_s'] = list(times)
                results[-1]['zoom_samples_s'] = list(zoom_times)
                results[-1]['first_move_ms'] = times[0]*1000
                (args.output/'results.json').write_text(json.dumps({'opening_s': opening,
                    'source_sha256': hashlib.sha256(raw).hexdigest(), 'item_stages': stages,
                    'cases': results}, indent=2))
                print(f'{round_index+1} {mode} {name}: {distribution(times)} end={end*1000:.1f}ms pixels={pixel_diff}', flush=True)
    assert args.project.read_bytes() == raw
    for ws in w.geographies.values(): ws.editor.mark_saved()
    w.close(); app.processEvents()


if __name__ == '__main__': main()
