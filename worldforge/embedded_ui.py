"""Display, selection and editing of embedded geography from existing projects."""
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QLabel, QInputDialog, QMessageBox, QTreeWidgetItem

from .custom_geography import user_dataset
from .geography_ui import GeographyWorkspace
from .project import Change, Editor, TerritoryStyle
from .storage import ProjectError, load_project


class EmbeddedGeographyMixin:
    def _setup_embedded_geography(self):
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
        self.rename_feature = QAction('重命名选中的历史地块…', self)
        self.rename_feature.triggered.connect(self._rename_custom_dialog)
        for key, text in [('modern', '现代行政区参考层'),
                          ('historical', '旧档历史地块参考层')]:
            action = QAction(text, self)
            action.setCheckable(True)
            action.setChecked(True)
            action.toggled.connect(lambda value, key=key: self._set_context_visible(key, value))
            self.context_actions[key] = action
        self.layer_actions['ADM1'].toggled.connect(self._active_layer_visibility)

    def _update_historical_selection_info(self):
        if self.editor.stroke_active or not hasattr(self, 'historical_selection_info'):
            return
        custom = self.editor.project.custom_features is not None and not self.editor.project.cow
        self.historical_selection_info.setVisible(custom)
        self.historical_hover_info.setVisible(custom)
        self.rename_feature.setVisible(custom)
        self.rename_feature.setEnabled(custom and self.map_view.selected_id in self.editor.feature_ids)
        if custom:
            self.historical_selection_info.setText(f'历史地块 · {len(self.editor.feature_ids)} 块 · 已选 {len(self.map_view.selected_ids)}')
            self._historical_pointer(self._historical_pointer_position)

    def _historical_pointer(self, position):
        self._historical_pointer_position = position
        if not hasattr(self, 'historical_hover_info') or self.editor.project.custom_features is None or self.editor.project.cow:
            return
        hover_id = ''
        if position is None:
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
                        if in_image else '此处没有当前可编辑历史地块；现代行政区仅为只读背景。')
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
        workspace = None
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
            for layer_key, action in self.context_actions.items():
                action.setVisible(layer_key != key and self.editor.project.cow is None
                                  and (context.custom_active or workspace is not None))
            self.layer_actions['ADM1'].setChecked(context.visibility[key])
            active = self.map_view.layers.get('ADM1')
            if active and active.visible != context.visibility[key]:
                self.map_view.set_layer_visible('ADM1', context.visibility[key])
        # The raster remains passive; in custom editing it is always below vectors.
        self.map_view.references.sync(self.editor.project.reference_layers)
        if hasattr(self, 'reference_stack'):
            self.reference_stack.setItemText(0, '图片间置顶（低于历史矢量）' if context.custom_active else '在地块与政治边界上方')
            self.reference_stack.setItemText(1, '图片间置底（低于历史矢量）' if context.custom_active else '在地块下方、底图上方')

    def _refresh_editor_ui(self):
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
