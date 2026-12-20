"""Opt-in local smoke diagnostic. Input is read-only, output must be a new folder."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6.QtCore import QTimer
from PySide6.QtGui import QImageReader
from .runtime import CACHE
from .project import Editor
from .storage import load_project, save_project
from .unified import check_source
from .export_task import Progress, snapshot, publish
from .work_settings import restore,thaw
from .atlas import entries,source_rect,page_plan
from .places import catalogue


def check(window,path,output):
    import cv2, numpy, pyproj, shapely
    from . import ocean_data,terrain_data
    from .hydro_data import INDEX
    import sqlite3
    output.mkdir(parents=True,exist_ok=False)
    def log(*args):
        with (output/'report.txt').open('a',encoding='utf8') as stream:
            print(*args,file=stream)
    log('ADM1',window.adm1_count,'cities',len(catalogue().by_id),'GEOS',shapely.geos_version_string,
        'EPSG',pyproj.CRS.from_epsg(4326).to_epsg(),'OpenCV',cv2.__version__,'NumPy',numpy.__version__)
    for db in [terrain_data.connect(),ocean_data.connect(),sqlite3.connect(INDEX.as_uri()+'?mode=ro',uri=True)]:
        try:
            log('SQLite',db.execute('SELECT count(*) FROM sqlite_master').fetchone())
        finally:
            db.close()
    p,_ = load_project(path,None,None)
    check_source(window,p)
    new = output/'地图副本.worldforge.json'
    save_project(new,p)
    restored,token = load_project(new,None,None)
    if (restored.countries,restored.factions,restored.ownership,restored.works,restored.display,
        restored.cities,restored.capitals,restored.regions)!=(p.countries,p.factions,p.ownership,
        p.works,p.display,p.cities,p.capitals,p.regions):
        raise ValueError('项目往返不一致')
    features = restored.custom_features or window.modern_source[0]
    window.install_unified(Editor(restored,(f.feature_id for f in features)),new,token)
    log('Restored',len(p.works),'works',sum(bool(c.emblem) for c in p.countries.values()),
        'flags',sum(bool(c.emblem) for c in p.factions.values()),'badges')
    cancelled = False
    for i,r in enumerate(restored.works.values()):
        restore(window,r['display'])
        spec = thaw(r['layout'])
        v = window.map_view
        rect = source_rect(v,spec.scope,spec.bounds)
        size = page_plan(v,spec,rect,entries(v,rect)).size
        target = output/f'{i+1}-{spec.width}.png'
        for cancel in ([True,False] if not cancelled else [False]):
            with TemporaryDirectory(prefix='print-',dir=CACHE) as private, TemporaryDirectory(
                    prefix='.wf-export-',dir=output) as staging:
                progress = Progress(window,size)
                window._active_export = progress
                try:
                    if cancel:
                        progress.bar.valueChanged.connect(
                            lambda n: QTimer.singleShot(0,progress.reject) if n>=10 else None)
                    ok = progress.run(snapshot(window,rect,spec.width,spec,size),Path(private),Path(staging))
                    if ok==cancel:
                        raise ValueError('导出或取消状态异常')
                    if ok:
                        publish(Path(staging)/'result.png',target,None)
                        reader = QImageReader(str(target))
                        if reader.size().toTuple()!=size:
                            raise ValueError('PNG 尺寸异常')
                        log(target.name,size,progress.bar.value())
                    else:
                        cancelled = True
                        log('Cancelled',progress.bar.value())
                finally:
                    window._active_export = None
                    progress.deleteLater()
            if Path(private).exists() or Path(staging).exists():
                raise ValueError('任务目录未释放')
    log('OK')
