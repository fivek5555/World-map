"""UI entry organization only; editing semantics and existing actions retained."""
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QFileDialog,QMessageBox
from pathlib import Path

def setup_compact_ui(w):
    advanced=w.menuBar().addMenu('高级工具')
    for action in list(w.menuBar().actions()):
        if action.text() in ('参考图层','历史边界提取','批量历史提取','地理图层显示'):
            w.menuBar().removeAction(action);advanced.addMenu(action.menu())
    w.reference_dock.hide()
    advanced.addAction(w.geography_dock.toggleViewAction())
    w.country_panel.raise_()
    relocate=QAction('重新定位 schema 7 基础数据…',w)
    advanced.addAction(relocate)
    def relink():
        from .relocation import relocate_project
        from .project import Editor
        project_path,_=QFileDialog.getOpenFileName(w,'选择原 schema 7 存档或双状态容器（不改写）','','JSON (*.json)')
        if not project_path:return
        source,_=QFileDialog.getOpenFileName(w,'选择基础数据（必须完整指纹匹配）','','GeoJSON (*.geojson *.json)')
        if not source:return
        try:
            import json
            if json.loads(Path(project_path).read_bytes()).get('format')=='WorldForgeWorkspaceContainer':
                w.open_unified(project_path,True,source=Path(source))
                return
            project=relocate_project(Path(project_path),Path(source))
            from .unified import check_source
            check_source(w,project)
            existing=w.geographies.get(project.dataset.dataset_id)
            if existing is not None and existing.editor is not w.editor and existing.editor.dirty:
                raise ValueError('对应数据集的另一工作区含未保存编辑；请先处理该工作区，不会覆盖')
            if not w._confirm_unsaved():return
            editor=Editor(project,(f.feature_id for f in project.custom_features));editor.mark_unsaved()
            w._protected_paths.add(Path(project_path).resolve())
            w.install_unified(editor)
            w.statusBar().showMessage('来源已验证并在内存重新关联；原存档未修改，请另存为新文件。')
        except (ValueError,OSError,KeyError,TypeError,AttributeError) as exc:QMessageBox.warning(w,'无法关联数据源',str(exc))
    relocate.triggered.connect(relink)
    from .interface import arrange
    arrange(w, advanced)
