"""Country management and explicit browse/brush/select/eraser tools."""
from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtWidgets import QLineEdit
from .emblem_ui import ICON_SIZE, edit_emblem, symbol_icon
from PySide6.QtWidgets import (QComboBox,QDockWidget,QHBoxLayout,QGridLayout,QLabel,QListWidget,
                              QListWidgetItem,QPushButton,QVBoxLayout,QWidget)


class CountryPanel(QDockWidget):
    create_requested = Signal()
    rename_requested = Signal()
    color_requested = Signal()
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
        find = QHBoxLayout()
        find.addWidget(self.search,1)
        self.flag_button=QPushButton('编辑国旗…')
        self.flag_button.clicked.connect(lambda: edit_emblem(parent,parent.editor.project.current_country_id))
        find.addWidget(self.flag_button)
        layout.addLayout(find)
        self.tool_status=QLabel("已选 0 个行政区")
        self.tool_status.setWordWrap(True)
        layout.addWidget(self.tool_status)
        batches=QGridLayout()
        self.assign_button=QPushButton("批量划归选中")
        self.clear_button=QPushButton("批量清除选中")
        batches.addWidget(self.assign_button,0,0)
        batches.addWidget(self.clear_button,0,1)
        layout.addLayout(batches)
        self.summary=QLabel("领土数量按当前数据集地块计数")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.countries=QListWidget()
        self.countries.setIconSize(ICON_SIZE)
        layout.insertWidget(1,self.countries,1)
        row=QGridLayout()
        self.create_button=QPushButton("创建国家")
        self.rename_button=QPushButton("重命名")
        self.color_button=QPushButton("颜色")
        self.delete_button=QPushButton("删除国家…")
        for index,button in enumerate((self.create_button,self.rename_button,self.color_button,self.delete_button)):
            row.addWidget(button,index//2,index%2)
        layout.addLayout(row)
        self.active=QLabel("当前国家：未选择")
        self.active.setWordWrap(True)
        layout.addWidget(self.active)
        hint=QLabel("单击单选 · Ctrl切换 · Shift添加\n中键 / 空格+左键：平移\n画笔/橡皮擦松开后整笔提交\nCtrl+Z 撤销 · Ctrl+Y 重做\nEsc 取消笔划并清空选中")
        hint.setWordWrap(True)
        self.mode.setToolTip(hint.text())
        self.setWidget(body)
        self.setMinimumWidth(232)
        self.setMaximumWidth(325)
        self.create_button.clicked.connect(self.create_requested)
        self.rename_button.clicked.connect(self.rename_requested)
        self.color_button.clicked.connect(self.color_requested)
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

    def _current_changed(self,current,previous):
        self.current_changed.emit(current.data(Qt.ItemDataRole.UserRole) if current else None)

    def update_selection(self,selected_count,ready,has_country):
        self.tool_status.setText(f"{self.mode.currentText().split(' · ')[0]}\n已选 {selected_count} 个行政区")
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
        self.active.setText(f"当前国家：{current.name}  {current.color}" if current else "当前国家：未选择")
        self.summary.setText(f"{len(project.countries)} 个国家 · {len(project.ownership)} 个已归属地块")
        idle=ready and not editor.stroke_active
        self.create_button.setEnabled(idle)
        for button in (self.rename_button,self.color_button,self.delete_button,self.flag_button):
            button.setEnabled(idle and current is not None)
        self.mode.setEnabled(idle)
        self.countries.setEnabled(idle)
        self.update_selection(selected_count,idle,current is not None)
