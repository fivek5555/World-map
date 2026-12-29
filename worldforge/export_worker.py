"""Dedicated Qt process. Never sees the destination path and never commits files."""
import json
import sys
import time
from pathlib import Path

from PySide6.QtWidgets import QApplication, QMenu
from PySide6.QtGui import QTransform
from PySide6.QtCore import QRectF
from .loader import GeoJSONSource, ADM1_PATH, ADM1_SHA256
from .models import MapFeature
from .project import Editor, TerritoryStyle
from .storage import decode_project
from .map_view import MapView
from .work_settings import apply_view, thaw
from .print_engine import output


def notify(stage,percent,size=None):
    line = json.dumps([stage,percent,size])
    if getattr(notify,'path',None):
        with notify.path.open('ab') as stream:
            stream.write(line.encode('ascii')+b'\n')
    else:
        print(line,flush=True)


def features_for(project,extra):
    if project.custom_features is not None:
        return project.custom_features
    if extra is not None:
        return tuple(MapFeature(**f) for f in extra)
    if project.dataset.sha256!=ADM1_SHA256:
        raise ValueError('无法匹配导出底图')
    return GeoJSONSource(ADM1_PATH,1,ADM1_SHA256).load()


def bind(view,project,job,folder):
    features = features_for(project,job.get('features'))
    style = TerritoryStyle(Editor(project,(f.feature_id for f in features)))
    view.lod.policy.manual = job['level']
    view.lod.enabled = job.get('lod',True)
    view.setTransform(QTransform.fromScale(job['zoom'],job['zoom']))
    view.set_layer_visible('ADM0',job.get('adm0',True))
    view.add_layer('ADM1',features,style,visible=job.get('adm1',True))
    view.set_political_project(project)
    view.set_region_mode(job.get('regions',False))
    view.references.sync(project.reference_layers)
    view.context.custom_active = job.get('custom',False)
    view.context.visibility.update(job.get('visibility',{}))
    for key,extra in job.get('context',{}).items():
        other = decode_project((folder/(key+'.json')).read_bytes())
        features = features_for(other,extra)
        view.context.set_geometry(key,features,TerritoryStyle(Editor(other,(f.feature_id for f in features))))
    menu = QMenu(view)
    for layer in (view.hydro,view.ocean,view.terrain,view.tile_engine.shade):
        layer.add_actions(menu)
    apply_view(view,job['display'])
    view.lod.sync()
    until = time.monotonic()+180
    while view.lod.coast_render.worker or view.lod.aggregation.worker:
        QApplication.processEvents()
        if time.monotonic()>until:
            raise ValueError('准备精确边界超时')
        time.sleep(.012)
    view.lod.sync()
    view.political.sync()


def main(folder,destination=None):
    app = QApplication.instance() or QApplication([])
    from .runtime import brand
    brand(app)
    from PySide6.QtGui import QFontDatabase
    if not QFontDatabase.families():
        raise ValueError('未找到系统字体，请使用 Windows 原生绘图环境')
    notify('准备地图数据',2)
    job = json.loads((folder/'job.json').read_bytes())
    project = decode_project((folder/'snapshot.json').read_bytes())
    view = MapView(GeoJSONSource().load())
    try:
        notify('准备精确边界与地理图层',5)
        bind(view,project,job,folder)
        if job.get('mode') == 'timeline_animation':
            from .timeline_export import run_timeline_animation_worker
            run_timeline_animation_worker(view,project,job,destination or folder,notify)
        else:
            notify('确定全图标注与图例布局',9)
            spec = thaw(job['layout']) if job.get('layout') else None
            output(view,QRectF(*job['rect']),job['edge'],spec,(destination or folder)/'result.png',notify,job.get('size'))
    finally:
        view.close()


def watch_parent():
    # The Windows venv launcher can outlive or be killed separately from Python.
    # Read the actual parent pipe in this interpreter. Only the parent publishes
    # files, so even cancellation during encoding leaves the target untouched.
    import os
    try:
        os.read(0,1)
    finally:
        os._exit(2)


def frozen_main(args):
    import ctypes,os,threading,logging
    from .runtime import CACHE
    folder,destination = (Path(x).resolve() for x in args[:2])
    if (folder.parent!=CACHE.resolve() or not folder.name.startswith('print-')
            or not destination.name.startswith('.wf-export-') or any(destination.iterdir())):
        raise ValueError('导出任务目录无效')
    notify.path = folder/'progress.jsonl'
    def monitor(pid):
        kernel = ctypes.WinDLL('kernel32')
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x100000,False,pid)
        if not handle or kernel.WaitForSingleObject(ctypes.c_void_p(handle),-1)==0:
            os._exit(2)
    threading.Thread(target=monitor,args=(int(args[2]),),daemon=True).start()
    try:
        main(folder,destination)
        return 0
    except Exception as exc:
        logging.exception('Export failed')
        notify(str(exc) or type(exc).__name__,-1)
        return 1


if __name__=='__main__':
    try:
        args = sys.argv[1:]
        if args and args[0]=='--watch-parent':
            import threading
            threading.Thread(target=watch_parent,daemon=True).start()
            args = args[1:]
        main(*map(Path,args))
    except Exception as error:
        notify(str(error) or type(error).__name__,-1)
        raise
