"""Historical raster import, control-point editing and passive layer management."""
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDockWidget, QFileDialog,
    QFormLayout, QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSlider, QSpinBox,
    QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .georeferencing import ControlPoint, ReferenceLayer, fit_affine, validate_reference
from .reference_view import read_reference_image


class ImagePointView(QGraphicsView):
    pixel_clicked = Signal(float, float)

    def __init__(self, image, parent=None):
        super().__init__(parent)
        from PySide6.QtGui import QPixmap
        self.setScene(QGraphicsScene(self))
        self.image = image
        self.scene().addPixmap(QPixmap.fromImage(image))
        self.setSceneRect(0, 0, image.width(), image.height())
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.markers = []
        self._press = None

    def showEvent(self, event):
        super().showEvent(event)
        if not hasattr(self, '_fitted'):
            self.fit_image()
            self._fitted = True

    def fit_image(self):
        self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def wheelEvent(self, event):
        factor = 1.2 if event.angleDelta().y() > 0 else 1/1.2
        if 0.01 < self.transform().m11()*factor < 100:
            self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
            self.scale(factor, factor)
        event.accept()

    def mousePressEvent(self, event):
        self._press = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if (event.button() == Qt.MouseButton.LeftButton and self._press is not None
                and (event.position().toPoint()-self._press).manhattanLength() < 4):
            p = self.mapToScene(event.position().toPoint())
            if self.sceneRect().contains(p):
                self.pixel_clicked.emit(p.x(), p.y())
        self._press = None

    def drawForeground(self, painter, rect):
        # Markers are drawn in screen units and never enter the saved image.
        for index, point in enumerate(self.markers, 1):
            position = self.viewportTransform().map(point)
            painter.save()
            painter.resetTransform()
            painter.setPen(QPen(QColor('#e53935'), 2))
            painter.drawEllipse(position, 5, 5)
            painter.drawText(position+QPointF(7, -7 if position.y() > 18 else 15), str(index))
            painter.restore()


class RegistrationDialog(QDialog):
    def __init__(self, window, layer):
        super().__init__(window)
        self.window = window
        self.editor = window.editor
        self.layer_id = layer.layer_id
        self.pick_row = None
        self._consume_release = False
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle('历史地图配准 — 点图片，再到主地图选对应位置')
        self.resize(880, 650)
        image, digest = read_reference_image(layer.image_path)
        if digest != layer.image_sha256:
            raise ValueError('图片内容已改变，请先重新定位图片')
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit(layer.name)
        self.year = QSpinBox()
        self.year.setRange(-10000, 10000)
        self.year.setValue(layer.year)
        form.addRow('图层名称', self.name)
        form.addRow('参考年份', self.year)
        layout.addLayout(form)
        note = QLabel('添加：单击图片，再点击“在主地图定位所选点”并到主地图单击对应位置；也可直接填写经纬度。\n'
            '修改：编辑表格；删除：选中行后删除。至少3组不共线点，推荐4组以上并覆盖全图。\n'
            '像素原点为左上角，向右/下为正；经纬度使用 WGS84 十进制度（东/北为正）。')
        note.setWordWrap(True)
        layout.addWidget(note)
        splitter = QSplitter(Qt.Orientation.Vertical)
        self.preview = ImagePointView(image)
        splitter.addWidget(self.preview)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(['像素 X', '像素 Y', '经度', '纬度', '残差（度）'])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        splitter.addWidget(self.table)
        splitter.setSizes([300, 180])
        layout.addWidget(splitter)
        self.message = QLabel('未配准图片不会叠加。仿射只能拟合平移、旋转、缩放和剪切；不能纠正复杂投影或纸张局部变形。')
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        row = QHBoxLayout()
        for text, callback in [('添加空行', lambda: self.add_point()),
                               ('删除所选点', self.delete_points),
                               ('在主地图定位所选点', self.arm_map_pick),
                               ('适合图片', self.preview.fit_image),
                               ('计算并应用', self.apply_registration),
                               ('关闭', self.close)]:
            button = QPushButton(text)
            button.clicked.connect(callback)
            row.addWidget(button)
        layout.addLayout(row)
        for p in layer.control_points:
            self.add_point(p.pixel_x, p.pixel_y, p.longitude, p.latitude)
        self.preview.pixel_clicked.connect(self.add_point)
        self.table.itemChanged.connect(self.points_changed)
        self.window.map_view.viewport().installEventFilter(self)
        self.window.map_view.installEventFilter(self)

    def add_point(self, x=None, y=None, lon=None, lat=None):
        row = self.table.rowCount()
        self.table.insertRow(row)
        for col, value in enumerate((x, y, lon, lat, None)):
            item = QTableWidgetItem('' if value is None else f'{value:.8f}')
            if col == 4:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, col, item)
        self.table.selectRow(row)
        self.points_changed()

    def points_changed(self):
        self.preview.markers = []
        for row in range(self.table.rowCount()):
            try:
                self.preview.markers.append(QPointF(float(self.table.item(row, 0).text()), float(self.table.item(row, 1).text())))
            except (ValueError, AttributeError):
                continue
        self.preview.viewport().update()

    def delete_points(self):
        self.pick_row = None
        for row in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(row)
        self.points_changed()

    def arm_map_pick(self):
        row = self.table.currentRow()
        if row < 0:
            self.message.setText('请先单击图片添加一个点，或选择表格中的行')
            return
        self.window.map_view.cancel_stroke()
        self.pick_row = row
        self.message.setText(f'请在主地图单击第 {row+1} 点对应位置；中键可平移，滚轮可缩放。Esc取消定位。')
        self.hide()
        self.window.statusBar().showMessage(f'定位控制点 {row+1}：在主地图单击对应位置；Esc取消')
        self.window.raise_()
        self.window.map_view.setFocus()

    def eventFilter(self, watched, event):
        if watched in (self.window.map_view, self.window.map_view.viewport()):
            if event.type() in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride) and event.key() == Qt.Key.Key_Escape and self.pick_row is not None:
                self.pick_row = None
                self.message.setText('已取消主地图定位；控制点尚未改动')
                self.show()
                self.raise_()
            if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton and self.pick_row is not None:
                point = self.window.map_view.mapToScene(event.position().toPoint())
                row = self.pick_row
                self.pick_row = None
                self._consume_release = True
                if -180 <= point.x() <= 180 and -90 <= point.y() <= 90 and row < self.table.rowCount():
                    self.table.item(row, 2).setText(f'{point.x():.8f}')
                    self.table.item(row, 3).setText(f'{-point.y():.8f}')
                    self.message.setText(f'第 {row+1} 点已定位。请继续添加对应点或计算并应用。')
                else:
                    self.message.setText('点击超出地球范围，请重新定位')
                return True
            if event.type() == QEvent.Type.MouseButtonRelease and self._consume_release and event.button() == Qt.MouseButton.LeftButton:
                self._consume_release = False
                self.show()
                self.raise_()
                return True
        return super().eventFilter(watched, event)

    def apply_registration(self):
        try:
            layer = next((r for r in self.window.editor.project.reference_layers if r.layer_id == self.layer_id), None) if self.editor is self.window.editor else None
            if layer is None:
                raise ValueError('参考图层或工作区已变化，请关闭此窗口后重新打开')
            labels = ('像素 X', '像素 Y', '经度', '纬度')
            for row in range(self.table.rowCount()):
                for col, label in enumerate(labels):
                    item = self.table.item(row, col)
                    if item is None or not item.text().strip():
                        raise ValueError(f'第 {row+1} 行的{label}为空：请填写数值，或使用主地图定位；不需要的点请删除。')
                    try:
                        float(item.text())
                    except ValueError:
                        raise ValueError(f'第 {row+1} 行的{label}必须填写十进制数值') from None
            points = tuple(ControlPoint(*(float(self.table.item(row, col).text()) for col in range(4)))
                           for row in range(self.table.rowCount()))
            fit = fit_affine(points)
            updated = replace(layer, name=self.name.text().strip(), year=self.year.value(),
                              control_points=points, transform=fit.coefficients)
            validate_reference(updated)
            self.window.replace_reference(updated)
            self.table.blockSignals(True)
            try:
                for row, residual in enumerate(fit.residuals):
                    item = self.table.item(row, 4)
                    item.setText(f'{residual:.6f}')
                    item.setBackground(QColor('#ffcccc') if residual > 0.25 else QColor('#ffffff'))
            finally:
                self.table.blockSignals(False)
            warning = ('；残差超过0.25°的行已标红，请核对控制点' if max(fit.residuals) > .25 else '')
            exact = '；仅3点无法独立验证精度，建议增加检查点' if len(points) == 3 else ''
            self.message.setText(f'已应用：RMS {fit.rms:.6f}°；最大残差 {max(fit.residuals):.6f}°{warning}{exact}。'
                                 '残差为等距圆柱平面角度误差，不是地面距离。')
        except (ValueError, AttributeError) as exc:
            QMessageBox.warning(self, '无法配准', str(exc))

    def closeEvent(self, event):
        self.pick_row = None
        self.window.map_view.viewport().removeEventFilter(self)
        self.window.map_view.removeEventFilter(self)
        super().closeEvent(event)


class ReferenceMixin:
    def _setup_references(self):
        self.reference_dialog = None
        self._reference_drag = None
        self._reference_snapshot = None
        dock = QDockWidget('历史地图参考图层', self)
        self.reference_dock = dock
        body = QWidget()
        layout = QVBoxLayout(body)
        self.reference_list = QListWidget()
        self.reference_list.setMinimumWidth(240)
        layout.addWidget(self.reference_list)
        self.reference_status = QLabel('导入本地图片，不复制或修改原始文件。未配准图片不会叠加。')
        self.reference_status.setWordWrap(True)
        layout.addWidget(self.reference_status)
        self.reference_visible = QCheckBox('显示所选参考层')
        layout.addWidget(self.reference_visible)
        self.reference_opacity = QSlider(Qt.Orientation.Horizontal)
        self.reference_opacity.setRange(0, 100)
        layout.addWidget(QLabel('透明度：左侧透明，右侧不透明'))
        layout.addWidget(self.reference_opacity)
        self.reference_stack = QComboBox()
        self.reference_stack.addItem('在地块与政治边界上方', 'above')
        self.reference_stack.addItem('在地块下方、现代 ADM0 上方', 'below')
        layout.addWidget(self.reference_stack)
        self.reference_move = QCheckBox('自由微调：左键拖图 / 方向键移动')
        layout.addWidget(self.reference_move)
        self.reference_move.toggled.connect(self._toggle_reference_move)
        self.adjustment_status = QLabel('微调独立于控制点：方向键1像素，Shift加速10倍')
        self.adjustment_status.setWordWrap(True)
        layout.addWidget(self.adjustment_status)
        row = QHBoxLayout()
        for text, callback in [('↶ 0.1°', lambda: self.nudge_reference(angle=-.1)),
                               ('↷ 0.1°', lambda: self.nudge_reference(angle=.1)),
                               ('缩小1%', lambda: self.nudge_reference(factor=1/1.01)),
                               ('放大1%', lambda: self.nudge_reference(factor=1.01))]:
            button = QPushButton(text)
            button.clicked.connect(callback)
            row.addWidget(button)
        layout.addLayout(row)
        reset = QPushButton('重置微调（保留原始配准）')
        reset.clicked.connect(lambda: self.change_reference(adjustment=(0, 0, 0, 1)))
        layout.addWidget(reset)
        self.map_view.viewport().installEventFilter(self)
        self.map_view.installEventFilter(self)
        for text, callback in [('导入历史地图图片…', self.import_reference_dialog),
                               ('编辑控制点 / 重新配准…', self.edit_reference_dialog),
                               ('定位所选参考图', self.zoom_to_reference),
                               ('重新定位缺失图片…', self.relink_reference_dialog),
                               ('刷新图片可用性', lambda: self.refresh_references(force=True)),
                               ('移除参考图层', self.remove_reference)]:
            button = QPushButton(text)
            button.clicked.connect(callback)
            layout.addWidget(button)
        dock.setWidget(body)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        self.menuBar().addMenu('参考图层').addAction(dock.toggleViewAction())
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
        if self.reference_dialog and self.reference_dialog.editor is not self.editor:
            self.reference_dialog.close()
            self.reference_dialog = None
        self._cancel_reference_drag()
        self.reference_move.setChecked(False)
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
        self._cancel_reference_drag()
        self.reference_move.setChecked(False)
        layer = self.selected_reference()
        for widget in (self.reference_visible, self.reference_opacity, self.reference_stack):
            widget.blockSignals(True)
            widget.setEnabled(layer is not None)
        self.reference_move.setEnabled(bool(layer and layer.transform and layer.visible and layer.layer_id in self.map_view.references.items))
        if layer:
            dx, dy, angle, scale = layer.adjustment
            self.adjustment_status.setText(f'独立微调：X {dx:.6f}° / Y {dy:.6f}°，旋转 {angle:.2f}°，缩放 {scale:.4f}\n方向键1屏幕像素，Shift加速10倍；Esc退出')
            self.reference_visible.setChecked(layer.visible)
            self.reference_opacity.setValue(round(layer.opacity*100))
            self.reference_stack.setCurrentIndex(self.reference_stack.findData(layer.stack))
            self.reference_status.setText(f'{layer.name} · {layer.year}\n{self.map_view.references.status.get(layer.layer_id, "")}\n{layer.image_path}')
        else:
            self.reference_status.setText('导入本地图片，不复制或修改原始文件。')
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

    def import_reference(self, path, *, name=None, year=1914):
        if not self._is_editor_ready():
            raise ValueError('请先等待地图加载完成并切换到可编辑工作区')
        if len(self.editor.project.reference_layers) >= 100:
            raise ValueError('最多支持100个参考层')
        image, digest = read_reference_image(path)
        layer = ReferenceLayer(str(Path(path).resolve()), name or Path(path).stem, year,
                               image_sha256=digest, width=image.width(), height=image.height())
        self.map_view.finish_stroke()
        self._apply_edit(self.editor.set_reference_layers([*self.editor.project.reference_layers, layer]))
        self.reference_list.setCurrentRow(self.reference_list.count()-1)
        return layer

    def import_reference_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, '导入本地历史地图（不会复制原图）', '', '图片 (*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp)')
        if path:
            try:
                self.import_reference(path)
                self.edit_reference_dialog()
            except (ValueError, OSError) as exc:
                QMessageBox.warning(self, '无法导入图片', str(exc))

    def edit_reference_dialog(self):
        self.reference_move.setChecked(False)
        layer = self.selected_reference()
        if not layer:
            return
        if self.reference_dialog:
            self.reference_dialog.close()
        try:
            dialog = RegistrationDialog(self, layer)
            self.reference_dialog = dialog
            dialog.destroyed.connect(lambda: self._registration_closed(dialog))
            dialog.show()
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, '无法编辑控制点', str(exc))

    def _registration_closed(self, dialog):
        if self.reference_dialog is dialog:
            self.reference_dialog = None

    def remove_reference(self):
        layer = self.selected_reference()
        if layer:
            if self.reference_dialog:
                self.reference_dialog.close()
                self.reference_dialog = None
            self.map_view.finish_stroke()
            self._apply_edit(self.editor.set_reference_layers([r for r in self.editor.project.reference_layers if r.layer_id != layer.layer_id]))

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
            raise ValueError('所选图片不是原图（SHA256或尺寸不同）；请将它作为新图层导入并重新配准')
        self.replace_reference(replace(layer, image_path=str(Path(path).resolve())))

    def _toggle_reference_move(self, enabled):
        if not enabled:
            self._cancel_reference_drag()
        else:
            if self.reference_dialog:
                self.reference_dialog.close()
                self.reference_dialog = None
            self.map_view.cancel_stroke()
            self.map_view.setFocus()
        self.map_view.viewport().setCursor(Qt.CursorShape.SizeAllCursor if enabled else Qt.CursorShape.ArrowCursor)

    def _cancel_reference_drag(self):
        drag = getattr(self, '_reference_drag', None)
        if drag:
            self._reference_drag = None
            item = self.map_view.references.items.get(drag[0].layer_id)
            if item is not None:
                from .reference_view import reference_transform
                item.setTransform(reference_transform(drag[0]))

    def nudge_reference(self, dx=0, dy=0, angle=0, factor=1):
        layer = self.selected_reference()
        if not layer or not layer.transform:
            return
        x, y, rotation, scale = layer.adjustment
        updated = replace(layer, adjustment=(x+dx, y+dy, rotation+angle, scale*factor))
        try:
            validate_reference(updated)
            moving = self.reference_move.isChecked()
            self.replace_reference(updated)
            self.reference_move.setChecked(moving and self.reference_move.isEnabled())
        except ValueError as exc:
            self.statusBar().showMessage(str(exc))

    def eventFilter(self, watched, event):
        view = getattr(self, 'map_view', None)
        if view and watched in (view, view.viewport()) and hasattr(self, 'reference_move'):
            kind = event.type()
            if self.reference_move.isChecked():
                if kind in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride):
                    key = event.key()
                    if key == Qt.Key.Key_Escape:
                        self.reference_move.setChecked(False)
                        event.accept()
                        return True
                    vectors = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0),
                               Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}
                    if key in vectors:
                        if kind == QEvent.Type.KeyPress:
                            self._cancel_reference_drag()
                            x, y = vectors[key]
                            step = 10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
                            inverse, ok = view.viewportTransform().inverted()
                            if ok:
                                delta = inverse.map(QPointF(x*step, y*step))-inverse.map(QPointF())
                                self.nudge_reference(delta.x(), delta.y())
                        event.accept()
                        return True
                    self._cancel_reference_drag()
                if kind == QEvent.Type.FocusOut:
                    self._cancel_reference_drag()
                if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton and not view._space_down:
                    layer = self.selected_reference()
                    item = view.references.items.get(layer.layer_id) if layer else None
                    point = view.mapToScene(event.position().toPoint())
                    if item is not None and item.isVisible() and item.contains(item.mapFromScene(point)):
                        self._reference_drag = (layer, point, layer)
                    return True
                if kind == QEvent.Type.MouseMove and self._reference_drag:
                    from .reference_view import reference_transform
                    layer, start, _ = self._reference_drag
                    delta = view.mapToScene(event.position().toPoint())-start
                    x, y, angle, scale = layer.adjustment
                    updated = replace(layer, adjustment=(x+delta.x(), y+delta.y(), angle, scale))
                    view.references.items[layer.layer_id].setTransform(reference_transform(updated))
                    self._reference_drag = (layer, start, updated)
                    return True
                if kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton and not view._space_down:
                    drag = self._reference_drag
                    self._reference_drag = None
                    if drag:
                        self.replace_reference(drag[2])
                        self.reference_move.setChecked(self.reference_move.isEnabled())
                    return True
                if kind == QEvent.Type.Wheel or kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.MiddleButton:
                    self._cancel_reference_drag()
        return super().eventFilter(watched, event)
