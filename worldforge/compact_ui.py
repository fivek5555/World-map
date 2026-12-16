"""UI entry organization only; editing semantics and existing actions retained."""
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QFileDialog,QMessageBox,QToolBar
from pathlib import Path

def setup_compact_ui(w):
    advanced=w.menuBar().addMenu('高级工具')
    for action in list(w.menuBar().actions()):
        if action.text() in ('参考图层','历史边界提取','批量历史提取'):
            w.menuBar().removeAction(action);advanced.addMenu(action.menu())
    w.reference_dock.hide()
    advanced.addAction(w.geography_dock.toggleViewAction())
    w.country_panel.raise_()
    bar=w.addToolBar('常用操作')
    select=QAction('选择地块',w)
    select.triggered.connect(lambda:(w._close_freehand(),w.country_panel.mode.setCurrentIndex(0)))
    bar.addAction(select)
    for toolbar in w.findChildren(QToolBar):
        if toolbar.windowTitle()=='自由边界':
            for action in toolbar.actions():bar.addAction(action)
            toolbar.hide()
        elif toolbar.windowTitle()=='编辑单位':
            toolbar.hide();advanced.addAction(toolbar.toggleViewAction())
    assign=QAction('划归国家',w);assign.triggered.connect(w.assign_selected);bar.addAction(assign)
    bar.addAction(w.project_actions['save']);bar.addAction(w.export_action)
    relocate=QAction('重新定位 schema 7 基础数据…',w)
    advanced.addAction(relocate)
    def relink():
        from .relocation import relocate_project
        from .project import Editor
        project_path,_=QFileDialog.getOpenFileName(w,'选择原schema 7存档（不改写）','','JSON (*.json)')
        if not project_path:return
        source,_=QFileDialog.getOpenFileName(w,'选择基础数据（必须完整指纹匹配）','','GeoJSON (*.geojson *.json)')
        if not source:return
        try:
            project=relocate_project(Path(project_path),Path(source))
            existing=w.geographies.get(project.dataset.dataset_id)
            if existing is not None and existing.editor is not w.editor and existing.editor.dirty:
                raise ValueError('对应数据集的另一工作区含未保存编辑；请先处理该工作区，不会覆盖')
            if not w._confirm_unsaved():return
            editor=Editor(project,(f.feature_id for f in project.custom_features));editor.mark_unsaved()
            w._close_freehand();w._activate_user_project(project,editor)
            w.statusBar().showMessage('来源已验证并在内存重新关联；原存档未修改，请另存为新文件。')
        except (ValueError,OSError) as exc:QMessageBox.warning(w,'无法关联数据源',str(exc))
    relocate.triggered.connect(relink)
