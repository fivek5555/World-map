"""Country management and explicit browse/brush/select/eraser tools."""
from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtWidgets import QLineEdit
from .emblem_ui import ICON_SIZE, symbol_icon
from PySide6.QtWidgets import (QComboBox,QDockWidget,QHBoxLayout,QGridLayout,QLabel,QListWidget,
                              QListWidgetItem,QPushButton,QVBoxLayout,QWidget)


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
        self.search=QLineEdit()
        self.search.setPlaceholderText("搜索国家…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_list)
        layout.addWidget(self.search)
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
        for row in range(self.countries.count()):
            item=self.countries.item(row)
            item.setHidden(query not in item.text().casefold())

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
        snapshot=tuple((c.country_id, c.name, c.color, c.emblem, counts[c.country_id]) for c in project.countries.values())
        if snapshot != self._list_snapshot:
            self._list_snapshot = snapshot
            self.countries.blockSignals(True)
            self.countries.clear()
            for country_id, name, color, art, count in snapshot:
                item=QListWidgetItem(f"{name}  ·  {count} 区")
                item.setData(Qt.ItemDataRole.UserRole,country_id)
                item.setToolTip(f"{name}\n{color}\n{country_id}")
                item.setIcon(self._swatch_icon(color, art))
                self.countries.addItem(item)
                if country_id == project.current_country_id:
                    self.countries.setCurrentItem(item)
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
        current=project.countries.get(project.current_country_id)
        self.active.setText('当前国家  ·  ' + current.name if current else '尚未选择国家')
        self.countries.setToolTip(f'{len(project.countries)} 个国家 · {len(project.ownership)} 个已归属地块')
        idle=ready and not editor.stroke_active
        self.create_button.setEnabled(idle)
        for button in (self.edit_button,self.lore_button,self.delete_button):
            button.setEnabled(idle and current is not None)
        self.mode.setEnabled(idle)
        self.countries.setEnabled(idle)
        self.update_selection(selected_count,idle,current is not None)
