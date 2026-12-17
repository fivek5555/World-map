"""Opt-in raster extraction preview and isolated, embedded geography workspaces."""
from dataclasses import replace
from pathlib import Path

import numpy as np
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QAction, QColor, QImage, QPen
from PySide6.QtWidgets import (QCheckBox, QDialog, QDoubleSpinBox, QFormLayout,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton,
    QSpinBox, QTreeWidgetItem)

from .boundary_extraction import ExtractionOptions, extract_boundary
from .custom_geography import feature_from_candidate, new_custom_project, user_dataset
from .geography_ui import GeographyWorkspace
from .political_view import geometry_path
from .project import Change, Editor, TerritoryStyle
from .reference_view import read_reference_image, reference_digest, reference_transform
from .storage import ProjectError, load_project


def effective_coefficients(layer):
    transform = reference_transform(layer)
    return (transform.m11(), transform.m21(), transform.dx(),
            transform.m12(), transform.m22(), transform.dy())


class ExtractionDialog(QDialog):
    def __init__(self, window, layer):
        super().__init__(window)
        self.window, self.editor, self.layer = window, window.editor, layer
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle('历史边界提取 · 候选须人工确认')
        self.resize(440, 540)
        self.image, digest = read_reference_image(layer.image_path)
        if digest != layer.image_sha256: raise ValueError('参考图片内容已改变，请重新定位')
        if (self.image.width(), self.image.height()) != (layer.width, layer.height):
            raise ValueError('参考图片尺寸已改变')
        self.rgb_image = self.image.convertToFormat(QImage.Format.Format_RGB888)
        rows = np.frombuffer(self.rgb_image.bits(), np.uint8).reshape(self.rgb_image.height(), self.rgb_image.bytesPerLine())
        self.rgb = rows[:, :self.rgb_image.width() * 3].reshape(self.rgb_image.height(), self.rgb_image.width(), 3)
        self.coefficients = effective_coefficients(layer)
        self.seeds, self.candidate, self.preview = [], None, None
        self._press, self._committing = None, False
        form = QFormLayout(self)
        note = QLabel('在地图上的历史地区内部单击添加种子，再检查候选轮廓。\n'
                      '中键或空格+左键平移，滚轮缩放；提取期间左键不编辑领土。\n'
                      '同色相邻地区可能无法分开，必须人工判断。')
        note.setWordWrap(True)
        form.addRow(note)
        self.name = QLineEdit('提取地区1')
        form.addRow('新地块名称', self.name)
        self.tolerance = QSpinBox(); self.tolerance.setRange(0, 100); self.tolerance.setValue(20)
        self.radius = QSpinBox(); self.radius.setRange(20, 1000); self.radius.setValue(512)
        self.closing = QSpinBox(); self.closing.setRange(0, 5); self.closing.setValue(1)
        self.holes = QSpinBox(); self.holes.setRange(0, 20000); self.holes.setValue(64)
        self.simplify = QDoubleSpinBox(); self.simplify.setRange(0, 5); self.simplify.setSingleStep(.25); self.simplify.setValue(.75)
        for label, field in [('颜色容差（Lab距离）', self.tolerance), ('识别半径（原图像素）', self.radius),
                             ('闭运算半径（0禁用）', self.closing), ('填补小孔面积（像素²）', self.holes),
                             ('轮廓简化（像素）', self.simplify)]:
            form.addRow(label, field)
            field.valueChanged.connect(self.invalidate)
        self.add_island = QCheckBox('追加种子选择岛屿（不自动合并全部同色区域）')
        form.addRow(self.add_island)
        buttons = QHBoxLayout()
        for text, callback in [('重新识别', self.compute), ('清空种子', self.clear_seeds)]:
            button = QPushButton(text); button.clicked.connect(callback); buttons.addWidget(button)
        form.addRow(buttons)
        self.status = QLabel('请选择区域内部，避免点中文字、国界和海洋。')
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow(self.status)
        self.confirm = QPushButton('人工确认轮廓并创建地块')
        self.confirm.setEnabled(False)
        self.confirm.clicked.connect(self.commit)
        form.addRow(self.confirm)
        cancel = QPushButton('取消（不创建地块）'); cancel.clicked.connect(self.reject); form.addRow(cancel)
        self.window.map_view.viewport().installEventFilter(self)

    def options(self):
        return ExtractionOptions(self.tolerance.value(), self.radius.value(), self.closing.value(),
                                 self.holes.value(), self.simplify.value())

    def clear_preview(self):
        if self.preview is not None:
            self.window.map_view.scene().removeItem(self.preview)
            self.preview = None

    def invalidate(self, *args):
        self.clear_preview()
        self.candidate = None
        self.confirm.setEnabled(False)
        self.status.setText('参数已变化，请重新识别并检查。')

    def clear_seeds(self):
        self.seeds.clear()
        self.invalidate()

    def add_scene_seed(self, scene):
        inverse, ok = reference_transform(self.layer).inverted()
        if not ok: raise ValueError('图片变换无法求逆')
        pixel = inverse.map(scene)
        seed = (pixel.x(), pixel.y())
        if not self.add_island.isChecked(): self.seeds = [seed]
        elif len(self.seeds) < 16: self.seeds.append(seed)
        else: raise ValueError('最多16个种子')
        self.compute()

    def compute(self):
        self.invalidate()
        try:
            self.candidate = extract_boundary(self.rgb, self.seeds, self.coefficients, self.options())
            pen = QPen(QColor('#006b60'), 2); pen.setCosmetic(True)
            self.preview = self.window.map_view.scene().addPath(
                geometry_path(self.candidate.geography), pen, QColor(60, 220, 180, 75))
            self.preview.setZValue(35)
            self.preview.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            self.status.setText(f'候选：{self.candidate.pixel_count}像素，{self.candidate.components}个部分。\n'
                                + '\n'.join(self.candidate.warnings))
            self.confirm.setEnabled(True)
        except (ValueError, RuntimeError) as exc:
            self.candidate = None
            self.status.setText('未创建地块：' + str(exc))

    def commit(self):
        if self.candidate is None: return
        try:
            current = next((r for r in self.editor.project.reference_layers if r.layer_id == self.layer.layer_id), None)
            if (self.window.editor is not self.editor or current is None
                    or effective_coefficients(current) != self.coefficients
                    or reference_digest(current.image_path) != self.layer.image_sha256):
                raise ValueError('配准、微调、工作区或原图已改变；请重新打开提取窗口')
            self._committing = True
            self.window.commit_extraction(self.candidate, current, self.seeds, self.options(),
                                          self.coefficients, self.name.text())
            self.clear_preview()
            self.accept()
        except (ValueError, OSError) as exc:
            self._committing = False
            self.status.setText('未创建地块：' + str(exc))

    def eventFilter(self, watched, event):
        if not self.isVisible() or self.window.map_view._space_down: return False
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self._press = event.position().toPoint()
            return True
        if kind == QEvent.Type.MouseMove and self._press is not None: return True
        if kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton and self._press is not None:
            press, self._press = self._press, None
            if (event.position().toPoint() - press).manhattanLength() < 4:
                try: self.add_scene_seed(self.window.map_view.mapToScene(event.position().toPoint()))
                except ValueError as exc: self.status.setText(str(exc))
            return True
        return False

    def done(self, result):
        self.clear_preview()
        self.window.map_view.viewport().removeEventFilter(self)
        if getattr(self.window, 'extraction_dialog', None) is self:
            self.window.extraction_dialog = None
        self.window._update_historical_selection_info()
        super().done(result)


class ExtractionMixin:
    def _setup_extraction(self):
        self.extraction_dialog = None
        self.context_actions = {}
        self.historical_selection_info = QLabel()
        self.historical_selection_info.setWordWrap(True)
        self.country_panel.widget().layout().insertWidget(3, self.historical_selection_info)
        self.historical_hover_info = QLabel()
        self.historical_hover_info.setWordWrap(True)
        self.country_panel.widget().layout().insertWidget(4, self.historical_hover_info)
        self.map_view.pointer_moved.connect(self._historical_pointer)
        self.map_view.selection_changed.connect(lambda feature: self._update_historical_selection_info())
        self._historical_pointer_position = None
        self.reference_move.toggled.connect(lambda enabled: self._update_historical_selection_info())
        menu = self.menuBar().addMenu('历史边界提取')
        self.extract_action = QAction('从已配准参考图提取区域…', self)
        self.extract_action.triggered.connect(self.open_extraction_dialog)
        menu.addAction(self.extract_action)
        action = QAction('重命名选中的用户历史地块…', self)
        action.triggered.connect(self._rename_custom_dialog)
        menu.addAction(action)
        layers = self.menuBar().addMenu('地理图层显示')
        for key, text in [('modern', '现代 ADM1（历史编辑时为只读参考）'),
                          ('historical', '用户提取历史矢量（现代编辑时为只读参考）')]:
            action = QAction(text, self)
            action.setCheckable(True)
            action.setChecked(True)
            action.toggled.connect(lambda value, key=key: self._set_context_visible(key, value))
            layers.addAction(action)
            self.context_actions[key] = action
        layers.addAction(self.layer_actions['ADM0'])
        layers.addAction(self.layer_actions['ADM1'])
        from PySide6.QtWidgets import QCheckBox
        for key, action in self.context_actions.items():
            checkbox = QCheckBox(action.text())
            checkbox.setChecked(action.isChecked())
            checkbox.toggled.connect(action.setChecked)
            action.toggled.connect(checkbox.setChecked)
            self.geography_visible.parentWidget().layout().addWidget(checkbox)
        self.layer_actions['ADM1'].toggled.connect(self._active_layer_visibility)

    def _update_historical_selection_info(self):
        if self.editor.stroke_active or not hasattr(self, 'historical_selection_info'):
            return
        custom = self.editor.project.custom_features is not None and not self.editor.project.cow
        self.historical_selection_info.setVisible(custom)
        self.historical_hover_info.setVisible(custom)
        if custom:
            self.historical_selection_info.setText(
                f'当前历史数据集：已创建 {len(self.editor.feature_ids)} 个矢量地块；已选 {len(self.map_view.selected_ids)} 个。'
                '\n单击单选 · Ctrl切换 · Shift添加 · Esc取消；图片彩色区域须提取确认后才可编辑。')
            self._historical_pointer(self._historical_pointer_position)

    def _historical_pointer(self, position):
        self._historical_pointer_position = position
        if not hasattr(self, 'historical_hover_info') or self.editor.project.custom_features is None or self.editor.project.cow:
            return
        hover_id = ''
        if getattr(self, 'batch_dialog', None):
            text = '批量提取预览尚未确认：框选后后台识别，逐项勾选并确认才会创建地块。'
        elif getattr(self, 'extraction_dialog', None):
            text = '当前为提取种子模式，点击用于识别；关闭提取窗口后可选择地块。'
        elif self.reference_move.isChecked():
            text = '当前为参考图自由微调，左键移动图片；关闭微调后可选择地块。'
        elif position is None:
            text = '移动鼠标可查看：已创建历史矢量 / 仅参考图片 / 无可编辑地块。'
        elif not self.map_view.layers.get('ADM1') or not self.map_view.layers['ADM1'].visible:
            text = '当前历史矢量层已隐藏，暂不可选择；请打开历史矢量显示。'
        else:
            feature = self.map_view.feature_at(position)
            if feature:
                text = f'已创建历史矢量：{feature.name}（可选择、编辑）'
                hover_id = feature.feature_id
            else:
                in_image = any(item.isVisible() and item.contains(item.mapFromScene(position))
                               for item in self.map_view.references.items.values())
                text = ('仅参考图片范围，此处没有已创建的历史矢量；图片色块不可编辑。'
                        if in_image else '此处没有当前可编辑历史地块；现代ADM1仅为只读背景。')
        self.historical_hover_info.setText(text)
        self.historical_hover_info.setToolTip(hover_id)

    def activate_geography(self, key):
        self._context_switching = True
        try:
            return super().activate_geography(key)
        finally:
            self._context_switching = False
            if hasattr(self, 'context_actions'):
                self._sync_context_layers()

    def _active_layer_visibility(self, visible):
        if not getattr(self, '_context_switching', False):
            key = 'historical' if self.editor.project.custom_features is not None else 'modern'
            self.context_actions[key].setChecked(visible)

    def _set_context_visible(self, key, visible):
        if not getattr(self, '_context_syncing', False):
            self.editor.project.context_visibility[key] = visible
        self.map_view.context.visibility[key] = visible
        self.map_view.context.sync()
        active = 'historical' if self.editor.project.custom_features is not None else 'modern'
        if key == active:
            self.layer_actions['ADM1'].setChecked(visible)

    def _sync_context_layers(self):
        if not hasattr(self, 'geographies'):
            return
        context = self.map_view.context
        context.custom_active = self.editor.project.custom_features is not None
        context.visibility = {key: self.editor.project.context_visibility.get(key, True)
                              for key in ('modern', 'historical')}
        self._context_syncing = True
        try:
            for key, action in getattr(self, 'context_actions', {}).items():
                action.setChecked(context.visibility[key])
        finally:
            self._context_syncing = False
        modern = self.geographies.get('modern')
        if context.custom_active and modern and self.editor.project.cow is None:
            context.set_geometry('modern', modern.features, TerritoryStyle(modern.editor))
        if self.editor.project.cow is not None:
            context.visibility['modern'] = False
        if context.custom_active:
            if self.editor.project.cow is None:
                self._last_custom_context = self.active_geography
        else:
            workspace = self.geographies.get(getattr(self, '_last_custom_context', None))
            if workspace:
                context.set_geometry('historical', workspace.features, TerritoryStyle(workspace.editor))
        self.map_view.lod.scale_changed()
        context.sync()
        base = self.map_view.layers.get('ADM0')
        if base:
            for items in base.items.values():
                for item in items:
                    item.setZValue(-15 if context.custom_active else 0)
        if hasattr(self, 'context_actions'):
            key = 'historical' if context.custom_active else 'modern'
            self.layer_actions['ADM1'].setChecked(context.visibility[key])
            active = self.map_view.layers.get('ADM1')
            if active and active.visible != context.visibility[key]:
                self.map_view.set_layer_visible('ADM1', context.visibility[key])
        # The raster remains passive; in custom editing it is always below vectors.
        self.map_view.references.sync(self.editor.project.reference_layers)
        if hasattr(self, 'reference_stack'):
            self.reference_stack.setItemText(0, '图片间置顶（低于历史矢量）' if context.custom_active else '在地块与政治边界上方')
            self.reference_stack.setItemText(1, '图片间置底（低于历史矢量）' if context.custom_active else '在地块下方、现代 ADM0 上方')

    def open_extraction_dialog(self):
        try:
            if not self._is_editor_ready(): raise ValueError('请先等待地图加载并切换到可编辑工作区')
            layer = self.selected_reference()
            if layer is None or layer.transform is None: raise ValueError('请先选中一张已经完成配准的参考图片')
            if not layer.visible: raise ValueError('请先显示所选参考图层，再在图片上选择种子')
            if self.reference_dialog and self.reference_dialog.isVisible():
                raise ValueError('请先完成或关闭控制点配准窗口')
            if self.extraction_dialog: self.extraction_dialog.close()
            self.map_view.finish_stroke()
            self.reference_move.setChecked(False)
            self.extraction_dialog = ExtractionDialog(self, layer)
            self.extraction_dialog.show()
            self._update_historical_selection_info()
            return self.extraction_dialog
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, '无法提取历史边界', str(exc))
            return None

    def _refresh_editor_ui(self):
        dialog = getattr(self, 'extraction_dialog', None)
        if dialog and not dialog._committing:
            layer = next((r for r in self.editor.project.reference_layers if r.layer_id == dialog.layer.layer_id), None)
            if (dialog.editor is not self.editor or layer is None or layer.transform is None
                    or effective_coefficients(layer) != dialog.coefficients or layer.year != dialog.layer.year):
                dialog.close()
        super()._refresh_editor_ui()
        self._sync_context_layers()
        self._update_historical_selection_info()

    def _apply_edit(self, event):
        if event.geometry_changed:
            workspace = self.geographies[self.active_geography]
            workspace.features = self.editor.project.custom_features
            workspace.dataset = user_dataset(self.editor.project)
            selected = set(self.map_view.selected_ids)
            self.map_view.add_layer('ADM1', workspace.features, TerritoryStyle(self.editor))
            self.map_view.set_political_project(self.editor.project)
            self._update_geography_info()
            self.map_view.set_selection(selected & self.editor.feature_ids)
        super()._apply_edit(event)

    def _activate_user_project(self, project, editor, path=None, token=None):
        key = project.dataset.dataset_id
        new = key not in self.geographies
        self.geographies[key] = GeographyWorkspace(project.custom_features, editor, path, token,
                                                  user_dataset(project), enabled=True)
        if new:
            self.geography_selector.addItem(f'{project.dataset.name} · {project.dataset.year} [用户提取]', key)
            item = QTreeWidgetItem(self.imports_item, [project.dataset.name, '用户提取，非正式'])
            item.setData(0, Qt.ItemDataRole.UserRole, key)
        if self.active_geography == key:
            self.editor, self.project_path, self._file_token = editor, path, token
            self._apply_edit(Change(frozenset(editor.feature_ids), True, True))
        else:
            self.activate_geography(key)

    def commit_extraction(self, candidate, layer, seeds, options, coefficients, name):
        return self.commit_extractions([(candidate,seeds,options,name)],layer,coefficients)[0]

    def commit_extractions(self, entries, layer, coefficients, *, batch_roi=None):
        """Validate the entire batch before a single geography history command."""
        if not 1<=len(entries)<=128: raise ValueError('每次须确认1至128个地块')
        current = self.editor.project
        if (layer not in current.reference_layers or layer.transform is None
                or effective_coefficients(layer) != tuple(coefficients)
                or reference_digest(layer.image_path) != layer.image_sha256):
            raise ValueError('参考图层或有效变换已改变，请重新识别')
        reuse = current.custom_features is not None and current.dataset.year == layer.year
        target = current if reuse else new_custom_project(f'用户提取历史图层 {layer.year}', layer.year)
        if not reuse:
            target.countries = dict(current.countries)
            target.current_country_id = current.current_country_id
            target.reference_layers = list(current.reference_layers)
            target.context_visibility = dict(current.context_visibility)
        features=[]
        for candidate,seeds,options,name in entries:
            name=name.strip()
            if not 1<=len(name)<=120: raise ValueError('地块名称须为1至120个字符')
            feature=feature_from_candidate(candidate,target.dataset,layer,seeds,options,coefficients,name)
            if batch_roi is not None:
                feature=replace(feature,properties=dict(feature.properties,
                    extraction_method='batch-color-components-v1',batch_roi=list(batch_roi)))
            features.append(feature)
        editor = self.editor if reuse else Editor(target, ())
        # set_custom_features validates all new/existing geometries and overlaps
        # before executing. No workspace is registered on validation failure.
        event = editor.set_custom_features((*target.custom_features,*features))
        if reuse: self._apply_edit(event)
        else: self._activate_user_project(target, editor)
        ids=[f.feature_id for f in features]
        self.map_view.set_selection(ids)
        self.last_extracted_id = ids[-1]
        self.last_extracted_ids = tuple(ids)
        return ids

    def rename_custom_feature(self, feature_id, name):
        if self.editor.project.custom_features is None: raise ValueError('当前不是用户提取历史图层')
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120: raise ValueError('名称须为1至120个字符')
        if feature_id not in self.editor.feature_ids: raise ValueError('地块不存在')
        features = tuple(replace(f, name=name.strip()) if f.feature_id == feature_id else f
                         for f in self.editor.project.custom_features)
        self._apply_edit(self.editor.set_custom_features(features))

    def _rename_custom_dialog(self):
        fid = self.map_view.selected_id
        if self.editor.project.custom_features is None or fid not in self.editor.feature_ids:
            QMessageBox.information(self, '重命名地块', '请先选择一个用户提取的历史地块')
            return
        feature = self.map_view.layers['ADM1'].features[fid]
        name, ok = QInputDialog.getText(self, '重命名地块', '新名称', text=feature.name)
        if ok:
            try: self.rename_custom_feature(fid, name)
            except ValueError as exc: QMessageBox.warning(self, '无法重命名', str(exc))

    def open_custom_project(self, path):
        try:
            project, token = load_project(path, None, None)
            if project.custom_features is None: raise ProjectError('不是内嵌用户历史图层')
            key = project.dataset.dataset_id
            existing = self.geographies.get(key)
            if existing and key != self.active_geography and existing.editor.dirty:
                raise ProjectError('同ID工作区有未保存修改，请先切换并保存该工作区')
            if not self._confirm_unsaved(): return False
            project, token = load_project(path, None, None)
            if project.custom_features is None or project.dataset.dataset_id != key:
                raise ProjectError('读取期间项目的数据集发生变化，请重新打开')
            editor = Editor(project, (f.feature_id for f in project.custom_features))
            saved_path = Path(path) if Path(path).suffix.lower() == '.json' else None
            if saved_path is None: editor.mark_unsaved()
            self._activate_user_project(project, editor, saved_path, token if saved_path else None)
            self.country_panel.mode.setCurrentIndex(0)
            return True
        except (ValueError, OSError) as exc:
            QMessageBox.critical(self, '无法打开用户历史图层', str(exc))
            return False
