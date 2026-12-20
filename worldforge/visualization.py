"""Display controls and map-only PNG export dialogs; no project mutations."""
from .framing import scope_controls, resolution
from .print_engine import estimate, dimensions
from .atlas import Layout, source_rect

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QComboBox,QDialog,QDialogButtonBox,QFormLayout,
                              QLabel,QMessageBox)


class ExportDialog(QDialog):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setWindowTitle('导出地图 PNG')
        layout=QFormLayout(self)
        self.spec = Layout()
        view = parent.map_view
        def update(edge=None):
            if edge is not None:
                self.spec.width = edge
            self.rect = source_rect(view,self.spec.scope,self.spec.bounds)
            try:
                self.info.setText(estimate(dimensions(self.rect,self.spec.width)))
                buttons.button(QDialogButtonBox.Ok).setEnabled(True)
            except ValueError as exc:
                self.info.setText(str(exc))
                buttons.button(QDialogButtonBox.Ok).setEnabled(False)
        scope_controls(layout,self,view,self.spec,update)
        resolution(layout,self.spec.width,update)
        self.info = QLabel()
        layout.addRow(self.info)
        note=QLabel('长边固定，短边按地图比例计算。\n不包含工具栏、侧栏、状态栏和选中高亮。\n阵营地图按当前显示设置导出阵营色、边界和名称。\n海洋深浅与地形阴影沿用当前开关和强度。\n河流与湖泊按导出范围和图层开关显示。\n城市仅导出可见层级的首都和重要城市，遵循图层开关。')
        note.setWordWrap(True)
        layout.addRow(note)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)
        update()


class VisualizationMixin:
    def _setup_visualization(self):
        toolbar=self.addToolBar('地图显示')
        toolbar.setMovable(False)

        self.display_selector=QComboBox()
        self.display_selector.addItem('自动地图显示','automatic')
        self.display_selector.addItem('行政区地图','administrative')
        self.display_selector.addItem('政治地图','political')
        self.display_selector.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.display_selector.addItem('阵营地图','faction')
        self.display_selector.currentIndexChanged.connect(self._display_changed)
        self.map_view.display_error.connect(self._display_error)
        self.map_view.display_mode_changed.connect(self._sync_display_selector)
        toolbar.addWidget(QLabel('国名：'))
        self.label_selector=QComboBox()
        self.label_selector.addItem('自动显示','automatic')
        self.label_selector.addItem('始终显示','always')
        self.label_selector.addItem('固定在地图 (HOI4)','fixed')
        self.label_selector.addItem('隐藏国名','hidden')
        self.label_selector.setToolTip('自动/始终按视口重排；固定在地图 (HOI4) 将国名焊死在领土地理坐标上随地图平移缩放。')
        self.label_selector.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        toolbar.addWidget(self.label_selector)
        self.label_selector.currentIndexChanged.connect(self._label_mode_changed)
        menu=self.menuBar().addMenu('导出')
        self.export_action=QAction('导出地图 PNG…',self)
        self.export_action.triggered.connect(self._export_dialog)
        menu.addAction(self.export_action)
        from .atlas_ui import open_layout
        menu.addSeparator()
        from .work_manager import manage
        self.works_action = menu.addAction('地图作品…',lambda:manage(self))
        menu.addAction('地图作品排版…',lambda:open_layout(self))
        menu.addAction('导出地图作品 PNG…',lambda:open_layout(self,direct=True))

    def _display_changed(self):
        self.map_view.set_display_mode(self.display_selector.currentData())

    def _label_mode_changed(self):
        self.map_view.political.set_label_mode(self.label_selector.currentData())

    def _sync_display_selector(self,mode):
        self.display_selector.blockSignals(True)
        self.display_selector.setCurrentIndex(self.display_selector.findData(mode))
        self.display_selector.blockSignals(False)

    def _display_error(self,message):
        self.display_selector.blockSignals(True)
        self.display_selector.setCurrentIndex(self.display_selector.findData('administrative'))
        self.display_selector.blockSignals(False)
        self.statusBar().showMessage(message+'；已切回行政区地图')
        if not getattr(self,'smoke_test',False):
            QMessageBox.warning(self,'政治地图无法生成',message+'\n已切回行政区地图，编辑数据未丢失。')

    def _export_dialog(self):
        from .export_task import export_png
        dialog = ExportDialog(self)
        if dialog.exec()==QDialog.DialogCode.Accepted:
            export_png(self,dialog.rect,dialog.spec.width,scope=dialog.spec.scope)
        dialog.deleteLater()
