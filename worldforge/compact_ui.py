"""UI entry organization only; editing semantics and existing actions retained."""
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QFileDialog,QMessageBox
from pathlib import Path

def setup_compact_ui(w):
    advanced=w.menuBar().addMenu('高级工具')
    w.geography_dock.setWindowTitle('历史 GIS 数据管理')
    advanced.addAction(w.geography_dock.toggleViewAction())
    advanced.addAction('地理覆盖诊断…', w._coverage_dialog)
    advanced.addAction(w.rename_feature)
    advanced.addSeparator()
    w.country_panel.raise_()
    relocate=QAction('重新定位基础数据…',w)
    advanced.addAction(relocate)
    def relink():
        from .relocation import relocate_project
        from .project import Editor
        project_path,_=QFileDialog.getOpenFileName(w,'选择原手绘项目或旧工作区（只读）','','JSON (*.json)')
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
    advanced.addAction(w.reference_dock.toggleViewAction())
    advanced.addSeparator()
    base = advanced.addMenu('基础地图图层')
    for action in (*w.layer_actions.values(), *w.context_actions.values()):
        base.addAction(action)
    from .interface import arrange
    arrange(w)
