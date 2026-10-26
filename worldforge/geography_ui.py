"""One editable geography per workspace; inactive workspaces retain their history.

The map's legacy ADM1 graphics slot is the editable slot, not a claim about the
administrative level. No historical geometry is mixed with modern ADM1 geometry.
"""
from dataclasses import dataclass
import json
from pathlib import Path

from PySide6.QtCore import Qt, QRectF
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QDockWidget, QFileDialog, QFormLayout, QInputDialog, QLabel, QLineEdit,
    QMessageBox, QPushButton, QSizePolicy, QSpinBox, QVBoxLayout, QWidget)

from .historical import HistoricalRef, coverage_report, source_digest
from .project import Editor, Project, TerritoryStyle


@dataclass
class GeographyWorkspace:
    features: tuple
    editor: Editor
    path: Path | None = None
    token: str | None = None
    dataset: object = None
    enabled: bool = False
    formal: bool = False


class GeographyMixin:
    def _setup_geography(self):
        self.geographies = {}
        self.active_geography = None
        dock = QDockWidget('地理数据 / 独立编辑工作区', self)
        body = QWidget()
        layout = QVBoxLayout(body)
        self.geography_selector = QComboBox()
        self.geography_selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.geography_selector.setMinimumContentsLength(12)
        layout.addWidget(self.geography_selector)
        self.geography_info = QLabel('现代行政区正在加载…')
        self.geography_info.setWordWrap(True)
        self.geography_info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.geography_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.geography_info)
        for text, callback in [('导入 GeoJSON / Shapefile…', self._import_geography_dialog),
                               ('加载历史数据清单…', self._load_geography_dialog),
                               ('加载本地 1914 测试案例（部分覆盖）', self._load_1914_case),
                               ('定位当前历史数据集', self.zoom_to_geography),
                               ('覆盖与重叠报告…', self._coverage_dialog)]:
            button = QPushButton(text)
            button.clicked.connect(callback)
            layout.addWidget(button)
        self.geography_visible = QCheckBox('显示当前可编辑地理图层')
        self.geography_visible.setChecked(True)
        self.geography_visible.toggled.connect(lambda value: self.layer_actions['ADM1'].setChecked(value))
        self.layer_actions['ADM1'].toggled.connect(self.geography_visible.setChecked)
        layout.addWidget(self.geography_visible)
        note = QLabel('每个数据集为独立项目工作区，切换保留未保存修改及撤销记录。\n'
                      '各工作区须分别保存。历史模式只编辑历史地块，现代 ADM0/ADM1 可作为只读参考底图。')
        note.setWordWrap(True)
        note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(note)
        dock.setWidget(body)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)
        self.tabifyDockWidget(self.country_panel, dock)
        self.country_panel.raise_()
        self.geography_selector.currentIndexChanged.connect(self._geography_selected)

    def zoom_to_geography(self):
        ref = self.editor.project.dataset
        if isinstance(ref, HistoricalRef):
            west, south, east, north = ref.bounds
            rect = QRectF(west, -north, east-west, north-south)
            self.map_view.finish_stroke()
            self.map_view.fitInView(rect.adjusted(-.5,-.5,.5,.5), Qt.AspectRatioMode.KeepAspectRatio)
            self.map_view.political.update_labels()
        else:
            self.map_view.fit_world()

    def _remember_geography(self):
        if self.active_geography in self.geographies:
            workspace = self.geographies[self.active_geography]
            workspace.editor = self.editor
            workspace.path = self.project_path
            workspace.token = self._file_token

    def _register_modern_geography(self, features):
        self.geographies['modern'] = GeographyWorkspace(tuple(features), self.editor)
        self.active_geography = 'modern'
        self.geography_selector.blockSignals(True)
        self.geography_selector.addItem('现代行政区 · Natural Earth ADM1', 'modern')
        self.geography_selector.setCurrentIndex(0)
        self.geography_selector.blockSignals(False)
        self._update_geography_info()

    def activate_geography(self, key):
        if key not in self.geographies:
            raise ValueError('地理数据集尚未加载，请先导入真实边界文件')
        if key == self.active_geography:
            return
        if self.worker and self.worker.isRunning():
            raise ValueError('请等待现代数据读取完成后切换')
        if not self._is_map_ready() and self.active_geography is not None:
            raise ValueError('请等待图层构建完成后切换')
        self.map_view.finish_stroke()
        self._remember_geography()
        self.map_view.cancel_selection()
        workspace = self.geographies[key]
        self.active_geography = key
        self.editor = workspace.editor
        self.project_path, self._file_token = workspace.path, workspace.token
        self.map_view.add_layer('ADM1', workspace.features, TerritoryStyle(self.editor))
        self.map_view.set_political_project(self.editor.project)
        self.layer_actions['ADM1'].setChecked(True)
        self.map_view.set_layer_visible('ADM1', True)
        # Reference maps are opt-in when historical boundaries are active.
        self.layer_actions['ADM0'].setChecked(key == 'modern')
        self.geography_selector.blockSignals(True)
        self.geography_selector.setCurrentIndex(self.geography_selector.findData(key))
        self.geography_selector.blockSignals(False)
        self._update_geography_info()
        self._refresh_editor_ui()
        self._selection_changed(None)

    def _geography_selected(self):
        try:
            self.activate_geography(self.geography_selector.currentData())
        except ValueError as exc:
            self.geography_selector.blockSignals(True)
            self.geography_selector.setCurrentIndex(self.geography_selector.findData(self.active_geography))
            self.geography_selector.blockSignals(False)
            QMessageBox.warning(self, '无法切换地理数据', str(exc))

    def _load_geography_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, '加载历史地理数据清单', '', '数据清单 (*.json)')
        if path:
            try:
                self.load_historical_dataset(path)
            except ValueError as exc:
                QMessageBox.critical(self, '历史数据加载失败', str(exc))

    def _import_geography_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, '导入真实历史多边形', '', '地理数据 (*.geojson *.json *.shp)')
        if not path:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('历史数据来源与字段映射')
        form = QFormLayout(dialog)
        fields = {}
        defaults = {'dataset_id': 'local-history', 'display_name': '', 'geographic_scope': '',
                    'admin_level': 'states', 'source': '', 'license': '',
                    'version': '', 'id_field': 'OBJECTID', 'name_field': 'STAAT_NAME',
                    'parent_field': '', 'crs': '', 'encoding': ''}
        for key, default in defaults.items():
            field = QLineEdit(default)
            form.addRow(key, field)
            fields[key] = field
        year = QSpinBox()
        year.setRange(-10000, 10000)
        year.setValue(1914)
        form.addRow('year', year)
        editable = QCheckBox('可用于该范围内的编辑（导入后仍需明确启用）')
        form.addRow(editable)
        note = QLabel('GeoJSON 无 CRS 声明时按 RFC 7946 使用 WGS84；Shapefile 必须带 .prj。\n'
                      'id_field 可用 $id 读取 GeoJSON 顶层 ID。许可填写原文或明确条款链接。')
        note.setWordWrap(True)
        form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name, _ = QFileDialog.getSaveFileName(self, '保存新的历史数据清单（不覆盖现有文件）', '', 'JSON (*.json)')
        if not name:
            return
        target = Path(name)
        if not target.suffix:
            target = target.with_suffix('.json')
        created = False
        try:
            metadata = {k: field.text().strip() for k, field in fields.items() if field.text().strip()}
            metadata.update(year=year.value(), file=str(Path(path).resolve()), sha256=source_digest(path),
                            editable=editable.isChecked(), status='experimental',
                            name=metadata.get('display_name', ''), level=metadata.get('admin_level', ''))
            with target.open('x', encoding='utf-8') as stream:
                json.dump(metadata, stream, ensure_ascii=False, indent=2)
            created = True
            self.load_historical_dataset(target)
        except (ValueError, OSError) as exc:
            if created:
                target.unlink(missing_ok=True)
            QMessageBox.critical(self, '导入失败', str(exc))

    def _coverage_dialog(self):
        workspace = self.geographies.get(self.active_geography)
        if not workspace:
            return
        reference = self.geographies.get('modern') if self.active_geography != 'modern' else None
        report = coverage_report(workspace.features, reference.features if reference else None)
        dialog = QMessageBox(self)
        dialog.setWindowTitle('地理覆盖诊断（不自动修改边界）')
        dialog.setText(f"要素：{report['feature_count']}；同层正面积重叠：{len(report['overlaps'])}；"
                       f"合并后内环：{report['internal_holes']}。\n{report['gap_status']}\n"
                       '详情中的现代对比仅报告年代差异，不补齐历史版图。')
        dialog.setDetailedText(json.dumps(report, ensure_ascii=False, indent=2))
        dialog.exec()

    def _confirm_geography_workspaces(self):
        self._remember_geography()
        original = self.active_geography
        dirty_keys = [key for key, workspace in self.geographies.items() if workspace.editor.dirty]
        for key in dirty_keys:
            self.activate_geography(key)
            if not self._confirm_unsaved():
                return False
        if original is not None:
            self.activate_geography(original)
        return True
