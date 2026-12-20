"""Single save/open entry over independently retained project states."""
import json
from pathlib import Path
from .runtime import documents
from dataclasses import replace
from PySide6.QtWidgets import QFileDialog,QMessageBox
from . import workspace_container as container
from .project import Editor
from .storage import ProjectError
from .geography_ui import GeographyWorkspace
from .custom_geography import user_dataset

def save_container(window,path=None,save_as=False):
    window.map_view.finish_stroke();window._remember_geography()
    if path is None and not save_as:path=getattr(window,'container_path',None)
    if path is None:
        name,_=QFileDialog.getSaveFileName(window,'另存统一项目容器（保留独立状态）',str(documents()/'worldforge-workspaces.json'),'JSON (*.json)')
        if not name:return False
        path=Path(name)
    path=Path(path).resolve()
    if not path.suffix:path=path.with_suffix('.json')
    protected=set(window._protected_paths)
    for ws in window.geographies.values():
        if ws.path:protected.add(Path(ws.path).resolve())
    if path in protected or path.with_name(path.name+'.bak') in protected:
        QMessageBox.critical(window,'无法保存','不能覆盖原有单项目或原始数据，请另存新容器');return False
    same=path==getattr(window,'container_path',None)
    try:
        window.statusBar().showMessage('正在序列化全部独立状态并原子写入统一容器…')
        for ws in window.geographies.values():ws.editor._ensure_idle()
        token=container.save(path,{key:ws.editor.project for key,ws in window.geographies.items()},window.active_geography,getattr(window,'container_token',None) if same else None)
    except (ProjectError,OSError) as exc:
        QMessageBox.critical(window,'统一项目保存失败',str(exc));return False
    window.container_path=path;window.container_token=token
    for ws in window.geographies.values():ws.editor.mark_saved()
    window._refresh_editor_ui();window.statusBar().showMessage('统一项目已保存：'+path.name);return True

def open_container(window,path):
    path=Path(path).resolve()
    def prepare():
        raw=path.read_bytes();states,active=container.decode(raw);workspaces={}
        for key,p in states.items():
            p.reference_layers=[replace(layer,image_path=str((path.parent/layer.image_path).resolve())) for layer in p.reference_layers]
            if p.custom_features is not None:
                if key!=p.dataset.dataset_id:raise ProjectError('自定义工作区标识不一致')
                features=p.custom_features;dataset=user_dataset(p)
            else:
                old=window.geographies.get(key)
                if old is None or old.editor.project.dataset!=p.dataset:raise ProjectError('请先加载容器所需的准确地理数据集：'+key)
                features=old.features;dataset=old.dataset
                ids=set(f.feature_id for f in features)
                if not set(p.ownership)<=ids:raise ProjectError('源地块ID不匹配')
                from .regions import validate_regions
                validate_regions(p.regions.values(),p.dataset,ids)
                if p.geography_metadata!=old.editor.project.geography_metadata:raise ProjectError('历史地理范围或来源不匹配')
            editor=Editor(p,(f.feature_id for f in features));workspaces[key]=GeographyWorkspace(features,editor,dataset=dataset,enabled=True)
        import hashlib
        return workspaces,active,hashlib.sha256(raw).hexdigest()
    try:
        workspaces,active,token=prepare() # Validate all states before changing anything.
        if not window._confirm_geography_workspaces():return False
        import hashlib
        if hashlib.sha256(path.read_bytes()).hexdigest()!=token:
            workspaces,active,token=prepare() # Saving may have changed the selected container.
    except (ProjectError,OSError,ValueError) as exc:
        QMessageBox.critical(window,'统一项目读取失败',str(exc));return False
    window._close_freehand();window.geographies=workspaces;window.active_geography=None
    window.geography_selector.blockSignals(True);window.geography_selector.clear()
    for key in workspaces:window.geography_selector.addItem(key,key)
    window.geography_selector.blockSignals(False)
    window.container_path=path if path.suffix.lower()=='.json' else None
    window.container_token=token if window.container_path else None
    if window.container_path is None:
        for ws in workspaces.values():ws.editor.mark_unsaved()
    window.activate_geography(active);return True
