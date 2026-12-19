"""Region management over the existing feature selection and editor commands."""
from PySide6.QtCore import Qt, QRectF
from PySide6.QtWidgets import (QDockWidget, QWidget, QVBoxLayout, QListWidget,
    QListWidgetItem, QComboBox, QPushButton, QInputDialog, QMessageBox, QLabel)
from .regions import ownership_status


class RegionMixin:
    def _setup_regions(self):
        dock = QDockWidget('地区管理（自定义逻辑分组）', self)
        self.region_dock = dock
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.addWidget(QLabel('多选基础地块后创建地区；分组不改变国家归属。'))
        lod_toolbar = self.addToolBar('边界细节')
        self.lod_selector = QComboBox()
        for text, value in [('自动 LOD', None), ('LOD 0 国家', 0), ('LOD 1 地区', 1), ('LOD 2 地块', 2)]:
            self.lod_selector.addItem(text, value)
        self.lod_status = QLabel('')
        lod_toolbar.addWidget(self.lod_selector)
        lod_toolbar.addWidget(self.lod_status)
        self.lod_selector.setToolTip('仅调整矢量显示细节，不消除参考图片内的线条，不改变编辑工具或地块命中。自动层级依据相对全图缩放并保留迟滞；LOD1现代及完整手绘地图只显示Region外轮廓，未分组地块保持中性填充/政治色；局部历史图层保留历史单位边界。')
        def detail_changed():
            self.map_view.lod.policy.manual = self.lod_selector.currentData()
            self.map_view.lod.scale_changed()
            self.map_view.lod.sync()
            # A tile-backed view can change detail with no visible scene items
            # changing bounds. Schedule the whole viewport at the new prefix.
            engine = self.map_view.tile_engine
            if engine.active() or engine.shade.active:
                engine.shade.cancel()
                self.map_view.viewport().update()
        self.lod_selector.currentIndexChanged.connect(detail_changed)
        self.map_view.lod_changed.connect(lambda level: self.lod_status.setText(f'当前 LOD {level}'))
        detail_changed()
        toolbar = self.addToolBar('编辑单位')
        self.region_mode_selector = QComboBox()
        self.region_mode_selector.addItem('精细地块编辑', False)
        self.region_mode_selector.addItem('地区整体编辑', True)
        self.region_mode_selector.setToolTip('地区模式：浏览工具下已选国家时单击直接整体划归；选择工具仅选择。中键或空格拖动平移。')
        toolbar.addWidget(self.region_mode_selector)
        self.region_mode_selector.currentIndexChanged.connect(lambda: self.map_view.set_region_mode(self.region_mode_selector.currentData()))
        self.map_view.feature_clicked.connect(self._region_map_clicked)
        self.region_list = QListWidget()
        layout.addWidget(self.region_list)
        self.region_buttons = []
        for text, callback in [('用选中地块创建地区', self._create_region_dialog),
                               ('重命名地区', self._rename_region_dialog),
                               ('编辑描述', self._describe_region_dialog),
                               ('将选中地块添加为成员', lambda: self._edit_region_members(True)),
                               ('从地区移除选中成员', lambda: self._edit_region_members(False)),
                               ('选择并定位地区', self.select_region),
                               ('查看地区成员', self._show_region_members),
                               ('整个地区划归当前国家', self.assign_current_region),
                               ('清除整个地区归属', lambda: self.assign_current_region(clear=True)),
                               ('删除地区（仅解除分组）', self._delete_region_dialog)]:
            button = QPushButton(text)
            button.clicked.connect(lambda checked=False, fn=callback: self._region_action(fn))
            layout.addWidget(button)
            self.region_buttons.append(button)
        dock.setWidget(body)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)
        self.tabifyDockWidget(self.country_panel, dock)
        self.country_panel.raise_()
        self.menuBar().addMenu('地区').addAction(dock.toggleViewAction())
        self.refresh_regions()

    def _region_map_clicked(self, feature):
        if self.map_view.region_mode and self.map_view.tool == 'browse' and self._is_editor_ready() and self.editor.project.current_country_id:
            self._apply_edit(self.editor.assign_many(self.map_view.edit_members(feature.feature_id), self.editor.project.current_country_id))

    def refresh_regions(self):
        if not hasattr(self, 'region_list'):
            return
        self.region_mode_selector.setEnabled(self._is_editor_ready() and not self.editor.stroke_active)
        self.map_view.sync_regions()
        current = self.region_list.currentItem()
        key = current.data(Qt.ItemDataRole.UserRole) if current else None
        self.region_list.clear()
        for region in self.editor.project.regions.values():
            item = QListWidgetItem(f'{region.name} · {len(region.member_feature_ids)} 地块 · {ownership_status(region, self.editor.project)}')
            item.setData(Qt.ItemDataRole.UserRole, region.region_id)
            item.setToolTip(region.description or '用户逻辑分组，不代表经核验的真实历史行政区')
            self.region_list.addItem(item)
            if region.region_id == key:
                self.region_list.setCurrentItem(item)
        if self.region_list.currentRow() < 0 and self.region_list.count():
            self.region_list.setCurrentRow(0)
        for button in self.region_buttons:
            button.setEnabled(self._is_editor_ready() and not self.editor.stroke_active)

    def current_region(self):
        item = self.region_list.currentItem()
        if item is None:
            raise ValueError('请先在地区列表选择一个地区')
        return self.editor.project.regions[item.data(Qt.ItemDataRole.UserRole)]

    def _region_action(self, callback):
        try:
            self.map_view.finish_stroke()
            if not self._is_editor_ready():
                raise ValueError('请先切换到已加载的可编辑地理工作区')
            callback()
        except (ValueError, KeyError) as exc:
            QMessageBox.warning(self, '地区操作未完成', str(exc))

    def _create_region_dialog(self):
        if not self.map_view.selected_ids:
            raise ValueError('请先使用选择工具选择一个或多个基础地块')
        name, ok = QInputDialog.getText(self, '创建自定义地区', '地区名称：')
        if ok:
            key, event = self.editor.create_region(name, self.map_view.selected_ids)
            self._apply_edit(event)
            for row in range(self.region_list.count()):
                if self.region_list.item(row).data(Qt.ItemDataRole.UserRole) == key:
                    self.region_list.setCurrentRow(row)

    def _rename_region_dialog(self):
        region = self.current_region()
        name, ok = QInputDialog.getText(self, '重命名地区', '名称：', text=region.name)
        if ok:
            self._apply_edit(self.editor.update_region(region.region_id, name=name))

    def _describe_region_dialog(self):
        region = self.current_region()
        text, ok = QInputDialog.getMultiLineText(self, '地区描述', '描述：', region.description)
        if ok:
            self._apply_edit(self.editor.update_region(region.region_id, description=text))

    def _edit_region_members(self, adding):
        region = self.current_region()
        selected = self.map_view.selected_ids
        if not selected:
            raise ValueError('请先选择需要添加或移除的基础地块')
        members = set(region.member_feature_ids)
        members = members | selected if adding else members - selected
        self._apply_edit(self.editor.update_region(region.region_id, members=members))

    def select_region(self):
        region = self.current_region()
        self.map_view.cancel_selection()
        self.layer_actions['ADM1'].setChecked(True)
        self.map_view.set_selection(region.member_feature_ids)
        rect = QRectF()
        for fid in region.member_feature_ids:
            for item in self.map_view.feature_items[fid]:
                rect = rect.united(item.sceneBoundingRect())
        self.map_view.fitInView(rect.adjusted(-.2, -.2, .2, .2), Qt.AspectRatioMode.KeepAspectRatio)
        self.map_view.political.update_labels()

    def _show_region_members(self):
        region = self.current_region()
        features = self.map_view.layers['ADM1'].features
        dialog = QMessageBox(self)
        dialog.setWindowTitle(region.name)
        dialog.setText(f'{len(region.member_feature_ids)} 个基础地块；{ownership_status(region, self.editor.project)}')
        dialog.setDetailedText('\n'.join(f'{features[fid].name} | {fid}' for fid in region.member_feature_ids))
        dialog.exec()

    def assign_current_region(self, *, clear=False):
        owner = None if clear else self.editor.project.current_country_id
        if not clear and owner is None:
            raise ValueError('请先选择当前编辑国家')
        self._apply_edit(self.editor.assign_region(self.current_region().region_id, owner))

    def _delete_region_dialog(self):
        region = self.current_region()
        if QMessageBox.question(self, '删除地区', f'解除“{region.name}”的分组？地块和国家归属将保留。',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self._apply_edit(self.editor.delete_region(region.region_id))
