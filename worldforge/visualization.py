"""Display controls and map-only PNG export dialogs; no project mutations."""
from .framing import scope_controls, resolution
from .print_engine import estimate, dimensions
from .atlas import Layout, source_rect

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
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
        note=QLabel('按地图比例导出当前图层，不含编辑标记。')
        note.setWordWrap(True)
        layout.addRow(note)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)
        update()


class VisualizationMixin:
    def _setup_visualization(self):
        self.display_selector=QComboBox()
        self.display_selector.addItem('自动地图显示','automatic')
        self.display_selector.addItem('行政区地图','administrative')
        self.display_selector.addItem('政治地图','political')
        self.display_selector.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.display_selector.addItem('阵营地图','faction')
        self.display_selector.currentIndexChanged.connect(self._display_changed)
        self.map_view.display_error.connect(self._display_error)
        self.map_view.display_mode_changed.connect(self._sync_display_selector)
        # Persist all legacy modes; only the visibility switch is exposed.
        self.label_selector=QComboBox(self)
        self.label_selector.hide()
        for mode in ('fixed','hidden','automatic','always'):
            self.label_selector.addItem(mode,mode)
        self.label_selector.currentIndexChanged.connect(self._label_mode_changed)
        from .work_manager import manage
        self.export_action = QAction('导出地图 PNG…', self)
        self.export_action.triggered.connect(self._export_dialog)
        self.works_action = QAction('地图作品…', self)
        self.works_action.triggered.connect(lambda: manage(self))
        self.lore_action = QAction('世界观', self)
        self.lore_action.setToolTip('打开架空历史世界观档案窗口')
        self.lore_action.triggered.connect(lambda: self.open_lore_window())
        self.timeline_action = QAction('时间轴', self)
        self.timeline_action.setCheckable(True)
        self.timeline_action.setShortcut(QKeySequence('Ctrl+T'))
        self.timeline_action.setToolTip('显示或收起底部时间轴工作条（Ctrl+T）')
        self.timeline_action.toggled.connect(self._toggle_timeline_dock)
        self.timeline_prev_action = QAction('上一时间节点', self)
        self.timeline_prev_action.setShortcut(QKeySequence('Alt+Left'))
        self.timeline_prev_action.triggered.connect(lambda: self._step_timeline(-1))
        self.addAction(self.timeline_prev_action)
        self.timeline_next_action = QAction('下一时间节点', self)
        self.timeline_next_action.setShortcut(QKeySequence('Alt+Right'))
        self.timeline_next_action.triggered.connect(lambda: self._step_timeline(1))
        self.addAction(self.timeline_next_action)

    def _toggle_timeline_dock(self, visible):
        dock = getattr(self, 'timeline_dock', None)
        if dock is not None and dock.isVisible() != bool(visible):
            dock.setVisible(bool(visible))

    def _step_timeline(self, delta):
        dock = getattr(self, 'timeline_dock', None)
        if dock is not None:
            dock.step_frame(delta)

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
