from math import hypot
from PySide6.QtCore import QEvent,Qt,QPointF
from PySide6.QtGui import QAction,QColor,QPen,QPainterPath
from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QPushButton,QGraphicsPathItem,QMessageBox,QProgressDialog
from .freehand import editable_copy,plan_cut,commit_cut
from .project import Editor
from .map_view import polygon_path

class FreehandDialog(QDialog):
    def __init__(self,w):
        super().__init__(w);self.window=w;self.editor=w.editor;self.snapshot=w.editor.project.custom_features
        self.plan=None;self.points=None;self.items=[];self.committing=False
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose);self.setWindowTitle('绘制边界 · 独立编辑层')
        layout=QVBoxLayout(self);self.info=QLabel('左键从地块外穿过并离开地块。\n橙色为切割预览，确认前不修改项目。\n中键/空格平移、滚轮缩放；Esc取消。');self.info.setWordWrap(True);layout.addWidget(self.info)
        if self.editor.project.cow is None:
            self.setWindowTitle('旧局部图层 · 不代表完整地图')
            layout.addWidget(QLabel('此旧图层只包含已存地块；缺失源地块及归属不会自动补齐。'))
        self.confirm=QPushButton('确认本次切割');self.confirm.setEnabled(False);self.confirm.clicked.connect(self.commit);layout.addWidget(self.confirm)
        retry=QPushButton('清除预览，重新绘制');retry.clicked.connect(self.reset);layout.addWidget(retry)
        cancel=QPushButton('退出绘制');cancel.clicked.connect(self.reject);layout.addWidget(cancel)
        self.trace=QGraphicsPathItem();pen=QPen(QColor('#d72f55'),3);pen.setCosmetic(True);self.trace.setPen(pen);self.trace.setZValue(80);self.trace.setAcceptedMouseButtons(Qt.MouseButton.NoButton);w.map_view.scene().addItem(self.trace)
        w.map_view.viewport().installEventFilter(self);w.map_view.installEventFilter(self);self.installEventFilter(self)
    def reset(self):
        self.window.map_view.pan_cache.end_overlay()
        for i in self.items:self.window.map_view.scene().removeItem(i)
        self.items=[];self.plan=None;self.points=None;self.overflow=False;self.trace.setPath(QPainterPath());self.confirm.setEnabled(False)
    def preview(self):
        try:
            self.plan=plan_cut(self.snapshot,self.points,self.editor.project.dataset,self.editor.project.cow)
            ids={c for children in self.plan.children.values() for c in children}
            for f in self.plan.after:
                if f.feature_id not in ids:continue
                for p in f.polygons:
                    i=QGraphicsPathItem(polygon_path(p));pen=QPen(QColor('#ee8d16'),2);pen.setCosmetic(True);i.setPen(pen);i.setBrush(QColor(240,170,50,45));i.setZValue(75);i.setAcceptedMouseButtons(Qt.MouseButton.NoButton);self.window.map_view.scene().addItem(i);self.items.append(i)
            self.info.setText(f'预览：切割{len(self.plan.children)}个父地块，产生{sum(map(len,self.plan.children.values()))}个子地块。\n归属与Region继承，尚未写入。');self.confirm.setEnabled(True)
        except Exception as exc:self.info.setText('未切割：'+str(exc));self.plan=None;self.points=None
    def commit(self):
        try:
            if self.window.editor is not self.editor:raise ValueError('编辑工作区已变化')
            if self.plan is None:return
            self.committing=True;event=commit_cut(self.editor,self.plan);self.window._apply_edit(event);self.accept()
        except ValueError as exc:self.committing=False;self.info.setText(str(exc))
    def eventFilter(self,obj,e):
        if not self.isVisible():return False
        k=e.type();v=self.window.map_view
        if k in (QEvent.Type.FocusOut,QEvent.Type.WindowDeactivate) and self.points is not None and self.plan is None:self.reset()
        if k in (QEvent.Type.ShortcutOverride,QEvent.Type.KeyPress) and e.key()==Qt.Key.Key_Escape:
            e.accept()
            if k==QEvent.Type.KeyPress:
                if self.points is not None or self.plan is not None:self.reset()
                else:self.reject()
            return True
        if obj is not v.viewport() or v._space_down:return False
        if k not in (QEvent.Type.MouseButtonPress,QEvent.Type.MouseButtonRelease,QEvent.Type.MouseMove):return False
        p=v.mapToScene(e.position().toPoint());point=(p.x(),-p.y())
        if k==QEvent.Type.MouseButtonPress and e.button()==Qt.MouseButton.LeftButton:
            self.reset();self.points=[point];self.trace.setPath(QPainterPath(p))
            if not (hasattr(v, 'tile_engine') and v.tile_engine.active()):
                v.pan_cache.begin_overlay(self.trace)
            return True
        if k==QEvent.Type.MouseMove and self.points is not None and self.plan is None:
            if len(self.points)>=9999:self.overflow=True;return True
            scale=hypot(v.transform().m11(),v.transform().m12())
            if hypot(point[0]-self.points[-1][0],point[1]-self.points[-1][1])*scale>=2 and len(self.points)<9999:
                self.points.append(point);path=self.trace.path();path.lineTo(p);self.trace.setPath(path)
            return True
        if k==QEvent.Type.MouseButtonRelease and e.button()==Qt.MouseButton.LeftButton:
            if self.points is not None and self.plan is None:
                v.pan_cache.end_overlay()
                if self.overflow:self.reset();self.info.setText('路径超过10000点，已取消，请缩小绘制范围');return True
                if point!=self.points[-1]:self.points.append(point)
                self.preview()
            return True
        return False
    def done(self,result):
        self.reset();v=self.window.map_view;v.scene().removeItem(self.trace);v.viewport().removeEventFilter(self);v.removeEventFilter(self)
        if self.window.freehand_dialog is self:self.window.freehand_dialog=None
        super().done(result)

class FreehandMixin:
    def save_project(self,path=None,*,save_as=False):
        if getattr(self,'container_path',None) is not None or (path is None and len(getattr(self,'geographies',{}))>1):
            from .container_ui import save_container
            return save_container(self,path,save_as)
        return super().save_project(path,save_as=save_as)

    def open_project(self,path=None):
        import json
        from pathlib import Path
        from PySide6.QtWidgets import QFileDialog
        if path is None:
            name,_=QFileDialog.getOpenFileName(self,'打开项目或统一容器','','WorldForge JSON (*.json);;备份 (*.bak)')
            if not name:return False
            path=Path(name)
        try:
            if json.loads(Path(path).read_bytes()).get('format')=='WorldForgeWorkspaceContainer':
                from .container_ui import open_container
                return open_container(self,path)
        except (ValueError,OSError,AttributeError):pass
        result=super().open_project(path)
        if result:self.container_path=None;self.container_token=None
        return result

    def _setup_freehand(self):
        self.workspace_worker=None;self.workspace_progress=None
        self.freehand_dialog=None;bar=self.addToolBar('自由边界')
        a=QAction('建立完整手绘工作区',self);a.triggered.connect(self.start_workspace_loading);bar.addAction(a)
        a=QAction('绘制边界',self);a.triggered.connect(self.open_freehand);bar.addAction(a)
        self.reference_move.toggled.connect(lambda enabled:self._close_freehand() if enabled else None)
        self.layer_actions['ADM1'].toggled.connect(lambda visible:self._close_freehand() if not visible else None)
    def _close_freehand(self):
        if self.freehand_dialog:self.freehand_dialog.close()
    def open_extraction_dialog(self):
        self._close_freehand();return super().open_extraction_dialog()
    def open_batch_dialog(self):
        self._close_freehand();return super().open_batch_dialog()
    def start_workspace_loading(self):
        from copy import deepcopy
        from .workspace_loading import WorkspacePreparation
        if self.workspace_worker is not None:return
        if self._batch_workers:
            QMessageBox.warning(self,'请稍候','请先完成或取消批量提取任务');return
        if not self._is_editor_ready() or self.active_geography!='modern':
            QMessageBox.warning(self,'无法建立工作区','请先加载并选择完整现代地图');return
        source=getattr(self.worker,'source',None)
        if getattr(source,'path',None) is None:
            QMessageBox.warning(self,'无法建立工作区','当前数据源缺少明确文件路径');return
        self.map_view.finish_stroke()
        original=self.editor
        snapshot=deepcopy(original.project)
        from .storage import encode_project
        original_state=encode_project(original.project)
        worker=WorkspacePreparation(snapshot,tuple(self.map_view.layers['ADM1'].features.values()),source.path,getattr(source,'verified_load',None),self)
        progress=QProgressDialog('准备完整工作区…','取消',0,0,self)
        progress.setWindowTitle('完整手绘工作区');progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumSize(520,140)
        progress.setMinimumDuration(0);progress.setAutoClose(False)
        self.workspace_worker=worker;self.workspace_progress=progress
        progress.canceled.connect(worker.cancel);worker.stage.connect(progress.setLabelText)
        def publish(project):
            if worker.cancelled.is_set():return
            if self.editor is not original or encode_project(original.project)!=original_state:
                QMessageBox.warning(self,'工作区未切换','原项目已变化，请重新建立工作区');return
            progress.setLabelText('应用精确显示路径与编辑模型…')
            editor=Editor(project,(f.feature_id for f in project.custom_features));editor.mark_unsaved()
            self._activate_user_project(project,editor);self.open_freehand()
        def finish():
            progress.close();self.workspace_worker=None;self.workspace_progress=None
            worker.deleteLater()
        worker.ready.connect(publish)
        worker.failed.connect(lambda message: QMessageBox.warning(self,'工作区加载失败',message) if not worker.cancelled.is_set() else None)
        worker.finished.connect(finish);progress.show();worker.start()

    def create_freehand_layer(self):
        try:
            if not self._is_editor_ready():raise ValueError('地图尚未加载')
            from .cow import new_project
            if self.active_geography!='modern':raise ValueError('请从现代完整地图建立新schema 7工作区；旧局部存档不会自动迁移')
            layer=self.map_view.layers['ADM1']
            path=getattr(getattr(self.worker,'source',None),'path',None)
            if path is None:raise ValueError('当前基础数据没有可验证的文件路径，不能建立可恢复工作区')
            p=new_project(self.editor.project,tuple(layer.features.values()),path,getattr(self.worker.source,'verified_load',None))
            editor=Editor(p,(f.feature_id for f in p.custom_features));editor.mark_unsaved()
            self._activate_user_project(p,editor);self.open_freehand()
        except ValueError as e:QMessageBox.warning(self,'无法建立手绘层',str(e))
    def open_freehand(self):
        try:
            if not self._is_editor_ready() or self.editor.project.custom_features is None:raise ValueError('请先建立完整手绘工作区，现代源文件不会被修改')
            if self._batch_workers:raise ValueError('请先完成或取消提取任务')
            for name in ('freehand_dialog','batch_dialog','extraction_dialog','reference_dialog'):
                d=getattr(self,name,None)
                if d:d.close()
            self.reference_move.setChecked(False);self.map_view.finish_stroke();self.freehand_dialog=FreehandDialog(self);self.freehand_dialog.show();return self.freehand_dialog
        except ValueError as e:QMessageBox.warning(self,'无法绘制',str(e))
    def _refresh_editor_ui(self):
        d=getattr(self,'freehand_dialog',None)
        if d and not d.committing and (self.editor is not d.editor or self.editor.project.custom_features is not d.snapshot):d.close()
        super()._refresh_editor_ui()
    def closeEvent(self,e):
        if self.workspace_worker is not None:
            self.workspace_worker.cancel()
            self.workspace_progress.setLabelText('正在取消，等待当前安全计算阶段结束…')
            if not getattr(self,'_workspace_close_pending',False):
                self._workspace_close_pending=True
                self.workspace_worker.finished.connect(self.close)
            e.ignore();return
        super().closeEvent(e)
        if e.isAccepted() or getattr(self,'_closing',False):
            if getattr(self,'freehand_dialog',None):self.freehand_dialog.close()
        if e.isAccepted():
            self.map_view.tile_engine.clear()
            self.map_view.political.label_timer.stop()
            self.map_view.lod.aggregation.stop()
            self.map_view.lod.coast_render.stop()
