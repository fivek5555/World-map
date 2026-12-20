"""Compatibility controls for images embedded by reference in older projects."""
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDockWidget, QFileDialog,
    QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSlider,
    QVBoxLayout, QWidget)

from .reference_view import read_reference_image


class ReferenceMixin:
    def _setup_references(self):
        self._reference_snapshot = None
        dock = QDockWidget('旧存档参考图片', self)
        self.reference_dock = dock
        body = QWidget()
        layout = QVBoxLayout(body)
        self.reference_list = QListWidget()
        self.reference_list.setMinimumWidth(240)
        layout.addWidget(self.reference_list)
        self.reference_status = QLabel('当前项目没有参考图片')
        self.reference_status.setWordWrap(True)
        layout.addWidget(self.reference_status)
        self.reference_visible = QCheckBox('显示所选参考层')
        layout.addWidget(self.reference_visible)
        self.reference_opacity = QSlider(Qt.Orientation.Horizontal)
        self.reference_opacity.setRange(0, 100)
        layout.addWidget(QLabel('不透明度'))
        layout.addWidget(self.reference_opacity)
        self.reference_stack = QComboBox()
        self.reference_stack.addItem('在地块与政治边界上方', 'above')
        self.reference_stack.addItem('在地块下方、底图上方', 'below')
        layout.addWidget(self.reference_stack)
        self.reference_controls = []
        for text, callback in [('定位所选参考图', self.zoom_to_reference),
                               ('重新定位缺失图片…', self.relink_reference_dialog),
                               ('刷新图片状态', lambda: self.refresh_references(force=True))]:
            button = QPushButton(text)
            self.reference_controls.append(button)
            button.clicked.connect(callback)
            layout.addWidget(button)
        dock.setWidget(body)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        self.reference_list.currentRowChanged.connect(self._reference_selected)
        self.reference_visible.toggled.connect(lambda value: self.change_reference(visible=value))
        self.reference_opacity.valueChanged.connect(self._opacity_preview)
        self.reference_opacity.sliderReleased.connect(lambda: self.change_reference(opacity=self.reference_opacity.value()/100))
        # Keyboard changes have no sliderReleased signal.
        self.reference_stack.currentIndexChanged.connect(lambda: self.change_reference(stack=self.reference_stack.currentData()))
        self.refresh_references()

    def selected_reference(self):
        item = self.reference_list.currentItem()
        key = item.data(Qt.ItemDataRole.UserRole) if item else None
        return next((r for r in self.editor.project.reference_layers if r.layer_id == key), None)

    def refresh_references(self, *, force=False):
        if not hasattr(self, 'reference_list'):
            return
        snapshot = (id(self.editor), tuple(self.editor.project.reference_layers))
        if not force and snapshot == self._reference_snapshot:
            return
        changed_editor = self._reference_snapshot is None or self._reference_snapshot[0] != snapshot[0]
        self._reference_snapshot = snapshot
        selected = self.selected_reference()
        self.map_view.references.sync(self.editor.project.reference_layers, reload=force or changed_editor)
        self._protected_paths.update(self.map_view.references.source_paths)
        self.reference_list.blockSignals(True)
        self.reference_list.clear()
        row = 0
        for index, layer in enumerate(self.editor.project.reference_layers):
            item = QListWidgetItem(f'{layer.name} · {layer.year}')
            item.setData(Qt.ItemDataRole.UserRole, layer.layer_id)
            item.setToolTip(f'{layer.image_path}\n{self.map_view.references.status.get(layer.layer_id, "")}')
            self.reference_list.addItem(item)
            if selected and layer.layer_id == selected.layer_id:
                row = index
        self.reference_list.setCurrentRow(row if self.reference_list.count() else -1)
        self.reference_list.blockSignals(False)
        self._reference_selected()

    def _reference_selected(self):
        layer = self.selected_reference()
        for button in self.reference_controls:
            button.setEnabled(layer is not None)
        self.reference_controls[0].setEnabled(bool(layer and layer.layer_id in self.map_view.references.items))
        for widget in (self.reference_visible, self.reference_opacity, self.reference_stack):
            widget.blockSignals(True)
            widget.setEnabled(layer is not None)
        if layer:
            self.reference_visible.setChecked(layer.visible)
            self.reference_opacity.setValue(round(layer.opacity*100))
            self.reference_stack.setCurrentIndex(self.reference_stack.findData(layer.stack))
            self.reference_status.setText(f'{layer.name} · {layer.year}\n{self.map_view.references.status.get(layer.layer_id, "")}\n{layer.image_path}')
        else:
            self.reference_status.setText('当前项目没有参考图片')
        for widget in (self.reference_visible, self.reference_opacity, self.reference_stack):
            widget.blockSignals(False)

    def replace_reference(self, layer):
        self.map_view.finish_stroke()
        layers = [layer if r.layer_id == layer.layer_id else r for r in self.editor.project.reference_layers]
        self._apply_edit(self.editor.set_reference_layers(layers))

    def change_reference(self, **values):
        layer = self.selected_reference()
        if layer:
            self.replace_reference(replace(layer, **values))

    def _opacity_preview(self, value):
        layer = self.selected_reference()
        if layer:
            item = self.map_view.references.items.get(layer.layer_id)
            if item:
                item.setOpacity(value/100)
            if not self.reference_opacity.isSliderDown():
                self.change_reference(opacity=value/100)

    def zoom_to_reference(self):
        layer = self.selected_reference()
        item = self.map_view.references.items.get(layer.layer_id) if layer else None
        if item is not None and layer.transform:
            self.map_view.cancel_stroke()
            self.map_view.fitInView(item.sceneBoundingRect(), Qt.AspectRatioMode.KeepAspectRatio)
            self.map_view.political.update_labels()

    def relink_reference_dialog(self):
        layer = self.selected_reference()
        if not layer:
            return
        path, _ = QFileDialog.getOpenFileName(self, '重新定位参考图片', '', '图片 (*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp)')
        if not path:
            return
        try:
            self.relink_reference(layer.layer_id, path)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, '无法重新定位', str(exc))

    def relink_reference(self, layer_id, path):
        layer = next(r for r in self.editor.project.reference_layers if r.layer_id == layer_id)
        image, digest = read_reference_image(path)
        if digest != layer.image_sha256 or (image.width(), image.height()) != (layer.width, layer.height):
            raise ValueError('所选图片不是原图（SHA256或尺寸不同）；请重新选择保存时使用的原图')
        self.replace_reference(replace(layer, image_path=str(Path(path).resolve())))
