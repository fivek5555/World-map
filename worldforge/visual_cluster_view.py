"""Background display aggregation. Scene objects stay in the GUI thread."""
from math import floor
from threading import Event
from PySide6.QtCore import QThread,Signal,Qt
from PySide6.QtGui import QPainterPath,QPen,QColor
from .visual_clusters import VisualClusterCache
from .political_view import geometry_path

_AGG_CELL_DEGREES = 10


class ClusterWorker(QThread):
    ready=Signal(object)
    failed=Signal(str)
    def __init__(self,cache,request,parent):
        super().__init__(parent);self.cache=cache;self.request=request;self.cancelled=Event()
    def run(self):
        token,features,owners,excluded,namespace=self.request
        try:
            clusters,metrics=self.cache.build(features,owners,excluded,namespace,self.cancelled.is_set)
            # 按 10° 空间格合并聚合边界，把数千个碎 QGraphicsPathItem 压减到百余个可视口裁切的图元。
            cells={}
            for cluster in clusters:
                if self.cancelled.is_set():return
                path=geometry_path(cluster.shape.boundary)
                if path.isEmpty():continue
                minx,miny,maxx,maxy=cluster.shape.bounds
                gx=floor((minx+maxx)*0.5/_AGG_CELL_DEGREES)
                gy=floor((miny+maxy)*0.5/_AGG_CELL_DEGREES)
                key=f'aggregate:{gx}:{gy}'
                bucket=cells.get(key)
                if bucket is None:
                    cells[key]=path
                else:
                    bucket.addPath(path)
            self.ready.emit((token,cells,metrics))
        except InterruptedError:pass
        except Exception as exc:self.failed.emit(str(exc))

class VisualClusterOverlay:
    def __init__(self,lod):
        self.lod=lod;self.cache=VisualClusterCache();self.worker=None;self.request=None;self.applied=None;self.metrics={};self.disposed=False;self.has_items=False
    def ensure(self,features,project):
        if self.disposed:return
        excluded=frozenset(fid for region in project.regions.values() for fid in region.member_feature_ids)
        ref=project.cow.reference if project.cow is not None else project.dataset
        namespace=(ref.source,ref.version,ref.sha256,ref.layer,'visual-clusters-v1')
        token=(namespace,tuple((f.feature_id,id(f)) for f in features),tuple(sorted(project.ownership.items())),excluded)
        if self.request is not None and token==self.request[0]:return
        same_dataset=self.request is not None and self.request[4]==namespace
        self.request=(token,tuple(features),dict(project.ownership),excluded,namespace)
        if not same_dataset:
            for key in [k for k in self.lod.items if k.startswith('aggregate:')]:
                self.lod.view.scene().removeItem(self.lod.items.pop(key))
            self.has_items=False
            self.applied=None
        self.lod._visibility_signature=None
        if self.worker:self.worker.cancelled.set()
        else:self.start()
    def clear(self):
        self.request=None;self.applied=None;self.has_items=False
        if self.worker:self.worker.cancelled.set()
        for key in [k for k in self.lod.items if k.startswith('aggregate:')]:
            self.lod.view.scene().removeItem(self.lod.items.pop(key))
    def start(self):
        if self.disposed or self.request is None:return
        if hasattr(self.lod.view.window(),'statusBar'):self.lod.view.window().statusBar().showMessage('LOD1：正在后台准备视觉地区，先保留政治边界与用户Region…')
        worker=ClusterWorker(self.cache,self.request,self.lod.view);self.worker=worker
        def publish(result):
            token,cells,metrics=result
            if self.disposed or worker.cancelled.is_set() or self.request is None or token!=self.request[0]:return
            pen=self.lod.unit_pen
            new_keys=set(cells.keys())
            for stale in [k for k in self.lod.items if k.startswith('aggregate:') and k not in new_keys]:
                self.lod.view.scene().removeItem(self.lod.items.pop(stale))
            for key,path in cells.items():
                item=self.lod.item(key,13);item.setPath(path);item.setPen(pen);item.setBrush(Qt.BrushStyle.NoBrush)
            self.has_items=bool(cells)
            self.metrics=metrics;self.applied=token;self.lod._visibility_signature=None;self.lod.visibility()
            tile_engine=getattr(self.lod.view,'tile_engine',None)
            if tile_engine is not None and tile_engine.active():
                tile_engine.invalidate_aggregation()
                self.lod.view.viewport().update()
            if self.lod.level==1 and hasattr(self.lod.view.window(),'statusBar'):
                self.lod.view.window().statusBar().showMessage(f'LOD1：视觉地区已就绪，隐藏 {metrics["hidden_shared_edges"]} 对共享内部边界；不改变编辑分组')
        def on_failed(text):
            if not self.disposed and hasattr(self.lod.view.window(),'statusBar'):
                self.lod.view.window().statusBar().showMessage('LOD1自动视觉聚合失败：'+text)
        def finish():
            if self.worker is worker:
                self.worker=None
            for sig,slot in getattr(worker,'_connections',()):
                try:sig.disconnect(slot)
                except (RuntimeError,TypeError):pass
            worker._connections=()
            worker.deleteLater()
            if not self.disposed and self.request is not None and (worker.cancelled.is_set() or worker.request[0]!=self.request[0]):self.start()
        worker._connections=((worker.ready,publish),(worker.failed,on_failed),(worker.finished,finish))
        worker.ready.connect(publish)
        worker.failed.connect(on_failed)
        worker.finished.connect(finish);worker.start()
    def stop(self):
        self.disposed=True
        self.request=None
        worker=self.worker
        if worker is not None:
            worker.cancelled.set()
            for sig,slot in getattr(worker,'_connections',()):
                try:sig.disconnect(slot)
                except (RuntimeError,TypeError):pass
            worker._connections=()
            worker.wait()
            if self.worker is worker:
                self.worker=None
            worker.deleteLater()
