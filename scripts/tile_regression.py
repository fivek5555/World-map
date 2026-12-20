"""Windows native regression. Each invocation writes only to a new output folder."""
import argparse
import ctypes
import json
import math
import shutil
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from time import perf_counter as clock

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, QEventLoop
from PySide6.QtGui import QWheelEvent, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from worldforge import land_cache
from worldforge.app import MainWindow
from worldforge.custom_geography import geometry
from worldforge.loader import GeoJSONSource, ADM1_PATH, DATA_PATH, ADM1_SHA256


def rss():
    fields = (ctypes.c_size_t * 10)()
    fields[0] = ctypes.sizeof(fields)
    assert ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(fields), fields[0])
    return round(fields[2] / 1048576, 1)


def fail(*args):
    raise RuntimeError(str(args[1:]))


def summary(values):
    return dict(n=len(values), mean=statistics.mean(values), median=statistics.median(values),
                p95=sorted(values)[math.ceil(.95 * len(values))-1], maximum=max(values))


def run():
    if not __debug__:
        raise SystemExit('Run without -O: regression checks require assertions')
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    parser.add_argument('projects', type=Path, nargs='+', help='First input must be KR schema 7')
    parser.add_argument('--prepare-only', action='store_true', help='Time initial aggregation and event-loop gaps')
    parser.add_argument('--reopen-only',action='store_true',help='Verify previously edited copies in a fresh window')
    parser.add_argument('--with-reference',type=Path,help='Add a passive test image in memory before workflow')
    parser.add_argument('--ordinary',action='store_true',help='Exercise first cut on a new modern map')
    parser.add_argument('--warm',action='store_true',help='Copy validated land cache candidates from local workspace')
    parser.add_argument('--only-workflow',action='store_true')
    parser.add_argument('--rounds', type=int, default=3)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True)
    land_cache.ROOT = out / 'cache'
    if args.warm:
        shutil.copytree(ROOT/'work/cache/exact-land-v1',land_cache.ROOT)
    app = QApplication([])
    assert app.platformName() == 'windows'
    app.setQuitOnLastWindowClosed(False)
    QMessageBox.critical = QMessageBox.warning = fail
    data = defaultdict(list)
    rows = []
    paints = []
    gaps = []
    last = clock()

    def pulse():
        nonlocal last
        gaps.append((clock()-last)*1000)
        last = clock()

    timer = QTimer()
    timer.timeout.connect(pulse)
    timer.start(10)

    def timed(key, fn, *params):
        start = clock()
        result = fn(*params)
        app.processEvents()
        data[key].append((clock()-start)*1000)
        return result

    def wait(predicate):
        start = clock()
        while not predicate():
            # Let Qt run the native event loop and release the GIL to Python workers.
            loop = QEventLoop()
            QTimer.singleShot(10,loop.quit)
            loop.exec()
            if clock()-start > 180:
                raise TimeoutError((v._render_interacting,len(te._pending_keys),v.lod.aggregation.worker,v.lod.coast_render.worker,v.political.label_timer.isActive()))
        app.processEvents()

    start = clock()
    w = MainWindow(GeoJSONSource(DATA_PATH), GeoJSONSource(ADM1_PATH, 1, ADM1_SHA256))
    w.smoke_test = True
    w.resize(1400, 820)
    if not args.only_workflow:
        w.map_view.setFixedSize(920, 680)
    w.show()
    v = w.map_view
    te = v.tile_engine
    original = v.paintEvent

    def paint(event):
        t = clock()
        original(event)
        paints.append((clock()-t)*1000)

    def ready():
        return not (v.lod.aggregation.worker or v.lod.coast_render.worker or
                    v._render_interacting or te._pending_keys or v.political.label_timer.isActive())

    def settle():
        app.processEvents()
        wait(ready)
        v.viewport().repaint()
        wait(ready)

    def record():
        (out/'report.json').write_text(json.dumps(dict(samples=data, stats={k:summary(x) for k,x in data.items() if x},
            rows=rows, timer_ms=summary(gaps) if gaps else {}, tiles=te.stats, cache=land_cache.STATS), indent=2))

    try:
        wait(w._is_editor_ready)
        data['startup'].append(1000*(clock()-start))
        v.paintEvent = paint
        if args.ordinary:
            # A new ordinary map has no COW base or precomputed cut index.
            ed = w.editor
            layer = v.layers['ADM1']
            f = next(x for x in layer.features.values() if x.country_name=='Germany' and x.name=='萨克森')
            x0,y0,x1,y1 = geometry(f).bounds
            y = (y0+y1)/2
            v.fitInView(QRectF(x0-.3,-y1-.3,x1-x0+.6,y1-y0+.6),Qt.AspectRatioMode.KeepAspectRatio)
            cid = w.create_country('普通地图测试','#8847a6')
            ed.set_current(cid)
            v.set_selection({f.feature_id})
            assert w.assign_selected()
            settle()
            start = clock()
            timed('requestCut',w.open_freehand)
            wait(lambda:w.workspace_worker is None)
            dlg = w.freehand_dialog
            assert dlg and ed.project.cow is None
            data['firstReady'].append(1000*(clock()-start))
            dlg.points = [(x0-.1,y),(x1+.1,y)]
            timed('preview',dlg.preview)
            children = dlg.plan.children[f.feature_id]
            timed('confirm',dlg.confirm.click)
            timed('refresh',settle)
            assert w.editor is ed and set(w.geographies)=={'modern'} and te.active()
            assert all(ed.project.ownership[i]==cid for i in children)
            point = geometry(layer.features[children[0]]).representative_point()
            hit = v.feature_at(QPointF(point.x,-point.y))
            assert hit.feature_id == children[0]
            v.select_feature(hit.feature_id)
            timed('clearChild',w.clear_selected)
            assert hit.feature_id not in ed.project.ownership
            for _ in range(3):
                w.undo_action.trigger()
            assert f.feature_id in ed.feature_ids and f.feature_id not in ed.project.ownership
            for _ in range(3):
                w.redo_action.trigger()
            assert set(children)<=ed.feature_ids and hit.feature_id not in ed.project.ownership
            assert w.save_project(out/'ordinary-cut.json',save_as=True)
            return
        if args.prepare_only:
            v.fit_world()
            settle()
            gaps.clear()
            pulse()
            gaps.clear()
            start = clock()
            v.fitInView(QRectF(-10,-60,45,25),Qt.AspectRatioMode.KeepAspectRatio)
            settle()
            assert te.active() and v.lod.aggregation.applied
            data['prepare'].append((clock()-start)*1000)
            data['aggregateWorker'].append(v.lod.aggregation.metrics['seconds']*1000)
            print('prepare',data['prepare'],data['aggregateWorker'],summary(gaps),flush=True)
            return
        if args.reopen_only:
            for index, source in enumerate(args.projects):
                path = out / f'check{index}.json'
                shutil.copyfile(source,path)
                assert timed('reopenFresh', w.open_project, path)
                settle()
                assert te.active()
                p = w.editor.project
                # Compare to the saved business payload; the number of child
                # features can change with the selected route and source map.
                raw = json.loads(path.read_bytes())['payload']
                from worldforge.cow import encode
                restored = json.loads(json.dumps(encode(p)['payload']))
                for field in ('features','replacements','base'):
                    assert restored[field] == raw[field], field
                for ref in raw['business']['reference_layers']:
                    ref['image_path']=str((path.parent/ref['image_path']).resolve())
                for field in ('regions','reference_layers','context_visibility','countries'):
                    assert restored['business'][field] == raw['business'][field], field
                assert p.ownership == raw['business']['ownership']
                assert set(p.countries) == {c['country_id'] for c in raw['business']['countries']}
                assert set(p.regions) == {r['region_id'] for r in raw['business']['regions']}
                assert len(p.custom_features) == len(p.cow.by_id) - len(raw['replacements']) + len(raw['features'])
                v.fit_world()
                settle()
                timed('pngFresh',v.export_png,out/f'fresh{index}.png',3840,'world')
                print('fresh',index,len(p.custom_features),flush=True)
            return
        views = dict(world=None, eurasia=(-15,-75,165,65), europe=(-10,-60,45,25),
                     germany=(5,-55,11,8), balkans=(14,-48,16,10), asia=(99,-52,46,32))
        for index, source in enumerate([None]+args.projects):
            if args.only_workflow and index != 1:
                continue
            if source:
                path = out / f'input{index}.json'
                shutil.copyfile(source, path)
                assert timed(f'{index}/open', w.open_project, path)
            timed(f'{index}/background', settle)
            if args.only_workflow:
                v.fitInView(QRectF(-10,-60,45,25),Qt.AspectRatioMode.KeepAspectRatio)
                settle()
                assert w.grab().save(str(out/'interface.png'))
            record()
            assert te.active()
            model = w.editor.project
            print(index, len(model.countries), len(model.ownership), len(model.regions), len(v.layers['ADM1'].features), flush=True)
            if index == 1:
                assert (len(model.countries),len(model.ownership),len(model.regions)) == (25,1187,41)
            for rep in range(0 if args.only_workflow else args.rounds):
                for name, coords in views.items():
                    key = f'{index}/{name}/'
                    print(key,rep,flush=True)
                    v.fit_world()
                    if coords:
                        v.fitInView(QRectF(*coords),Qt.AspectRatioMode.KeepAspectRatio)
                    else:
                        v.scale(1.5,1.5)
                    timed(key+'prepare',settle)
                    vp = v.viewport()
                    if index==1 and rep==0 and name in ('world','europe'):
                        assert vp.grab().save(str(out/(name+'.png')))
                    if index == 1 and rep == 0 and name == 'europe':
                        assert w.grab().save(str(out/'window.png'))
                    old = te.stats.copy()
                    gaps.clear()
                    paints.clear()
                    for _ in range(5):
                        vp.repaint()
                    assert paints and te.active(), key
                    data[key+'paint'].extend(paints)
                    before = v.viewportTransform()
                    pt = vp.rect().center()
                    button = Qt.MouseButton.MiddleButton
                    QTest.mousePress(vp, button, pos=pt)
                    paints.clear()
                    for step in range(1,11):
                        pos = pt + QPoint(-14*step,-9*step)
                        timed(key+('first' if step==1 else 'drag'), QTest.mouseMove, vp, pos, 0)
                    assert v.viewportTransform()!=before, key
                    data[key+'dragPaint'].extend(paints)
                    timed(key+'release', lambda: QTest.mouseRelease(vp,button,pos=pos))
                    timed(key+'releaseRestore',settle)
                    def wheel(delta):
                        v.wheelEvent(QWheelEvent(QPointF(pt), QPointF(vp.mapToGlobal(pt)), QPoint(), QPoint(0,delta),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase,False))
                    for angle in (120,-120)*3:
                        timed(key+'wheel',wheel,angle)
                    timed(key+'restore',settle)
                    if index and name in ('europe','world'):
                        v.political.layout_cache.clear()
                        v.political.territory_routes.clear()
                        timed(key+'labels',lambda:v.political.layout_labels(v.mapToScene(vp.rect()).boundingRect(),
                            v.transform().m11(),vp.width(),vp.height(),band='world' if name=='world' else 'strategy'))
                    assert te.bytes_used<=te.max_bytes
                    assert all(k in te.cache for k,_ in te._coord_fallback.values())
                    wait(ready)
                    rows.append(dict(clusterSeconds=v.lod.aggregation.metrics.get('seconds'),view=key,rep=rep,dpr=vp.devicePixelRatioF(),size=vp.size().toTuple(),
                        scale=before.m11(),lod=v.lod.level,rss=rss(),tileMiB=te.bytes_used/1048576,
                        gap=max(gaps,default=0),delta={k:x-old[k] for k,x in te.stats.items()}))
                v.fit_world()
                levels=set()
                paints.clear()
                for _ in range(19):
                    timed(f'{index}/cross',wheel,120)
                    levels.add(v.lod.level)
                data[f'{index}/crossPaint'].extend(paints)
                settle()
                assert levels == {0,1,2}, levels
                print(rep,levels,rss(),flush=True)
                record()
            if source:
                for _ in range(0 if args.only_workflow else args.rounds):
                    assert timed(f'{index}/repeat', w.open_project, path)
                    settle()
                if index == 1:
                    for rep in range(args.rounds):
                        if args.with_reference:
                            from dataclasses import replace
                            import sys
                            from pathlib import Path
                            sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tests'))
                            from legacy_maps import install_reference
                            ref=install_reference(w, args.with_reference,year=1949)
                            w.replace_reference(replace(ref,opacity=.35,adjustment=(2.,-1.,3.,1.02)))
                        workflow(w, v, timed, settle, out, rep, data)
                        record()
                        assert w.open_project(path)
                        settle()
            record()
    finally:
        record()
        for ws in w.geographies.values():
            ws.editor.mark_saved()
        w.close()
        wait(lambda:not w.isVisible())
        timer.stop()



def workflow(w, v, timed, settle, out, rep, data):
    ed = w.editor
    m = ed.project
    cid = next(iter(m.countries))
    ed.set_current(cid)
    v.fitInView(QRectF(-10,-60,45,25), Qt.AspectRatioMode.KeepAspectRatio)
    settle()
    print('workflow',rep,flush=True)
    timed('color',lambda:w._apply_edit(ed.update_country(cid,color='#8847a6')))
    fids = [f for f,c in m.ownership.items() if c != cid]
    layer = v.layers['ADM1']
    v.set_tool('brush')
    for n in (15,100):
        key = f'brush{n}'
        start = clock()
        w._start_stroke('brush')
        for fid in fids[:n]:
            def step():
                v.select_feature(fid)
                w._paint_feature(layer.features[fid])
            timed(key+'/step',step)
        timed(key+'/commit',w._end_stroke)
        data_ms = (clock()-start)*1000
        data[key+'/total'].append(data_ms)
        print(key,data_ms,flush=True)
        assert all(m.ownership[f]==cid for f in fids[:n])
        timed(key+'/restore',settle)
        if n==15:
            timed('undoStroke', w.undo_action.trigger)
        settle()
    v.set_tool('browse')
    v.set_selection(set(fids[100:115]))
    assert timed('batch',w.assign_selected)
    assert all(m.ownership[f]==cid for f in fids[100:115])
    f = next(x for x in layer.features.values() if x.country_name=='Germany' and x.name=='萨克森')
    x0,y0,x1,y1 = geometry(f).bounds
    y = (y0+y1)/2
    v.fitInView(QRectF(x0-.3,-y1-.3,x1-x0+.6,y1-y0+.6),Qt.AspectRatioMode.KeepAspectRatio)
    settle()
    dlg = timed('enter',w.open_freehand)
    dlg.points = [(x0-.1,y),(x1+.1,y)]
    timed('preview',dlg.preview)
    assert dlg.plan,dlg.info.text()
    children = dlg.plan.children
    timed('cut',dlg.confirm.click)
    assert all(k not in v.layers['ADM1'].features for k in children)
    timed('cutRefresh',settle)
    child = next(iter(children.values()))[0]
    owner = next(c for c in m.countries if c!=m.ownership.get(child))
    ed.set_current(owner)
    interior = geometry(v.layers['ADM1'].features[child]).representative_point()
    exact = v.feature_at(QPointF(interior.x,-interior.y))
    assert exact and exact.feature_id == child
    v.select_feature(exact.feature_id)
    assert timed('childAssign',w.assign_selected)
    assert m.ownership[child]==owner
    w.undo_action.trigger()
    w.undo_action.trigger()
    assert child not in ed.feature_ids and set(children)<=ed.feature_ids
    w.redo_action.trigger()
    w.redo_action.trigger()
    assert m.ownership[child]==owner and w.editor is ed
    rid = next(iter(m.regions))
    old = m.regions[rid]
    free = next(i for i in v.layers['ADM1'].features if i not in v.lod.grouped)
    timed('region',lambda:w._apply_edit(ed.update_region(rid,members=(*old.member_feature_ids,free))))
    timed('undo',w.undo_action.trigger)
    assert m.regions[rid]==old
    timed('redo',w.redo_action.trigger)
    assert free in m.regions[rid].member_feature_ids
    settle()
    path = out/f'edited{rep}.json'
    assert timed('save',lambda:w.save_project(path,save_as=True))
    assert timed('reopen',w.open_project,path)
    actual = w.editor.project
    for attr in ('countries','ownership','regions','custom_features','reference_layers'):
        assert getattr(actual,attr)==getattr(m,attr),attr
    settle()
    png = out/f'world{rep}.png'
    timed('export',v.export_png,png,3840,'world')
    image = QImage(str(png))
    assert image.size().toTuple()==(3840,1920)
    assert len({image.pixelColor(x, y).rgb() for x in range(0,3840,80) for y in range(0,1920,80)}) > 10
    assert len(actual.custom_features) > 4596
    print('roundtrip',len(actual.custom_features),len(actual.ownership),flush=True)


if __name__ == '__main__':
    run()
