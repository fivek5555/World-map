from math import hypot
from PySide6.QtCore import QEvent,Qt,QPointF
from PySide6.QtGui import QColor,QPen,QPainterPath
from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QPushButton,QGraphicsPathItem,QMessageBox,QProgressDialog
from .freehand import editable_copy,plan_cut,commit_cut
from .project import Editor
from .map_view import polygon_path
from .unified import UnifiedMixin
from .storage import encode_project

class FreehandDialog(QDialog):
    def __init__(self,w,prepared=None):
        super().__init__(w);self.window=w;self.editor=w.editor;self.prepared=prepared
        self.cut_project=prepared or self.editor.project
        self.snapshot=self.cut_project.custom_features
        self.source_state=encode_project(self.editor.project) if prepared else None
        self.plan=None;self.points=None;self.items=[];self.committing=False;self._cleaned=False
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose);self.setWindowTitle('手绘切割')
        layout=QVBoxLayout(self);self.info=QLabel('左键从地块外穿过并离开地块。\n橙色为切割预览，确认前不修改项目。\n中键/空格平移、滚轮缩放；Esc取消。');self.info.setWordWrap(True);layout.addWidget(self.info)
        if self.cut_project.cow is None:
            self.setWindowTitle('旧局部图层 · 不代表完整地图')
            layout.addWidget(QLabel('此旧图层只包含已存地块；缺失源地块及归属不会自动补齐。'))
        self.confirm=QPushButton('确认本次切割');self.confirm.setEnabled(False);self.confirm.clicked.connect(self.commit);layout.addWidget(self.confirm)
        retry=QPushButton('清除预览，重新绘制');retry.clicked.connect(self.reset);layout.addWidget(retry)
        cancel=QPushButton('退出绘制');cancel.clicked.connect(self.reject);layout.addWidget(cancel)
        self.trace=QGraphicsPathItem();pen=QPen(QColor('#d72f55'),3);pen.setCosmetic(True);self.trace.setPen(pen);self.trace.setZValue(80);self.trace.setAcceptedMouseButtons(Qt.MouseButton.NoButton);w.map_view.scene().addItem(self.trace)
        w.map_view.viewport().installEventFilter(self);w.map_view.installEventFilter(self);self.installEventFilter(self)
    def reset(self):
        self.window.map_view.pan_cache.end_overlay()
        scene=self.window.map_view.scene()
        for i in self.items:
            if i is not None and i.scene() is scene:
                scene.removeItem(i)
        self.items=[];self.plan=None;self.points=None;self.overflow=False
        if getattr(self,'trace',None) is not None:
            self.trace.setPath(QPainterPath())
        self.confirm.setEnabled(False)
    def preview(self):
        try:
            self.plan=plan_cut(self.snapshot,self.points,self.cut_project.dataset,self.cut_project.cow)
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
            project=self.editor.project
            if self.prepared:
                if encode_project(project)!=self.source_state:
                    raise ValueError('地图已变化，请重新开启手绘')
                original=vars(project).copy()
                vars(project).update(vars(self.prepared))
            try:
                event=commit_cut(self.editor,self.plan)
            except Exception:
                if self.prepared:
                    vars(project).clear()
                    vars(project).update(original)
                raise
            self.committing=True
            if self.prepared and self.window.project_path:
                self.window._protected_paths.add(self.window.project_path.resolve())
                self.window.project_path=self.window._file_token=None
                self.window._remember_geography()
            self.window._apply_edit(event)
            self.accept()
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
        if self._cleaned:
            super().done(result)
            return
        self._cleaned=True
        self.reset();v=self.window.map_view
        if self.trace is not None and self.trace.scene() is v.scene():
            v.scene().removeItem(self.trace)
        self.trace=None
        v.viewport().removeEventFilter(self);v.removeEventFilter(self);self.removeEventFilter(self)
        if self.window.freehand_dialog is self:self.window.freehand_dialog=None
        if not getattr(self.window,'_closing',False) and hasattr(self.window,'tool_actions'):
            self.window.tool_actions[self.window.country_panel.mode.currentData()].setChecked(True)
        self.prepared=None;self.cut_project=None;self.snapshot=None
        super().done(result)

class FreehandMixin(UnifiedMixin):
    def _tool_changed(self):
        self._close_freehand()
        super()._tool_changed()

    def save_project(self,path=None,*,save_as=False,_drafts_checked=False):
        self._stop_timeline_playback()
        if not _drafts_checked and not self._resolve_lore_drafts_before_save():
            return False
        if getattr(self,'container_path',None) is not None or (path is None and len(getattr(self,'geographies',{}))>1):
            from .container_ui import save_container
            return save_container(self,path,save_as)
        return super().save_project(path,save_as=save_as,_drafts_checked=True)

    def open_project(self,path=None):
        self._stop_timeline_playback()
        import json
        from pathlib import Path
        from PySide6.QtWidgets import QFileDialog
        if path is None:
            name,_=QFileDialog.getOpenFileName(self,'打开项目或统一容器','','WorldForge JSON (*.json);;备份 (*.bak)')
            if not name:return False
            path=Path(name)
        try:
            container=json.loads(Path(path).read_bytes()).get('format')=='WorldForgeWorkspaceContainer'
        except (ValueError,OSError,AttributeError):
            container=False
        if self.active_geography=='modern' and self._is_editor_ready():
            return self.open_unified(path,container)
        if container:
            from .container_ui import open_container
            return open_container(self,path)
        result=super().open_project(path)
        if result:self.container_path=None;self.container_token=None
        return result

    def _setup_freehand(self):
        self.workspace_worker=None;self.workspace_progress=None;self._retiring_workspace_workers=[]
        self.freehand_dialog=None
        self.layer_actions['ADM1'].toggled.connect(lambda visible:self._close_freehand() if not visible else None)
    def _close_freehand(self):
        if getattr(self,'freehand_dialog',None):self.freehand_dialog.close()
    def _close_progress_dialog(self, progress):
        if progress is None:return
        slot=getattr(progress,'_cancel_slot',None)
        if slot is not None:
            try:progress.canceled.disconnect(slot)
            except (RuntimeError,TypeError):pass
            progress._cancel_slot=None
        progress.hide();progress.close();progress.deleteLater()
    def start_workspace_loading(self, *, unified=False):
        from copy import deepcopy
        from .workspace_loading import WorkspacePreparation
        if self.workspace_worker is not None:
            if not self.workspace_worker.cancelled.is_set() and self.workspace_worker.isRunning():
                return
            if self.workspace_worker.isRunning():
                self._retiring_workspace_workers.append(self.workspace_worker)
            self._close_progress_dialog(self.workspace_progress)
            self.workspace_worker=None;self.workspace_progress=None
        if not self._is_editor_ready() or self.active_geography!='modern':
            QMessageBox.warning(self,'无法建立工作区','请先加载并选择完整现代地图');return
        source=getattr(self.worker,'source',None)
        if getattr(source,'path',None) is None:
            QMessageBox.warning(self,'无法建立工作区','当前数据源缺少明确文件路径');return
        self.map_view.finish_stroke()
        original=self.editor
        # Modern Project holds only business state. Geometry stays shared.
        snapshot=deepcopy(original.project)
        original_state=encode_project(original.project)
        worker=WorkspacePreparation(snapshot,tuple(self.map_view.layers['ADM1'].features.values()),source.path,getattr(source,'verified_load',None),self)
        worker.prepare_cut=unified
        progress=QProgressDialog('准备切割索引…','取消',0,0,self)
        progress.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose,True)
        progress.setWindowTitle('手绘切割');progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumSize(520,140)
        progress.setMinimumDuration(0);progress.setAutoClose(False)
        self.workspace_worker=worker;self.workspace_progress=progress
        def cancel_current():
            worker.cancel()
            if self.workspace_worker is worker:
                if worker.isRunning() and worker not in self._retiring_workspace_workers:
                    self._retiring_workspace_workers.append(worker)
                self.workspace_worker=None
                self.workspace_progress=None
                self._close_progress_dialog(progress)
                if not getattr(self,'_closing',False) and not self.freehand_dialog and hasattr(self,'tool_actions'):
                    self.tool_actions[self.country_panel.mode.currentData()].setChecked(True)
        progress._cancel_slot=cancel_current
        progress.canceled.connect(cancel_current)
        def update_stage(text):
            if self.workspace_worker is worker and self.workspace_progress is progress and not worker.cancelled.is_set():
                progress.setLabelText(text)
        worker.stage.connect(update_stage)
        def publish(project):
            if worker.cancelled.is_set() or getattr(self,'_closing',False) or self.workspace_worker is not worker:return
            if self.editor is not original or encode_project(original.project)!=original_state:
                self._close_progress_dialog(progress)
                if self.workspace_progress is progress:self.workspace_progress=None
                QMessageBox.warning(self,'工作区未切换','原项目已变化，请重新建立工作区');return
            if unified:
                # 先退出模态进度窗再打开手绘对话框，避免 WindowModal 残留导致阻塞或焦点死锁
                self._close_progress_dialog(progress)
                if self.workspace_progress is progress:self.workspace_progress=None
                self.open_freehand(prepared=project)
                return
            progress.setLabelText('应用精确显示路径与编辑模型…')
            editor=Editor(project,(f.feature_id for f in project.custom_features));editor.mark_unsaved()
            self._close_progress_dialog(progress)
            if self.workspace_progress is progress:self.workspace_progress=None
            self._activate_user_project(project,editor);self.open_freehand()
        def on_failed(message):
            if worker.cancelled.is_set() or getattr(self,'_closing',False) or self.workspace_worker is not worker:return
            self._close_progress_dialog(progress)
            if self.workspace_progress is progress:self.workspace_progress=None
            QMessageBox.warning(self,'工作区加载失败',message)
        def finish():
            if worker in self._retiring_workspace_workers:
                self._retiring_workspace_workers.remove(worker)
            if self.workspace_worker is worker:
                self.workspace_worker=None
            if self.workspace_progress is progress:
                self.workspace_progress=None
                self._close_progress_dialog(progress)
            if not getattr(self,'_closing',False) and not self.freehand_dialog and hasattr(self,'tool_actions'):
                self.tool_actions[self.country_panel.mode.currentData()].setChecked(True)
            for sig,slot in ((worker.stage,update_stage),(worker.ready,publish),(worker.failed,on_failed),(worker.finished,finish)):
                try:sig.disconnect(slot)
                except (RuntimeError,TypeError):pass
            worker.deleteLater()
            if getattr(self,'_workspace_close_pending',False) and not self._active_workspace_workers():
                self._workspace_close_pending=False
                from PySide6.QtCore import QTimer
                QTimer.singleShot(0,self.close)
        worker.ready.connect(publish)
        worker.failed.connect(on_failed)
        worker.finished.connect(finish);progress.show();worker.start()
        return worker
    def _active_workspace_workers(self):
        workers=[]
        if self.workspace_worker is not None and self.workspace_worker.isRunning():
            workers.append(self.workspace_worker)
        for w in list(getattr(self,'_retiring_workspace_workers',())):
            if w.isRunning():
                if w not in workers:workers.append(w)
            else:
                self._retiring_workspace_workers.remove(w)
        return workers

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
    def open_freehand(self, checked=False, *, prepared=None):
        dock = getattr(self, 'timeline_dock', None)
        if dock is not None and dock.is_playing:
            dock.stop_playback()
        if self.map_view.tool=='city':
            self.country_panel.mode.setCurrentIndex(self.country_panel.mode.findData('select'))
        try:
            if not self._is_editor_ready():raise ValueError('请等待地图加载')
            if prepared is None and self.editor.project.custom_features is None:
                return self.start_workspace_loading(unified=True)
            self._close_freehand()
            self.map_view.finish_stroke()
            self.freehand_dialog=FreehandDialog(self,prepared);self.freehand_dialog.show()
            self.tool_actions['cut'].setChecked(True)
            return self.freehand_dialog
        except ValueError as e:QMessageBox.warning(self,'无法绘制',str(e))
    def _refresh_editor_ui(self):
        d=getattr(self,'freehand_dialog',None)
        if d and not d.committing and (self.editor is not d.editor or (d.prepared is None and self.editor.project.custom_features is not d.snapshot)):d.close()
        super()._refresh_editor_ui()
    def closeEvent(self,e):
        active_workers=self._active_workspace_workers()
        if active_workers:
            self._closing=True
            for worker in active_workers:
                worker.cancel()
            if self.workspace_progress is not None:
                self.workspace_progress.setLabelText('正在取消，等待当前安全计算阶段结束…')
            self._workspace_close_pending=True
            e.ignore();return
        super().closeEvent(e)
        if e.isAccepted() or getattr(self,'_closing',False):
            if getattr(self,'timeline_dock',None):
                try:
                    self.timeline_dock.stop_playback()
                except RuntimeError:pass
            if getattr(self,'freehand_dialog',None):self.freehand_dialog.close()
            if getattr(self,'country_card',None):
                try:
                    self.country_card.hide()
                    self.country_card.close()
                    self.country_card.deleteLater()
                except RuntimeError:pass
                self.country_card=None
            if getattr(self,'lore_window',None):
                try:
                    self.lore_window._skip_close_prompt=True
                    self.lore_window.close()
                except RuntimeError:pass
        if e.isAccepted():
            self._close_progress_dialog(self.workspace_progress)
            self.workspace_progress=None;self.workspace_worker=None
            self.map_view.pan_cache.end()
            self.map_view.pan_cache.end_zoom(update=False)
            self.map_view.terrain.close()
            self.map_view.ocean.close()
            self.map_view.hydro.close()
            self.map_view.tile_engine.clear()
            self.map_view.political.label_timer.stop()
            self.map_view.political.reset({})
            self.map_view.lod.aggregation.stop()
            self.map_view.lod.coast_render.stop()
