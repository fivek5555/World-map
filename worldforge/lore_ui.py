"""架空历史世界观档案独立工作窗口（深色战略主题，非模态，统一走 Editor 命令栈）。"""
from pathlib import Path
import re

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .emblem_ui import ICON_SIZE, image_for, import_image, symbol_icon
from .lore import (
    EVENT_CATEGORIES,
    MAX_CATEGORY_TEXT,
    MAX_DATE_TEXT,
    MAX_MEDIUM_TEXT,
    MAX_MOTTO_TEXT,
    MAX_SHORT_TEXT,
    build_city_dossier,
    build_country_dossier,
    build_faction_dossier,
    export_lore_markdown,
)
from .runtime import documents

ROLE = Qt.ItemDataRole.UserRole

LORE_STYLESHEET = """
QDialog#lore-window {
    background: #202831;
    color: #E4E9EF;
}
QDialog#lore-window QWidget {
    color: #E4E9EF;
}
QFrame#lore-topbar {
    background: #1B232C;
    border-bottom: 1px solid #394756;
}
QFrame#lore-sidebar {
    background: #242E39;
    border-right: 1px solid #394756;
}
QFrame#lore-card {
    background: #28323E;
    border: 1px solid #3F4E5F;
    border-radius: 7px;
}
QLabel#lore-title {
    color: #ECE6DA;
    font-size: 17px;
    font-weight: bold;
}
QLabel#lore-subtitle {
    color: #A6B4C2;
    font-size: 12px;
}
QLabel#lore-section-head {
    color: #E6BC68;
    font-size: 14px;
    font-weight: bold;
}
QLabel#lore-muted {
    color: #9EB0C0;
    font-size: 12px;
}
QLabel#lore-dirty {
    color: #E6BC68;
    font-weight: bold;
}
QListWidget#lore-nav {
    background: #242E39;
    border: 0;
    outline: none;
    padding: 6px;
}
QListWidget#lore-nav::item {
    padding: 10px 10px;
    margin: 2px 0;
    border-radius: 6px;
    color: #D7E0E8;
}
QListWidget#lore-nav::item:hover {
    background: #334252;
}
QListWidget#lore-nav::item:selected {
    background: #E6BC68;
    color: #1B232C;
    font-weight: bold;
}
QListWidget {
    background: #202831;
    border: 1px solid #415061;
    border-radius: 6px;
    outline: none;
    padding: 3px;
}
QListWidget::item {
    padding: 5px 8px;
    border-radius: 4px;
}
QListWidget::item:hover {
    background: #334252;
}
QListWidget::item:selected {
    background: #E6BC68;
    color: #1B232C;
}
QLineEdit, QPlainTextEdit, QComboBox {
    background: #1C242D;
    color: #E4E9EF;
    border: 1px solid #4A5B6E;
    border-radius: 5px;
    padding: 6px 8px;
    selection-background-color: #E6BC68;
    selection-color: #1B232C;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {
    border: 1px solid #E6BC68;
}
QComboBox QAbstractItemView {
    background: #202831;
    color: #E4E9EF;
    selection-background-color: #E6BC68;
    selection-color: #1B232C;
    border: 1px solid #4A5B6E;
}
QPushButton {
    background: #2F3C4A;
    color: #E4E9EF;
    border: 1px solid #4E6074;
    border-radius: 5px;
    padding: 6px 12px;
}
QPushButton:hover {
    background: #3E4F61;
    border-color: #697C90;
}
QPushButton:disabled {
    background: #252E38;
    color: #798796;
    border-color: #364352;
}
QPushButton#primary-btn {
    background: #E6BC68;
    color: #1B232C;
    border: 1px solid #E6BC68;
    font-weight: bold;
}
QPushButton#primary-btn:hover {
    background: #F0CA7D;
}
QPushButton#primary-btn:disabled {
    background: #4B4639;
    color: #8B8575;
    border-color: #4B4639;
}
QPushButton#danger-btn:hover {
    background: #7A3838;
    border-color: #A54C4C;
}
QPushButton#chip-btn {
    background: #24303D;
    border: 1px solid #53667A;
    border-radius: 12px;
    padding: 3px 10px;
    font-size: 12px;
}
QPushButton#chip-btn:hover {
    background: #394B5E;
    border-color: #E6BC68;
}
QPushButton#link-btn {
    background: transparent;
    border: 1px solid #4A5C70;
    border-radius: 4px;
    color: #E6BC68;
    padding: 3px 8px;
    font-size: 12px;
}
QPushButton#link-btn:hover {
    background: #354556;
}
QTabWidget::pane {
    border: 1px solid #3F4E5F;
    border-radius: 6px;
    background: #232C36;
}
QTabBar::tab {
    background: #28323E;
    color: #C7D2DD;
    border: 1px solid #3F4E5F;
    border-bottom: 0;
    padding: 7px 16px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 4px;
}
QTabBar::tab:selected {
    background: #E6BC68;
    color: #1B232C;
    font-weight: bold;
}
QScrollArea {
    background: transparent;
    border: 0;
}
QScrollArea > QWidget > QWidget {
    background: transparent;
}
QSplitter::handle {
    background: #394756;
    width: 2px;
}
QCheckBox {
    spacing: 6px;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 3px;
    border: 1px solid #5B6E82;
    background: #1C242D;
}
QCheckBox::indicator:checked {
    background: #E6BC68;
    border-color: #E6BC68;
}
"""


class FlowLayout(QLayout):
    """简洁自动换行布局，用于展示成员国和年表关联实体标签。"""

    def __init__(self, parent=None, margin=0, spacing=6):
        super().__init__(parent)
        self.setContentsMargins(margin, margin, margin, margin)
        self._spacing = spacing
        self._items = []

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def clear(self):
        while self._items:
            item = self._items.pop()
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect, *, test_only):
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_height = 0
        for item in self._items:
            hint = item.sizeHint()
            next_x = x + hint.width() + self._spacing
            if next_x - self._spacing > eff.right() and line_height > 0:
                x = eff.x()
                y = y + line_height + self._spacing
                next_x = x + hint.width() + self._spacing
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y() + m.bottom()


def _make_card(title=None):
    frame = QFrame()
    frame.setObjectName("lore-card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(14, 12, 14, 12)
    layout.setSpacing(8)
    if title:
        head = QLabel(title)
        head.setObjectName("lore-section-head")
        layout.addWidget(head)
    return frame, layout


def _scroll_container():
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    content = QWidget()
    layout = QVBoxLayout(content)
    layout.setContentsMargins(10, 8, 12, 16)
    layout.setSpacing(12)
    scroll.setWidget(content)
    return scroll, content, layout


def _parse_optional_int(text, subject):
    raw = text.strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{subject}必须为整数（或留空）") from exc


def _portrait_icon(art, dpi):
    if art is None:
        return QIcon()
    pm = QPixmap(round(28 * dpi), round(28 * dpi))
    pm.setDevicePixelRatio(dpi)
    pm.fill(Qt.GlobalColor.transparent)
    img = image_for(art).scaled(round(28 * dpi), round(28 * dpi),
                                Qt.AspectRatioMode.KeepAspectRatio,
                                Qt.TransformationMode.SmoothTransformation)
    with QPainter(pm) as painter:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        x = (28 - img.width() / dpi) / 2
        y = (28 - img.height() / dpi) / 2
        painter.drawImage(QRect(round(x), round(y), round(img.width() / dpi), round(img.height() / dpi)), img)
    return QIcon(pm)


def _color_dot_icon(color_hex, size=14):
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    with QPainter(pm) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(color_hex))
        painter.setPen(QColor(236, 230, 218, 145))
        painter.drawRoundedRect(1, 1, size - 2, size - 2, 3, 3)
    icon = QIcon()
    icon.addPixmap(pm, QIcon.Mode.Normal)
    icon.addPixmap(pm, QIcon.Mode.Disabled)
    return icon


class _LorePageBase(QWidget):
    """世界观单页基类，统一处理草稿脏状态与提交。"""

    def __init__(self, window):
        super().__init__(window)
        self.win = window
        self.host = window.host
        self._loading = False
        self._draft_dirty = False
        self._bound_editor_id = None

    def has_unsaved_draft(self) -> bool:
        return self._draft_dirty

    def apply_draft(self) -> bool:
        return True

    def discard_draft(self):
        self._draft_dirty = False
        self.refresh(force=True)

    def refresh(self, *, force=False):
        raise NotImplementedError

    def _set_dirty(self, dirty: bool):
        self._draft_dirty = bool(dirty)
        self._update_draft_controls()

    def _update_draft_controls(self):
        pass

    def _on_field_edited(self):
        if not self._loading:
            self._set_dirty(True)

    def _make_action_bar(self, *, with_clear=False):
        bar = QHBoxLayout()
        status = QLabel("已同步到项目")
        status.setObjectName("lore-muted")
        apply_btn = QPushButton("应用修改")
        apply_btn.setObjectName("primary-btn")
        apply_btn.setEnabled(False)
        revert_btn = QPushButton("还原")
        revert_btn.setEnabled(False)
        bar.addWidget(status, 1)
        clear_btn = None
        if with_clear:
            clear_btn = QPushButton("清空档案")
            clear_btn.setObjectName("danger-btn")
            bar.addWidget(clear_btn)
        bar.addWidget(revert_btn)
        bar.addWidget(apply_btn)
        return bar, status, apply_btn, revert_btn, clear_btn

    def _sync_action_bar(self, status, apply_btn, revert_btn, *, enabled=True):
        if not enabled:
            status.setText("未选中条目")
            status.setObjectName("lore-muted")
            apply_btn.setEnabled(False)
            revert_btn.setEnabled(False)
        elif self._draft_dirty:
            status.setText("● 有未应用的修改（点击「应用修改」写入撤销历史）")
            status.setObjectName("lore-dirty")
            apply_btn.setEnabled(True)
            revert_btn.setEnabled(True)
        else:
            status.setText("已同步到项目")
            status.setObjectName("lore-muted")
            apply_btn.setEnabled(False)
            revert_btn.setEnabled(False)
        status.style().unpolish(status)
        status.style().polish(status)


# ============================================================================
# 1. 世界总览页
# ============================================================================
class OverviewPage(_LorePageBase):
    def __init__(self, window):
        super().__init__(window)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll, _, col = _scroll_container()
        outer.addWidget(scroll)

        stat_card, stat_lay = _make_card("项目世界观统计")
        self.stats_label = QLabel()
        self.stats_label.setWordWrap(True)
        stat_lay.addWidget(self.stats_label)
        col.addWidget(stat_card)

        form_card, form_lay = _make_card("世界总览设定")
        form = QFormLayout()
        form.setSpacing(10)
        self.title_edit = QLineEdit()
        self.title_edit.setMaxLength(MAX_SHORT_TEXT)
        self.title_edit.setPlaceholderText("例如：西陆群星纪元 / 1949 欧亚架空战局")
        self.era_edit = QLineEdit()
        self.era_edit.setMaxLength(MAX_SHORT_TEXT)
        self.era_edit.setPlaceholderText("支持任意纪年，如 1949、公元前 202 年、新历 34 年")
        self.divergence_edit = QPlainTextEdit()
        self.divergence_edit.setPlaceholderText("描述架空历史与现实分叉的关键转折点（Point of Divergence）…")
        self.divergence_edit.setFixedHeight(80)
        self.summary_edit = QPlainTextEdit()
        self.summary_edit.setPlaceholderText("概述世界的整体格局、国际秩序、科技与文化特征…")
        self.summary_edit.setMinimumHeight(180)
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setPlaceholderText("创作备忘、待补完设定或参考资料备注…")
        self.notes_edit.setMinimumHeight(110)
        form.addRow("世界标题 / 名称", self.title_edit)
        form.addRow("架空年份 / 时期", self.era_edit)
        form.addRow("历史分歧点", self.divergence_edit)
        form.addRow("世界背景概要", self.summary_edit)
        form.addRow("补充备注", self.notes_edit)
        form_lay.addLayout(form)

        bar, self.status_lbl, self.apply_btn, self.revert_btn, _ = self._make_action_bar()
        form_lay.addLayout(bar)
        col.addWidget(form_card)
        col.addStretch()

        self.title_edit.textChanged.connect(self._on_field_edited)
        self.era_edit.textChanged.connect(self._on_field_edited)
        self.divergence_edit.textChanged.connect(self._on_field_edited)
        self.summary_edit.textChanged.connect(self._on_field_edited)
        self.notes_edit.textChanged.connect(self._on_field_edited)
        self.apply_btn.clicked.connect(self.apply_draft)
        self.revert_btn.clicked.connect(self.discard_draft)
        self._last_overview = None

    def _update_draft_controls(self):
        self._sync_action_bar(self.status_lbl, self.apply_btn, self.revert_btn, enabled=True)

    def refresh(self, *, force=False):
        ed = self.host.editor
        p = ed.project
        lore = p.lore
        self.stats_label.setText(
            f"国家 {len(p.countries)}（已建档 {len(lore.countries)}）  ·  "
            f"阵营 {len(p.factions)}（已建档 {len(lore.factions)}）  ·  "
            f"项目城市 {len(p.cities)}（已建档 {len(lore.cities)}）  ·  "
            f"人物 {len(lore.people)}  ·  领导人任期 {len(lore.terms)}  ·  历史年表 {len(lore.events)} 条"
        )
        editor_changed = self._bound_editor_id != id(ed)
        self._bound_editor_id = id(ed)
        if not force and not editor_changed and self._draft_dirty and self._last_overview == lore.overview:
            return
        self._last_overview = lore.overview
        self._loading = True
        try:
            ov = lore.overview
            self.title_edit.setText(ov.title)
            self.era_edit.setText(ov.era)
            self.divergence_edit.setPlainText(ov.divergence)
            self.summary_edit.setPlainText(ov.summary)
            self.notes_edit.setPlainText(ov.notes)
        finally:
            self._loading = False
        self._set_dirty(False)

    def apply_draft(self) -> bool:
        if not self.host._is_editor_ready():
            QMessageBox.warning(self.win, "世界总览", "当前地图尚未就绪或不可编辑。")
            return False
        self.host.map_view.finish_stroke()
        try:
            event = self.host.editor.update_world_overview(
                title=self.title_edit.text(),
                era=self.era_edit.text(),
                divergence=self.divergence_edit.toPlainText(),
                summary=self.summary_edit.toPlainText(),
                notes=self.notes_edit.toPlainText(),
            )
        except ValueError as exc:
            QMessageBox.warning(self.win, "世界总览保存失败", str(exc))
            return False
        self._last_overview = self.host.editor.project.lore.overview
        self._set_dirty(False)
        self.host._apply_edit(event)
        return True


# ============================================================================
# 2. 国家档案页
# ============================================================================
class CountryLorePage(_LorePageBase):
    def __init__(self, window):
        super().__init__(window)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter)

        # 左栏：国家列表
        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(8, 8, 6, 8)
        left_lay.setSpacing(6)
        self.search = QLineEdit()
        self.search.setPlaceholderText("筛选国家…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter_list)
        left_lay.addWidget(self.search)
        self.listing = QListWidget()
        self.listing.setIconSize(ICON_SIZE)
        left_lay.addWidget(self.listing, 1)
        splitter.addWidget(left)

        # 右栏：详情区
        scroll, _, right_lay = _scroll_container()
        self.empty_hint = QLabel("当前项目尚未创建国家。请先在主界面右侧「国家」面板创建国家。")
        self.empty_hint.setObjectName("lore-muted")
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right_lay.addWidget(self.empty_hint)

        self.detail_box = QWidget()
        dlay = QVBoxLayout(self.detail_box)
        dlay.setContentsMargins(0, 0, 0, 0)
        dlay.setSpacing(12)
        right_lay.addWidget(self.detail_box)

        # 动态地图汇总卡
        sum_card, sum_lay = _make_card("当前地图状态（实时汇总）")
        top_row = QHBoxLayout()
        self.flag_label = QLabel()
        self.flag_label.setFixedSize(76, 52)
        self.flag_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.flag_label.setStyleSheet("background:#1C242D;border:1px solid #425264;border-radius:5px")
        top_row.addWidget(self.flag_label)
        meta_col = QVBoxLayout()
        self.name_label = QLabel()
        self.name_label.setObjectName("lore-title")
        self.meta_label = QLabel()
        self.meta_label.setWordWrap(True)
        self.meta_label.setObjectName("lore-muted")
        meta_col.addWidget(self.name_label)
        meta_col.addWidget(self.meta_label)
        top_row.addLayout(meta_col, 1)
        sum_lay.addLayout(top_row)

        quick_row = QHBoxLayout()
        self.locate_btn = QPushButton("在地图上定位并选中")
        self.locate_btn.clicked.connect(self._locate_country)
        self.jump_faction_btn = QPushButton("查看所属阵营档案")
        self.jump_faction_btn.setObjectName("link-btn")
        self.jump_faction_btn.clicked.connect(self._jump_faction)
        self.jump_capital_btn = QPushButton("查看首都档案")
        self.jump_capital_btn.setObjectName("link-btn")
        self.jump_capital_btn.clicked.connect(self._jump_capital)
        self.era_override_btn = QPushButton("本年份国名/颜色覆写")
        self.era_override_btn.setObjectName("link-btn")
        self.era_override_btn.clicked.connect(self._edit_era_override)
        quick_row.addWidget(self.locate_btn)
        quick_row.addWidget(self.jump_faction_btn)
        quick_row.addWidget(self.jump_capital_btn)
        quick_row.addWidget(self.era_override_btn)
        quick_row.addStretch()
        sum_lay.addLayout(quick_row)
        dlay.addWidget(sum_card)

        # 国家档案编辑表单
        edit_card, edit_lay = _make_card("国家世界观档案")
        form = QFormLayout()
        form.setSpacing(9)
        self.official_edit = QLineEdit()
        self.official_edit.setMaxLength(MAX_MEDIUM_TEXT)
        self.official_edit.setPlaceholderText("例如：西陆美利坚合众联邦 / 大不列颠帝国")
        self.gov_edit = QLineEdit()
        self.gov_edit.setMaxLength(MAX_MEDIUM_TEXT)
        self.gov_edit.setPlaceholderText("例如：议会共和制、二元君主立宪制、军政府")
        self.ideology_edit = QLineEdit()
        self.ideology_edit.setMaxLength(MAX_MEDIUM_TEXT)
        self.ideology_edit.setPlaceholderText("例如：社会民主主义、保守自由主义、民族工团主义")
        self.motto_edit = QLineEdit()
        self.motto_edit.setMaxLength(MAX_MOTTO_TEXT)
        self.motto_edit.setPlaceholderText("国家格言或官方口号")
        self.summary_edit = QPlainTextEdit()
        self.summary_edit.setMinimumHeight(160)
        self.summary_edit.setPlaceholderText("国家建国渊源、政治结构、军政实力与历史背景…")
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setMinimumHeight(90)
        self.notes_edit.setPlaceholderText("补充备注…")
        form.addRow("国号全称", self.official_edit)
        form.addRow("政体 / 政治体制", self.gov_edit)
        form.addRow("意识形态 / 倾向", self.ideology_edit)
        form.addRow("国家格言 / 口号", self.motto_edit)
        form.addRow("历史背景与国情", self.summary_edit)
        form.addRow("备注", self.notes_edit)
        edit_lay.addLayout(form)

        bar, self.status_lbl, self.apply_btn, self.revert_btn, self.clear_btn = self._make_action_bar(with_clear=True)
        edit_lay.addLayout(bar)
        dlay.addWidget(edit_card)

        # 关联任期与年表速览
        rel_card, rel_lay = _make_card("关联领导人任期与历史年表")
        term_head = QHBoxLayout()
        term_head.addWidget(QLabel("领导人任期记录"))
        self.manage_terms_btn = QPushButton("前往管理该国任期 →")
        self.manage_terms_btn.setObjectName("link-btn")
        self.manage_terms_btn.clicked.connect(self._open_country_terms)
        term_head.addStretch()
        term_head.addWidget(self.manage_terms_btn)
        rel_lay.addLayout(term_head)
        self.terms_chips = FlowLayout()
        rel_lay.addLayout(self.terms_chips)

        rel_lay.addWidget(QLabel("相关历史年表事件"))
        self.events_chips = FlowLayout()
        rel_lay.addLayout(self.events_chips)
        dlay.addWidget(rel_card)
        right_lay.addStretch()

        splitter.addWidget(scroll)
        splitter.setSizes([255, 720])

        self._current_id = None
        self._last_record = None
        self.listing.currentItemChanged.connect(self._on_selection_changed)
        for w in (self.official_edit, self.gov_edit, self.ideology_edit, self.motto_edit):
            w.textChanged.connect(self._on_field_edited)
        for w in (self.summary_edit, self.notes_edit):
            w.textChanged.connect(self._on_field_edited)
        self.apply_btn.clicked.connect(self.apply_draft)
        self.revert_btn.clicked.connect(self.discard_draft)
        self.clear_btn.clicked.connect(self._clear_lore)

    def _update_draft_controls(self):
        self._sync_action_bar(self.status_lbl, self.apply_btn, self.revert_btn, enabled=self._current_id is not None)
        has_lore = bool(self._current_id and self._current_id in self.host.editor.project.lore.countries)
        self.clear_btn.setEnabled(has_lore)

    def _filter_list(self):
        q = self.search.text().strip().casefold()
        for i in range(self.listing.count()):
            item = self.listing.item(i)
            item.setHidden(q not in item.text().casefold())

    def select_country(self, country_id):
        for i in range(self.listing.count()):
            item = self.listing.item(i)
            if item.data(ROLE) == country_id:
                self.listing.setCurrentRow(i)
                self.listing.scrollToItem(item)
                return True
        return False

    def _on_selection_changed(self, current, previous):
        if self._loading:
            return
        new_id = current.data(ROLE) if current else None
        if new_id == self._current_id:
            return
        if self._draft_dirty and not self.win.confirm_leave_draft(self):
            self._loading = True
            try:
                self.listing.setCurrentItem(previous)
            finally:
                self._loading = False
            return
        self._current_id = new_id
        self._load_detail(force=True)

    def refresh(self, *, force=False):
        ed = self.host.editor
        p = ed.project
        editor_changed = self._bound_editor_id != id(ed)
        self._bound_editor_id = id(ed)
        if editor_changed:
            self._current_id = p.current_country_id if p.current_country_id in p.countries else None
            self._draft_dirty = False
        if self._current_id not in p.countries:
            self._current_id = p.current_country_id if p.current_country_id in p.countries else next(iter(p.countries), None)
            self._draft_dirty = False

        self._loading = True
        try:
            self.listing.clear()
            selected_row = -1
            for idx, (cid, c) in enumerate(p.countries.items()):
                dc = p.display_country(cid)
                mark = " · 已建档" if cid in p.lore.countries else ""
                ov_mark = " [本年覆写]" if dc.name != c.name or dc.color != c.color else ""
                item = QListWidgetItem(symbol_icon(dc.color, dc.emblem, self.devicePixelRatioF()), f"{dc.name}{ov_mark}{mark}")
                item.setData(ROLE, cid)
                item.setToolTip(f"{dc.name} ({dc.color})" + (f"\n基准：{c.name} ({c.color})" if ov_mark else ""))
                self.listing.addItem(item)
                if cid == self._current_id:
                    selected_row = idx
            if selected_row >= 0:
                self.listing.setCurrentRow(selected_row)
            self._filter_list()
        finally:
            self._loading = False
        self._load_detail(force=force or editor_changed)

    def _load_detail(self, *, force=False):
        ed = self.host.editor
        p = ed.project
        cid = self._current_id
        if cid is None or cid not in p.countries:
            self.empty_hint.setVisible(True)
            self.detail_box.setVisible(False)
            self._set_dirty(False)
            return
        self.empty_hint.setVisible(False)
        self.detail_box.setVisible(True)

        base_c = p.countries[cid]
        c = p.display_country(cid)
        counts = p.counts()
        faction = p.factions.get(c.faction_id) if c.faction_id else None
        cap_id = p.capitals.get(cid)
        cap = p.cities.get(cap_id) if cap_id else None
        city_cnt = sum(1 for city in p.cities.values() if ed.city_owner(city.city_id) == cid)

        if c.emblem is not None:
            d = self.devicePixelRatioF()
            pix = QPixmap.fromImage(image_for(c.emblem)).scaled(
                round(72 * d), round(48 * d),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            pix.setDevicePixelRatio(d)
            self.flag_label.setPixmap(pix)
        else:
            pm = QPixmap(44, 28)
            pm.fill(QColor(c.color))
            self.flag_label.setPixmap(pm)

        self.name_label.setText(c.name + (f"（基准：{base_c.name}）" if c.name != base_c.name else ""))
        self.meta_label.setText(
            f"配色：{c.color.upper()}   ·   阵营：{faction.name if faction else '无阵营'}   ·   "
            f"首都：{cap.name if cap else '未设定'}\n"
            f"当前领土：{counts[cid]} 块   ·   境内项目城市：{city_cnt} 座"
        )
        self.jump_faction_btn.setVisible(faction is not None)
        self.jump_capital_btn.setVisible(cap is not None)
        self.era_override_btn.setVisible(ed.timeline_enabled)

        # 刷新关联芯片（只读）
        self.terms_chips.clear()
        c_terms = p.lore.sorted_terms(cid)
        if c_terms:
            for term in c_terms:
                holder = (
                    p.lore.people[term.person_id].name
                    if term.person_id and term.person_id in p.lore.people
                    else term.holder_name
                )
                star = "★ " if term.is_current else ""
                span = "–".join(x for x in (term.start_date, term.end_date) if x)
                text = f"{star}{term.office}：{holder}" + (f" ({span})" if span else "")
                btn = QPushButton(text)
                btn.setObjectName("chip-btn")
                if term.person_id and term.person_id in p.lore.people:
                    btn.clicked.connect(lambda _=False, pid=term.person_id: self.win.navigate("person", pid))
                else:
                    btn.clicked.connect(lambda _=False, tid=term.term_id: self.win.navigate("term", tid))
                self.terms_chips.addWidget(btn)
        else:
            lbl = QLabel("暂无领导人任期记录")
            lbl.setObjectName("lore-muted")
            self.terms_chips.addWidget(lbl)

        self.events_chips.clear()
        c_events = [e for e in p.lore.sorted_events() if cid in e.country_ids]
        if c_events:
            for ev in c_events:
                label = (f"[{ev.date_text}] " if ev.date_text else "") + ev.title
                btn = QPushButton(label)
                btn.setObjectName("chip-btn")
                btn.clicked.connect(lambda _=False, eid=ev.event_id: self.win.navigate("event", eid))
                self.events_chips.addWidget(btn)
        else:
            lbl = QLabel("暂无关联的历史年表事件")
            lbl.setObjectName("lore-muted")
            self.events_chips.addWidget(lbl)

        record = p.lore.countries.get(cid)
        if not force and self._draft_dirty and self._last_record == record:
            self._update_draft_controls()
            return
        self._last_record = record
        self._loading = True
        try:
            self.official_edit.setText(record.official_name if record else "")
            self.gov_edit.setText(record.government if record else "")
            self.ideology_edit.setText(record.ideology if record else "")
            self.motto_edit.setText(record.motto if record else "")
            self.summary_edit.setPlainText(record.summary if record else "")
            self.notes_edit.setPlainText(record.notes if record else "")
        finally:
            self._loading = False
        self._set_dirty(False)

    def apply_draft(self) -> bool:
        if self._current_id is None:
            return True
        if not self.host._is_editor_ready():
            QMessageBox.warning(self.win, "国家档案", "当前地图尚未就绪或不可编辑。")
            return False
        self.host.map_view.finish_stroke()
        try:
            event = self.host.editor.set_country_lore(
                self._current_id,
                official_name=self.official_edit.text(),
                government=self.gov_edit.text(),
                ideology=self.ideology_edit.text(),
                motto=self.motto_edit.text(),
                summary=self.summary_edit.toPlainText(),
                notes=self.notes_edit.toPlainText(),
            )
        except ValueError as exc:
            QMessageBox.warning(self.win, "国家档案保存失败", str(exc))
            return False
        self._last_record = self.host.editor.project.lore.countries.get(self._current_id)
        self._set_dirty(False)
        self.host._apply_edit(event)
        return True

    def _clear_lore(self):
        if not self._current_id or self._current_id not in self.host.editor.project.lore.countries:
            return
        name = self.host.editor.project.countries[self._current_id].name
        if QMessageBox.question(
            self.win, "清空国家档案", f"清空“{name}”的文字档案？国家领土与地图属性保持不变，可撤销。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        self.host.map_view.finish_stroke()
        event = self.host.editor.set_country_lore(self._current_id)
        self._last_record = None
        self._set_dirty(False)
        self.host._apply_edit(event)

    def _locate_country(self):
        if self._current_id:
            self.host.focus_country_on_map(self._current_id)

    def _jump_faction(self):
        c = self.host.editor.project.countries.get(self._current_id)
        if c and c.faction_id:
            self.win.navigate("faction", c.faction_id)

    def _jump_capital(self):
        cap_id = self.host.editor.project.capitals.get(self._current_id)
        if cap_id:
            self.win.navigate("city", cap_id)

    def _open_country_terms(self):
        if self._current_id:
            self.win.navigate("terms_country", self._current_id)

    def _edit_era_override(self):
        if self._current_id and hasattr(self.host, "open_timeline_frame_editor"):
            self.host.open_timeline_frame_editor(initial_tab=1, initial_country_id=self._current_id)


# ============================================================================
# 3. 阵营档案页
# ============================================================================
class FactionLorePage(_LorePageBase):
    def __init__(self, window):
        super().__init__(window)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter)

        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(8, 8, 6, 8)
        left_lay.setSpacing(6)
        self.search = QLineEdit()
        self.search.setPlaceholderText("筛选阵营…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter_list)
        left_lay.addWidget(self.search)
        self.listing = QListWidget()
        self.listing.setIconSize(ICON_SIZE)
        left_lay.addWidget(self.listing, 1)
        splitter.addWidget(left)

        scroll, _, right_lay = _scroll_container()
        self.empty_hint = QLabel("当前项目尚未创建阵营。请先在主界面右侧「阵营」面板创建阵营。")
        self.empty_hint.setObjectName("lore-muted")
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right_lay.addWidget(self.empty_hint)

        self.detail_box = QWidget()
        dlay = QVBoxLayout(self.detail_box)
        dlay.setContentsMargins(0, 0, 0, 0)
        dlay.setSpacing(12)
        right_lay.addWidget(self.detail_box)

        # 动态汇总卡片
        sum_card, sum_lay = _make_card("阵营状态（实时汇总）")
        top_row = QHBoxLayout()
        self.badge_label = QLabel()
        self.badge_label.setFixedSize(76, 52)
        self.badge_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge_label.setStyleSheet("background:#1C242D;border:1px solid #425264;border-radius:5px")
        top_row.addWidget(self.badge_label)
        meta_col = QVBoxLayout()
        self.name_label = QLabel()
        self.name_label.setObjectName("lore-title")
        self.meta_label = QLabel()
        self.meta_label.setWordWrap(True)
        self.meta_label.setObjectName("lore-muted")
        meta_col.addWidget(self.name_label)
        meta_col.addWidget(self.meta_label)
        top_row.addLayout(meta_col, 1)
        sum_lay.addLayout(top_row)
        sum_lay.addWidget(QLabel("成员国列表（点击打开对应国家档案）"))
        self.members_chips = FlowLayout()
        sum_lay.addLayout(self.members_chips)
        dlay.addWidget(sum_card)

        # 阵营档案表单
        edit_card, edit_lay = _make_card("阵营世界观档案")
        form = QFormLayout()
        form.setSpacing(9)
        self.official_edit = QLineEdit()
        self.official_edit.setMaxLength(MAX_MEDIUM_TEXT)
        self.official_edit.setPlaceholderText("例如：西海共同防务与贸易公约组织")
        self.founded_edit = QLineEdit()
        self.founded_edit.setMaxLength(MAX_MEDIUM_TEXT)
        self.founded_edit.setPlaceholderText("例如：新历 12 年 · 《澄川海权条约》")
        self.charter_edit = QPlainTextEdit()
        self.charter_edit.setFixedHeight(84)
        self.charter_edit.setPlaceholderText("共同防务条款、政治纲领或经济一体化宗旨…")
        self.summary_edit = QPlainTextEdit()
        self.summary_edit.setMinimumHeight(150)
        self.summary_edit.setPlaceholderText("阵营组建过程、内部派系与地缘博弈背景…")
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setMinimumHeight(85)
        self.notes_edit.setPlaceholderText("备注…")
        form.addRow("阵营全称", self.official_edit)
        form.addRow("成立时间 / 条约", self.founded_edit)
        form.addRow("阵营宗旨", self.charter_edit)
        form.addRow("背景简介", self.summary_edit)
        form.addRow("备注", self.notes_edit)
        edit_lay.addLayout(form)

        bar, self.status_lbl, self.apply_btn, self.revert_btn, self.clear_btn = self._make_action_bar(with_clear=True)
        edit_lay.addLayout(bar)
        dlay.addWidget(edit_card)

        rel_card, rel_lay = _make_card("关联人物与历史年表")
        rel_lay.addWidget(QLabel("主要关联人物"))
        self.people_chips = FlowLayout()
        rel_lay.addLayout(self.people_chips)
        rel_lay.addWidget(QLabel("相关历史年表事件"))
        self.events_chips = FlowLayout()
        rel_lay.addLayout(self.events_chips)
        dlay.addWidget(rel_card)
        right_lay.addStretch()

        splitter.addWidget(scroll)
        splitter.setSizes([255, 720])

        self._current_id = None
        self._last_record = None
        self.listing.currentItemChanged.connect(self._on_selection_changed)
        for w in (self.official_edit, self.founded_edit):
            w.textChanged.connect(self._on_field_edited)
        for w in (self.charter_edit, self.summary_edit, self.notes_edit):
            w.textChanged.connect(self._on_field_edited)
        self.apply_btn.clicked.connect(self.apply_draft)
        self.revert_btn.clicked.connect(self.discard_draft)
        self.clear_btn.clicked.connect(self._clear_lore)

    def _update_draft_controls(self):
        self._sync_action_bar(self.status_lbl, self.apply_btn, self.revert_btn, enabled=self._current_id is not None)
        has_lore = bool(self._current_id and self._current_id in self.host.editor.project.lore.factions)
        self.clear_btn.setEnabled(has_lore)

    def _filter_list(self):
        q = self.search.text().strip().casefold()
        for i in range(self.listing.count()):
            item = self.listing.item(i)
            item.setHidden(q not in item.text().casefold())

    def select_faction(self, faction_id):
        for i in range(self.listing.count()):
            item = self.listing.item(i)
            if item.data(ROLE) == faction_id:
                self.listing.setCurrentRow(i)
                self.listing.scrollToItem(item)
                return True
        return False

    def _on_selection_changed(self, current, previous):
        if self._loading:
            return
        new_id = current.data(ROLE) if current else None
        if new_id == self._current_id:
            return
        if self._draft_dirty and not self.win.confirm_leave_draft(self):
            self._loading = True
            try:
                self.listing.setCurrentItem(previous)
            finally:
                self._loading = False
            return
        self._current_id = new_id
        self._load_detail(force=True)

    def refresh(self, *, force=False):
        ed = self.host.editor
        p = ed.project
        editor_changed = self._bound_editor_id != id(ed)
        self._bound_editor_id = id(ed)
        if editor_changed or self._current_id not in p.factions:
            self._current_id = next(iter(p.factions), None)
            self._draft_dirty = False

        self._loading = True
        try:
            self.listing.clear()
            selected_row = -1
            for idx, (fid, f) in enumerate(p.factions.items()):
                mark = " · 已建档" if fid in p.lore.factions else ""
                item = QListWidgetItem(symbol_icon(f.color, f.emblem, self.devicePixelRatioF()), f"{f.name}{mark}")
                item.setData(ROLE, fid)
                self.listing.addItem(item)
                if fid == self._current_id:
                    selected_row = idx
            if selected_row >= 0:
                self.listing.setCurrentRow(selected_row)
            self._filter_list()
        finally:
            self._loading = False
        self._load_detail(force=force or editor_changed)

    def _load_detail(self, *, force=False):
        p = self.host.editor.project
        fid = self._current_id
        if fid is None or fid not in p.factions:
            self.empty_hint.setVisible(True)
            self.detail_box.setVisible(False)
            self._set_dirty(False)
            return
        self.empty_hint.setVisible(False)
        self.detail_box.setVisible(True)

        f = p.factions[fid]
        counts = p.counts()
        members = [c for c in p.countries.values() if c.faction_id == fid]
        total_parcels = sum(counts[c.country_id] for c in members)

        if f.emblem is not None:
            d = self.devicePixelRatioF()
            pix = QPixmap.fromImage(image_for(f.emblem)).scaled(
                round(72 * d), round(48 * d),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            pix.setDevicePixelRatio(d)
            self.badge_label.setPixmap(pix)
        else:
            pm = QPixmap(44, 28)
            pm.fill(QColor(f.color))
            self.badge_label.setPixmap(pm)

        self.name_label.setText(f.name)
        self.meta_label.setText(f"阵营色：{f.color.upper()}   ·   成员国 {len(members)} 个   ·   总领土 {total_parcels} 块")

        self.members_chips.clear()
        if members:
            for m in members:
                btn = QPushButton(f"{m.name} ({counts[m.country_id]} 块)")
                btn.setObjectName("chip-btn")
                btn.setIcon(_color_dot_icon(m.color))
                btn.clicked.connect(lambda _=False, cid=m.country_id: self.win.navigate("country", cid))
                self.members_chips.addWidget(btn)
        else:
            lbl = QLabel("暂无成员国")
            lbl.setObjectName("lore-muted")
            self.members_chips.addWidget(lbl)

        self.people_chips.clear()
        f_people = [person for person in p.lore.people.values() if person.faction_id == fid]
        if f_people:
            for person in f_people:
                btn = QPushButton(person.name + (f" · {person.title}" if person.title else ""))
                btn.setObjectName("chip-btn")
                btn.clicked.connect(lambda _=False, pid=person.person_id: self.win.navigate("person", pid))
                self.people_chips.addWidget(btn)
        else:
            lbl = QLabel("暂无关联人物")
            lbl.setObjectName("lore-muted")
            self.people_chips.addWidget(lbl)

        self.events_chips.clear()
        f_events = [e for e in p.lore.sorted_events() if fid in e.faction_ids]
        if f_events:
            for ev in f_events:
                label = (f"[{ev.date_text}] " if ev.date_text else "") + ev.title
                btn = QPushButton(label)
                btn.setObjectName("chip-btn")
                btn.clicked.connect(lambda _=False, eid=ev.event_id: self.win.navigate("event", eid))
                self.events_chips.addWidget(btn)
        else:
            lbl = QLabel("暂无关联年表事件")
            lbl.setObjectName("lore-muted")
            self.events_chips.addWidget(lbl)

        record = p.lore.factions.get(fid)
        if not force and self._draft_dirty and self._last_record == record:
            self._update_draft_controls()
            return
        self._last_record = record
        self._loading = True
        try:
            self.official_edit.setText(record.official_name if record else "")
            self.founded_edit.setText(record.founded if record else "")
            self.charter_edit.setPlainText(record.charter if record else "")
            self.summary_edit.setPlainText(record.summary if record else "")
            self.notes_edit.setPlainText(record.notes if record else "")
        finally:
            self._loading = False
        self._set_dirty(False)

    def apply_draft(self) -> bool:
        if self._current_id is None:
            return True
        if not self.host._is_editor_ready():
            QMessageBox.warning(self.win, "阵营档案", "当前地图尚未就绪或不可编辑。")
            return False
        self.host.map_view.finish_stroke()
        try:
            event = self.host.editor.set_faction_lore(
                self._current_id,
                official_name=self.official_edit.text(),
                founded=self.founded_edit.text(),
                charter=self.charter_edit.toPlainText(),
                summary=self.summary_edit.toPlainText(),
                notes=self.notes_edit.toPlainText(),
            )
        except ValueError as exc:
            QMessageBox.warning(self.win, "阵营档案保存失败", str(exc))
            return False
        self._last_record = self.host.editor.project.lore.factions.get(self._current_id)
        self._set_dirty(False)
        self.host._apply_edit(event)
        return True

    def _clear_lore(self):
        if not self._current_id or self._current_id not in self.host.editor.project.lore.factions:
            return
        name = self.host.editor.project.factions[self._current_id].name
        if QMessageBox.question(
            self.win, "清空阵营档案", f"清空“{name}”的文字档案？阵营及成员关系保持不变，可撤销。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        self.host.map_view.finish_stroke()
        event = self.host.editor.set_faction_lore(self._current_id)
        self._last_record = None
        self._set_dirty(False)
        self.host._apply_edit(event)


# ============================================================================
# 4. 人物与领导人任期页
# ============================================================================
class _PersonSubPage(_LorePageBase):
    def __init__(self, window):
        super().__init__(window)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter)

        # 左栏
        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(8, 8, 6, 8)
        left_lay.setSpacing(6)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索人物姓名或头衔…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._rebuild_list)
        left_lay.addWidget(self.search)

        self.country_filter = QComboBox()
        self.country_filter.currentIndexChanged.connect(self._rebuild_list)
        left_lay.addWidget(self.country_filter)

        self.listing = QListWidget()
        self.listing.setIconSize(QSize(28, 28))
        left_lay.addWidget(self.listing, 1)

        btn_row = QHBoxLayout()
        self.add_btn = QPushButton("新建人物")
        self.add_btn.setObjectName("primary-btn")
        self.del_btn = QPushButton("删除人物")
        self.del_btn.setObjectName("danger-btn")
        btn_row.addWidget(self.add_btn)
        btn_row.addWidget(self.del_btn)
        left_lay.addLayout(btn_row)
        splitter.addWidget(left)

        # 右栏
        scroll, _, right_lay = _scroll_container()
        self.empty_hint = QLabel("点击左侧「新建人物」创建第一位架空历史人物。")
        self.empty_hint.setObjectName("lore-muted")
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right_lay.addWidget(self.empty_hint)

        self.detail_box = QWidget()
        dlay = QVBoxLayout(self.detail_box)
        dlay.setContentsMargins(0, 0, 0, 0)
        dlay.setSpacing(12)
        right_lay.addWidget(self.detail_box)

        card, card_lay = _make_card("人物档案")
        top = QHBoxLayout()
        portrait_col = QVBoxLayout()
        self.portrait_preview = QLabel("无肖像")
        self.portrait_preview.setFixedSize(112, 132)
        self.portrait_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.portrait_preview.setStyleSheet("background:#1C242D;border:1px solid #445464;border-radius:6px;color:#8D9DAE")
        portrait_col.addWidget(self.portrait_preview)
        p_btns = QHBoxLayout()
        self.import_portrait_btn = QPushButton("导入肖像")
        self.remove_portrait_btn = QPushButton("移除")
        p_btns.addWidget(self.import_portrait_btn)
        p_btns.addWidget(self.remove_portrait_btn)
        portrait_col.addLayout(p_btns)
        portrait_col.addStretch()
        top.addLayout(portrait_col)

        form = QFormLayout()
        form.setSpacing(9)
        self.name_edit = QLineEdit()
        self.name_edit.setMaxLength(MAX_SHORT_TEXT)
        self.title_edit = QLineEdit()
        self.title_edit.setMaxLength(MAX_MEDIUM_TEXT)
        self.title_edit.setPlaceholderText("例如：西陆联邦大执政官、元帅、外交部长")
        self.lifespan_edit = QLineEdit()
        self.lifespan_edit.setMaxLength(MAX_SHORT_TEXT)
        self.lifespan_edit.setPlaceholderText("例如：1892–1964 / 活跃于群星纪元 10–40 年")

        c_row = QHBoxLayout()
        self.country_combo = QComboBox()
        self.jump_country_btn = QPushButton("国家档案")
        self.jump_country_btn.setObjectName("link-btn")
        c_row.addWidget(self.country_combo, 1)
        c_row.addWidget(self.jump_country_btn)

        f_row = QHBoxLayout()
        self.faction_combo = QComboBox()
        self.jump_faction_btn = QPushButton("阵营档案")
        self.jump_faction_btn.setObjectName("link-btn")
        f_row.addWidget(self.faction_combo, 1)
        f_row.addWidget(self.jump_faction_btn)

        form.addRow("姓名 *", self.name_edit)
        form.addRow("头衔 / 称谓", self.title_edit)
        form.addRow("生卒年 / 活跃期", self.lifespan_edit)
        form.addRow("主要关联国家", c_row)
        form.addRow("主要关联阵营", f_row)
        top.addLayout(form, 1)
        card_lay.addLayout(top)

        text_form = QFormLayout()
        text_form.setSpacing(9)
        self.summary_edit = QPlainTextEdit()
        self.summary_edit.setMinimumHeight(140)
        self.summary_edit.setPlaceholderText("人物生平、政治主张、功绩与历史评价…")
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setMinimumHeight(80)
        self.notes_edit.setPlaceholderText("补充备注…")
        text_form.addRow("人物简介", self.summary_edit)
        text_form.addRow("备注", self.notes_edit)
        card_lay.addLayout(text_form)

        bar, self.status_lbl, self.apply_btn, self.revert_btn, _ = self._make_action_bar()
        card_lay.addLayout(bar)
        dlay.addWidget(card)

        rel_card, rel_lay = _make_card("任职履历与关联年表")
        rel_lay.addWidget(QLabel("担任过的国家领导人任期"))
        self.terms_chips = FlowLayout()
        rel_lay.addLayout(self.terms_chips)
        rel_lay.addWidget(QLabel("参与的历史年表事件"))
        self.events_chips = FlowLayout()
        rel_lay.addLayout(self.events_chips)
        dlay.addWidget(rel_card)
        right_lay.addStretch()

        splitter.addWidget(scroll)
        splitter.setSizes([255, 720])

        self._current_id = None
        self._last_record = None
        self._draft_portrait = None

        self.listing.currentItemChanged.connect(self._on_selection_changed)
        self.add_btn.clicked.connect(self._create_person)
        self.del_btn.clicked.connect(self._delete_person)
        self.import_portrait_btn.clicked.connect(self._import_portrait)
        self.remove_portrait_btn.clicked.connect(self._remove_portrait)
        self.jump_country_btn.clicked.connect(lambda: self._jump_entity("country", self.country_combo.currentData()))
        self.jump_faction_btn.clicked.connect(lambda: self._jump_entity("faction", self.faction_combo.currentData()))
        for w in (self.name_edit, self.title_edit, self.lifespan_edit):
            w.textChanged.connect(self._on_field_edited)
        for w in (self.summary_edit, self.notes_edit):
            w.textChanged.connect(self._on_field_edited)
        self.country_combo.currentIndexChanged.connect(self._on_ref_changed)
        self.faction_combo.currentIndexChanged.connect(self._on_ref_changed)
        self.apply_btn.clicked.connect(self.apply_draft)
        self.revert_btn.clicked.connect(self.discard_draft)

    def _on_ref_changed(self):
        self.jump_country_btn.setEnabled(bool(self.country_combo.currentData()))
        self.jump_faction_btn.setEnabled(bool(self.faction_combo.currentData()))
        self._on_field_edited()

    def _jump_entity(self, kind, key):
        if key:
            self.win.navigate(kind, key)

    def _update_draft_controls(self):
        has_sel = self._current_id is not None
        self.del_btn.setEnabled(has_sel)
        self._sync_action_bar(self.status_lbl, self.apply_btn, self.revert_btn, enabled=has_sel)

    def select_person(self, person_id):
        if person_id not in self.host.editor.project.lore.people:
            return False
        self._loading = True
        try:
            self.search.clear()
            self.country_filter.setCurrentIndex(0)
        finally:
            self._loading = False
        self._rebuild_list(prefer=person_id)
        for i in range(self.listing.count()):
            if self.listing.item(i).data(ROLE) == person_id:
                self.listing.setCurrentRow(i)
                self.listing.scrollToItem(self.listing.item(i))
                self._current_id = person_id
                self._load_detail(force=True)
                return True
        return False

    def _on_selection_changed(self, current, previous):
        if self._loading:
            return
        new_id = current.data(ROLE) if current else None
        if new_id == self._current_id:
            return
        if self._draft_dirty and not self.win.confirm_leave_draft(self):
            self._loading = True
            try:
                self.listing.setCurrentItem(previous)
            finally:
                self._loading = False
            return
        self._current_id = new_id
        self._load_detail(force=True)

    def refresh(self, *, force=False):
        ed = self.host.editor
        p = ed.project
        editor_changed = self._bound_editor_id != id(ed)
        self._bound_editor_id = id(ed)
        if editor_changed or self._current_id not in p.lore.people:
            self._current_id = next(iter(p.lore.people), None)
            self._draft_dirty = False

        prev_filter = self.country_filter.currentData()
        self._loading = True
        try:
            self.country_filter.clear()
            self.country_filter.addItem("全部关联国家", None)
            for cid, c in p.countries.items():
                self.country_filter.addItem(c.name, cid)
            idx = self.country_filter.findData(prev_filter)
            self.country_filter.setCurrentIndex(idx if idx >= 0 else 0)

            cur_c = self.country_combo.currentData()
            cur_f = self.faction_combo.currentData()
            self.country_combo.clear()
            self.country_combo.addItem("（无关联国家）", None)
            for cid, c in p.countries.items():
                self.country_combo.addItem(c.name, cid)
            if self._draft_dirty and cur_c in p.countries:
                self.country_combo.setCurrentIndex(self.country_combo.findData(cur_c))

            self.faction_combo.clear()
            self.faction_combo.addItem("（无关联阵营）", None)
            for fid, f in p.factions.items():
                self.faction_combo.addItem(f.name, fid)
            if self._draft_dirty and cur_f in p.factions:
                self.faction_combo.setCurrentIndex(self.faction_combo.findData(cur_f))
        finally:
            self._loading = False

        self._rebuild_list(prefer=self._current_id)
        self._load_detail(force=force or editor_changed)

    def _rebuild_list(self, *_, prefer=None):
        if self._loading and prefer is None:
            return
        p = self.host.editor.project
        q = self.search.text().strip().casefold()
        c_filter = self.country_filter.currentData()
        target = prefer if prefer is not None else self._current_id
        self._loading = True
        try:
            self.listing.clear()
            selected = -1
            for pid, person in p.lore.people.items():
                if c_filter is not None and person.country_id != c_filter:
                    continue
                c_name = p.countries[person.country_id].name if person.country_id in p.countries else ""
                hay = f"{person.name} {person.title} {person.lifespan} {c_name}".casefold()
                if q and q not in hay:
                    continue
                subtitle = " · ".join(x for x in (person.title, c_name) if x)
                text = person.name + (f" ({subtitle})" if subtitle else "")
                item = QListWidgetItem(_portrait_icon(person.portrait, self.devicePixelRatioF()), text)
                item.setData(ROLE, pid)
                self.listing.addItem(item)
                if pid == target:
                    selected = self.listing.count() - 1
            if selected >= 0:
                self.listing.setCurrentRow(selected)
        finally:
            self._loading = False

    def _render_portrait_preview(self):
        art = self._draft_portrait
        self.remove_portrait_btn.setEnabled(art is not None)
        if art is not None:
            d = self.devicePixelRatioF()
            pix = QPixmap.fromImage(image_for(art)).scaled(
                round(104 * d), round(124 * d),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            pix.setDevicePixelRatio(d)
            self.portrait_preview.setPixmap(pix)
        else:
            self.portrait_preview.setPixmap(QPixmap())
            self.portrait_preview.setText("无肖像")

    def _load_detail(self, *, force=False):
        p = self.host.editor.project
        pid = self._current_id
        if pid is None or pid not in p.lore.people:
            self.empty_hint.setVisible(True)
            self.detail_box.setVisible(False)
            self._set_dirty(False)
            return
        self.empty_hint.setVisible(False)
        self.detail_box.setVisible(True)

        # 关联只读区总是更新
        self.terms_chips.clear()
        p_terms = [t for t in p.lore.sorted_terms() if t.person_id == pid]
        if p_terms:
            for term in p_terms:
                cname = p.countries[term.country_id].name if term.country_id in p.countries else ""
                span = "–".join(x for x in (term.start_date, term.end_date) if x)
                star = "★ " if term.is_current else ""
                btn = QPushButton(f"{star}{cname} · {term.office}" + (f" ({span})" if span else ""))
                btn.setObjectName("chip-btn")
                btn.clicked.connect(lambda _=False, tid=term.term_id: self.win.navigate("term", tid))
                self.terms_chips.addWidget(btn)
        else:
            lbl = QLabel("尚未关联任何领导人任期")
            lbl.setObjectName("lore-muted")
            self.terms_chips.addWidget(lbl)

        self.events_chips.clear()
        p_events = [e for e in p.lore.sorted_events() if pid in e.person_ids]
        if p_events:
            for ev in p_events:
                btn = QPushButton((f"[{ev.date_text}] " if ev.date_text else "") + ev.title)
                btn.setObjectName("chip-btn")
                btn.clicked.connect(lambda _=False, eid=ev.event_id: self.win.navigate("event", eid))
                self.events_chips.addWidget(btn)
        else:
            lbl = QLabel("尚未关联任何年表事件")
            lbl.setObjectName("lore-muted")
            self.events_chips.addWidget(lbl)

        person = p.lore.people[pid]
        if not force and self._draft_dirty and self._last_record == person:
            self._update_draft_controls()
            return
        self._last_record = person
        self._draft_portrait = person.portrait
        self._loading = True
        try:
            self.name_edit.setText(person.name)
            self.title_edit.setText(person.title)
            self.lifespan_edit.setText(person.lifespan)
            ci = self.country_combo.findData(person.country_id)
            self.country_combo.setCurrentIndex(ci if ci >= 0 else 0)
            fi = self.faction_combo.findData(person.faction_id)
            self.faction_combo.setCurrentIndex(fi if fi >= 0 else 0)
            self.summary_edit.setPlainText(person.summary)
            self.notes_edit.setPlainText(person.notes)
            self.jump_country_btn.setEnabled(person.country_id is not None)
            self.jump_faction_btn.setEnabled(person.faction_id is not None)
            self._render_portrait_preview()
        finally:
            self._loading = False
        self._set_dirty(False)

    def _import_portrait(self):
        path, _ = QFileDialog.getOpenFileName(
            self.win, "选择人物肖像", "", "图片 (*.png *.jpg *.jpeg *.PNG *.JPG *.JPEG)"
        )
        if not path:
            return
        try:
            art = import_image(path)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self.win, "导入肖像失败", str(exc))
            return
        self._draft_portrait = art
        self._render_portrait_preview()
        self._set_dirty(True)

    def _remove_portrait(self):
        if self._draft_portrait is not None:
            self._draft_portrait = None
            self._render_portrait_preview()
            self._set_dirty(True)

    def apply_draft(self) -> bool:
        if self._current_id is None:
            return True
        if not self.host._is_editor_ready():
            QMessageBox.warning(self.win, "人物档案", "当前地图尚未就绪或不可编辑。")
            return False
        self.host.map_view.finish_stroke()
        try:
            event = self.host.editor.update_person(
                self._current_id,
                name=self.name_edit.text(),
                title=self.title_edit.text(),
                lifespan=self.lifespan_edit.text(),
                country_id=self.country_combo.currentData(),
                faction_id=self.faction_combo.currentData(),
                summary=self.summary_edit.toPlainText(),
                notes=self.notes_edit.toPlainText(),
                portrait=self._draft_portrait,
            )
        except ValueError as exc:
            QMessageBox.warning(self.win, "人物档案保存失败", str(exc))
            return False
        self._last_record = self.host.editor.project.lore.people.get(self._current_id)
        self._set_dirty(False)
        self.host._apply_edit(event)
        return True

    def _create_person(self):
        if self._draft_dirty and not self.win.confirm_leave_draft(self):
            return
        if not self.host._is_editor_ready():
            return
        dlg = QDialog(self.win)
        dlg.setWindowTitle("新建人物")
        form = QFormLayout(dlg)
        name = QLineEdit()
        name.setMaxLength(MAX_SHORT_TEXT)
        name.setPlaceholderText("必填，人物姓名")
        title = QLineEdit()
        title.setMaxLength(MAX_MEDIUM_TEXT)
        title.setPlaceholderText("可选，头衔或职务")
        country = QComboBox()
        country.addItem("（无关联国家）", None)
        p = self.host.editor.project
        for cid, c in p.countries.items():
            country.addItem(c.name, cid)
        default_c = self.country_filter.currentData() or p.current_country_id
        if default_c in p.countries:
            country.setCurrentIndex(country.findData(default_c))
        form.addRow("姓名 *", name)
        form.addRow("头衔 / 称谓", title)
        form.addRow("主要关联国家", country)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("创建")
        btns.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        form.addRow(btns)
        name.setFocus()
        if dlg.exec() != QDialog.DialogCode.Accepted:
            dlg.deleteLater()
            return
        n_val, t_val, c_val = name.text(), title.text(), country.currentData()
        dlg.deleteLater()
        self.host.map_view.finish_stroke()
        try:
            pid, event = self.host.editor.create_person(n_val, title=t_val, country_id=c_val)
        except ValueError as exc:
            QMessageBox.warning(self.win, "新建人物失败", str(exc))
            return
        self._current_id = pid
        self.host._apply_edit(event)
        self.select_person(pid)

    def _delete_person(self):
        if not self._current_id or self._current_id not in self.host.editor.project.lore.people:
            return
        person = self.host.editor.project.lore.people[self._current_id]
        if QMessageBox.question(
            self.win, "删除人物档案",
            f"删除人物“{person.name}”？\n其已关联的任期记录将转为纯文本人名保留，年表中的人物关联将被移除；执行一次撤销即可完整恢复。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        self.host.map_view.finish_stroke()
        event = self.host.editor.delete_person(self._current_id)
        self._current_id = None
        self._draft_dirty = False
        self.host._apply_edit(event)


class _TermsSubPage(_LorePageBase):
    def __init__(self, window):
        super().__init__(window)
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # 顶栏过滤与排序按钮
        top = QHBoxLayout()
        top.addWidget(QLabel("国家筛选"))
        self.country_filter = QComboBox()
        self.country_filter.setMinimumWidth(190)
        self.country_filter.currentIndexChanged.connect(self._on_filter_changed)
        top.addWidget(self.country_filter)
        self.add_btn = QPushButton("新建任期")
        self.add_btn.setObjectName("primary-btn")
        self.del_btn = QPushButton("删除任期")
        self.del_btn.setObjectName("danger-btn")
        self.up_btn = QPushButton("上移")
        self.down_btn = QPushButton("下移")
        self.sort_btn = QPushButton("按排序值重排")
        self.sort_btn.setToolTip("选中特定国家后，按每条任期的数值排序键重排显示顺序")
        for b in (self.add_btn, self.del_btn, self.up_btn, self.down_btn, self.sort_btn):
            top.addWidget(b)
        top.addStretch()
        root.addLayout(top)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, 1)

        self.listing = QListWidget()
        splitter.addWidget(self.listing)

        scroll, _, right_lay = _scroll_container()
        self.empty_hint = QLabel("选择一条领导人任期查看或编辑，或点击上方「新建任期」。")
        self.empty_hint.setObjectName("lore-muted")
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right_lay.addWidget(self.empty_hint)

        self.detail_box = QWidget()
        dlay = QVBoxLayout(self.detail_box)
        dlay.setContentsMargins(0, 0, 0, 0)
        right_lay.addWidget(self.detail_box)

        card, card_lay = _make_card("领导人任期详情")
        form = QFormLayout()
        form.setSpacing(9)
        self.country_combo = QComboBox()
        self.office_edit = QLineEdit()
        self.office_edit.setMaxLength(MAX_SHORT_TEXT)
        self.office_edit.setPlaceholderText("例如：国家元首、执政官、首相、总司令")

        p_row = QHBoxLayout()
        self.person_combo = QComboBox()
        self.jump_person_btn = QPushButton("打开人物档案")
        self.jump_person_btn.setObjectName("link-btn")
        p_row.addWidget(self.person_combo, 1)
        p_row.addWidget(self.jump_person_btn)

        self.holder_edit = QLineEdit()
        self.holder_edit.setMaxLength(MAX_SHORT_TEXT)
        self.holder_edit.setPlaceholderText("未关联人物时必填；已关联人物时可留空")
        self.start_edit = QLineEdit()
        self.start_edit.setMaxLength(MAX_DATE_TEXT)
        self.start_edit.setPlaceholderText("例如：新历 18 年 / 1945 年 5 月")
        self.end_edit = QLineEdit()
        self.end_edit.setMaxLength(MAX_DATE_TEXT)
        self.end_edit.setPlaceholderText("例如：至今 / 1952 年")
        self.sort_key_edit = QLineEdit()
        self.sort_key_edit.setPlaceholderText("可选整数（如 1945 或 194504），与时间轴刻度保持一致")
        self.end_sort_key_edit = QLineEdit()
        self.end_sort_key_edit.setPlaceholderText("可选结束排序键（如 1953 或 195301）；留空按同职务下任自动推算")
        self.current_chk = QCheckBox("标记为该国「当前在任」领导人（单帧模式生效）")
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setMinimumHeight(110)
        self.notes_edit.setPlaceholderText("任期执政重点、政权更迭背景或政变说明…")

        form.addRow("所属国家 *", self.country_combo)
        form.addRow("职务名称 *", self.office_edit)
        form.addRow("关联人物", p_row)
        form.addRow("任职人姓名（兜底）", self.holder_edit)
        form.addRow("任期开始", self.start_edit)
        form.addRow("任期结束", self.end_edit)
        form.addRow("起始排序键", self.sort_key_edit)
        form.addRow("结束排序键", self.end_sort_key_edit)
        form.addRow("", self.current_chk)
        form.addRow("任期备注", self.notes_edit)
        card_lay.addLayout(form)

        bar, self.status_lbl, self.apply_btn, self.revert_btn, _ = self._make_action_bar()
        card_lay.addLayout(bar)
        dlay.addWidget(card)
        right_lay.addStretch()

        splitter.addWidget(scroll)
        splitter.setSizes([310, 650])

        self._current_id = None
        self._last_record = None
        self.listing.currentItemChanged.connect(self._on_selection_changed)
        self.add_btn.clicked.connect(self._create_term)
        self.del_btn.clicked.connect(self._delete_term)
        self.up_btn.clicked.connect(lambda: self._move_term(-1))
        self.down_btn.clicked.connect(lambda: self._move_term(1))
        self.sort_btn.clicked.connect(self._sort_by_key)
        self.jump_person_btn.clicked.connect(self._jump_person)
        for w in (self.office_edit, self.holder_edit, self.start_edit, self.end_edit, self.sort_key_edit, self.end_sort_key_edit):
            w.textChanged.connect(self._on_field_edited)
        self.notes_edit.textChanged.connect(self._on_field_edited)
        self.country_combo.currentIndexChanged.connect(self._on_field_edited)
        self.person_combo.currentIndexChanged.connect(self._on_person_changed)
        self.current_chk.toggled.connect(self._on_field_edited)
        self.apply_btn.clicked.connect(self.apply_draft)
        self.revert_btn.clicked.connect(self.discard_draft)

    def _on_person_changed(self):
        self.jump_person_btn.setEnabled(bool(self.person_combo.currentData()))
        self._on_field_edited()

    def _jump_person(self):
        pid = self.person_combo.currentData()
        if pid:
            self.win.navigate("person", pid)

    def _on_filter_changed(self):
        if self._loading:
            return
        if self._draft_dirty and not self.win.confirm_leave_draft(self):
            return
        self._rebuild_list()

    def select_country_filter(self, country_id):
        idx = self.country_filter.findData(country_id)
        if idx >= 0:
            self.country_filter.setCurrentIndex(idx)

    def select_term(self, term_id):
        term = self.host.editor.project.lore.terms.get(term_id)
        if term is None:
            return False
        self._loading = True
        try:
            idx = self.country_filter.findData(term.country_id)
            if idx >= 0:
                self.country_filter.setCurrentIndex(idx)
        finally:
            self._loading = False
        self._rebuild_list(prefer=term_id)
        for i in range(self.listing.count()):
            if self.listing.item(i).data(ROLE) == term_id:
                self.listing.setCurrentRow(i)
                self.listing.scrollToItem(self.listing.item(i))
                self._current_id = term_id
                self._load_detail(force=True)
                return True
        return False

    def _update_draft_controls(self):
        has_sel = self._current_id is not None
        single_country = self.country_filter.currentData() is not None
        row = self.listing.currentRow()
        count = self.listing.count()
        self.add_btn.setEnabled(bool(self.host.editor.project.countries))
        self.del_btn.setEnabled(has_sel)
        self.up_btn.setEnabled(single_country and has_sel and row > 0)
        self.down_btn.setEnabled(single_country and has_sel and 0 <= row < count - 1)
        self.sort_btn.setEnabled(single_country and count > 1)
        self._sync_action_bar(self.status_lbl, self.apply_btn, self.revert_btn, enabled=has_sel)

    def _on_selection_changed(self, current, previous):
        if self._loading:
            return
        new_id = current.data(ROLE) if current else None
        if new_id == self._current_id:
            return
        if self._draft_dirty and not self.win.confirm_leave_draft(self):
            self._loading = True
            try:
                self.listing.setCurrentItem(previous)
            finally:
                self._loading = False
            return
        self._current_id = new_id
        self._load_detail(force=True)

    def refresh(self, *, force=False):
        ed = self.host.editor
        p = ed.project
        editor_changed = self._bound_editor_id != id(ed)
        self._bound_editor_id = id(ed)
        if editor_changed or self._current_id not in p.lore.terms:
            self._current_id = None
            self._draft_dirty = False

        prev_filter = self.country_filter.currentData()
        cur_c = self.country_combo.currentData()
        cur_p = self.person_combo.currentData()
        self._loading = True
        try:
            self.country_filter.clear()
            self.country_filter.addItem("全部国家", None)
            for cid, c in p.countries.items():
                self.country_filter.addItem(c.name, cid)
            idx = self.country_filter.findData(prev_filter)
            if idx < 0 and editor_changed and p.current_country_id in p.countries:
                idx = self.country_filter.findData(p.current_country_id)
            self.country_filter.setCurrentIndex(idx if idx >= 0 else 0)

            self.country_combo.clear()
            for cid, c in p.countries.items():
                self.country_combo.addItem(c.name, cid)
            if self._draft_dirty and cur_c in p.countries:
                self.country_combo.setCurrentIndex(self.country_combo.findData(cur_c))

            self.person_combo.clear()
            self.person_combo.addItem("（仅填写人名，不关联人物表）", None)
            for pid, person in p.lore.people.items():
                self.person_combo.addItem(person.name + (f" · {person.title}" if person.title else ""), pid)
            if self._draft_dirty and (cur_p is None or cur_p in p.lore.people):
                self.person_combo.setCurrentIndex(self.person_combo.findData(cur_p))
        finally:
            self._loading = False

        self._rebuild_list(prefer=self._current_id)
        self._load_detail(force=force or editor_changed)

    def _rebuild_list(self, prefer=None):
        p = self.host.editor.project
        c_filter = self.country_filter.currentData()
        target = prefer if prefer is not None else self._current_id
        terms = p.lore.sorted_terms(c_filter)
        self._loading = True
        try:
            self.listing.clear()
            selected = -1
            for term in terms:
                holder = (
                    p.lore.people[term.person_id].name
                    if term.person_id and term.person_id in p.lore.people
                    else term.holder_name
                )
                cname = p.countries[term.country_id].name if term.country_id in p.countries else ""
                prefix = f"[{cname}] " if c_filter is None else ""
                star = "★ " if term.is_current else ""
                span = " – ".join(x for x in (term.start_date, term.end_date) if x)
                text = f"{prefix}{star}{term.office} · {holder}" + (f" ({span})" if span else "")
                item = QListWidgetItem(text)
                item.setData(ROLE, term.term_id)
                self.listing.addItem(item)
                if term.term_id == target:
                    selected = self.listing.count() - 1
            if selected < 0 and not self._draft_dirty:
                if self.listing.count() > 0:
                    selected = 0
                    self._current_id = self.listing.item(0).data(ROLE)
                elif self._current_id not in p.lore.terms:
                    self._current_id = None
            if selected >= 0:
                self.listing.setCurrentRow(selected)
        finally:
            self._loading = False
        self._load_detail(force=False)

    def _load_detail(self, *, force=False):
        p = self.host.editor.project
        tid = self._current_id
        if tid is None or tid not in p.lore.terms:
            self.empty_hint.setVisible(True)
            self.detail_box.setVisible(False)
            self._set_dirty(False)
            return
        self.empty_hint.setVisible(False)
        self.detail_box.setVisible(True)
        term = p.lore.terms[tid]
        if not force and self._draft_dirty and self._last_record == term:
            self._update_draft_controls()
            return
        self._last_record = term
        self._loading = True
        try:
            ci = self.country_combo.findData(term.country_id)
            self.country_combo.setCurrentIndex(ci if ci >= 0 else 0)
            self.office_edit.setText(term.office)
            pi = self.person_combo.findData(term.person_id)
            self.person_combo.setCurrentIndex(pi if pi >= 0 else 0)
            self.holder_edit.setText(term.holder_name)
            self.start_edit.setText(term.start_date)
            self.end_edit.setText(term.end_date)
            self.sort_key_edit.setText("" if term.sort_key is None else str(term.sort_key))
            self.end_sort_key_edit.setText("" if term.end_sort_key is None else str(term.end_sort_key))
            self.current_chk.setChecked(term.is_current)
            self.notes_edit.setPlainText(term.notes)
            self.jump_person_btn.setEnabled(term.person_id is not None)
        finally:
            self._loading = False
        self._set_dirty(False)

    def apply_draft(self) -> bool:
        if self._current_id is None:
            return True
        if not self.host._is_editor_ready():
            QMessageBox.warning(self.win, "领导人任期", "当前地图尚未就绪或不可编辑。")
            return False
        self.host.map_view.finish_stroke()
        try:
            sk = _parse_optional_int(self.sort_key_edit.text(), "任期起始排序值")
            esk = _parse_optional_int(self.end_sort_key_edit.text(), "任期结束排序值")
            event = self.host.editor.update_term(
                self._current_id,
                country_id=self.country_combo.currentData(),
                office=self.office_edit.text(),
                person_id=self.person_combo.currentData(),
                holder_name=self.holder_edit.text(),
                start_date=self.start_edit.text(),
                end_date=self.end_edit.text(),
                sort_key=sk,
                end_sort_key=esk,
                is_current=self.current_chk.isChecked(),
                notes=self.notes_edit.toPlainText(),
            )
        except ValueError as exc:
            QMessageBox.warning(self.win, "领导人任期保存失败", str(exc))
            return False
        self._last_record = self.host.editor.project.lore.terms.get(self._current_id)
        self._set_dirty(False)
        self.host._apply_edit(event)
        return True

    def _create_term(self):
        if self._draft_dirty and not self.win.confirm_leave_draft(self):
            return
        p = self.host.editor.project
        if not p.countries:
            QMessageBox.information(self.win, "新建领导人任期", "请先在地图项目中创建至少一个国家。")
            return
        dlg = QDialog(self.win)
        dlg.setWindowTitle("新建领导人任期")
        form = QFormLayout(dlg)
        c_box = QComboBox()
        for cid, c in p.countries.items():
            c_box.addItem(c.name, cid)
        default_c = self.country_filter.currentData() or p.current_country_id
        if default_c in p.countries:
            c_box.setCurrentIndex(c_box.findData(default_c))
        office = QLineEdit()
        office.setMaxLength(MAX_SHORT_TEXT)
        office.setPlaceholderText("必填，例如：国家元首、总理、执政官")
        p_box = QComboBox()
        p_box.addItem("（仅填写人名）", None)
        for pid, person in p.lore.people.items():
            p_box.addItem(person.name, pid)
        holder = QLineEdit()
        holder.setMaxLength(MAX_SHORT_TEXT)
        holder.setPlaceholderText("不关联人物时必填")
        is_cur = QCheckBox("标记为当前在任")
        form.addRow("所属国家 *", c_box)
        form.addRow("职务名称 *", office)
        form.addRow("关联人物", p_box)
        form.addRow("任职人姓名", holder)
        form.addRow("", is_cur)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("创建")
        btns.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        form.addRow(btns)
        office.setFocus()
        if dlg.exec() != QDialog.DialogCode.Accepted:
            dlg.deleteLater()
            return
        cid_v, off_v, pid_v, hold_v, cur_v = (
            c_box.currentData(), office.text(), p_box.currentData(), holder.text(), is_cur.isChecked()
        )
        dlg.deleteLater()
        self.host.map_view.finish_stroke()
        try:
            tid, event = self.host.editor.create_term(
                cid_v, off_v, person_id=pid_v, holder_name=hold_v, is_current=cur_v
            )
        except ValueError as exc:
            QMessageBox.warning(self.win, "新建任期失败", str(exc))
            return
        self._current_id = tid
        self.host._apply_edit(event)
        self.select_term(tid)

    def _delete_term(self):
        if not self._current_id or self._current_id not in self.host.editor.project.lore.terms:
            return
        if QMessageBox.question(
            self.win, "删除任期记录", "删除当前选中的领导人任期记录？此操作可撤销。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        self.host.map_view.finish_stroke()
        event = self.host.editor.delete_term(self._current_id)
        self._current_id = None
        self._draft_dirty = False
        self.host._apply_edit(event)

    def _move_term(self, delta):
        cid = self.country_filter.currentData()
        if cid is None or not self._current_id:
            return
        if self._draft_dirty and not self.win.confirm_leave_draft(self):
            return
        terms = self.host.editor.project.lore.sorted_terms(cid)
        ids = [t.term_id for t in terms]
        idx = ids.index(self._current_id)
        target = idx + delta
        if not (0 <= target < len(ids)):
            return
        ids[idx], ids[target] = ids[target], ids[idx]
        self.host.map_view.finish_stroke()
        event = self.host.editor.reorder_country_terms(cid, ids)
        self.host._apply_edit(event)
        self.select_term(self._current_id)

    def _sort_by_key(self):
        cid = self.country_filter.currentData()
        if cid is None:
            return
        if self._draft_dirty and not self.win.confirm_leave_draft(self):
            return
        terms = self.host.editor.project.lore.sorted_terms(cid)
        ordered = sorted(terms, key=lambda t: (t.sort_key is None, t.sort_key or 0, t.order, t.term_id))
        ids = [t.term_id for t in ordered]
        self.host.map_view.finish_stroke()
        event = self.host.editor.reorder_country_terms(cid, ids)
        self.host._apply_edit(event)


class PeopleTermsPage(_LorePageBase):
    """封装「人物档案」与「国家领导人任期」两个子分页。"""

    def __init__(self, window):
        super().__init__(window)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.tabs = QTabWidget()
        self.people_page = _PersonSubPage(window)
        self.terms_page = _TermsSubPage(window)
        self.tabs.addTab(self.people_page, "人物档案")
        self.tabs.addTab(self.terms_page, "国家领导人任期")
        lay.addWidget(self.tabs)
        self._last_tab = 0
        self.tabs.currentChanged.connect(self._on_tab_changed)

    def _on_tab_changed(self, idx):
        if idx == self._last_tab:
            return
        prev_page = self.people_page if self._last_tab == 0 else self.terms_page
        if prev_page.has_unsaved_draft() and not self.win.confirm_leave_draft(prev_page):
            self.tabs.blockSignals(True)
            self.tabs.setCurrentIndex(self._last_tab)
            self.tabs.blockSignals(False)
            return
        self._last_tab = idx

    def active_subpage(self):
        return self.people_page if self.tabs.currentIndex() == 0 else self.terms_page

    def has_unsaved_draft(self) -> bool:
        return self.people_page.has_unsaved_draft() or self.terms_page.has_unsaved_draft()

    def apply_draft(self) -> bool:
        ok = True
        if self.people_page.has_unsaved_draft():
            ok &= self.people_page.apply_draft()
        if ok and self.terms_page.has_unsaved_draft():
            ok &= self.terms_page.apply_draft()
        return ok

    def discard_draft(self):
        self.people_page.discard_draft()
        self.terms_page.discard_draft()

    def refresh(self, *, force=False):
        self.people_page.refresh(force=force)
        self.terms_page.refresh(force=force)

    def show_person(self, person_id):
        self.tabs.setCurrentIndex(0)
        self._last_tab = 0
        return self.people_page.select_person(person_id)

    def show_term(self, term_id):
        self.tabs.setCurrentIndex(1)
        self._last_tab = 1
        return self.terms_page.select_term(term_id)

    def show_country_terms(self, country_id):
        self.tabs.setCurrentIndex(1)
        self._last_tab = 1
        self.terms_page.select_country_filter(country_id)


# ============================================================================
# 5. 历史年表页
# ============================================================================
class _EntityRefPicker(QWidget):
    """简洁多实体关联控件：已选列表 + 添加下拉 + 移除按钮。"""

    def __init__(self, title, on_change):
        super().__init__()
        self._on_change = on_change
        self._options = []
        self._label_map = {}
        self._selected = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(QLabel(title))
        add_row = QHBoxLayout()
        self.combo = QComboBox()
        self.add_btn = QPushButton("添加")
        self.add_btn.clicked.connect(self._add_selected)
        self.rem_btn = QPushButton("移除")
        self.rem_btn.clicked.connect(self._remove_selected)
        add_row.addWidget(self.combo, 1)
        add_row.addWidget(self.add_btn)
        add_row.addWidget(self.rem_btn)
        lay.addLayout(add_row)
        self.list_widget = QListWidget()
        self.list_widget.setFixedHeight(78)
        self.list_widget.itemDoubleClicked.connect(lambda _: self._remove_selected())
        lay.addWidget(self.list_widget)

    def set_options(self, options):
        """options: list[(id, label)]"""
        self._options = list(options)
        self._label_map = dict(self._options)
        cur = self.combo.currentData()
        self.combo.blockSignals(True)
        self.combo.clear()
        for key, label in self._options:
            self.combo.addItem(label, key)
        idx = self.combo.findData(cur)
        if idx >= 0:
            self.combo.setCurrentIndex(idx)
        self.combo.blockSignals(False)
        self._sync_list()

    def set_selected(self, ids):
        self._selected = [k for k in ids if k in self._label_map]
        self._sync_list()

    def selected_ids(self) -> tuple[str, ...]:
        return tuple(self._selected)

    def _sync_list(self):
        self.list_widget.clear()
        for key in self._selected:
            item = QListWidgetItem(self._label_map.get(key, key))
            item.setData(ROLE, key)
            self.list_widget.addItem(item)
        self.add_btn.setEnabled(bool(self._options))
        self.rem_btn.setEnabled(bool(self._selected))

    def _add_selected(self):
        key = self.combo.currentData()
        if key is None or key in self._selected:
            return
        self._selected.append(key)
        self._sync_list()
        self._on_change()

    def _remove_selected(self):
        item = self.list_widget.currentItem()
        if item is None:
            return
        key = item.data(ROLE)
        if key in self._selected:
            self._selected.remove(key)
            self._sync_list()
            self._on_change()


class TimelinePage(_LorePageBase):
    def __init__(self, window):
        super().__init__(window)
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # 多维筛选栏
        fbar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索事件标题、时间或记述…")
        self.search.setClearButtonEnabled(True)
        self.cat_filter = QComboBox()
        self.country_filter = QComboBox()
        self.faction_filter = QComboBox()
        self.person_filter = QComboBox()
        self.city_filter = QComboBox()
        self.reset_filter_btn = QPushButton("重置")
        fbar.addWidget(self.search, 2)
        for box in (self.cat_filter, self.country_filter, self.faction_filter, self.person_filter, self.city_filter):
            fbar.addWidget(box, 1)
        fbar.addWidget(self.reset_filter_btn)
        root.addLayout(fbar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, 1)

        # 左栏：时间线列表
        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 6, 0)
        left_lay.setSpacing(6)
        self.listing = QListWidget()
        left_lay.addWidget(self.listing, 1)

        b1 = QHBoxLayout()
        self.add_btn = QPushButton("新建事件")
        self.add_btn.setObjectName("primary-btn")
        self.del_btn = QPushButton("删除事件")
        self.del_btn.setObjectName("danger-btn")
        b1.addWidget(self.add_btn)
        b1.addWidget(self.del_btn)
        left_lay.addLayout(b1)

        b2 = QHBoxLayout()
        self.up_btn = QPushButton("同纪年上移")
        self.down_btn = QPushButton("同纪年下移")
        b2.addWidget(self.up_btn)
        b2.addWidget(self.down_btn)
        left_lay.addLayout(b2)
        splitter.addWidget(left)

        # 右栏：详情与多实体关联
        scroll, _, right_lay = _scroll_container()
        self.empty_hint = QLabel("点击左侧「新建事件」记录第一条架空历史年表事件。")
        self.empty_hint.setObjectName("lore-muted")
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right_lay.addWidget(self.empty_hint)

        self.detail_box = QWidget()
        dlay = QVBoxLayout(self.detail_box)
        dlay.setContentsMargins(0, 0, 0, 0)
        dlay.setSpacing(12)
        right_lay.addWidget(self.detail_box)

        # 快速跳转芯片卡
        jump_card, jump_lay = _make_card("关联实体快捷跳转与地图定位")
        self.jump_chips = FlowLayout()
        jump_lay.addLayout(self.jump_chips)
        dlay.addWidget(jump_card)

        # 事件编辑表单
        edit_card, edit_lay = _make_card("年表事件编辑")
        form = QFormLayout()
        form.setSpacing(9)
        self.title_edit = QLineEdit()
        self.title_edit.setMaxLength(MAX_MEDIUM_TEXT)
        self.date_edit = QLineEdit()
        self.date_edit.setMaxLength(MAX_SHORT_TEXT)
        self.date_edit.setPlaceholderText("支持任意历法，例如：群星纪元 14 年秋 / 1949-03-12")
        self.sort_key_edit = QLineEdit()
        self.sort_key_edit.setPlaceholderText("可选整数年份/排序键（如 1949、-202），决定年表先后")
        self.cat_combo = QComboBox()
        self.cat_combo.setEditable(True)
        self.cat_combo.lineEdit().setMaxLength(MAX_CATEGORY_TEXT)
        self.cat_combo.addItem("")
        for cat in EVENT_CATEGORIES:
            self.cat_combo.addItem(cat)
        self.desc_edit = QPlainTextEdit()
        self.desc_edit.setMinimumHeight(140)
        self.desc_edit.setPlaceholderText("详细记述事件起因、经过、参战/签约各方及历史后果…")

        form.addRow("事件标题 *", self.title_edit)
        form.addRow("时间显示文本", self.date_edit)
        form.addRow("数值排序键", self.sort_key_edit)
        form.addRow("事件分类", self.cat_combo)
        form.addRow("详细记述", self.desc_edit)
        edit_lay.addLayout(form)

        # 四类多实体关联选择器（2x2 排布）
        ref_row1 = QHBoxLayout()
        self.country_picker = _EntityRefPicker("关联国家", self._on_field_edited)
        self.faction_picker = _EntityRefPicker("关联阵营", self._on_field_edited)
        ref_row1.addWidget(self.country_picker)
        ref_row1.addWidget(self.faction_picker)
        edit_lay.addLayout(ref_row1)

        ref_row2 = QHBoxLayout()
        self.person_picker = _EntityRefPicker("关联人物", self._on_field_edited)
        self.city_picker = _EntityRefPicker("关联城市", self._on_field_edited)
        ref_row2.addWidget(self.person_picker)
        ref_row2.addWidget(self.city_picker)
        edit_lay.addLayout(ref_row2)

        bar, self.status_lbl, self.apply_btn, self.revert_btn, _ = self._make_action_bar()
        edit_lay.addLayout(bar)
        dlay.addWidget(edit_card)
        right_lay.addStretch()

        splitter.addWidget(scroll)
        splitter.setSizes([310, 665])

        self._current_id = None
        self._last_record = None
        self.search.textChanged.connect(self._rebuild_list)
        for box in (self.cat_filter, self.country_filter, self.faction_filter, self.person_filter, self.city_filter):
            box.currentIndexChanged.connect(self._rebuild_list)
        self.reset_filter_btn.clicked.connect(self._reset_filters)
        self.listing.currentItemChanged.connect(self._on_selection_changed)
        self.add_btn.clicked.connect(self._create_event)
        self.del_btn.clicked.connect(self._delete_event)
        self.up_btn.clicked.connect(lambda: self._move_same_key(-1))
        self.down_btn.clicked.connect(lambda: self._move_same_key(1))
        for w in (self.title_edit, self.date_edit, self.sort_key_edit):
            w.textChanged.connect(self._on_field_edited)
        self.cat_combo.editTextChanged.connect(self._on_field_edited)
        self.desc_edit.textChanged.connect(self._on_field_edited)
        self.apply_btn.clicked.connect(self.apply_draft)
        self.revert_btn.clicked.connect(self.discard_draft)

    def _reset_filters(self):
        self._loading = True
        try:
            self.search.clear()
            for box in (self.cat_filter, self.country_filter, self.faction_filter, self.person_filter, self.city_filter):
                box.setCurrentIndex(0)
        finally:
            self._loading = False
        self._rebuild_list()

    def select_event(self, event_id):
        if event_id not in self.host.editor.project.lore.events:
            return False
        self._reset_filters()
        for i in range(self.listing.count()):
            if self.listing.item(i).data(ROLE) == event_id:
                self.listing.setCurrentRow(i)
                self.listing.scrollToItem(self.listing.item(i))
                self._current_id = event_id
                self._load_detail(force=True)
                return True
        return False

    def _update_draft_controls(self):
        has_sel = self._current_id is not None and self._current_id in self.host.editor.project.lore.events
        self.del_btn.setEnabled(has_sel)
        can_up = can_down = False
        if has_sel:
            ev = self.host.editor.project.lore.events[self._current_id]
            same_group = [e.event_id for e in self.host.editor.project.lore.sorted_events() if e.sort_key == ev.sort_key]
            if self._current_id in same_group:
                pos = same_group.index(self._current_id)
                can_up = pos > 0
                can_down = pos < len(same_group) - 1
        self.up_btn.setEnabled(can_up)
        self.down_btn.setEnabled(can_down)
        self._sync_action_bar(self.status_lbl, self.apply_btn, self.revert_btn, enabled=has_sel)

    def _on_selection_changed(self, current, previous):
        if self._loading:
            return
        new_id = current.data(ROLE) if current else None
        if new_id == self._current_id:
            return
        if self._draft_dirty and not self.win.confirm_leave_draft(self):
            self._loading = True
            try:
                self.listing.setCurrentItem(previous)
            finally:
                self._loading = False
            return
        self._current_id = new_id
        self._load_detail(force=True)

    def refresh(self, *, force=False):
        ed = self.host.editor
        p = ed.project
        editor_changed = self._bound_editor_id != id(ed)
        self._bound_editor_id = id(ed)
        if editor_changed or self._current_id not in p.lore.events:
            self._current_id = None
            self._draft_dirty = False

        # 刷新筛选下拉与多选选项
        prev_cat = self.cat_filter.currentData()
        prev_c = self.country_filter.currentData()
        prev_f = self.faction_filter.currentData()
        prev_p = self.person_filter.currentData()
        prev_city = self.city_filter.currentData()
        self._loading = True
        try:
            cats = sorted({e.category for e in p.lore.events.values() if e.category} | set(EVENT_CATEGORIES))
            self.cat_filter.clear()
            self.cat_filter.addItem("全部分类", None)
            for c in cats:
                self.cat_filter.addItem(c, c)
            self.cat_filter.setCurrentIndex(max(0, self.cat_filter.findData(prev_cat)))

            self.country_filter.clear()
            self.country_filter.addItem("全部国家", None)
            c_opts = [(cid, c.name) for cid, c in p.countries.items()]
            for cid, name in c_opts:
                self.country_filter.addItem(name, cid)
            self.country_filter.setCurrentIndex(max(0, self.country_filter.findData(prev_c)))

            self.faction_filter.clear()
            self.faction_filter.addItem("全部阵营", None)
            f_opts = [(fid, f.name) for fid, f in p.factions.items()]
            for fid, name in f_opts:
                self.faction_filter.addItem(name, fid)
            self.faction_filter.setCurrentIndex(max(0, self.faction_filter.findData(prev_f)))

            self.person_filter.clear()
            self.person_filter.addItem("全部人物", None)
            p_opts = [(pid, person.name) for pid, person in p.lore.people.items()]
            for pid, name in p_opts:
                self.person_filter.addItem(name, pid)
            self.person_filter.setCurrentIndex(max(0, self.person_filter.findData(prev_p)))

            self.city_filter.clear()
            self.city_filter.addItem("全部城市", None)
            city_opts = [(cid, c.name) for cid, c in p.cities.items()]
            for cid, name in city_opts:
                self.city_filter.addItem(name, cid)
            self.city_filter.setCurrentIndex(max(0, self.city_filter.findData(prev_city)))

            self.country_picker.set_options(c_opts)
            self.faction_picker.set_options(f_opts)
            self.person_picker.set_options(p_opts)
            self.city_picker.set_options(city_opts)
        finally:
            self._loading = False

        self._rebuild_list(prefer=self._current_id)
        self._load_detail(force=force or editor_changed)

    def _rebuild_list(self, *_, prefer=None):
        if self._loading and prefer is None:
            return
        p = self.host.editor.project
        q = self.search.text().strip().casefold()
        cat_f = self.cat_filter.currentData()
        c_f = self.country_filter.currentData()
        f_f = self.faction_filter.currentData()
        p_f = self.person_filter.currentData()
        city_f = self.city_filter.currentData()
        target = prefer if prefer is not None else self._current_id

        events = p.lore.sorted_events()
        self._loading = True
        try:
            self.listing.clear()
            selected = -1
            for ev in events:
                if cat_f is not None and ev.category != cat_f:
                    continue
                if c_f is not None and c_f not in ev.country_ids:
                    continue
                if f_f is not None and f_f not in ev.faction_ids:
                    continue
                if p_f is not None and p_f not in ev.person_ids:
                    continue
                if city_f is not None and city_f not in ev.city_ids:
                    continue
                if q:
                    hay = f"{ev.date_text} {ev.title} {ev.category} {ev.description}".casefold()
                    if q not in hay:
                        continue
                d_txt = f"[{ev.date_text}] " if ev.date_text else ""
                c_txt = f" · {ev.category}" if ev.category else ""
                item = QListWidgetItem(f"{d_txt}{ev.title}{c_txt}")
                item.setData(ROLE, ev.event_id)
                self.listing.addItem(item)
                if ev.event_id == target:
                    selected = self.listing.count() - 1
            if selected < 0 and not self._draft_dirty:
                if self.listing.count() > 0:
                    selected = 0
                    self._current_id = self.listing.item(0).data(ROLE)
                elif self._current_id not in p.lore.events:
                    self._current_id = None
            if selected >= 0:
                self.listing.setCurrentRow(selected)
        finally:
            self._loading = False
        self._load_detail(force=False)

    def _rebuild_jump_chips(self, ev):
        p = self.host.editor.project
        self.jump_chips.clear()
        added = False
        for cid in ev.country_ids:
            if cid in p.countries:
                c = p.countries[cid]
                btn = QPushButton(f"国家 · {c.name}")
                btn.setObjectName("chip-btn")
                btn.setIcon(_color_dot_icon(c.color))
                btn.setToolTip("点击打开该国世界观档案")
                btn.clicked.connect(lambda _=False, k=cid: self.win.navigate("country", k))
                self.jump_chips.addWidget(btn)
                loc = QPushButton(f"定位 {c.name}")
                loc.setObjectName("link-btn")
                loc.setToolTip("在主地图选中并缩放到该国疆域")
                loc.clicked.connect(lambda _=False, k=cid: self.host.focus_country_on_map(k))
                self.jump_chips.addWidget(loc)
                added = True
        for fid in ev.faction_ids:
            if fid in p.factions:
                f = p.factions[fid]
                btn = QPushButton(f"阵营 · {f.name}")
                btn.setObjectName("chip-btn")
                btn.setIcon(_color_dot_icon(f.color))
                btn.clicked.connect(lambda _=False, k=fid: self.win.navigate("faction", k))
                self.jump_chips.addWidget(btn)
                added = True
        for pid in ev.person_ids:
            if pid in p.lore.people:
                person = p.lore.people[pid]
                btn = QPushButton(f"人物 · {person.name}")
                btn.setObjectName("chip-btn")
                btn.clicked.connect(lambda _=False, k=pid: self.win.navigate("person", k))
                self.jump_chips.addWidget(btn)
                added = True
        for cid in ev.city_ids:
            if cid in p.cities:
                city = p.cities[cid]
                btn = QPushButton(f"城市 · {city.name}")
                btn.setObjectName("chip-btn")
                btn.clicked.connect(lambda _=False, k=cid: self.win.navigate("city", k))
                self.jump_chips.addWidget(btn)
                loc = QPushButton(f"定位 {city.name}")
                loc.setObjectName("link-btn")
                loc.setToolTip("在主地图居中并缩放到该城市")
                loc.clicked.connect(lambda _=False, k=cid: self.host.focus_city_on_map(k))
                self.jump_chips.addWidget(loc)
                added = True
        if not added:
            lbl = QLabel("此事件尚未关联实体。可在下方添加关联的国家、阵营、人物或城市。")
            lbl.setObjectName("lore-muted")
            self.jump_chips.addWidget(lbl)

    def _load_detail(self, *, force=False):
        p = self.host.editor.project
        eid = self._current_id
        if eid is None or eid not in p.lore.events:
            self.empty_hint.setVisible(True)
            self.detail_box.setVisible(False)
            self._set_dirty(False)
            return
        self.empty_hint.setVisible(False)
        self.detail_box.setVisible(True)
        ev = p.lore.events[eid]
        self._rebuild_jump_chips(ev)

        if not force and self._draft_dirty and self._last_record == ev:
            self._update_draft_controls()
            return
        self._last_record = ev
        self._loading = True
        try:
            self.title_edit.setText(ev.title)
            self.date_edit.setText(ev.date_text)
            self.sort_key_edit.setText("" if ev.sort_key is None else str(ev.sort_key))
            self.cat_combo.setCurrentText(ev.category)
            self.desc_edit.setPlainText(ev.description)
            self.country_picker.set_selected(ev.country_ids)
            self.faction_picker.set_selected(ev.faction_ids)
            self.person_picker.set_selected(ev.person_ids)
            self.city_picker.set_selected(ev.city_ids)
        finally:
            self._loading = False
        self._set_dirty(False)

    def apply_draft(self) -> bool:
        if self._current_id is None:
            return True
        if not self.host._is_editor_ready():
            QMessageBox.warning(self.win, "历史年表", "当前地图尚未就绪或不可编辑。")
            return False
        self.host.map_view.finish_stroke()
        try:
            sk = _parse_optional_int(self.sort_key_edit.text(), "事件排序键")
            event = self.host.editor.update_event(
                self._current_id,
                title=self.title_edit.text(),
                date_text=self.date_edit.text(),
                sort_key=sk,
                category=self.cat_combo.currentText(),
                description=self.desc_edit.toPlainText(),
                country_ids=self.country_picker.selected_ids(),
                faction_ids=self.faction_picker.selected_ids(),
                person_ids=self.person_picker.selected_ids(),
                city_ids=self.city_picker.selected_ids(),
            )
        except ValueError as exc:
            QMessageBox.warning(self.win, "年表事件保存失败", str(exc))
            return False
        self._last_record = self.host.editor.project.lore.events.get(self._current_id)
        self._set_dirty(False)
        self.host._apply_edit(event)
        return True

    def _create_event(self):
        if self._draft_dirty and not self.win.confirm_leave_draft(self):
            return
        if not self.host._is_editor_ready():
            return
        dlg = QDialog(self.win)
        dlg.setWindowTitle("新建历史年表事件")
        form = QFormLayout(dlg)
        title = QLineEdit()
        title.setMaxLength(MAX_MEDIUM_TEXT)
        title.setPlaceholderText("必填，事件标题")
        date_txt = QLineEdit()
        date_txt.setMaxLength(MAX_SHORT_TEXT)
        date_txt.setPlaceholderText("例如：1949 年春 / 群星纪元 18 年")
        sort_k = QLineEdit()
        sort_k.setPlaceholderText("可选整数年份（如 1949），用于自动排序")
        cat = QComboBox()
        cat.setEditable(True)
        cat.addItem("")
        for c in EVENT_CATEGORIES:
            cat.addItem(c)
        form.addRow("事件标题 *", title)
        form.addRow("时间显示文本", date_txt)
        form.addRow("数值排序键", sort_k)
        form.addRow("事件分类", cat)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("创建")
        btns.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        form.addRow(btns)
        title.setFocus()
        if dlg.exec() != QDialog.DialogCode.Accepted:
            dlg.deleteLater()
            return
        t_v, d_v, sk_raw, cat_v = title.text(), date_txt.text(), sort_k.text(), cat.currentText()
        dlg.deleteLater()
        self.host.map_view.finish_stroke()
        try:
            sk = _parse_optional_int(sk_raw, "事件排序键")
            eid, event = self.host.editor.create_event(t_v, date_text=d_v, sort_key=sk, category=cat_v)
        except ValueError as exc:
            QMessageBox.warning(self.win, "新建事件失败", str(exc))
            return
        self._current_id = eid
        self.host._apply_edit(event)
        self.select_event(eid)

    def _delete_event(self):
        if not self._current_id or self._current_id not in self.host.editor.project.lore.events:
            return
        ev = self.host.editor.project.lore.events[self._current_id]
        if QMessageBox.question(
            self.win, "删除年表事件", f"删除事件“{ev.title}”？此操作可撤销。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        self.host.map_view.finish_stroke()
        event = self.host.editor.delete_event(self._current_id)
        self._current_id = None
        self._draft_dirty = False
        self.host._apply_edit(event)

    def _move_same_key(self, delta):
        if not self._current_id or self._current_id not in self.host.editor.project.lore.events:
            return
        if self._draft_dirty and not self.win.confirm_leave_draft(self):
            return
        ev = self.host.editor.project.lore.events[self._current_id]
        same_ids = [e.event_id for e in self.host.editor.project.lore.sorted_events() if e.sort_key == ev.sort_key]
        idx = same_ids.index(self._current_id)
        target = idx + delta
        if not (0 <= target < len(same_ids)):
            return
        same_ids[idx], same_ids[target] = same_ids[target], same_ids[idx]
        self.host.map_view.finish_stroke()
        event = self.host.editor.reorder_same_key_events(ev.sort_key, same_ids)
        self.host._apply_edit(event)
        self.select_event(self._current_id)


# ============================================================================
# 6. 城市档案页
# ============================================================================
class CityLorePage(_LorePageBase):
    def __init__(self, window):
        super().__init__(window)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter)

        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(8, 8, 6, 8)
        left_lay.setSpacing(6)
        self.search = QLineEdit()
        self.search.setPlaceholderText("筛选项目城市…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._rebuild_list)
        left_lay.addWidget(self.search)
        self.country_filter = QComboBox()
        self.country_filter.currentIndexChanged.connect(self._rebuild_list)
        left_lay.addWidget(self.country_filter)
        self.listing = QListWidget()
        left_lay.addWidget(self.listing, 1)
        splitter.addWidget(left)

        scroll, _, right_lay = _scroll_container()
        self.empty_hint = QLabel("当前项目尚无已加入的城市。请先在主界面右侧「城市」面板新建城市或从底库加入项目。")
        self.empty_hint.setObjectName("lore-muted")
        self.empty_hint.setWordWrap(True)
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right_lay.addWidget(self.empty_hint)

        self.detail_box = QWidget()
        dlay = QVBoxLayout(self.detail_box)
        dlay.setContentsMargins(0, 0, 0, 0)
        dlay.setSpacing(12)
        right_lay.addWidget(self.detail_box)

        # 动态城市状态卡
        sum_card, sum_lay = _make_card("城市实时状态（自动随领土归属推导）")
        self.name_label = QLabel()
        self.name_label.setObjectName("lore-title")
        self.meta_label = QLabel()
        self.meta_label.setWordWrap(True)
        self.meta_label.setObjectName("lore-muted")
        sum_lay.addWidget(self.name_label)
        sum_lay.addWidget(self.meta_label)
        qrow = QHBoxLayout()
        self.locate_btn = QPushButton("在地图上定位")
        self.locate_btn.setObjectName("primary-btn")
        self.locate_btn.clicked.connect(self._locate_city)
        self.jump_owner_btn = QPushButton("查看归属国档案")
        self.jump_owner_btn.setObjectName("link-btn")
        self.jump_owner_btn.clicked.connect(self._jump_owner)
        qrow.addWidget(self.locate_btn)
        qrow.addWidget(self.jump_owner_btn)
        qrow.addStretch()
        sum_lay.addLayout(qrow)
        dlay.addWidget(sum_card)

        # 编辑表单
        edit_card, edit_lay = _make_card("城市世界观档案")
        form = QFormLayout()
        form.setSpacing(9)
        self.aliases_edit = QLineEdit()
        self.aliases_edit.setMaxLength(MAX_MOTTO_TEXT)
        self.aliases_edit.setPlaceholderText("古称、别称或不同阵营使用的异名")
        self.role_edit = QLineEdit()
        self.role_edit.setMaxLength(MAX_MEDIUM_TEXT)
        self.role_edit.setPlaceholderText("例如：政治中心、军港、工业重镇、自由商埠")
        self.summary_edit = QPlainTextEdit()
        self.summary_edit.setMinimumHeight(130)
        self.summary_edit.setPlaceholderText("城市风貌、地理要冲、产业与战略地位…")
        self.history_edit = QPlainTextEdit()
        self.history_edit.setMinimumHeight(130)
        self.history_edit.setPlaceholderText("建城渊源、历次易手、重大战役或条约签定地记录…")
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setMinimumHeight(80)
        self.notes_edit.setPlaceholderText("备注…")
        form.addRow("别名 / 旧称", self.aliases_edit)
        form.addRow("定位标签", self.role_edit)
        form.addRow("城市简介", self.summary_edit)
        form.addRow("历史沿革", self.history_edit)
        form.addRow("备注", self.notes_edit)
        edit_lay.addLayout(form)

        bar, self.status_lbl, self.apply_btn, self.revert_btn, self.clear_btn = self._make_action_bar(with_clear=True)
        edit_lay.addLayout(bar)
        dlay.addWidget(edit_card)

        rel_card, rel_lay = _make_card("关联历史年表事件")
        self.events_chips = FlowLayout()
        rel_lay.addLayout(self.events_chips)
        dlay.addWidget(rel_card)
        right_lay.addStretch()

        splitter.addWidget(scroll)
        splitter.setSizes([255, 720])

        self._current_id = None
        self._last_record = None
        self.listing.currentItemChanged.connect(self._on_selection_changed)
        for w in (self.aliases_edit, self.role_edit):
            w.textChanged.connect(self._on_field_edited)
        for w in (self.summary_edit, self.history_edit, self.notes_edit):
            w.textChanged.connect(self._on_field_edited)
        self.apply_btn.clicked.connect(self.apply_draft)
        self.revert_btn.clicked.connect(self.discard_draft)
        self.clear_btn.clicked.connect(self._clear_lore)

    def _update_draft_controls(self):
        self._sync_action_bar(self.status_lbl, self.apply_btn, self.revert_btn, enabled=self._current_id is not None)
        has_lore = bool(self._current_id and self._current_id in self.host.editor.project.lore.cities)
        self.clear_btn.setEnabled(has_lore)

    def select_city(self, city_id):
        if city_id not in self.host.editor.project.cities:
            return False
        self._loading = True
        try:
            self.search.clear()
            self.country_filter.setCurrentIndex(0)
        finally:
            self._loading = False
        self._rebuild_list(prefer=city_id)
        for i in range(self.listing.count()):
            if self.listing.item(i).data(ROLE) == city_id:
                self.listing.setCurrentRow(i)
                self.listing.scrollToItem(self.listing.item(i))
                self._current_id = city_id
                self._load_detail(force=True)
                return True
        return False

    def _on_selection_changed(self, current, previous):
        if self._loading:
            return
        new_id = current.data(ROLE) if current else None
        if new_id == self._current_id:
            return
        if self._draft_dirty and not self.win.confirm_leave_draft(self):
            self._loading = True
            try:
                self.listing.setCurrentItem(previous)
            finally:
                self._loading = False
            return
        self._current_id = new_id
        self._load_detail(force=True)

    def refresh(self, *, force=False):
        ed = self.host.editor
        p = ed.project
        editor_changed = self._bound_editor_id != id(ed)
        self._bound_editor_id = id(ed)
        if editor_changed or self._current_id not in p.cities:
            self._current_id = next(iter(p.cities), None)
            self._draft_dirty = False

        prev_f = self.country_filter.currentData()
        self._loading = True
        try:
            self.country_filter.clear()
            self.country_filter.addItem("全部归属国家", None)
            for cid, c in p.countries.items():
                self.country_filter.addItem(c.name, cid)
            idx = self.country_filter.findData(prev_f)
            self.country_filter.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self._loading = False

        self._rebuild_list(prefer=self._current_id)
        self._load_detail(force=force or editor_changed)

    def _rebuild_list(self, *_, prefer=None):
        if self._loading and prefer is None:
            return
        ed = self.host.editor
        p = ed.project
        q = self.search.text().strip().casefold()
        c_filter = self.country_filter.currentData()
        target = prefer if prefer is not None else self._current_id
        caps = set(p.capitals.values())
        self._loading = True
        try:
            self.listing.clear()
            selected = -1
            for cid, city in p.cities.items():
                owner_id = ed.city_owner(cid)
                if c_filter is not None and owner_id != c_filter:
                    continue
                owner_name = p.countries[owner_id].name if owner_id in p.countries else "未归属"
                cl = p.lore.cities.get(cid)
                extra = f"{cl.aliases} {cl.role}" if cl else ""
                if q and q not in f"{city.name} {owner_name} {extra}".casefold():
                    continue
                icon_ch = "★ " if cid in caps else ("● " if city.importance else "○ ")
                mark = " · 已建档" if cl else ""
                item = QListWidgetItem(f"{icon_ch}{city.name} · {owner_name}{mark}")
                item.setData(ROLE, cid)
                self.listing.addItem(item)
                if cid == target:
                    selected = self.listing.count() - 1
            if selected >= 0:
                self.listing.setCurrentRow(selected)
        finally:
            self._loading = False

    def _load_detail(self, *, force=False):
        ed = self.host.editor
        p = ed.project
        cid = self._current_id
        if cid is None or cid not in p.cities:
            self.empty_hint.setVisible(True)
            self.detail_box.setVisible(False)
            self._set_dirty(False)
            return
        self.empty_hint.setVisible(False)
        self.detail_box.setVisible(True)

        city = p.cities[cid]
        owner_id = ed.city_owner(cid)
        owner = p.countries.get(owner_id) if owner_id else None
        is_cap = bool(owner_id and p.capitals.get(owner_id) == cid)
        rank = "首都 ★" if is_cap else ("重要城市" if city.importance else "普通城市")
        self.name_label.setText(city.name)
        self.meta_label.setText(
            f"当前归属国家：{owner.name if owner else '未归属'}   ·   "
            f"地位：{rank}   ·   经纬度：{city.lon:.4f}°, {city.lat:.4f}°"
        )
        self.jump_owner_btn.setVisible(owner is not None)

        self.events_chips.clear()
        c_events = [e for e in p.lore.sorted_events() if cid in e.city_ids]
        if c_events:
            for ev in c_events:
                btn = QPushButton((f"[{ev.date_text}] " if ev.date_text else "") + ev.title)
                btn.setObjectName("chip-btn")
                btn.clicked.connect(lambda _=False, eid=ev.event_id: self.win.navigate("event", eid))
                self.events_chips.addWidget(btn)
        else:
            lbl = QLabel("暂无关联的历史年表事件")
            lbl.setObjectName("lore-muted")
            self.events_chips.addWidget(lbl)

        record = p.lore.cities.get(cid)
        if not force and self._draft_dirty and self._last_record == record:
            self._update_draft_controls()
            return
        self._last_record = record
        self._loading = True
        try:
            self.aliases_edit.setText(record.aliases if record else "")
            self.role_edit.setText(record.role if record else "")
            self.summary_edit.setPlainText(record.summary if record else "")
            self.history_edit.setPlainText(record.history if record else "")
            self.notes_edit.setPlainText(record.notes if record else "")
        finally:
            self._loading = False
        self._set_dirty(False)

    def apply_draft(self) -> bool:
        if self._current_id is None:
            return True
        if not self.host._is_editor_ready():
            QMessageBox.warning(self.win, "城市档案", "当前地图尚未就绪或不可编辑。")
            return False
        self.host.map_view.finish_stroke()
        try:
            event = self.host.editor.set_city_lore(
                self._current_id,
                aliases=self.aliases_edit.text(),
                role=self.role_edit.text(),
                summary=self.summary_edit.toPlainText(),
                history=self.history_edit.toPlainText(),
                notes=self.notes_edit.toPlainText(),
            )
        except ValueError as exc:
            QMessageBox.warning(self.win, "城市档案保存失败", str(exc))
            return False
        self._last_record = self.host.editor.project.lore.cities.get(self._current_id)
        self._set_dirty(False)
        self.host._apply_edit(event)
        return True

    def _clear_lore(self):
        if not self._current_id or self._current_id not in self.host.editor.project.lore.cities:
            return
        city = self.host.editor.project.cities[self._current_id]
        if QMessageBox.question(
            self.win, "清空城市档案", f"清空“{city.name}”的文字档案？城市坐标与归属不变，可撤销。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        self.host.map_view.finish_stroke()
        event = self.host.editor.set_city_lore(self._current_id)
        self._last_record = None
        self._set_dirty(False)
        self.host._apply_edit(event)

    def _locate_city(self):
        if self._current_id:
            self.host.focus_city_on_map(self._current_id)

    def _jump_owner(self):
        if self._current_id and self._current_id in self.host.editor.project.cities:
            owner_id = self.host.editor.city_owner(self._current_id)
            if owner_id:
                self.win.navigate("country", owner_id)


# ============================================================================
# 全局搜索结果视图
# ============================================================================
class _GlobalSearchPage(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.win = window
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)
        self.header = QLabel("全局搜索结果")
        self.header.setObjectName("lore-section-head")
        lay.addWidget(self.header)
        self.results = QListWidget()
        self.results.itemClicked.connect(self._open_hit)
        self.results.itemDoubleClicked.connect(self._open_hit)
        lay.addWidget(self.results, 1)

    def run_search(self, query):
        q = query.strip().casefold()
        ed = self.win.host.editor
        p = ed.project
        lore = p.lore
        hits = []

        def snippet(text):
            t = " ".join(text.split())
            if not t:
                return ""
            idx = t.casefold().find(q)
            if idx < 0:
                return t[:60]
            start = max(0, idx - 18)
            end = min(len(t), idx + len(q) + 38)
            return ("…" if start > 0 else "") + t[start:end] + ("…" if end < len(t) else "")

        ov = lore.overview
        ov_blob = " ".join((ov.title, ov.era, ov.divergence, ov.summary, ov.notes))
        if q in ov_blob.casefold():
            hits.append(("overview", None, f"[世界总览] {ov.title or '未命名世界'} · {snippet(ov_blob)}"))

        for cid, c in p.countries.items():
            cl = lore.countries.get(cid)
            blob = " ".join(
                (c.name, cl.official_name, cl.government, cl.ideology, cl.motto, cl.summary, cl.notes)
                if cl else (c.name,)
            )
            if q in blob.casefold():
                hits.append(("country", cid, f"[国家档案] {c.name} · {snippet(blob)}"))

        for fid, f in p.factions.items():
            fl = lore.factions.get(fid)
            blob = " ".join(
                (f.name, fl.official_name, fl.founded, fl.charter, fl.summary, fl.notes)
                if fl else (f.name,)
            )
            if q in blob.casefold():
                hits.append(("faction", fid, f"[阵营档案] {f.name} · {snippet(blob)}"))

        for pid, person in lore.people.items():
            blob = " ".join((person.name, person.title, person.lifespan, person.summary, person.notes))
            if q in blob.casefold():
                hits.append(("person", pid, f"[人物档案] {person.name} · {snippet(blob)}"))

        for term in lore.sorted_terms():
            cname = p.countries[term.country_id].name if term.country_id in p.countries else ""
            holder = (
                lore.people[term.person_id].name
                if term.person_id and term.person_id in lore.people
                else term.holder_name
            )
            blob = " ".join((cname, term.office, holder, term.start_date, term.end_date, term.notes))
            if q in blob.casefold():
                hits.append(("term", term.term_id, f"[领导人任期] {cname} · {term.office} · {holder} · {snippet(blob)}"))

        for ev in lore.sorted_events():
            blob = " ".join((ev.date_text, ev.title, ev.category, ev.description))
            if q in blob.casefold():
                hits.append(("event", ev.event_id, f"[历史年表] {ev.date_text} {ev.title} · {snippet(blob)}"))

        for cid, city in p.cities.items():
            cl = lore.cities.get(cid)
            owner_id = ed.city_owner(cid)
            owner = p.countries[owner_id].name if owner_id in p.countries else ""
            blob = " ".join(
                (city.name, owner, cl.aliases, cl.role, cl.summary, cl.history, cl.notes)
                if cl else (city.name, owner)
            )
            if q in blob.casefold():
                hits.append(("city", cid, f"[城市档案] {city.name} · {snippet(blob)}"))

        self.header.setText(f"全局搜索“{query.strip()}”—— 共找到 {len(hits)} 条匹配（点击直达）")
        self.results.clear()
        for kind, key, text in hits:
            item = QListWidgetItem(text)
            item.setData(ROLE, (kind, key))
            self.results.addItem(item)

    def _open_hit(self, item):
        kind, key = item.data(ROLE)
        self.win.global_search.blockSignals(True)
        self.win.global_search.clear()
        self.win.global_search.blockSignals(False)
        self.win.navigate(kind, key)


# ============================================================================
# 主非模态工作窗口：世界观档案
# ============================================================================
class LoreWindow(QDialog):
    """非模态独立世界观档案窗口。"""

    SECTIONS = (
        ("overview", "世界总览"),
        ("country", "国家档案"),
        ("faction", "阵营档案"),
        ("people", "人物与任期"),
        ("timeline", "历史年表"),
        ("city", "城市档案"),
    )

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.setObjectName("lore-window")
        self.setWindowTitle("WorldForge — 世界观档案")
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowMinMaxButtonsHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.setMinimumSize(920, 580)
        self.resize(1140, 720)
        self.setStyleSheet(LORE_STYLESHEET)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 顶栏
        topbar = QFrame()
        topbar.setObjectName("lore-topbar")
        tlay = QHBoxLayout(topbar)
        tlay.setContentsMargins(16, 10, 16, 10)
        tlay.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        self.head_title = QLabel("世界观档案")
        self.head_title.setObjectName("lore-title")
        self.head_sub = QLabel("架空历史设定、人物任期与年表管理")
        self.head_sub.setObjectName("lore-subtitle")
        title_col.addWidget(self.head_title)
        title_col.addWidget(self.head_sub)
        tlay.addLayout(title_col)

        tlay.addSpacing(12)
        self.global_search = QLineEdit()
        self.global_search.setPlaceholderText("全局搜索世界观（国家、阵营、人物、任期、年表、城市）…")
        self.global_search.setClearButtonEnabled(True)
        self.global_search.setMinimumWidth(300)
        self.global_search.textChanged.connect(self._on_global_search)
        tlay.addWidget(self.global_search, 1)

        self.undo_btn = QPushButton("撤销")
        self.undo_btn.setToolTip("撤销上一次项目修改（Ctrl+Z）")
        self.undo_btn.clicked.connect(self._trigger_undo)
        self.redo_btn = QPushButton("重做")
        self.redo_btn.setToolTip("重做项目修改（Ctrl+Y）")
        self.redo_btn.clicked.connect(self._trigger_redo)
        self.export_md_btn = QPushButton("导出设定集 (.md)…")
        self.export_md_btn.clicked.connect(self._export_markdown)
        tlay.addWidget(self.undo_btn)
        tlay.addWidget(self.redo_btn)
        tlay.addWidget(self.export_md_btn)
        root.addWidget(topbar)

        # 主体：左侧导航 + 右侧分页堆叠
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("lore-sidebar")
        sidebar.setFixedWidth(164)
        slay = QVBoxLayout(sidebar)
        slay.setContentsMargins(0, 6, 0, 8)
        self.nav = QListWidget()
        self.nav.setObjectName("lore-nav")
        for key, label in self.SECTIONS:
            item = QListWidgetItem(label)
            item.setData(ROLE, key)
            self.nav.addItem(item)
        slay.addWidget(self.nav, 1)
        body.addWidget(sidebar)

        self.stack = QStackedWidget()
        self.overview_page = OverviewPage(self)
        self.country_page = CountryLorePage(self)
        self.faction_page = FactionLorePage(self)
        self.people_page = PeopleTermsPage(self)
        self.timeline_page = TimelinePage(self)
        self.city_page = CityLorePage(self)
        self.search_page = _GlobalSearchPage(self)

        self.pages = [
            self.overview_page,
            self.country_page,
            self.faction_page,
            self.people_page,
            self.timeline_page,
            self.city_page,
        ]
        for page in (*self.pages, self.search_page):
            self.stack.addWidget(page)
        body.addWidget(self.stack, 1)
        root.addLayout(body, 1)

        self._nav_index = 0
        self.nav.setCurrentRow(0)
        self.nav.currentRowChanged.connect(self._on_nav_changed)
        self.refresh_from_host(force=True)

    def _current_section_page(self):
        return self.pages[self._nav_index]

    def confirm_leave_draft(self, page=None) -> bool:
        target = page or self._current_section_page()
        if not target.has_unsaved_draft():
            return True
        ans = QMessageBox.question(
            self, "未应用的档案修改",
            "当前表单有尚未应用的修改。是否先应用到项目？",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if ans == QMessageBox.StandardButton.Save:
            return target.apply_draft()
        if ans == QMessageBox.StandardButton.Discard:
            target.discard_draft()
            return True
        return False

    def _on_nav_changed(self, row):
        if row < 0 or row >= len(self.pages):
            return
        if row == self._nav_index and self.stack.currentWidget() is not self.search_page:
            return
        if row != self._nav_index and not self.confirm_leave_draft():
            self.nav.blockSignals(True)
            self.nav.setCurrentRow(self._nav_index)
            self.nav.blockSignals(False)
            return
        if self.global_search.text():
            self.global_search.blockSignals(True)
            self.global_search.clear()
            self.global_search.blockSignals(False)
        self._nav_index = row
        self.stack.setCurrentIndex(row)
        self.pages[row].refresh()

    def _on_global_search(self, text):
        if text.strip():
            self.search_page.run_search(text)
            self.stack.setCurrentWidget(self.search_page)
        else:
            self.stack.setCurrentIndex(self._nav_index)

    def navigate(self, kind, target_id=None):
        """统一跳转至指定模块与实体（支持 overview/country/faction/person/term/terms_country/timeline/event/city）。"""
        mapping = {
            "overview": 0,
            "country": 1,
            "faction": 2,
            "people": 3,
            "person": 3,
            "term": 3,
            "terms_country": 3,
            "timeline": 4,
            "event": 4,
            "city": 5,
        }
        target_row = mapping.get(kind, 0)
        if target_row != self._nav_index and not self.confirm_leave_draft():
            return False
        if self.global_search.text():
            self.global_search.blockSignals(True)
            self.global_search.clear()
            self.global_search.blockSignals(False)
        self._nav_index = target_row
        self.nav.blockSignals(True)
        self.nav.setCurrentRow(target_row)
        self.nav.blockSignals(False)
        self.stack.setCurrentIndex(target_row)
        self.pages[target_row].refresh()
        if kind == "country" and target_id:
            self.country_page.select_country(target_id)
        elif kind == "faction" and target_id:
            self.faction_page.select_faction(target_id)
        elif kind == "person" and target_id:
            self.people_page.show_person(target_id)
        elif kind == "term" and target_id:
            self.people_page.show_term(target_id)
        elif kind == "terms_country" and target_id:
            self.people_page.show_country_terms(target_id)
        elif kind == "event" and target_id:
            self.timeline_page.select_event(target_id)
        elif kind == "city" and target_id:
            self.city_page.select_city(target_id)
        return True

    def refresh_from_host(self, *, force=False):
        ed = self.host.editor
        p = ed.project
        lore = p.lore
        ready = self.host._is_editor_ready() and not ed.stroke_active

        ov = lore.overview
        self.head_title.setText(ov.title or "世界观档案")
        sub_parts = []
        if ov.era:
            sub_parts.append(ov.era)
        sub_parts.append(f"{len(p.countries)} 国 · {len(p.factions)} 阵营 · {len(lore.people)} 人 · {len(lore.events)} 条年表")
        self.head_sub.setText("   |   ".join(sub_parts))

        self.undo_btn.setEnabled(ready and ed.can_undo)
        self.redo_btn.setEnabled(ready and ed.can_redo)
        self.export_md_btn.setEnabled(ready)

        # 更新侧栏徽章计数
        labels = [
            "世界总览",
            f"国家档案 ({len(lore.countries)}/{len(p.countries)})",
            f"阵营档案 ({len(lore.factions)}/{len(p.factions)})",
            f"人物与任期 ({len(lore.people)}/{len(lore.terms)})",
            f"历史年表 ({len(lore.events)})",
            f"城市档案 ({len(lore.cities)}/{len(p.cities)})",
        ]
        for idx, text in enumerate(labels):
            self.nav.item(idx).setText(text)

        for page in self.pages:
            page.refresh(force=force)
        if self.stack.currentWidget() is self.search_page and self.global_search.text().strip():
            self.search_page.run_search(self.global_search.text())

    def _trigger_undo(self):
        if self._current_section_page().has_unsaved_draft() and not self.confirm_leave_draft():
            return
        if self.host._is_editor_ready() and self.host.editor.can_undo:
            self.host._apply_edit(self.host.editor.undo())

    def _trigger_redo(self):
        if self._current_section_page().has_unsaved_draft() and not self.confirm_leave_draft():
            return
        if self.host._is_editor_ready() and self.host.editor.can_redo:
            self.host._apply_edit(self.host.editor.redo())

    def _export_markdown(self):
        if not self.confirm_leave_draft():
            return
        p = self.host.editor.project
        raw_name = p.lore.overview.title or "worldforge-worldbuilding"
        default_name = re.sub(r'[\\/:*?"<>|]+', "_", raw_name).strip(" .") or "worldforge-worldbuilding"
        path, _ = QFileDialog.getSaveFileName(
            self, "导出世界观设定集（Markdown）",
            str(documents() / f"{default_name}.md"),
            "Markdown 文件 (*.md);;全部文件 (*)",
        )
        if not path:
            return
        target = Path(path)
        if not target.suffix:
            target = target.with_suffix(".md")
        target = target.resolve()
        if target in getattr(self.host, "_protected_paths", set()):
            QMessageBox.critical(self, "无法导出", "不能覆盖受保护的原始地图数据文件。")
            return
        try:
            content = export_lore_markdown(p)
            target.write_text(content, encoding="utf-8")
        except OSError as exc:
            QMessageBox.critical(self, "导出失败", str(exc))
            return
        self.host.statusBar().showMessage(f"世界观设定集已导出：{target.name}", 5000)
        QMessageBox.information(self, "导出成功", f"设定集已导出至：\n{target}")

    def has_unsaved_draft(self) -> bool:
        return any(page.has_unsaved_draft() for page in self.pages)

    def resolve_unsaved_drafts_for_save(self, parent=None) -> bool:
        """主窗口保存/关闭/切换项目前检测所有未提交的世界观草稿。"""
        dirty_pages = [page for page in self.pages if page.has_unsaved_draft()]
        if not dirty_pages:
            return True
        ans = QMessageBox.question(
            parent or self,
            "世界观档案有未应用的修改",
            "「世界观档案」窗口中存在尚未点击「应用修改」的草稿内容。\n"
            "是否先将这些修改应用到项目后再继续？",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if ans == QMessageBox.StandardButton.Save:
            for page in dirty_pages:
                if not page.apply_draft():
                    return False
            return True
        if ans == QMessageBox.StandardButton.Discard:
            return True
        return False

    def closeEvent(self, event):
        if (not getattr(self, "_skip_close_prompt", False)
                and not getattr(self.host, "_closing", False)
                and not self.confirm_leave_draft()):
            event.ignore()
            return
        self._skip_close_prompt = False
        super().closeEvent(event)


def open_lore(host, *, section="overview", target_id=None):
    """打开或唤起唯一的非模态世界观档案窗口并定位到目标模块/实体。"""
    if not host._is_editor_ready():
        QMessageBox.information(host, "世界观档案", "请等待地图加载完成后再打开世界观档案。")
        return None
    host.map_view.finish_stroke()
    win = getattr(host, "lore_window", None)
    if win is None:
        win = LoreWindow(host)
        host.lore_window = win
    else:
        win.refresh_from_host()
    if section:
        win.navigate(section, target_id)
    win.show()
    win.raise_()
    win.activateWindow()
    return win


# ============================================================================
# HOI4 风格单实例情报卡片浮窗（支持国家 / 阵营 / 城市无缝互切）
# ============================================================================
DOSSIER_STYLESHEET = """
QDialog#country-dossier {
    background: transparent;
}
QFrame#dossier-shell {
    background: #202831;
    border: 1px solid #697C90;
    border-radius: 8px;
}
QFrame#dossier-header {
    background: #182029;
    border-bottom: 1px solid #9E834B;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
}
QFrame#dossier-core {
    background: #28323E;
    border: 1px solid #3F4E5F;
    border-radius: 6px;
}
QFrame#dossier-scroll-box {
    background: #242E39;
    border: 1px solid #3D4C5D;
    border-radius: 6px;
}
QFrame#dossier-footer {
    background: #1B232C;
    border-top: 1px solid #394756;
    border-bottom-left-radius: 7px;
    border-bottom-right-radius: 7px;
}
QDialog#country-dossier QLabel {
    color: #E4E9EF;
    background: transparent;
}
QLabel#dossier-country-name {
    color: #ECE6DA;
    font-size: 16px;
    font-weight: bold;
}
QLabel#dossier-official {
    color: #9EB0C0;
    font-size: 11px;
}
QLabel#dossier-office {
    color: #E6BC68;
    font-size: 12px;
    font-weight: bold;
}
QLabel#dossier-muted {
    color: #9EB0C0;
    font-size: 12px;
}
QLabel#dossier-motto {
    color: #DFC385;
    font-size: 12px;
    font-style: italic;
}
QLabel#dossier-section {
    color: #E6BC68;
    font-size: 12px;
    font-weight: bold;
}
QLabel#dossier-era-badge {
    background: #273341;
    border: 1px solid #9E834B;
    border-radius: 4px;
    color: #E6BC68;
    padding: 1px 6px;
    font-size: 11px;
    font-weight: bold;
}
QLabel#dossier-archived-badge {
    background: #3A2C22;
    border: 1px solid #B58848;
    border-radius: 4px;
    color: #F0C97A;
    padding: 2px 7px;
    font-size: 11px;
    font-weight: bold;
}
QCheckBox#dossier-filter-chk {
    color: #9EB0C0;
    font-size: 11px;
    spacing: 5px;
}
QCheckBox#dossier-filter-chk::indicator {
    width: 13px;
    height: 13px;
    border-radius: 3px;
    border: 1px solid #5B6E82;
    background: #1C242D;
}
QCheckBox#dossier-filter-chk::indicator:checked {
    background: #E6BC68;
    border-color: #E6BC68;
}
QFrame#dossier-portrait {
    background: #151D26;
    border: 2px solid #9E834B;
    border-radius: 4px;
}
QFrame#dossier-portrait-overlay {
    background: rgba(14, 20, 28, 224);
    border-top: 1px solid rgba(158, 131, 75, 165);
    border-bottom-left-radius: 2px;
    border-bottom-right-radius: 2px;
}
QLabel#dossier-flag {
    background: #151D26;
    border: 1px solid #56687C;
    border-radius: 4px;
}
QPushButton {
    background: #2F3C4A;
    color: #E4E9EF;
    border: 1px solid #4E6074;
    border-radius: 5px;
    padding: 5px 10px;
    font-size: 12px;
}
QPushButton:hover {
    background: #3E4F61;
    border-color: #697C90;
}
QPushButton:disabled {
    background: #252E38;
    color: #798796;
    border-color: #364352;
}
QPushButton#dossier-primary {
    background: #E6BC68;
    color: #1B232C;
    border: 1px solid #E6BC68;
    font-weight: bold;
}
QPushButton#dossier-primary:hover {
    background: #F0CA7D;
}
QPushButton#dossier-primary:disabled {
    background: #4B4639;
    color: #8B8575;
    border-color: #4B4639;
}
QPushButton#dossier-close {
    background: transparent;
    border: 0;
    color: #A6B4C2;
    font-size: 15px;
    font-weight: bold;
    padding: 2px 7px;
    border-radius: 4px;
}
QPushButton#dossier-close:hover {
    background: #7A3838;
    color: #FFFFFF;
}
QPushButton#dossier-back {
    background: #24303D;
    border: 1px solid #4B5D70;
    color: #ECE6DA;
    font-size: 13px;
    font-weight: bold;
    padding: 2px 7px;
    border-radius: 4px;
}
QPushButton#dossier-back:hover {
    background: #38495B;
    border-color: #E6BC68;
    color: #E6BC68;
}
QPushButton#dossier-faction {
    background: #24303D;
    border: 1px solid #53667A;
    border-radius: 12px;
    padding: 4px 10px;
    color: #ECE6DA;
    font-size: 12px;
}
QPushButton#dossier-faction:hover {
    background: #394B5E;
    border-color: #E6BC68;
}
QPushButton#dossier-faction:disabled {
    background: #222B35;
    color: #B9C6D3;
    border-color: #4A5B6D;
}
QPushButton#dossier-leader-link {
    background: transparent;
    border: 0;
    padding: 0;
    text-align: left;
    color: #ECE6DA;
    font-size: 15px;
    font-weight: bold;
}
QPushButton#dossier-leader-link:hover {
    color: #E6BC68;
}
QPushButton#dossier-inline-link {
    background: transparent;
    border: 1px solid #4A5C70;
    border-radius: 4px;
    color: #E6BC68;
    padding: 2px 7px;
    font-size: 12px;
}
QPushButton#dossier-inline-link:hover {
    background: #354556;
}
QPushButton#dossier-toggle {
    background: transparent;
    border: 0;
    padding: 0 2px;
    color: #9EB0C0;
    font-size: 11px;
}
QPushButton#dossier-toggle:hover {
    color: #E6BC68;
}
QPushButton#dossier-mini {
    background: #25303C;
    border: 1px solid #4B5D70;
    border-radius: 4px;
    padding: 2px 6px;
    font-size: 11px;
}
QPushButton#dossier-mini:hover {
    background: #38495B;
    border-color: #E6BC68;
}
QPushButton#dossier-overlay-btn {
    background: rgba(47, 60, 74, 210);
    color: #ECE6DA;
    border: 1px solid #5A6F85;
    border-radius: 3px;
    padding: 1px 5px;
    font-size: 11px;
}
QPushButton#dossier-overlay-btn:hover {
    background: #E6BC68;
    color: #1B232C;
    border-color: #E6BC68;
}
QPushButton#dossier-member-chip {
    background: #222C37;
    border: 1px solid #46586B;
    border-radius: 5px;
    padding: 3px 8px;
    color: #E4E9EF;
    font-size: 12px;
}
QPushButton#dossier-member-chip:hover {
    background: #344658;
    border-color: #E6BC68;
    color: #ECE6DA;
}
QPushButton#dossier-event-btn {
    background: #202A34;
    border: 1px solid #3B4B5C;
    border-radius: 4px;
    text-align: left;
    padding: 4px 8px;
    color: #DCE4EC;
    font-size: 12px;
}
QPushButton#dossier-event-btn:hover {
    background: #324354;
    border-color: #E6BC68;
    color: #ECE6DA;
}
QScrollArea {
    background: transparent;
    border: 0;
}
QScrollArea > QWidget > QWidget {
    background: transparent;
}
QScrollBar {
    background: #1C242D;
    border: 0;
    width: 8px;
}
QScrollBar::handle {
    background: #546474;
    border-radius: 4px;
    min-height: 18px;
}
QScrollBar::add-line, QScrollBar::sub-line {
    width: 0;
    height: 0;
}
"""

_BIO_COLLAPSE_LIMIT = 74


def _compact_bio(text: str, limit: int = _BIO_COLLAPSE_LIMIT) -> tuple[str, bool]:
    """将较长简介折叠为约 2 行精炼摘要，避免把相关历史年表挤出首屏。"""
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return text.strip(), False
    return cleaned[: limit - 1].rstrip("，、；：,;: ") + "…", True


def _render_flag_pixmap(art, color_hex: str, dpi: float, width: int = 64, height: int = 40) -> QPixmap:
    """渲染国旗或阵营徽章并补 1px 柔亮描边，防止深色旗帜融进深色顶栏。"""
    if art is not None:
        img = image_for(art).scaled(
            round(width * dpi), round(height * dpi),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        pm = QPixmap(img.width(), img.height())
        pm.setDevicePixelRatio(dpi)
        pm.fill(Qt.GlobalColor.transparent)
        img.setDevicePixelRatio(dpi)
        lw, lh = img.width() / dpi, img.height() / dpi
        with QPainter(pm) as painter:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(0, 0, img)
            painter.setPen(QPen(QColor(236, 230, 218, 82), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRect(0, 0, max(1, round(lw) - 1), max(1, round(lh) - 1)))
        return pm
    pw, ph = round(54 * dpi), round(34 * dpi)
    pm = QPixmap(pw, ph)
    pm.setDevicePixelRatio(dpi)
    pm.fill(QColor(color_hex))
    with QPainter(pm) as painter:
        painter.setPen(QPen(QColor(236, 230, 218, 95), 1.0))
        painter.drawRect(0, 0, 53, 33)
    return pm


def _render_city_badge(is_capital: bool, importance: int, owner_color: str | None, dpi: float) -> QPixmap:
    """为城市情报卡顶栏绘制统一尺寸的战略地位徽标（首都星 / 重要城市双环 / 普通圆点）。"""
    w, h = 64, 40
    pm = QPixmap(round(w * dpi), round(h * dpi))
    pm.setDevicePixelRatio(dpi)
    pm.fill(Qt.GlobalColor.transparent)
    with QPainter(pm) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0.0, QColor("#25313E"))
        grad.setColorAt(1.0, QColor("#151D26"))
        painter.fillRect(QRect(0, 0, w, h), grad)
        if owner_color:
            painter.fillRect(QRect(0, h - 4, w, 4), QColor(owner_color))
        cx, cy = w / 2.0, (h - 2) / 2.0
        if is_capital:
            from math import cos, pi, sin
            star = QPainterPath()
            for i in range(10):
                ang = -pi / 2 + i * pi / 5
                r = 11.5 if i % 2 == 0 else 4.8
                px, py = cx + r * cos(ang), cy + r * sin(ang)
                if i == 0:
                    star.moveTo(px, py)
                else:
                    star.lineTo(px, py)
            star.closeSubpath()
            painter.setPen(QPen(QColor("#1A222B"), 1.2))
            painter.setBrush(QColor("#E6BC68"))
            painter.drawPath(star)
        elif importance:
            painter.setPen(QPen(QColor("#E6BC68"), 1.6))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPoint(round(cx), round(cy)), 9, 9)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#ECE6DA"))
            painter.drawEllipse(QPoint(round(cx), round(cy)), 4, 4)
        else:
            painter.setPen(QPen(QColor("#8DA0B5"), 1.3))
            painter.setBrush(QColor("#DCE4EC"))
            painter.drawEllipse(QPoint(round(cx), round(cy)), 5, 5)
    return pm


def _render_portrait_pixmap(art, name, dpi, width=108, height=138, *, empty_label=None):
    """渲染竖版 HOI4 肖像；有图按比例居中清晰呈现，无图绘制深色剪影占位。"""
    pw, ph = round(width * dpi), round(height * dpi)
    pm = QPixmap(pw, ph)
    pm.setDevicePixelRatio(dpi)
    pm.fill(Qt.GlobalColor.transparent)
    with QPainter(pm) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        grad = QLinearGradient(0, 0, 0, height)
        grad.setColorAt(0.0, QColor("#25313E"))
        grad.setColorAt(1.0, QColor("#141B23"))
        painter.fillRect(QRect(0, 0, width, height), grad)
        if art is not None:
            img = image_for(art)
            aspect = img.width() / max(1, img.height())
            # 常见肖像/近方比例采用居中偏上裁切填满相框；极端长条图等比完整居中
            if 0.52 <= aspect <= 1.65:
                scaled = img.scaled(pw, ph, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                    Qt.TransformationMode.SmoothTransformation)
                sx = max(0, (scaled.width() - pw) // 2)
                sy = max(0, int((scaled.height() - ph) * 0.22))
                cropped = scaled.copy(sx, sy, pw, ph)
                cropped.setDevicePixelRatio(dpi)
                painter.drawImage(0, 0, cropped)
            else:
                scaled = img.scaled(pw, ph, Qt.AspectRatioMode.KeepAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation)
                scaled.setDevicePixelRatio(dpi)
                dx = (width - scaled.width() / dpi) / 2
                dy = (height - scaled.height() / dpi) / 2
                painter.drawImage(QPoint(round(dx), round(dy)), scaled)
        else:
            # 优雅的战略暗色半身剪影 + 姓名首字暗金徽印
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#2F3D4C"))
            painter.drawEllipse(QRect(33, 24, 42, 42))
            shoulders = QPainterPath()
            shoulders.moveTo(14, 134)
            shoulders.quadTo(18, 82, 54, 82)
            shoulders.quadTo(90, 82, 94, 134)
            shoulders.closeSubpath()
            painter.drawPath(shoulders)
            initial = (name.strip()[:1] if name else "")
            if initial:
                painter.setPen(QColor("#E6BC68"))
                font = QFont()
                font.setPixelSize(22)
                font.setBold(True)
                painter.setFont(font)
                painter.drawText(QRect(0, 24, width, 42), Qt.AlignmentFlag.AlignCenter, initial)
            if empty_label:
                painter.setPen(QColor("#92A3B4"))
                small = QFont()
                small.setPixelSize(11)
                painter.setFont(small)
                painter.drawText(QRect(4, height - 26, width - 8, 20), Qt.AlignmentFlag.AlignCenter, empty_label)
    return pm


class _PortraitFrame(QFrame):
    """竖版暗金肖像相框：平时纯粹展示肖像，鼠标悬停时底部浮现编辑操作条。"""

    def __init__(self, on_upload, on_clear, parent=None):
        super().__init__(parent)
        self.setObjectName("dossier-portrait")
        self.setFixedSize(112, 142)
        self._editable = False

        self.image_lbl = QLabel(self)
        self.image_lbl.setGeometry(2, 2, 108, 138)
        self.image_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.overlay = QFrame(self)
        self.overlay.setObjectName("dossier-portrait-overlay")
        self.overlay.setGeometry(2, 112, 108, 28)
        olay = QHBoxLayout(self.overlay)
        olay.setContentsMargins(4, 3, 4, 3)
        olay.setSpacing(4)
        self.upload_btn = QPushButton("上传肖像")
        self.upload_btn.setObjectName("dossier-overlay-btn")
        self.upload_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.upload_btn.clicked.connect(on_upload)
        self.clear_btn = QPushButton("清除")
        self.clear_btn.setObjectName("dossier-overlay-btn")
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.setToolTip("清除该人物肖像（可撤销）")
        self.clear_btn.clicked.connect(on_clear)
        olay.addWidget(self.upload_btn, 1)
        olay.addWidget(self.clear_btn)
        self.overlay.hide()

    def set_portrait(self, pixmap: QPixmap, *, editable: bool, has_portrait: bool):
        self.image_lbl.setPixmap(pixmap)
        self._editable = editable
        if editable:
            self.upload_btn.setText("更换" if has_portrait else "上传肖像")
            self.clear_btn.setVisible(has_portrait)
            self.setToolTip("悬停底部可更换或清除人物肖像" if has_portrait else "悬停底部可上传人物肖像")
        else:
            self.setToolTip("")
        if not editable or not self.underMouse():
            self.overlay.hide()

    def enterEvent(self, event):
        if self._editable:
            self.overlay.show()
            self.overlay.raise_()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.overlay.hide()
        super().leaveEvent(event)


def _clear_vbox(layout):
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()


class CountryDossierDialog(QDialog):
    """右键弹出的单实例 HOI4 风格情报卡片浮窗（支持国家 / 阵营 / 城市卡面无缝互切）。"""

    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.setObjectName("country-dossier")
        self.setWindowTitle("国家情报卡片")
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(508)
        self.setStyleSheet(DOSSIER_STYLESHEET)

        self._mode: str | None = None  # "country" | "faction" | "city"
        self._entity_id: str | None = None
        self._country_id: str | None = None
        self._bound_editor_id: int | None = None
        self._dossier = None
        self._faction_dossier = None
        self._city_dossier = None
        self._leader_index = 0
        self._selected_term_id: str | None = None
        self._leader_bio_expanded = False
        self._country_bio_expanded = False
        self._filter_events_until_frame = False
        self._history: list[tuple[str, str]] = []
        self._drag_offset: QPoint | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(2, 2, 2, 2)
        outer.setSpacing(0)

        self.shell = QFrame()
        self.shell.setObjectName("dossier-shell")
        shell_lay = QVBoxLayout(self.shell)
        shell_lay.setContentsMargins(0, 0, 0, 0)
        shell_lay.setSpacing(0)
        outer.addWidget(self.shell)

        # ---- 1. 公共顶栏（可拖动） ----
        self.header_bar = QFrame()
        self.header_bar.setObjectName("dossier-header")
        hlay = QHBoxLayout(self.header_bar)
        hlay.setContentsMargins(12, 10, 10, 10)
        hlay.setSpacing(9)

        self.back_btn = QPushButton("←")
        self.back_btn.setObjectName("dossier-back")
        self.back_btn.setToolTip("返回上一张情报卡片")
        self.back_btn.setVisible(False)
        self.back_btn.clicked.connect(self._go_back)
        hlay.addWidget(self.back_btn)

        self.flag_lbl = QLabel()
        self.flag_lbl.setObjectName("dossier-flag")
        self.flag_lbl.setFixedSize(68, 44)
        self.flag_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hlay.addWidget(self.flag_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        name_row = QHBoxLayout()
        name_row.setContentsMargins(0, 0, 0, 0)
        name_row.setSpacing(6)
        self.country_name_lbl = QLabel()
        self.country_name_lbl.setObjectName("dossier-country-name")
        self.frame_badge_lbl = QLabel()
        self.frame_badge_lbl.setObjectName("dossier-era-badge")
        self.frame_badge_lbl.setVisible(False)
        name_row.addWidget(self.country_name_lbl)
        name_row.addWidget(self.frame_badge_lbl)
        name_row.addStretch()
        self.official_name_lbl = QLabel()
        self.official_name_lbl.setObjectName("dossier-official")
        self.official_name_lbl.setWordWrap(True)
        title_col.addLayout(name_row)
        title_col.addWidget(self.official_name_lbl)
        hlay.addLayout(title_col, 1)

        self.faction_btn = QPushButton("独立 / 无阵营")
        self.faction_btn.setObjectName("dossier-faction")
        self.faction_btn.setIconSize(QSize(18, 14))
        self.faction_btn.clicked.connect(self._on_header_badge_clicked)
        hlay.addWidget(self.faction_btn)

        close_x = QPushButton("×")
        close_x.setObjectName("dossier-close")
        close_x.setToolTip("关闭（Esc）")
        close_x.clicked.connect(self.hide)
        hlay.addWidget(close_x)
        shell_lay.addWidget(self.header_bar)

        # ---- 2. 三模式卡面堆栈 ----
        self.card_stack = QStackedWidget()
        shell_lay.addWidget(self.card_stack)

        self._build_country_page()
        self._build_faction_page()
        self._build_city_page()

        # ---- 3. 公共底栏 ----
        footer = QFrame()
        footer.setObjectName("dossier-footer")
        flay = QHBoxLayout(footer)
        flay.setContentsMargins(10, 8, 10, 8)
        flay.setSpacing(6)
        self.set_current_btn = QPushButton("设为当前国家")
        self.set_current_btn.setObjectName("dossier-primary")
        self.set_current_btn.clicked.connect(self._set_as_current)
        self.open_country_btn = QPushButton("国家档案")
        self.open_country_btn.clicked.connect(self._open_primary_lore)
        self.open_leader_btn = QPushButton("人物 / 任期")
        self.open_leader_btn.clicked.connect(self._open_leader_or_terms)
        self.locate_city_btn = QPushButton("地图定位")
        self.locate_city_btn.setObjectName("dossier-primary")
        self.locate_city_btn.clicked.connect(self._locate_active_city)
        self.close_btn = QPushButton("关闭")
        self.close_btn.clicked.connect(self.hide)
        for btn in (self.set_current_btn, self.locate_city_btn, self.open_country_btn, self.open_leader_btn, self.close_btn):
            flay.addWidget(btn)
        shell_lay.addWidget(footer)

    def _build_country_page(self):
        page = QWidget()
        blay = QVBoxLayout(page)
        blay.setContentsMargins(12, 10, 12, 10)
        blay.setSpacing(9)

        # 核心区（左肖像 + 右国情）
        core = QFrame()
        core.setObjectName("dossier-core")
        clay = QHBoxLayout(core)
        clay.setContentsMargins(10, 10, 10, 10)
        clay.setSpacing(12)

        pcol = QVBoxLayout()
        pcol.setSpacing(6)
        self.portrait_frame = _PortraitFrame(self._upload_leader_portrait, self._clear_leader_portrait)
        self.portrait_lbl = self.portrait_frame.image_lbl
        self.upload_portrait_btn = self.portrait_frame.upload_btn
        self.clear_portrait_btn = self.portrait_frame.clear_btn
        pcol.addWidget(self.portrait_frame, 0, Qt.AlignmentFlag.AlignHCenter)

        pager = QHBoxLayout()
        pager.setContentsMargins(0, 0, 0, 0)
        pager.setSpacing(4)
        self.prev_leader_btn = QPushButton("◀")
        self.prev_leader_btn.setObjectName("dossier-mini")
        self.prev_leader_btn.setFixedWidth(26)
        self.prev_leader_btn.clicked.connect(lambda: self._step_leader(-1))
        self.leader_page_lbl = QLabel("1/1")
        self.leader_page_lbl.setObjectName("dossier-muted")
        self.leader_page_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.next_leader_btn = QPushButton("▶")
        self.next_leader_btn.setObjectName("dossier-mini")
        self.next_leader_btn.setFixedWidth(26)
        self.next_leader_btn.clicked.connect(lambda: self._step_leader(1))
        pager.addWidget(self.prev_leader_btn)
        pager.addWidget(self.leader_page_lbl, 1)
        pager.addWidget(self.next_leader_btn)
        self.pager_widget = QWidget()
        self.pager_widget.setLayout(pager)
        pcol.addWidget(self.pager_widget)
        pcol.addStretch()
        clay.addLayout(pcol)

        icol = QVBoxLayout()
        icol.setSpacing(5)
        self.leader_office_lbl = QLabel()
        self.leader_office_lbl.setObjectName("dossier-office")
        self.leader_office_lbl.setWordWrap(True)
        self.leader_name_btn = QPushButton()
        self.leader_name_btn.setObjectName("dossier-leader-link")
        self.leader_name_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.leader_name_btn.clicked.connect(self._open_active_leader)
        self.leader_meta_lbl = QLabel()
        self.leader_meta_lbl.setObjectName("dossier-muted")
        self.leader_meta_lbl.setWordWrap(True)
        icol.addWidget(self.leader_office_lbl)
        icol.addWidget(self.leader_name_btn)
        icol.addWidget(self.leader_meta_lbl)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color:#3D4D5E;background:#3D4D5E;max-height:1px")
        icol.addWidget(sep)

        self.gov_lbl = QLabel()
        self.gov_lbl.setWordWrap(True)
        self.ideology_lbl = QLabel()
        self.ideology_lbl.setWordWrap(True)
        self.motto_lbl = QLabel()
        self.motto_lbl.setObjectName("dossier-motto")
        self.motto_lbl.setWordWrap(True)
        icol.addWidget(self.gov_lbl)
        icol.addWidget(self.ideology_lbl)
        icol.addWidget(self.motto_lbl)

        map_row = QHBoxLayout()
        map_row.setSpacing(6)
        self.capital_btn = QPushButton()
        self.capital_btn.setObjectName("dossier-inline-link")
        self.capital_btn.setToolTip("点击在主地图上定位首都")
        self.capital_btn.clicked.connect(self._locate_capital)
        self.map_stats_lbl = QLabel()
        self.map_stats_lbl.setObjectName("dossier-muted")
        map_row.addWidget(self.capital_btn)
        map_row.addWidget(self.map_stats_lbl, 1)
        icol.addLayout(map_row)
        self.archived_badge_lbl = QLabel("历史归档 · 当前年份无领土")
        self.archived_badge_lbl.setObjectName("dossier-archived-badge")
        self.archived_badge_lbl.setVisible(False)
        icol.addWidget(self.archived_badge_lbl, 0, Qt.AlignmentFlag.AlignLeft)
        icol.addStretch()
        clay.addLayout(icol, 1)
        blay.addWidget(core)

        # 详情滚动区（加高并默认折叠长简介，保证首屏直接露出年表条目）
        scroll_box = QFrame()
        scroll_box.setObjectName("dossier-scroll-box")
        sblay = QVBoxLayout(scroll_box)
        sblay.setContentsMargins(2, 2, 2, 2)
        self.detail_scroll = QScrollArea()
        self.detail_scroll.setWidgetResizable(True)
        self.detail_scroll.setFixedHeight(222)
        scroll_inner = QWidget()
        self.scroll_lay = QVBoxLayout(scroll_inner)
        self.scroll_lay.setContentsMargins(10, 8, 10, 8)
        self.scroll_lay.setSpacing(5)

        lb_row = QHBoxLayout()
        lb_row.setContentsMargins(0, 0, 0, 0)
        self.leader_bio_head = QLabel("领导人简介")
        self.leader_bio_head.setObjectName("dossier-section")
        self.leader_bio_toggle = QPushButton("展开全文")
        self.leader_bio_toggle.setObjectName("dossier-toggle")
        self.leader_bio_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.leader_bio_toggle.clicked.connect(self._toggle_leader_bio)
        lb_row.addWidget(self.leader_bio_head)
        lb_row.addStretch()
        lb_row.addWidget(self.leader_bio_toggle)
        self.leader_bio_bar = QWidget()
        self.leader_bio_bar.setLayout(lb_row)
        self.leader_bio_lbl = QLabel()
        self.leader_bio_lbl.setWordWrap(True)
        self.scroll_lay.addWidget(self.leader_bio_bar)
        self.scroll_lay.addWidget(self.leader_bio_lbl)

        cb_row = QHBoxLayout()
        cb_row.setContentsMargins(0, 2, 0, 0)
        self.country_bio_head = QLabel("国家背景与国情")
        self.country_bio_head.setObjectName("dossier-section")
        self.country_bio_toggle = QPushButton("展开全文")
        self.country_bio_toggle.setObjectName("dossier-toggle")
        self.country_bio_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.country_bio_toggle.clicked.connect(self._toggle_country_bio)
        cb_row.addWidget(self.country_bio_head)
        cb_row.addStretch()
        cb_row.addWidget(self.country_bio_toggle)
        self.country_bio_bar = QWidget()
        self.country_bio_bar.setLayout(cb_row)
        self.country_bio_lbl = QLabel()
        self.country_bio_lbl.setWordWrap(True)
        self.scroll_lay.addWidget(self.country_bio_bar)
        self.scroll_lay.addWidget(self.country_bio_lbl)

        ev_row = QHBoxLayout()
        ev_row.setContentsMargins(0, 2, 0, 0)
        self.events_head = QLabel("相关历史年表")
        self.events_head.setObjectName("dossier-section")
        self.events_filter_chk = QCheckBox("仅显示截至当前年份")
        self.events_filter_chk.setObjectName("dossier-filter-chk")
        self.events_filter_chk.setVisible(False)
        self.events_filter_chk.toggled.connect(self._on_events_filter_toggled)
        ev_row.addWidget(self.events_head)
        ev_row.addStretch()
        ev_row.addWidget(self.events_filter_chk)
        self.scroll_lay.addLayout(ev_row)
        self.events_container = QVBoxLayout()
        self.events_container.setSpacing(4)
        self.scroll_lay.addLayout(self.events_container)
        self.scroll_lay.addStretch()

        self.detail_scroll.setWidget(scroll_inner)
        sblay.addWidget(self.detail_scroll)
        blay.addWidget(scroll_box)
        self.card_stack.addWidget(page)

    def _build_faction_page(self):
        page = QWidget()
        blay = QVBoxLayout(page)
        blay.setContentsMargins(12, 10, 12, 10)
        blay.setSpacing(9)

        core = QFrame()
        core.setObjectName("dossier-core")
        clay = QVBoxLayout(core)
        clay.setContentsMargins(10, 9, 10, 9)
        clay.setSpacing(6)
        self.faction_founded_lbl = QLabel()
        self.faction_founded_lbl.setObjectName("dossier-office")
        self.faction_founded_lbl.setWordWrap(True)
        self.faction_stats_lbl = QLabel()
        self.faction_stats_lbl.setObjectName("dossier-muted")
        self.faction_stats_lbl.setWordWrap(True)
        clay.addWidget(self.faction_founded_lbl)
        clay.addWidget(self.faction_stats_lbl)

        members_title = QLabel("成员国（点击切至国家情报卡片）")
        members_title.setObjectName("dossier-section")
        clay.addWidget(members_title)
        self.faction_members_flow = FlowLayout(spacing=5)
        clay.addLayout(self.faction_members_flow)
        blay.addWidget(core)

        scroll_box = QFrame()
        scroll_box.setObjectName("dossier-scroll-box")
        sblay = QVBoxLayout(scroll_box)
        sblay.setContentsMargins(2, 2, 2, 2)
        self.faction_scroll = QScrollArea()
        self.faction_scroll.setWidgetResizable(True)
        self.faction_scroll.setFixedHeight(216)
        inner = QWidget()
        flay = QVBoxLayout(inner)
        flay.setContentsMargins(10, 8, 10, 8)
        flay.setSpacing(6)

        self.faction_charter_head = QLabel("阵营宗旨")
        self.faction_charter_head.setObjectName("dossier-section")
        self.faction_charter_lbl = QLabel()
        self.faction_charter_lbl.setWordWrap(True)
        flay.addWidget(self.faction_charter_head)
        flay.addWidget(self.faction_charter_lbl)

        self.faction_summary_head = QLabel("背景简介")
        self.faction_summary_head.setObjectName("dossier-section")
        self.faction_summary_lbl = QLabel()
        self.faction_summary_lbl.setWordWrap(True)
        flay.addWidget(self.faction_summary_head)
        flay.addWidget(self.faction_summary_lbl)

        fev_row = QHBoxLayout()
        fev_row.setContentsMargins(0, 2, 0, 0)
        self.faction_events_head = QLabel("相关历史年表")
        self.faction_events_head.setObjectName("dossier-section")
        self.faction_events_filter_chk = QCheckBox("仅显示截至当前年份")
        self.faction_events_filter_chk.setObjectName("dossier-filter-chk")
        self.faction_events_filter_chk.setVisible(False)
        self.faction_events_filter_chk.toggled.connect(self._on_events_filter_toggled)
        fev_row.addWidget(self.faction_events_head)
        fev_row.addStretch()
        fev_row.addWidget(self.faction_events_filter_chk)
        flay.addLayout(fev_row)
        self.faction_events_container = QVBoxLayout()
        self.faction_events_container.setSpacing(4)
        flay.addLayout(self.faction_events_container)
        flay.addStretch()

        self.faction_scroll.setWidget(inner)
        sblay.addWidget(self.faction_scroll)
        blay.addWidget(scroll_box)
        self.card_stack.addWidget(page)

    def _build_city_page(self):
        page = QWidget()
        blay = QVBoxLayout(page)
        blay.setContentsMargins(12, 10, 12, 10)
        blay.setSpacing(9)

        core = QFrame()
        core.setObjectName("dossier-core")
        clay = QVBoxLayout(core)
        clay.setContentsMargins(10, 9, 10, 9)
        clay.setSpacing(5)
        self.city_role_lbl = QLabel()
        self.city_role_lbl.setObjectName("dossier-office")
        self.city_role_lbl.setWordWrap(True)
        self.city_aliases_lbl = QLabel()
        self.city_aliases_lbl.setWordWrap(True)
        self.city_coords_lbl = QLabel()
        self.city_coords_lbl.setObjectName("dossier-muted")
        clay.addWidget(self.city_role_lbl)
        clay.addWidget(self.city_aliases_lbl)
        clay.addWidget(self.city_coords_lbl)
        blay.addWidget(core)

        scroll_box = QFrame()
        scroll_box.setObjectName("dossier-scroll-box")
        sblay = QVBoxLayout(scroll_box)
        sblay.setContentsMargins(2, 2, 2, 2)
        self.city_scroll = QScrollArea()
        self.city_scroll.setWidgetResizable(True)
        self.city_scroll.setFixedHeight(220)
        inner = QWidget()
        slay = QVBoxLayout(inner)
        slay.setContentsMargins(10, 8, 10, 8)
        slay.setSpacing(6)

        self.city_summary_head = QLabel("城市简介")
        self.city_summary_head.setObjectName("dossier-section")
        self.city_summary_lbl = QLabel()
        self.city_summary_lbl.setWordWrap(True)
        slay.addWidget(self.city_summary_head)
        slay.addWidget(self.city_summary_lbl)

        self.city_history_head = QLabel("历史沿革")
        self.city_history_head.setObjectName("dossier-section")
        self.city_history_lbl = QLabel()
        self.city_history_lbl.setWordWrap(True)
        slay.addWidget(self.city_history_head)
        slay.addWidget(self.city_history_lbl)

        cev_row = QHBoxLayout()
        cev_row.setContentsMargins(0, 2, 0, 0)
        self.city_events_head = QLabel("相关历史年表")
        self.city_events_head.setObjectName("dossier-section")
        self.city_events_filter_chk = QCheckBox("仅显示截至当前年份")
        self.city_events_filter_chk.setObjectName("dossier-filter-chk")
        self.city_events_filter_chk.setVisible(False)
        self.city_events_filter_chk.toggled.connect(self._on_events_filter_toggled)
        cev_row.addWidget(self.city_events_head)
        cev_row.addStretch()
        cev_row.addWidget(self.city_events_filter_chk)
        slay.addLayout(cev_row)
        self.city_events_container = QVBoxLayout()
        self.city_events_container.setSpacing(4)
        slay.addLayout(self.city_events_container)
        slay.addStretch()

        self.city_scroll.setWidget(inner)
        sblay.addWidget(self.city_scroll)
        blay.addWidget(scroll_box)
        self.card_stack.addWidget(page)

    def current_mode(self) -> str | None:
        return self._mode

    def current_entity_id(self) -> str | None:
        return self._entity_id

    def current_country_id(self) -> str | None:
        return self._country_id if self._mode == "country" else None

    def _entity_exists(self, mode: str, entity_id: str) -> bool:
        p = self.host.editor.project
        if mode == "country":
            return entity_id in p.countries
        if mode == "faction":
            return entity_id in p.factions
        if mode == "city":
            return entity_id in p.cities
        return False

    def _switch_entity(self, mode: str, entity_id: str, global_pos: QPoint | None = None, *, push_history: bool = False):
        ed = self.host.editor
        if not self._entity_exists(mode, entity_id):
            self.hide()
            self._clear_state()
            return False
        was_visible = self.isVisible()
        same_target = (self._mode == mode and self._entity_id == entity_id and self._bound_editor_id == id(ed))
        if push_history and self._mode and self._entity_id and not same_target:
            self._history.append((self._mode, self._entity_id))
            if len(self._history) > 12:
                self._history = self._history[-12:]
        elif not push_history and not same_target:
            self._history.clear()

        self._mode = mode
        self._entity_id = entity_id
        self._country_id = entity_id if mode == "country" else None
        self._bound_editor_id = id(ed)
        if not same_target:
            self._leader_index = 0
            self._selected_term_id = None
            self._leader_bio_expanded = False
            self._country_bio_expanded = False

        self._render_active()
        if not was_visible:
            self.adjustSize()
            if global_pos is not None:
                self._place_near(global_pos)
            self.show()
        else:
            self.adjustSize()
        self.raise_()
        return True

    def show_country(self, country_id: str, global_pos: QPoint | None = None, *, push_history: bool = False):
        """打开或原地平滑刷新指定国家的情报卡片。"""
        return self._switch_entity("country", country_id, global_pos, push_history=push_history)

    def show_faction(self, faction_id: str, global_pos: QPoint | None = None, *, push_history: bool = False):
        """打开或原地平滑切换至指定阵营的情报卡片。"""
        return self._switch_entity("faction", faction_id, global_pos, push_history=push_history)

    def show_city(self, city_id: str, global_pos: QPoint | None = None, *, push_history: bool = False):
        """打开或原地平滑切换至指定项目城市的情报卡片。"""
        return self._switch_entity("city", city_id, global_pos, push_history=push_history)

    def _clear_state(self):
        self._mode = None
        self._entity_id = None
        self._country_id = None
        self._dossier = None
        self._faction_dossier = None
        self._city_dossier = None
        self._history.clear()

    def refresh_from_host(self):
        """与主窗口同步：切换/新建项目或当前展示实体被删除时自动隐藏。"""
        ed = self.host.editor
        if not self.isVisible():
            if self._bound_editor_id != id(ed):
                self._clear_state()
                self._bound_editor_id = id(ed)
            return
        if self._bound_editor_id != id(ed) or not self._mode or not self._entity_id or not self._entity_exists(self._mode, self._entity_id):
            self._clear_state()
            self._bound_editor_id = id(ed)
            self.hide()
            return
        # 清理历史栈中已失效的实体引用
        self._history = [(m, k) for m, k in self._history if self._entity_exists(m, k)]
        self._render_active()

    def _go_back(self):
        while self._history:
            mode, key = self._history.pop()
            if self._entity_exists(mode, key):
                self._mode = mode
                self._entity_id = key
                self._country_id = key if mode == "country" else None
                self._leader_index = 0
                self._selected_term_id = None
                self._leader_bio_expanded = False
                self._country_bio_expanded = False
                self._render_active()
                self.adjustSize()
                return
        self.back_btn.setVisible(False)

    def _render_active(self):
        self.back_btn.setVisible(bool(self._history))
        if self._mode == "country":
            self.setWindowTitle("国家情报卡片")
            self.card_stack.setCurrentIndex(0)
            self._render_dossier()
        elif self._mode == "faction":
            self.setWindowTitle("阵营情报卡片")
            self.card_stack.setCurrentIndex(1)
            self._render_faction_dossier()
        elif self._mode == "city":
            self.setWindowTitle("城市情报卡片")
            self.card_stack.setCurrentIndex(2)
            self._render_city_dossier()

    def _place_near(self, global_pos: QPoint):
        screen = QGuiApplication.screenAt(global_pos) or self.host.screen() or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else QRect(0, 0, 1280, 760)
        w = self.width()
        h = self.sizeHint().height()
        x = global_pos.x() + 14
        y = global_pos.y() + 14
        if x + w > avail.right() - 8:
            x = global_pos.x() - w - 14
        if y + h > avail.bottom() - 8:
            y = avail.bottom() - h - 8
        x = max(avail.left() + 8, min(x, avail.right() - w - 8))
        y = max(avail.top() + 8, min(y, avail.bottom() - h - 8))
        self.move(x, y)

    def _active_leader(self):
        if self._dossier is None or not self._dossier.leaders:
            return None
        idx = max(0, min(self._leader_index, len(self._dossier.leaders) - 1))
        return self._dossier.leaders[idx]

    def _populate_events(self, head_lbl, container, related_events, total_count):
        _clear_vbox(container)
        if total_count > len(related_events):
            head_lbl.setText(f"相关历史年表（近 {len(related_events)} / 共 {total_count} 条）")
        else:
            head_lbl.setText(f"相关历史年表（{total_count} 条）")
        if related_events:
            for ev in related_events:
                prefix = f"[{ev.date_text}] " if ev.date_text else ""
                btn = QPushButton(f"{prefix}{ev.title}")
                btn.setObjectName("dossier-event-btn")
                btn.setToolTip("点击在世界观档案中查看该历史事件")
                btn.clicked.connect(lambda _=False, eid=ev.event_id: self.host.open_lore_window("event", eid))
                container.addWidget(btn)
        else:
            empty_ev = QLabel("暂无关联的历史年表事件")
            empty_ev.setObjectName("dossier-muted")
            container.addWidget(empty_ev)

    def _on_events_filter_toggled(self, checked: bool):
        if self._filter_events_until_frame == bool(checked):
            return
        self._filter_events_until_frame = bool(checked)
        for chk in (self.events_filter_chk, self.faction_events_filter_chk, self.city_events_filter_chk):
            chk.blockSignals(True)
            chk.setChecked(self._filter_events_until_frame)
            chk.blockSignals(False)
        if self._mode and self._entity_id and self._entity_exists(self._mode, self._entity_id):
            self._render_active()

    def _sync_time_chrome(self, frame_date_text: str, has_timeline: bool):
        self.frame_badge_lbl.setVisible(bool(frame_date_text))
        self.frame_badge_lbl.setText(frame_date_text)
        for chk in (self.events_filter_chk, self.faction_events_filter_chk, self.city_events_filter_chk):
            chk.setVisible(has_timeline)
            chk.blockSignals(True)
            chk.setChecked(self._filter_events_until_frame)
            chk.blockSignals(False)

    def _render_dossier(self):
        ed = self.host.editor
        dossier = build_country_dossier(
            ed, self._entity_id,
            filter_events_until_frame=self._filter_events_until_frame,
        )
        self._dossier = dossier
        self._faction_dossier = None
        self._city_dossier = None
        self._sync_time_chrome(dossier.frame_date_text, dossier.frame_sort_key is not None)

        if dossier.leaders:
            if self._selected_term_id is not None:
                matched = next((i for i, item in enumerate(dossier.leaders) if item.term_id == self._selected_term_id), None)
                if matched is not None:
                    self._leader_index = matched
            self._leader_index = max(0, min(self._leader_index, len(dossier.leaders) - 1))
            self._selected_term_id = dossier.leaders[self._leader_index].term_id
        else:
            self._leader_index = 0
            self._selected_term_id = None

        dpi = self.devicePixelRatioF()
        self.flag_lbl.setPixmap(_render_flag_pixmap(dossier.emblem, dossier.color, dpi))
        self.country_name_lbl.setText(dossier.name)
        sub_parts = []
        if dossier.official_name and dossier.official_name != dossier.name:
            sub_parts.append(dossier.official_name)
        if dossier.has_era_override and dossier.base_name and dossier.base_name != dossier.name:
            sub_parts.append(f"基准名：{dossier.base_name}")
        self.official_name_lbl.setVisible(bool(sub_parts))
        self.official_name_lbl.setText(" · ".join(sub_parts))

        self.faction_btn.setVisible(True)
        if dossier.faction_id is not None:
            self.faction_btn.setText(dossier.faction_name)
            self.faction_btn.setEnabled(True)
            self.faction_btn.setToolTip("点击切换查看该阵营情报卡片")
            if dossier.faction_emblem is not None:
                self.faction_btn.setIcon(symbol_icon(dossier.faction_color or "#697c90", dossier.faction_emblem, dpi))
            else:
                self.faction_btn.setIcon(_color_dot_icon(dossier.faction_color or "#697c90", 12))
        else:
            self.faction_btn.setText("独立 / 无阵营")
            self.faction_btn.setIcon(QIcon())
            self.faction_btn.setEnabled(False)
            self.faction_btn.setToolTip("该国当前未加入任何阵营")

        self.gov_lbl.setText(f"政体：{dossier.government or '未记录'}")
        self.ideology_lbl.setText(f"意识形态：{dossier.ideology or '未记录'}")
        self.motto_lbl.setVisible(bool(dossier.motto))
        self.motto_lbl.setText(f"“{dossier.motto}”")

        if dossier.capital_id is not None:
            self.capital_btn.setText(f"★ 首都：{dossier.capital_name}")
            self.capital_btn.setVisible(True)
        else:
            self.capital_btn.setVisible(False)
        cap_prefix = "" if dossier.capital_id else "首都：未设定 · "
        share_text = f"（{dossier.territory_share:.1f}%）" if dossier.parcel_count > 0 and dossier.territory_share > 0 else ""
        self.map_stats_lbl.setText(f"{cap_prefix}领土 {dossier.parcel_count} 块{share_text} · 城市 {dossier.city_count} 座")
        self.archived_badge_lbl.setVisible(dossier.is_archived_in_frame)

        self._render_country_bio()
        self._populate_events(self.events_head, self.events_container, dossier.related_events, dossier.total_event_count)

        # 底栏按钮状态
        is_current = ed.project.current_country_id == dossier.country_id
        self.set_current_btn.setVisible(True)
        self.set_current_btn.setText("已是当前国家" if is_current else "设为当前国家")
        self.set_current_btn.setEnabled(not is_current and self.host._is_editor_ready() and not ed.stroke_active)
        self.locate_city_btn.setVisible(False)
        self.open_country_btn.setText("国家档案")
        self.open_leader_btn.setVisible(True)

        self._render_leader_section()

    def _render_country_bio(self):
        dossier = self._dossier
        if dossier and dossier.summary:
            compact, truncated = _compact_bio(dossier.summary)
            self.country_bio_lbl.setText(dossier.summary if self._country_bio_expanded else compact)
            self.country_bio_lbl.setObjectName("")
            self.country_bio_toggle.setVisible(truncated)
            self.country_bio_toggle.setText("收起" if self._country_bio_expanded else "展开全文")
        else:
            self.country_bio_lbl.setText("暂无国家文字档案，可点击下方「国家档案」补充设定。")
            self.country_bio_lbl.setObjectName("dossier-muted")
            self.country_bio_toggle.setVisible(False)
        self.country_bio_lbl.style().unpolish(self.country_bio_lbl)
        self.country_bio_lbl.style().polish(self.country_bio_lbl)

    def _render_leader_section(self):
        dossier = self._dossier
        dpi = self.devicePixelRatioF()
        leader = self._active_leader()
        total = len(dossier.leaders) if dossier else 0

        self.pager_widget.setVisible(total > 1)
        if total > 1:
            self.leader_page_lbl.setText(f"{self._leader_index + 1} / {total}")

        if leader is None:
            self.portrait_frame.set_portrait(
                _render_portrait_pixmap(None, "", dpi, empty_label="暂无领导人"),
                editable=False,
                has_portrait=False,
            )
            self.leader_office_lbl.setText("国家领导人")
            self.leader_name_btn.setText("暂无领导人任期记录")
            self.leader_name_btn.setEnabled(False)
            self.leader_meta_lbl.setText("可在「人物 / 任期」中为该国添加现任或历任领导人")
            self.leader_bio_bar.setVisible(False)
            self.leader_bio_lbl.setVisible(False)
            return

        has_person = leader.person_id is not None
        self.portrait_frame.set_portrait(
            _render_portrait_pixmap(leader.portrait, leader.name, dpi),
            editable=has_person,
            has_portrait=leader.portrait is not None,
        )

        span = " — ".join(x for x in (leader.start_date, leader.end_date) if x)
        tag = "历任 · " if leader.is_historical_fallback else ""
        self.leader_office_lbl.setText(f"{tag}{leader.office}" + (f"  （{span}）" if span else ""))
        self.leader_name_btn.setText(leader.name)
        self.leader_name_btn.setEnabled(True)
        self.leader_name_btn.setToolTip("点击打开人物档案" if has_person else "点击编辑该任期记录")

        meta_parts = [x for x in (leader.title, leader.lifespan) if x]
        self.leader_meta_lbl.setVisible(bool(meta_parts))
        self.leader_meta_lbl.setText(" · ".join(meta_parts))

        bio_text = leader.summary or leader.notes
        self.leader_bio_bar.setVisible(bool(bio_text))
        self.leader_bio_lbl.setVisible(bool(bio_text))
        if bio_text:
            self.leader_bio_head.setText(f"领导人简介 · {leader.name}")
            compact, truncated = _compact_bio(bio_text)
            self.leader_bio_lbl.setText(bio_text if self._leader_bio_expanded else compact)
            self.leader_bio_toggle.setVisible(truncated)
            self.leader_bio_toggle.setText("收起" if self._leader_bio_expanded else "展开全文")

    def _render_faction_dossier(self):
        ed = self.host.editor
        fd = build_faction_dossier(
            ed, self._entity_id,
            filter_events_until_frame=self._filter_events_until_frame,
        )
        self._faction_dossier = fd
        self._dossier = None
        self._city_dossier = None
        self._sync_time_chrome(fd.frame_date_text, fd.frame_sort_key is not None)

        dpi = self.devicePixelRatioF()
        self.flag_lbl.setPixmap(_render_flag_pixmap(fd.emblem, fd.color, dpi))
        self.country_name_lbl.setText(fd.name)
        show_official = bool(fd.official_name and fd.official_name != fd.name)
        self.official_name_lbl.setVisible(show_official)
        self.official_name_lbl.setText(fd.official_name)

        self.faction_btn.setVisible(True)
        self.faction_btn.setText(f"阵营 · {len(fd.members)} 国")
        self.faction_btn.setIcon(_color_dot_icon(fd.color, 12))
        self.faction_btn.setEnabled(False)
        self.faction_btn.setToolTip("当前正在查看该阵营情报卡片")

        self.faction_founded_lbl.setVisible(bool(fd.founded))
        self.faction_founded_lbl.setText(f"成立 / 条约：{fd.founded}")
        share_text = f"（占已归属领土 {fd.territory_share:.1f}%）" if fd.total_parcels > 0 and fd.territory_share > 0 else ""
        self.faction_stats_lbl.setText(f"成员国 {len(fd.members)} 个 · 总领土 {fd.total_parcels} 块{share_text} · 境内城市 {fd.total_cities} 座")

        self.faction_members_flow.clear()
        if fd.members:
            for member in fd.members:
                btn = QPushButton(f"{member.name} ({member.parcel_count})")
                btn.setObjectName("dossier-member-chip")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setIconSize(QSize(18, 13))
                btn.setIcon(symbol_icon(member.color, member.emblem, dpi))
                btn.setToolTip(f"点击查看“{member.name}”国家情报卡片（领土 {member.parcel_count} 块 · 城市 {member.city_count} 座）")
                btn.clicked.connect(lambda _=False, cid=member.country_id: self.show_country(cid, push_history=True))
                self.faction_members_flow.addWidget(btn)
        else:
            lbl = QLabel("该阵营当前暂无成员国")
            lbl.setObjectName("dossier-muted")
            self.faction_members_flow.addWidget(lbl)

        self.faction_charter_head.setVisible(bool(fd.charter))
        self.faction_charter_lbl.setVisible(bool(fd.charter))
        self.faction_charter_lbl.setText(fd.charter)

        if fd.summary:
            self.faction_summary_lbl.setText(fd.summary)
            self.faction_summary_lbl.setObjectName("")
        else:
            self.faction_summary_lbl.setText("暂无阵营背景简介，可点击下方「阵营档案」补充设定。")
            self.faction_summary_lbl.setObjectName("dossier-muted")
        self.faction_summary_lbl.style().unpolish(self.faction_summary_lbl)
        self.faction_summary_lbl.style().polish(self.faction_summary_lbl)

        self._populate_events(self.faction_events_head, self.faction_events_container, fd.related_events, fd.total_event_count)

        self.set_current_btn.setVisible(False)
        self.locate_city_btn.setVisible(False)
        self.open_country_btn.setText("阵营档案")
        self.open_leader_btn.setVisible(False)

    def _render_city_dossier(self):
        ed = self.host.editor
        cd = build_city_dossier(
            ed, self._entity_id,
            filter_events_until_frame=self._filter_events_until_frame,
        )
        self._city_dossier = cd
        self._dossier = None
        self._faction_dossier = None
        self._sync_time_chrome(cd.frame_date_text, cd.frame_sort_key is not None)

        dpi = self.devicePixelRatioF()
        self.flag_lbl.setPixmap(_render_city_badge(cd.is_capital, cd.importance, cd.owner_color, dpi))
        self.country_name_lbl.setText(cd.name)
        rank = "首都" if cd.is_capital else ("重要城市" if cd.importance else "普通城市")
        self.official_name_lbl.setVisible(True)
        self.official_name_lbl.setText(f"{rank} · {cd.lon:.4f}°, {cd.lat:.4f}°")

        self.faction_btn.setVisible(True)
        if cd.owner_id is not None:
            self.faction_btn.setText(cd.owner_name)
            self.faction_btn.setEnabled(True)
            self.faction_btn.setToolTip(f"点击切换查看归属国“{cd.owner_name}”情报卡片")
            self.faction_btn.setIcon(symbol_icon(cd.owner_color or "#697c90", cd.owner_emblem, dpi))
        else:
            self.faction_btn.setText("未归属国家")
            self.faction_btn.setIcon(QIcon())
            self.faction_btn.setEnabled(False)
            self.faction_btn.setToolTip("该城市所在地块当前无归属国家")

        self.city_role_lbl.setVisible(bool(cd.role))
        self.city_role_lbl.setText(f"城市定位：{cd.role}")
        self.city_aliases_lbl.setVisible(bool(cd.aliases))
        self.city_aliases_lbl.setText(f"别名 / 旧称：{cd.aliases}")
        owner_desc = f"当前归属：{cd.owner_name}" if cd.owner_id else "当前归属：无归属"
        self.city_coords_lbl.setText(f"{owner_desc} · 坐标 {cd.lon:.4f}°, {cd.lat:.4f}°")

        if cd.summary:
            self.city_summary_lbl.setText(cd.summary)
            self.city_summary_lbl.setObjectName("")
        else:
            self.city_summary_lbl.setText("暂无城市文字档案，可点击下方「城市档案」补充设定。")
            self.city_summary_lbl.setObjectName("dossier-muted")
        self.city_summary_lbl.style().unpolish(self.city_summary_lbl)
        self.city_summary_lbl.style().polish(self.city_summary_lbl)

        self.city_history_head.setVisible(bool(cd.history))
        self.city_history_lbl.setVisible(bool(cd.history))
        self.city_history_lbl.setText(cd.history)

        self._populate_events(self.city_events_head, self.city_events_container, cd.related_events, cd.total_event_count)

        self.set_current_btn.setVisible(False)
        self.locate_city_btn.setVisible(True)
        self.locate_city_btn.setEnabled(self.host._is_editor_ready() and not ed.stroke_active)
        self.open_country_btn.setText("城市档案")
        self.open_leader_btn.setVisible(False)

    def _toggle_leader_bio(self):
        self._leader_bio_expanded = not self._leader_bio_expanded
        self._render_leader_section()

    def _toggle_country_bio(self):
        self._country_bio_expanded = not self._country_bio_expanded
        self._render_country_bio()

    def _step_leader(self, delta: int):
        if self._dossier is None or len(self._dossier.leaders) <= 1:
            return
        self._leader_index = (self._leader_index + delta) % len(self._dossier.leaders)
        self._selected_term_id = self._dossier.leaders[self._leader_index].term_id
        self._leader_bio_expanded = False
        self._render_leader_section()

    def _upload_leader_portrait(self):
        leader = self._active_leader()
        if leader is None or leader.person_id is None or not self.host._is_editor_ready():
            return
        path, _ = QFileDialog.getOpenFileName(
            self, f"为“{leader.name}”选择人物肖像", "", "图片 (*.png *.jpg *.jpeg *.PNG *.JPG *.JPEG)"
        )
        if not path:
            return
        try:
            art = import_image(path)
            self.host.map_view.finish_stroke()
            event = self.host.editor.update_person(leader.person_id, portrait=art)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "肖像上传失败", str(exc))
            return
        self.host._apply_edit(event)

    def _clear_leader_portrait(self):
        leader = self._active_leader()
        if leader is None or leader.person_id is None or leader.portrait is None or not self.host._is_editor_ready():
            return
        self.host.map_view.finish_stroke()
        try:
            event = self.host.editor.update_person(leader.person_id, portrait=None)
        except ValueError as exc:
            QMessageBox.warning(self, "清除肖像失败", str(exc))
            return
        self.host._apply_edit(event)

    def _set_as_current(self):
        if self._mode == "country" and self._entity_id and self._entity_id in self.host.editor.project.countries:
            self.host._current_country_changed(self._entity_id)

    def _on_header_badge_clicked(self):
        if self._mode == "country" and self._dossier and self._dossier.faction_id:
            self.show_faction(self._dossier.faction_id, push_history=True)
        elif self._mode == "city" and self._city_dossier and self._city_dossier.owner_id:
            self.show_country(self._city_dossier.owner_id, push_history=True)

    def _open_primary_lore(self):
        if self._mode == "country" and self._entity_id:
            self.host.open_lore_window("country", self._entity_id)
        elif self._mode == "faction" and self._entity_id:
            self.host.open_lore_window("faction", self._entity_id)
        elif self._mode == "city" and self._entity_id:
            self.host.open_lore_window("city", self._entity_id)

    def _open_active_leader(self):
        leader = self._active_leader()
        if leader is None:
            return
        if leader.person_id is not None:
            self.host.open_lore_window("person", leader.person_id)
        else:
            self.host.open_lore_window("term", leader.term_id)

    def _open_leader_or_terms(self):
        leader = self._active_leader()
        if leader is not None and leader.person_id is not None:
            self.host.open_lore_window("person", leader.person_id)
        elif self._mode == "country" and self._entity_id:
            self.host.open_lore_window("terms_country", self._entity_id)

    def _locate_capital(self):
        if self._dossier and self._dossier.capital_id:
            self.host.focus_city_on_map(self._dossier.capital_id)

    def _locate_active_city(self):
        if self._mode == "city" and self._entity_id:
            self.host.focus_city_on_map(self._entity_id)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            # 点击顶栏空白/文字区域时允许拖动卡片位置
            local_in_header = self.header_bar.rect().contains(self.header_bar.mapFrom(self, event.position().toPoint()))
            if local_in_header:
                self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._drag_offset is not None:
            self._drag_offset = None
            event.accept()
            return
        super().mouseReleaseEvent(event)


def _ensure_dossier_card(host) -> CountryDossierDialog:
    card = getattr(host, "country_card", None)
    if card is None:
        card = CountryDossierDialog(host)
        host.country_card = card
    return card


def open_country_card(host, country_id: str, global_pos: QPoint | None = None):
    """打开或原地刷新单实例 HOI4 风格国家情报卡片，不触发任何地图重绘。"""
    if not host._is_editor_ready() or country_id not in host.editor.project.countries:
        return None
    card = _ensure_dossier_card(host)
    card.show_country(country_id, global_pos)
    return card


def open_faction_card(host, faction_id: str, global_pos: QPoint | None = None):
    """打开或原地刷新单实例 HOI4 风格阵营情报卡片，不触发任何地图重绘。"""
    if not host._is_editor_ready() or faction_id not in host.editor.project.factions:
        return None
    card = _ensure_dossier_card(host)
    card.show_faction(faction_id, global_pos)
    return card


def open_city_card(host, city_id: str, global_pos: QPoint | None = None):
    """打开或原地刷新单实例 HOI4 风格城市情报卡片，不触发任何地图重绘。"""
    if not host._is_editor_ready() or city_id not in host.editor.project.cities:
        return None
    card = _ensure_dossier_card(host)
    card.show_city(city_id, global_pos)
    return card
