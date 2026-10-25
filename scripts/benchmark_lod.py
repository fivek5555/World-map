"""Measurement only; no product files or personal projects are written."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import sys, json, math, ctypes, statistics, argparse
from pathlib import Path
from time import perf_counter
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QFontDatabase, QFont, QImage, QWheelEvent
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from worldforge.app import MainWindow
from worldforge.loader import GeoJSONSource, ADM1_PATH
from worldforge.project import Change


def memory():
    class Counters(ctypes.Structure):
        _fields_ = [('cb', ctypes.c_ulong), ('faults', ctypes.c_ulong)] + [(k, ctypes.c_size_t) for k in
            ('peak_ws','ws','peak_paged','paged','peak_nonpaged','nonpaged','pagefile','peak_pagefile','private')]
    value = Counters()
    value.cb = ctypes.sizeof(value)
    fn = ctypes.windll.psapi.GetProcessMemoryInfo
    fn.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_ulong]
    if not fn(ctypes.c_void_p(-1), ctypes.byref(value), value.cb): raise ctypes.WinError()
    return {'working_set_mb':round(value.ws/1048576,2), 'private_mb':round(value.private/1048576,2)}


def summary(values):
    ordered = sorted(values)
    return {'median_ms':round(statistics.median(values),3),
            'p95_ms':round(ordered[math.ceil(.95*len(ordered))-1],3), 'max_ms':round(max(values),3)}


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--include-automatic', action='store_true')
parser.add_argument('--output', default='outputs/v082-performance-baseline.json')
args = parser.parse_args()
app = QApplication([])
QFontDatabase.addApplicationFont('C:/Windows/Fonts/msyh.ttc')
app.setFont(QFont('Microsoft YaHei',9))
result = {'method':'Windows Qt offscreen, synchronous wheel dispatch + processEvents, explicit viewport.render to QImage; CPU timing, not monitor/GPU FPS',
          'events_per_case':24, 'memory_before_map':memory(), 'cases':[]}
started = perf_counter()
window = MainWindow(GeoJSONSource(), GeoJSONSource(ADM1_PATH,1))
window.smoke_test = True
window.resize(1440,900)
window.show()
while not window._is_editor_ready() and perf_counter()-started < 90:
    app.processEvents()
assert window._is_editor_ready()
view = window.map_view
target = (599,809)
for _ in range(4):
    app.processEvents()
    dx,dy=target[0]-view.viewport().width(),target[1]-view.viewport().height()
    if not (dx or dy): break
    window.resize(window.width()+dx,window.height()+dy)
assert (view.viewport().width(),view.viewport().height()) == target
result['map_ready_seconds'] = round(perf_counter()-started,3)
result['memory_after_map'] = memory()
view = window.map_view
result['feature_count'] = len(view.layers['ADM1'].features)
result['source_items'] = sum(len(v) for layer in view.layers.values() for v in layer.items.values())
result['viewport_px'] = [view.viewport().width(),view.viewport().height()]
result['scene_index'] = str(view.scene().itemIndexMethod())
result['viewport_update_mode'] = str(view.viewportUpdateMode())
features = view.layers['ADM1'].features
for code in ('CHN','USA','JPN'):
    cid, _ = window.editor.create_country('Benchmark '+code, '#638cad')
    ids = sorted(fid for fid,f in features.items() if f.country_code == code)
    window.editor.assign_many(ids,cid)
    for start in range(0,len(ids),10):
        window.editor.create_region('Benchmark logical group', ids[start:start+10])
window._apply_edit(Change(frozenset(features),True))
result['benchmark_countries'] = 3
result['benchmark_regions'] = len(window.editor.project.regions)
cases = [('administrative',False),('administrative',True),('political',False),('political',True)]
if args.include_automatic: cases.append(('automatic',False))
for display,region in cases:
    view.set_display_mode(display)
    view.set_region_mode(region)
    for extent in ('world','east_asia'):
        view.fit_world()
        if extent == 'east_asia':
            view.scale(8,8)
            view._zoom = 8
            view.centerOn(125,-38)
        app.processEvents()
        image = QImage(view.viewport().size(),QImage.Format.Format_ARGB32)
        view.viewport().render(image)
        handler,frame,paint,labels = [],[],[],[]
        original = view.political.update_labels
        def measured_labels(*args, **kwargs):
            begin=perf_counter()
            try: return original(*args, **kwargs)
            finally: labels.append((perf_counter()-begin)*1000)
        view.political.update_labels = measured_labels
        computed_before = view.political.layout_computations
        layout_calls = [0]
        layout_times = []
        original_layout = view.political.layout_labels
        def measured_layout(*args, **kwargs):
            layout_calls[0] += 1
            begin = perf_counter()
            try: return original_layout(*args, **kwargs)
            finally: layout_times.append((perf_counter()-begin)*1000)
        view.political.layout_labels = measured_layout
        for index in range(24):
            delta = 120 if index%12 < 6 else -120
            pos = QPointF(view.viewport().rect().center())
            event = QWheelEvent(pos,QPointF(view.viewport().mapToGlobal(pos.toPoint())),QPoint(),QPoint(0,delta),
                                Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.NoScrollPhase,False)
            begin=perf_counter()
            app.sendEvent(view.viewport(),event)
            handler.append((perf_counter()-begin)*1000)
            app.processEvents()
            frame.append((perf_counter()-begin)*1000)
            begin=perf_counter()
            view.viewport().render(image)
            paint.append((perf_counter()-begin)*1000)
        # Observe the idle layout after the continuous wheel burst separately.
        QTest.qWait(120)
        view.political.update_labels = original
        view.political.layout_labels = original_layout
        case={'label_layout_cpu':summary(layout_times) if layout_times else None, 'visible_country_labels':sum(item.isVisible() for item in view.political.label_items.values()), 'label_cache_misses':view.political.layout_computations-computed_before, 'display':display,'region_editing':region,'extent':extent,'wheel_handler':summary(handler),
              'wheel_and_event_flush':summary(frame),'explicit_viewport_render':summary(paint),
              'actual_layouts_per_wheel':round(layout_calls[0]/24,2),'lod_level_end':view.lod.level,'label_calls_per_wheel':round(len(labels)/24,2),'label_total_ms':round(sum(labels),3), 'memory':memory()}
        result['cases'].append(case)
        print(json.dumps(case),flush=True)
result['memory_final'] = memory()
Path(args.output).write_text(json.dumps(result,indent=2),encoding='utf8')
window.editor.mark_saved()
window.close()
app.processEvents()
print('BASELINE COMPLETE',flush=True)
