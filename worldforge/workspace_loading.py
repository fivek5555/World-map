"""Background preparation only; no widgets, scene items or model publication."""
from threading import Event
from time import perf_counter
from PySide6.QtCore import QThread, Signal
from shapely import union_all
from .cow import new_project,digest
from .political_geometry import PoliticalGeometry
from .political_view import geometry_path
from . import land_cache

class WorkspacePreparation(QThread):
    stage = Signal(str)
    ready = Signal(object)
    failed = Signal(str)
    def __init__(self, source, features, path, token, parent=None):
        super().__init__(parent)
        self.source,self.features,self.path,self.token=source,features,path,token
        self.cancelled=Event()
    def cancel(self): self.cancelled.set()
    def checkpoint(self, text):
        if self.cancelled.is_set(): raise InterruptedError('已取消，原项目保持不变')
        self.stage.emit(text)
    def run(self):
        try:
            started=perf_counter();timings={}
            self.checkpoint('校验数据源并建立基础几何索引…')
            project=new_project(self.source,self.features,self.path,self.token)
            timings["source_and_index"]=perf_counter()-started;started=perf_counter()
            base=project.cow
            if getattr(self, 'prepare_cut', False):
                # LOD would otherwise read or union the entire coast on the
                # GUI thread during the first confirmation. No unit paths here.
                self.checkpoint('准备精确海岸显示…')
                land=land_cache.load(base)
                if land is None:
                    engine=PoliticalGeometry(base.by_id)
                    shapes=[]
                    for fid in base.by_id:
                        if self.cancelled.is_set(): raise InterruptedError()
                        shapes.append(engine.feature_geometry(fid))
                    land=union_all(shapes)
                    self.checkpoint('缓存海岸…')
                    land_cache.store(base,land)
                self.checkpoint('完成切割准备…')
                project._prepared_display=({}, {}, geometry_path(land))
                if digest(base.path)!=base.reference.sha256:
                    raise ValueError('准备期间基础数据发生变化')
                if not self.cancelled.is_set(): self.ready.emit(project)
                return
            engine=PoliticalGeometry(base.by_id)
            engine.feature_cache.update((fid,shape) for fid,shape in base.shape_by_id.items() if shape.is_valid)
            units={}
            for i,f in enumerate(base.features):
                if i%100==0:self.checkpoint(f'准备精确显示边界 {i}/{len(base.features)}…')
                shape=engine.feature_geometry(f.feature_id)
                units[f.feature_id]=(f,geometry_path(shape.boundary))
            timings['units']=perf_counter()-started;started=perf_counter()
            self.checkpoint('读取或计算精确海岸（复杂数据可能需要等待）…')
            land=land_cache.load(base)
            if land is None:
                land=union_all(list(engine.feature_cache.values()))
                self.checkpoint('验证并缓存精确海岸…')
                land_cache.store(base,land)
            coast=geometry_path(land)
            self.checkpoint('最终核验数据源字节…')
            if digest(base.path)!=base.reference.sha256:raise ValueError('准备期间基础数据发生变化，拒绝切换')
            self.checkpoint('准备完成，等待主线程切换…')
            timings['coast']=perf_counter()-started
            project._preparation_timings=timings
            project._prepared_display=(engine.feature_cache,units,coast)
            if not self.cancelled.is_set():self.ready.emit(project)
        except InterruptedError:pass
        except Exception as exc:self.failed.emit(str(exc))
