"""Exit saving without activating/rebuilding inactive geography scenes."""
from pathlib import Path
from .runtime import documents
from PySide6.QtWidgets import QMessageBox,QFileDialog
from .storage import save_project,ProjectError

def save_workspace(window,key):
    ws=window.geographies[key]
    if key==window.active_geography:return window.save_project()
    path=ws.path
    if path is None:
        name,_=QFileDialog.getSaveFileName(window,'保存独立工作区：'+key,str(documents()/'worldforge-project.json'),'WorldForge JSON (*.json)')
        if not name:return False
        path=Path(name)
    path=Path(path).resolve()
    if not path.suffix:path=path.with_suffix('.json')
    if {path,path.with_name(path.name+'.bak')} & window._protected_paths:
        QMessageBox.critical(window,'无法保存','不能覆盖原始地图数据');return False
    same=ws.path is not None and path==Path(ws.path).resolve()
    overwrite=False
    if path.exists() and not same:
        answer=QMessageBox.question(window,'确认覆盖',f'{path.name} 已存在，是否覆盖并保留备份？',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if answer!=QMessageBox.StandardButton.Yes:return False
        overwrite=True
    try:
        window.statusBar().showMessage('正在保存工作区：'+key)
        token=save_project(path,ws.editor.project,expected_token=ws.token if same else None,overwrite=overwrite)
    except (ProjectError,OSError) as exc:
        QMessageBox.critical(window,'项目保存失败',str(exc));return False
    ws.path=path;ws.token=token;ws.editor.mark_saved();return True

def confirm_exit(window):
    if hasattr(window, '_has_lore_unsaved_draft') and window._has_lore_unsaved_draft():
        if not window._resolve_lore_drafts_before_save():
            return False
    window._remember_geography()
    dirty=[key for key,ws in window.geographies.items() if ws.editor.dirty]
    if not dirty:return True
    answer=QMessageBox.question(window,'退出前保存','以下独立工作区有未保存修改：\n'+ '\n'.join('普通地图' if key=='modern' else getattr(window.geographies[key].editor.project.dataset,'name',key) for key in dirty)+'\n\n保存全部、放弃本次未保存修改，或取消退出？',
        QMessageBox.StandardButton.Save|QMessageBox.StandardButton.Discard|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)
    if answer==QMessageBox.StandardButton.Cancel:return False
    if answer==QMessageBox.StandardButton.Discard:return True
    return window.save_project() if len(window.geographies)>1 or getattr(window,'container_path',None) else all(save_workspace(window,key) for key in dirty)
