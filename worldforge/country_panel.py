"""Country management and explicit browse/brush/select/eraser tools."""
from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import QLineEdit
from .emblem_ui import ICON_SIZE, symbol_icon
from PySide6.QtWidgets import (QComboBox,QDockWidget,QHBoxLayout,QGridLayout,QLabel,QListWidget,
                              QListWidgetItem,QPushButton,QVBoxLayout,QWidget)

ARCHIVED_ROLE = Qt.ItemDataRole.UserRole + 1
ARCHIVED_BRUSH = QBrush(QColor("#8E9AA6"))


class CountryPanel(QDockWidget):
    create_requested = Signal()
    edit_requested = Signal()
    lore_requested = Signal()
    context_lore_requested = Signal(str, object)
    delete_requested = Signal()
    assign_requested = Signal()
    clear_requested = Signal()
    current_changed = Signal(object)

    def __init__(self,parent=None):
        super().__init__("架空国家与领土",parent)
        self.setObjectName("country-panel")
        self.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        body=QWidget()
        layout=QVBoxLayout(body)
        self.mode=QComboBox()
        self.mode.addItem("平移 · 左键拖动地图，Ctrl/Shift 多选","browse")
        self.mode.addItem("画笔 · 左键连续划归","brush")
        self.mode.addItem("橡皮擦 · 左键连续清除","erase")
        self.mode.addItem("选择 · Ctrl 切换 / Shift 添加","select")
        self.mode.addItem("城市 · 点选、创建或移动城市","city")
        self.mode.setParent(body)
        self.mode.hide()
        search_row = QHBoxLayout()
        search_row.setContentsMargins(0, 0, 0, 0)
        search_row.setSpacing(4)
        self.search=QLineEdit()
        self.search.setPlaceholderText("搜索国家…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_list)
        self.hide_archived_btn = QPushButton("仅在图")
        self.hide_archived_btn.setCheckable(True)
        self.hide_archived_btn.setChecked(False)
        self.hide_archived_btn.setVisible(False)
        self.hide_archived_btn.setToolTip("仅显示当前时间节点拥有领土的国家（隐藏 0 领土历史归档国）")
        self.hide_archived_btn.setStyleSheet(
            "QPushButton{padding:3px 7px;font-size:11px;border-radius:4px;}"
            "QPushButton:checked{background:#384336;color:#E6BC68;border:1px solid #E6BC68;font-weight:bold;}"
        )
        self.hide_archived_btn.toggled.connect(self.filter_list)
        search_row.addWidget(self.search, 1)
        search_row.addWidget(self.hide_archived_btn)
        layout.addLayout(search_row)
        self.countries=QListWidget()
        self.countries.setIconSize(ICON_SIZE)
        self.countries.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.countries.customContextMenuRequested.connect(self._on_country_context_menu)
        layout.addWidget(self.countries,1)
        row=QGridLayout()
        self.create_button=QPushButton("创建国家")
        self.edit_button=QPushButton("编辑国家")
        self.lore_button=QPushButton("国家档案")
        self.delete_button=QPushButton("删除")
        row.addWidget(self.create_button,0,0)
        row.addWidget(self.edit_button,0,1)
        row.addWidget(self.lore_button,1,0)
        row.addWidget(self.delete_button,1,1)
        layout.addLayout(row)
        self.active=QLabel()
        self.active.setWordWrap(True)
        self.active.setTextFormat(Qt.PlainText)
        layout.addWidget(self.active)
        self.tool_status=QLabel("已选 0 个行政区")
        self.tool_status.setWordWrap(True)
        layout.addWidget(self.tool_status)
        batches=QGridLayout()
        self.assign_button=QPushButton("批量划归")
        self.clear_button=QPushButton("批量清除")
        batches.addWidget(self.assign_button,0,0)
        batches.addWidget(self.clear_button,0,1)
        layout.addLayout(batches)
        self.setWidget(body)
        self.setMinimumWidth(232)
        self.setMaximumWidth(325)
        self.create_button.clicked.connect(self.create_requested)
        self.edit_button.clicked.connect(self.edit_requested)
        self.lore_button.clicked.connect(self.lore_requested)
        self.countries.itemDoubleClicked.connect(lambda _: self.edit_button.click())
        self.delete_button.clicked.connect(self.delete_requested)
        self.assign_button.clicked.connect(self.assign_requested)
        self.clear_button.clicked.connect(self.clear_requested)
        self.countries.currentItemChanged.connect(self._current_changed)
        self._list_snapshot = None


    def filter_list(self):
        query=self.search.text().strip().casefold()
        hide_archived = (not self.hide_archived_btn.isHidden()) and self.hide_archived_btn.isChecked()
        for row in range(self.countries.count()):
            item=self.countries.item(row)
            is_archived = bool(item.data(ARCHIVED_ROLE))
            text_mismatch = bool(query) and (query not in item.text().casefold())
            item.setHidden(text_mismatch or (hide_archived and is_archived))

    def _on_country_context_menu(self, pos):
        item = self.countries.itemAt(pos)
        if item is None:
            return
        cid = item.data(Qt.ItemDataRole.UserRole)
        if cid:
            self.context_lore_requested.emit(cid, self.countries.viewport().mapToGlobal(pos))

    def _current_changed(self,current,previous):
        self.current_changed.emit(current.data(Qt.ItemDataRole.UserRole) if current else None)

    def update_selection(self,selected_count,ready,has_country):
        self.tool_status.setText(f"{self.mode.currentText().split(' · ')[0]}  ·  已选 {selected_count} 个地块")
        self.assign_button.setEnabled(ready and has_country and selected_count>0)
        self.clear_button.setEnabled(ready and selected_count>0)

    def _swatch_icon(self, color, art=None):
        return symbol_icon(color, art, self.devicePixelRatioF())

    def refresh(self,editor,ready,selected_count=0):
        project=editor.project
        counts=project.counts()
        active_frame = project.timeline.active_frame if not project.timeline.is_empty() else None
        timeline_on = active_frame is not None
        was_hide_archived = self.hide_archived_btn.isChecked()
        if not timeline_on and was_hide_archived:
            self.hide_archived_btn.blockSignals(True)
            self.hide_archived_btn.setChecked(False)
            self.hide_archived_btn.blockSignals(False)
        self.hide_archived_btn.setVisible(timeline_on)
        snapshot=tuple(
            (c.country_id, dc.name, dc.color, dc.emblem, counts[c.country_id],
             c.name, c.color, timeline_on and c.country_id in active_frame.country_overrides,
             timeline_on and counts[c.country_id] == 0)
            for c in project.countries.values()
            for dc in (project.display_country(c.country_id),)
        )
        if snapshot != self._list_snapshot:
            prev = self._list_snapshot
            self._list_snapshot = snapshot
            same_order = (
                prev is not None
                and len(prev) == len(snapshot)
                and self.countries.count() == len(snapshot)
                and all(a[0] == b[0] for a, b in zip(prev, snapshot))
            )
            self.countries.blockSignals(True)
            if same_order:
                for row, (old_row, new_row) in enumerate(zip(prev, snapshot)):
                    if old_row == new_row:
                        continue
                    country_id, name, color, art, count, base_name, base_color, has_ov, is_archived = new_row
                    item = self.countries.item(row)
                    self._apply_country_item(item, country_id, name, color, art, count, base_name, base_color, has_ov, is_archived, refresh_icon=(old_row[2] != color or old_row[3] != art))
            else:
                self.countries.clear()
                for country_id, name, color, art, count, base_name, base_color, has_ov, is_archived in snapshot:
                    item=QListWidgetItem()
                    item.setData(Qt.ItemDataRole.UserRole,country_id)
                    self._apply_country_item(item, country_id, name, color, art, count, base_name, base_color, has_ov, is_archived, refresh_icon=True)
                    self.countries.addItem(item)
                    if country_id == project.current_country_id:
                        self.countries.setCurrentItem(item)
            if self.search.text().strip() or self.hide_archived_btn.isChecked() or was_hide_archived:
                self.filter_list()
            self.countries.blockSignals(False)
        else:
            current_item = self.countries.currentItem()
            current_id = current_item.data(Qt.ItemDataRole.UserRole) if current_item else None
            if current_id != project.current_country_id:
                self.countries.blockSignals(True)
                matched = None
                for row in range(self.countries.count()):
                    it = self.countries.item(row)
                    if it.data(Qt.ItemDataRole.UserRole) == project.current_country_id:
                        matched = it
                        break
                self.countries.setCurrentItem(matched)
                self.countries.blockSignals(False)
            if self.hide_archived_btn.isChecked() or was_hide_archived:
                self.filter_list()
        current=project.display_country(project.current_country_id) if project.current_country_id in project.countries else None
        self.active.setText('当前国家  ·  ' + current.name if current else '尚未选择国家')
        self.countries.setToolTip(f'{len(project.countries)} 个国家 · {len(project.ownership)} 个已归属地块')
        idle=ready and not editor.stroke_active
        self.create_button.setEnabled(idle)
        for button in (self.edit_button,self.lore_button,self.delete_button):
            button.setEnabled(idle and current is not None)
        self.mode.setEnabled(idle)
        self.countries.setEnabled(idle)
        self.hide_archived_btn.setEnabled(idle)
        self.update_selection(selected_count,idle,current is not None)

    def _apply_country_item(self, item, country_id, name, color, art, count, base_name, base_color, has_ov, is_archived, *, refresh_icon: bool):
        badge = " [覆写]" if has_ov else ""
        archived_tag = " [归档]" if is_archived else ""
        item.setText(f"{name}{badge}  ·  {count} 区{archived_tag}")
        item.setData(ARCHIVED_ROLE, is_archived)
        if is_archived:
            item.setForeground(ARCHIVED_BRUSH)
        else:
            item.setData(Qt.ItemDataRole.ForegroundRole, None)
        tip = f"{name}\n{color}\n{country_id}"
        if has_ov:
            tip = f"{name}（本年份覆写）\n基准身份：{base_name} · {base_color}\n双击编辑基准身份；年代覆写请在时间轴「编辑」修改"
        if is_archived:
            tip += "\n当前时间节点无领土（历史归档态）"
        item.setToolTip(tip)
        if refresh_icon:
            item.setIcon(self._swatch_icon(color, art))
