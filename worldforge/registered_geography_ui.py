"""Registration policy and hierarchy UI over the existing geography workspaces."""
from dataclasses import replace
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QMessageBox, QPushButton, QScrollArea, QTreeWidget, QTreeWidgetItem

from .geography_ui import GeographyMixin, GeographyWorkspace
from .historical import load_historical
from .historical_registry import HistoricalRegistry
from .project import Editor, Project


class RegisteredGeographyMixin(GeographyMixin):
    def _setup_geography(self, registry=None):
        self.historical_registry = registry or HistoricalRegistry.load()
        self.history_context = False
        super()._setup_geography()
        layout = self.geography_info.parentWidget().layout()
        self.current_geography_label = QLabel('当前编辑来源：现代 ADM1')
        self.current_geography_label.setWordWrap(True)
        layout.insertWidget(0, self.current_geography_label)
        self.geography_tree = QTreeWidget()
        self.geography_tree.setHeaderLabels(['数据集 / 历史实体', '状态'])
        self.geography_tree.setColumnHidden(1, True)
        self.geography_tree.setMinimumWidth(0)
        self.geography_tree.setMaximumHeight(240)
        layout.insertWidget(2, self.geography_tree)
        self.registry_items = {}
        def add(key):
            if key in self.registry_items:
                return self.registry_items[key]
            meta = self.historical_registry.entries[key].metadata
            parent = add(meta.parent_id) if meta.parent_id else self.geography_tree
            state = {'enabled':'已注册', 'context':'结构节点，无多边形', 'unavailable':'边界缺失',
                     'disabled':'未启用', 'experimental':'实验'}[meta.status]
            short = {'german-empire-1914-states':'States · 1914 [边界缺失]',
                     'prussia-1914':'Prussia · 1914', 'histogis-1914-provinces':'Provinces · 1914',
                     'histogis-1914-districts':'Districts · 1914',
                     'histogis-1914-empire-outline':'Outline · 1914 [只读]'}.get(key, f'{meta.display_name} · {meta.year}')
            item = QTreeWidgetItem(parent, [short, state])
            item.setToolTip(0, f'{meta.display_name}\n{state}\n{meta.geographic_scope} / {meta.admin_level}')
            item.setData(0, Qt.ItemDataRole.UserRole, key)
            self.registry_items[key] = item
            return item
        for key in self.historical_registry.entries:
            add(key)
        self.imports_item = QTreeWidgetItem(self.geography_tree, ['本地导入（非正式）', '默认不启用'])
        self.geography_tree.expandAll()
        self.geography_tree.currentItemChanged.connect(self._show_catalog_metadata)
        for index, (text, callback) in enumerate([('加载所选正式层', self._activate_selected_registry),
                               ('返回现代 ADM1 编辑', lambda: self.activate_geography('modern')),
                               ('预览所选导入（只读）', self._preview_import),
                               ('明确启用所选导入编辑', self._enable_import_dialog)], start=3):
            button = QPushButton(text)
            button.clicked.connect(callback)
            layout.insertWidget(index, button)
        for button in self.geography_info.parentWidget().findChildren(QPushButton):
            if button.text().startswith('加载本地 1914'):
                button.setText('查看1914层级目录（不自动切换）')
        self.geography_selector.setToolTip('切换已加载工作区；本地导入默认仅只读预览')
        body = self.geography_info.parentWidget()
        self.geography_dock = body.parentWidget()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        self.geography_dock.setWidget(scroll)

    @property
    def geography_editable(self):
        if not hasattr(self, 'active_geography') or self.active_geography is None:
            return True
        if self.active_geography == 'modern':
            return not self.history_context
        workspace = self.geographies.get(self.active_geography)
        return bool(workspace and workspace.enabled)

    @property
    def current_editable_dataset(self):
        return self.active_geography if self.geography_editable else None

    def _selected_registry_key(self):
        item = self.geography_tree.currentItem()
        return item.data(0, Qt.ItemDataRole.UserRole) if item else None

    def _show_catalog_metadata(self, item, previous=None):
        key = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        entry = self.historical_registry.entries.get(key)
        workspace = self.geographies.get(key)
        meta = entry.metadata if entry else (workspace.dataset.metadata if workspace and workspace.dataset else None)
        if meta:
            path = self.historical_registry.lineage(key) if entry else (meta,)
            self.geography_info.setText(f'所选：{meta.display_name}\n年份：{meta.year}\n范围：{meta.geographic_scope}\n'
                f'层级：{meta.admin_level}\nID：{meta.dataset_id}\n来源：{meta.source}\n许可：{meta.license}\n'
                f'editable：{meta.editable}；状态：{meta.status}\n'
                f'父子路径：{" > ".join(m.display_name for m in path)}\n{meta.coverage_note}')

    def _activate_selected_registry(self):
        key = self._selected_registry_key()
        if key not in self.historical_registry.entries:
            return
        try:
            self.activate_registered_dataset(key)
            self.zoom_to_geography()
        except ValueError as exc:
            if self.active_geography == 'modern':
                self.history_context = True
                self.map_view.set_tool('browse')
                self._update_geography_info()
                self._refresh_editor_ui()
            QMessageBox.warning(self, '历史图层不可用', str(exc))

    def _load_1914_case(self):
        self.map_view.finish_stroke()
        self.history_context = True
        self.map_view.set_tool('browse')
        self.geography_tree.setCurrentItem(self.registry_items['german-empire-1914-states'])
        self.geography_dock.raise_()
        self._update_geography_info()
        self._refresh_editor_ui()

    def _register_dataset(self, dataset, *, formal=False, enabled=False):
        key = dataset.reference.dataset_id
        existing = self.geographies.get(key)
        if existing and (existing.editor.project.dataset != dataset.reference or existing.dataset.metadata != dataset.metadata):
            raise ValueError('相同数据集 ID 的版本、范围或层级不同；拒绝覆盖工作区')
        if not existing:
            self._remember_geography()
            editor = Editor(Project(dataset.reference, geography_metadata=dataset.metadata), (f.feature_id for f in dataset.features))
            self.geographies[key] = GeographyWorkspace(dataset.features, editor, dataset=dataset, enabled=enabled, formal=formal)
            self.geography_selector.blockSignals(True)
            self.geography_selector.addItem(f'{dataset.metadata.display_name} · {dataset.metadata.year}', key)
            self.geography_selector.blockSignals(False)
            if not formal:
                item = QTreeWidgetItem(self.imports_item, [dataset.metadata.display_name, '导入，未启用'])
                item.setData(0, Qt.ItemDataRole.UserRole, key)
                self.imports_item.setExpanded(True)
        else:
            existing.enabled = existing.enabled or enabled
            existing.formal = existing.formal or formal
        self._protected_paths.update(dataset.source_paths)
        self._protected_paths.add(dataset.manifest_path)

    def load_historical_dataset(self, manifest_path, *, activate=False, enable_editing=False):
        dataset = load_historical(manifest_path)
        if dataset.reference.dataset_id in self.historical_registry.entries:
            raise ValueError('此 ID 属于正式目录，请从层级树加载；导入文件不能覆盖正式注册项')
        dataset = replace(dataset, metadata=replace(dataset.metadata, status='experimental'))
        if enable_editing and (not dataset.metadata.editable or dataset.metadata.geographic_scope == 'unspecified'):
            raise ValueError('缺少明确范围或 editable=true；旧清单只允许预览')
        self._register_dataset(dataset, enabled=enable_editing)
        if activate:
            self.activate_geography(dataset.reference.dataset_id)
        return dataset

    def activate_registered_dataset(self, key):
        dataset = self.historical_registry.load_dataset(key)
        self._register_dataset(dataset, formal=True, enabled=dataset.metadata.editable)
        self.activate_geography(key)
        return dataset

    def activate_geography(self, key):
        # Read-only previews can be left even though the editor is disabled.
        if key not in self.geographies:
            raise ValueError('数据集未加载；不会以普鲁士子层顶替帝国邦国层')
        super().activate_geography(key)
        self.history_context = key != 'modern'
        self.map_view.set_tool('browse')
        self.country_panel.mode.setCurrentIndex(0)
        if key in self.registry_items:
            self.geography_tree.setCurrentItem(self.registry_items[key])
        self._update_geography_info()
        self._refresh_editor_ui()

    def _update_geography_info(self):
        if not hasattr(self, 'current_geography_label'):
            return
        workspace = self.geographies.get(self.active_geography)
        if workspace and workspace.dataset:
            meta = workspace.dataset.metadata
            state = '可编辑' if workspace.enabled else '只读预览，未启用编辑'
            text = f'当前：{meta.display_name} · {meta.year}\n范围：{meta.geographic_scope}；层级：{meta.admin_level}；{state}'
        elif self.history_context:
            key = self._selected_registry_key()
            entry = self.historical_registry.entries.get(key)
            selected = f'{entry.metadata.display_name} · {entry.metadata.year}' if entry else '历史数据'
            text = f'当前无可编辑历史层。{selected} 未启用或边界缺失；现代地图仅参考。'
        else:
            text = '当前编辑来源：现代 ADM1 · Natural Earth'
        self.current_geography_label.setText(text)
        self._adm1_message = text.replace('\n',' ')
        self.layer_actions['ADM0'].setText('现代 ADM0 参考')
        self.layer_actions['ADM1'].setText('当前地块图层' if self.history_context else '当前可编辑地块')
        self._selection_changed(None)

    def _preview_import(self):
        key = self._selected_registry_key()
        if key in self.geographies and not self.geographies[key].formal:
            self.activate_geography(key)

    def _enable_import_dialog(self):
        key = self._selected_registry_key()
        workspace = self.geographies.get(key)
        if not workspace or workspace.formal:
            return
        meta = workspace.dataset.metadata
        if not meta.editable or meta.geographic_scope == 'unspecified':
            QMessageBox.warning(self, '不能启用', '请补齐数据集范围、层级和 editable=true；旧清单不会自动获得编辑权限。')
            return
        answer = QMessageBox.question(self, '明确启用本地导入',
            f'{meta.display_name} · {meta.year}\n范围：{meta.geographic_scope}\n仅在该范围编辑，不会成为正式注册层。是否启用？',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            workspace.enabled = True
            self.activate_geography(key)
