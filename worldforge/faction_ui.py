"""Right-hand faction controls. All mutations go through the active Editor."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDockWidget,
    QGridLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QVBoxLayout, QWidget)

from .emblem_ui import ICON_SIZE, edit_identity

ROLE = Qt.ItemDataRole.UserRole


class FactionDock(QDockWidget):
    def __init__(self, window):
        super().__init__('阵营', window)
        self.host = window
        self.setObjectName('factions')
        self.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.setMinimumWidth(245)
        self.setMaximumWidth(320)
        body = QWidget()
        self.setWidget(body)
        layout = QVBoxLayout(body)
        self.groups = QListWidget()
        layout.addWidget(self.groups, 2)
        grid = QGridLayout()
        layout.addLayout(grid)
        self.controls = []
        for i,(title,operation) in enumerate([('创建阵营',self.create), ('编辑阵营',self.edit), ('阵营档案',self.open_lore), ('解散',self.remove)]):
            button = QPushButton(title)
            button.clicked.connect(lambda checked=False, op=operation:self.run(op))
            self.controls.append(button)
            grid.addWidget(button,i//2,i%2)
        self.groups.itemDoubleClicked.connect(lambda _: self.controls[1].click())
        self.groups.setIconSize(ICON_SIZE)
        self.groups.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.groups.customContextMenuRequested.connect(self._on_group_context_menu)
        self.stats = QLabel()
        self.stats.setWordWrap(True)
        layout.addWidget(self.stats)
        self.members = QListWidget()
        self.members.setIconSize(ICON_SIZE)
        self.members.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.members.setToolTip('Ctrl 或 Shift 多选成员国，双击设为当前编辑国家，右键查看国家情报卡片')
        self.members.itemDoubleClicked.connect(self.activate)
        self.members.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.members.customContextMenuRequested.connect(self._on_member_context_menu)
        layout.addWidget(self.members, 3)
        self.leave = QPushButton('移出选中成员')
        self.leave.clicked.connect(lambda:self.run(self.detach))
        layout.addWidget(self.leave)
        layout.addWidget(QLabel('加入或转入本阵营'))
        self.candidates = QComboBox()
        self.candidates.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.candidates.setMinimumContentsLength(12)
        layout.addWidget(self.candidates)
        self.join = QPushButton('加入 / 转移')
        self.join.clicked.connect(lambda:self.run(self.attach))
        layout.addWidget(self.join)
        self.groups.currentRowChanged.connect(self.details)
        self.members.itemSelectionChanged.connect(self.buttons)
        self.snapshot = None
        self.widget().setEnabled(False)
        self.visibilityChanged.connect(self._panel_visible)

    def _panel_visible(self, visible):
        if visible:
            self.refresh(self.host._is_editor_ready())

    def current(self):
        item = self.groups.currentItem()
        return item.data(ROLE) if item else None

    def refresh(self, ready):
        ed = self.host.editor
        self.widget().setEnabled(ready and not ed.stroke_active)
        if not self.isVisible():
            return
        p = ed.project
        counts = p.counts()
        display_countries = tuple(p.display_country(cid) for cid in p.countries)
        state = (id(ed), p.timeline.active_frame_id, tuple(p.factions.values()), display_countries,
                 counts)
        if state == self.snapshot:
            if self.last_country != p.current_country_id:
                self.follow_country(p)
            return
        self.snapshot = state
        selected = self.current()
        self.groups.blockSignals(True)
        self.groups.clear()
        row = 0
        for i,f in enumerate(p.factions.values()):
            item = QListWidgetItem(self.host.country_panel._swatch_icon(f.color,f.emblem), f.name)
            item.setData(ROLE, f.faction_id)
            item.setToolTip(f'{f.name} · {f.color}')
            self.groups.addItem(item)
            if selected == f.faction_id:
                row = i
        self.groups.setCurrentRow(row)
        self.groups.blockSignals(False)
        self.details()

    def details(self):
        p = self.host.editor.project
        fid = self.current()
        counts = p.counts()
        total = 0
        self.members.clear()
        self.candidates.clear()
        for cid in p.countries:
            c = p.display_country(cid)
            if fid and c.faction_id == fid:
                item = QListWidgetItem(self.host.country_panel._swatch_icon(c.color,c.emblem),
                                       f'{c.name} · {counts[c.country_id]} 块')
                item.setData(ROLE,c.country_id)
                self.members.addItem(item)
                total += counts[c.country_id]
            else:
                origin = p.factions[c.faction_id].name if c.faction_id else '无阵营'
                self.candidates.addItem(f'{c.name} · {origin}',c.country_id)
        self.follow_country(p)
        self.stats.setText(f'成员国 {self.members.count()} · 领土 {total} 块' if fid
                           else '先新建一个阵营，再添加成员国。')
        self.buttons()

    def follow_country(self, p):
        self.last_country = p.current_country_id
        idx = self.candidates.findData(p.current_country_id)
        if idx >= 0:
            self.candidates.setCurrentIndex(idx)
        for i in range(self.members.count()):
            item = self.members.item(i)
            font = item.font()
            font.setBold(item.data(ROLE) == p.current_country_id)
            item.setFont(font)

    def buttons(self):
        for button in self.controls[1:]:
            button.setEnabled(bool(self.current()))
        self.leave.setEnabled(bool(self.members.selectedItems()))
        self.join.setEnabled(bool(self.current() and self.candidates.count()))

    def run(self, operation):
        self.host.map_view.finish_stroke()
        try:
            operation(self.host.editor)
        except (KeyError,ValueError) as exc:
            QMessageBox.warning(self,'阵营操作失败',str(exc))

    def activate(self,item):
        cid = item.data(ROLE)
        self.host._current_country_changed(cid)
        self.host.statusBar().showMessage('当前编辑国家 · '+self.host.editor.project.display_country(cid).name, 3500)

    def create(self, ed):
        fid = edit_identity(self.host, faction=True)
        if fid:
            self.groups.setCurrentRow(list(ed.project.factions).index(fid))

    def edit(self, ed):
        if self.current():
            edit_identity(self.host, self.current(), faction=True)

    def open_lore(self, ed):
        if self.current():
            self.host.open_lore_window('faction', self.current())

    def _on_group_context_menu(self, pos):
        item = self.groups.itemAt(pos)
        if item is None:
            return
        fid = item.data(ROLE)
        if fid and self.host._is_editor_ready() and not self.host.editor.stroke_active:
            self.host.open_faction_card(fid, self.groups.viewport().mapToGlobal(pos))

    def _on_member_context_menu(self, pos):
        item = self.members.itemAt(pos)
        if item is None:
            return
        cid = item.data(ROLE)
        if cid and self.host._is_editor_ready() and not self.host.editor.stroke_active:
            self.host.open_country_card(cid, self.members.viewport().mapToGlobal(pos))

    def remove(self, ed):
        fid = self.current()
        if QMessageBox.question(self,'解散阵营',f'解散“{ed.project.factions[fid].name}”？成员国与领土保留。',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.host._apply_edit(ed.delete_faction(fid))

    def attach(self, ed):
        self.host._apply_edit(ed.transfer_members([self.candidates.currentData()],self.current()))

    def detach(self, ed):
        ids = [i.data(ROLE) for i in self.members.selectedItems()]
        self.host._apply_edit(ed.transfer_members(ids,None))
