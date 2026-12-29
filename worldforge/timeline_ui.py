"""底部时间轴工作条、关键帧卡片轨道、年表事件标点带与帧编辑对话框（深色战略主题）。"""
from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen, QPolygon
from PySide6.QtWidgets import (
    QButtonGroup,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .emblem_ui import ICON_SIZE, symbol_icon
from .timeline import (
    MAX_FRAME_DATE_TEXT,
    MAX_FRAME_NOTES,
    MAX_FRAME_TITLE,
    find_nearest_frame_for_key,
    infer_timeline_scale,
    is_year_month_key,
    time_key_axis_value,
    time_key_le,
)

ROLE = Qt.ItemDataRole.UserRole

SCALE_ITEMS = (
    ("年月（6 位，如 194910）", "year_month"),
    ("公历年份（4 位，如 1949）", "year"),
    ("自由纪年（整数，如 28、-202）", "custom"),
)

SPEED_ITEMS = (
    ("0.8s/帧", 800),
    ("1.5s/帧", 1500),
    ("2.5s/帧", 2500),
)

TIMELINE_STYLESHEET = """
QDockWidget#timeline-dock {
    background: #1B232C;
    color: #E4E9EF;
}
QWidget#timeline-body {
    background: #1B232C;
    border-top: 1px solid #415163;
}
QLabel#tl-badge {
    background: #26313E;
    border: 1px solid #9E834B;
    border-radius: 4px;
    color: #E6BC68;
    padding: 2px 8px;
    font-weight: bold;
    font-size: 12px;
}
QLabel#tl-muted {
    color: #9EB0C0;
    font-size: 12px;
}
QPushButton#tl-btn {
    background: #2A3644;
    color: #E4E9EF;
    border: 1px solid #495A6D;
    border-radius: 4px;
    padding: 3px 7px;
    font-size: 12px;
}
QPushButton#tl-btn:hover {
    background: #3A4B5E;
    border-color: #697C90;
}
QPushButton#tl-btn:disabled {
    background: #222B35;
    color: #6E7D8C;
    border-color: #34414F;
}
QPushButton#tl-btn:checked {
    background: #384336;
    color: #E6BC68;
    border-color: #E6BC68;
    font-weight: bold;
}
QPushButton#tl-primary {
    background: #E6BC68;
    color: #1B232C;
    border: 1px solid #E6BC68;
    border-radius: 4px;
    padding: 4px 12px;
    font-size: 12px;
    font-weight: bold;
}
QPushButton#tl-primary:hover {
    background: #F0CA7D;
}
QPushButton#tl-primary:disabled {
    background: #4B4639;
    color: #8B8575;
    border-color: #4B4639;
}
QPushButton#tl-danger {
    background: #2A3644;
    color: #E4E9EF;
    border: 1px solid #594448;
    border-radius: 4px;
    padding: 3px 7px;
    font-size: 12px;
}
QPushButton#tl-danger:hover {
    background: #7A3838;
    border-color: #A54C4C;
}
QPushButton#tl-danger:disabled {
    background: #222B35;
    color: #6E7D8C;
    border-color: #34414F;
}
QPushButton#tl-frame-card {
    background: #242E39;
    color: #DCE4EC;
    border: 1px solid #435365;
    border-radius: 5px;
    padding: 3px 10px;
    text-align: left;
    font-size: 12px;
}
QPushButton#tl-frame-card:hover {
    background: #313F4E;
    border-color: #7A8FA4;
}
QPushButton#tl-frame-card[active="true"] {
    background: #323D49;
    color: #ECE6DA;
    border: 2px solid #E6BC68;
    font-weight: bold;
}
QComboBox#tl-speed {
    background: #242E39;
    color: #E4E9EF;
    border: 1px solid #495A6D;
    border-radius: 4px;
    padding: 2px 6px;
    font-size: 12px;
}
QScrollArea#tl-track-scroll {
    background: transparent;
    border: 0;
}
QScrollArea#tl-track-scroll > QWidget > QWidget {
    background: transparent;
}
"""


def _parse_int(text: str, subject: str) -> int:
    raw = text.strip()
    if not raw:
        raise ValueError(f"{subject}不能为空")
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{subject}必须为整数") from exc


def _scale_hint(scale: str) -> str:
    if scale == "year_month":
        return "推荐 6 位年月整数（如 194910 表示 1949 年 10 月）"
    if scale == "year":
        return "推荐 4 位公历年份（如 1949）"
    return "支持任意整数纪年（如 12、28、-202）"


class _EnableTimelineDialog(QDialog):
    """引导单帧项目以当前地图作为起始时间节点启用时间轴。"""

    def __init__(self, host, parent=None):
        super().__init__(parent or host)
        self.setWindowTitle("启用时间轴地图")
        self.setMinimumWidth(440)
        p = host.editor.project
        ov = p.lore.overview
        keys = [e.sort_key for e in p.lore.events.values() if e.sort_key is not None]
        keys.extend(t.sort_key for t in p.lore.terms.values() if t.sort_key is not None)
        suggested_scale = infer_timeline_scale(keys)
        default_date = ov.era or "起始时期"
        default_key = max(keys) if keys else (194910 if suggested_scale == "year_month" else (1949 if suggested_scale == "year" else 1))

        lay = QVBoxLayout(self)
        tip = QLabel("将当前地图的领土归属、阵营关系与首都保存为第一个时间节点。\n此操作可整项撤销（Ctrl+Z）恢复为单帧模式。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#A6B4C2")
        lay.addWidget(tip)

        form = QFormLayout()
        form.setSpacing(8)
        self.scale_combo = QComboBox()
        for label, key in SCALE_ITEMS:
            self.scale_combo.addItem(label, key)
        self.scale_combo.setCurrentIndex(max(0, self.scale_combo.findData(suggested_scale)))

        self.date_edit = QLineEdit(default_date)
        self.date_edit.setMaxLength(MAX_FRAME_DATE_TEXT)
        self.date_edit.setPlaceholderText("例如：1949 年 10 月 / 新历 28 年")

        self.sort_edit = QLineEdit(str(default_key))
        self.sort_hint = QLabel(_scale_hint(suggested_scale))
        self.sort_hint.setStyleSheet("color:#9EB0C0;font-size:11px")
        self.scale_combo.currentIndexChanged.connect(
            lambda: self.sort_hint.setText(_scale_hint(self.scale_combo.currentData()))
        )

        self.title_edit = QLineEdit(ov.title or "初始格局")
        self.title_edit.setMaxLength(MAX_FRAME_TITLE)
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setFixedHeight(72)
        self.notes_edit.setPlaceholderText("可选：记录该起始节点的时代背景说明…")

        form.addRow("时间刻度", self.scale_combo)
        form.addRow("起始日期文本 *", self.date_edit)
        form.addRow("时间排序键 *", self.sort_edit)
        form.addRow("", self.sort_hint)
        form.addRow("节点标题", self.title_edit)
        form.addRow("节点备注", self.notes_edit)
        lay.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("启用时间轴")
        btns.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        btns.accepted.connect(self._validate_and_accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
        self.result_data = None

    def _validate_and_accept(self):
        try:
            date_text = self.date_edit.text().strip()
            if not date_text:
                raise ValueError("起始日期文本不能为空")
            sort_key = _parse_int(self.sort_edit.text(), "时间排序键")
            self.result_data = (
                date_text,
                sort_key,
                self.title_edit.text().strip(),
                self.notes_edit.toPlainText().strip(),
                self.scale_combo.currentData(),
            )
        except ValueError as exc:
            QMessageBox.warning(self, "启用时间轴", str(exc))
            return
        self.accept()


class _CloneFrameDialog(QDialog):
    """克隆当前时间节点为新关键帧。"""

    def __init__(self, host, source_frame, parent=None):
        super().__init__(parent or host)
        self.setWindowTitle("克隆新时间节点")
        self.setMinimumWidth(420)
        scale = host.editor.project.timeline.scale
        if scale == "year_month" and is_year_month_key(source_frame.sort_key):
            yr, mo = source_frame.sort_key // 100, source_frame.sort_key % 100
            suggested_key = (yr + 1) * 100 + mo
            suggested_date = f"{yr + 1} 年 {mo} 月"
        else:
            suggested_key = source_frame.sort_key + 1
            suggested_date = f"{suggested_key} 年" if scale == "year" else f"时期 {suggested_key}"

        lay = QVBoxLayout(self)
        tip = QLabel(f"将基于「{source_frame.date_text}」深拷贝领土归属、阵营、首都与年代覆写，生成独立的新时间节点。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#A6B4C2")
        lay.addWidget(tip)

        form = QFormLayout()
        form.setSpacing(8)
        self.date_edit = QLineEdit(suggested_date)
        self.date_edit.setMaxLength(MAX_FRAME_DATE_TEXT)
        self.sort_edit = QLineEdit(str(suggested_key))
        self.sort_hint = QLabel(_scale_hint(scale))
        self.sort_hint.setStyleSheet("color:#9EB0C0;font-size:11px")
        self.title_edit = QLineEdit()
        self.title_edit.setMaxLength(MAX_FRAME_TITLE)
        self.title_edit.setPlaceholderText("例如：华约成立 / 停战协定后")
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setFixedHeight(70)
        self.notes_edit.setPlaceholderText("可选：记录本时间节点的主要局势变化…")

        form.addRow("新节点日期 *", self.date_edit)
        form.addRow("时间排序键 *", self.sort_edit)
        form.addRow("", self.sort_hint)
        form.addRow("节点标题", self.title_edit)
        form.addRow("节点备注", self.notes_edit)
        lay.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("克隆创建")
        btns.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        btns.accepted.connect(self._validate_and_accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
        self.result_data = None

    def _validate_and_accept(self):
        try:
            date_text = self.date_edit.text().strip()
            if not date_text:
                raise ValueError("新节点日期不能为空")
            sort_key = _parse_int(self.sort_edit.text(), "时间排序键")
            self.result_data = (
                date_text,
                sort_key,
                self.title_edit.text().strip(),
                self.notes_edit.toPlainText().strip(),
            )
        except ValueError as exc:
            QMessageBox.warning(self, "克隆新时间节点", str(exc))
            return
        self.accept()


class _EditFrameDialog(QDialog):
    """编辑当前时间节点元信息，并支持管理本年份的国家国名/颜色年代覆写。"""

    def __init__(self, host, frame, parent=None, *, initial_tab=0, initial_country_id=None):
        super().__init__(parent or host)
        self.host = host
        self.frame_id = frame.frame_id
        self.setWindowTitle(f"编辑时间节点 — {frame.date_text}")
        self.setMinimumSize(540, 420)

        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)

        # ---- Tab 1: 节点元信息（纯元信息保存走 timeline_meta_only 零重绘） ----
        meta_tab = QWidget()
        mlay = QVBoxLayout(meta_tab)
        form = QFormLayout()
        form.setSpacing(8)
        self.date_edit = QLineEdit(frame.date_text)
        self.date_edit.setMaxLength(MAX_FRAME_DATE_TEXT)
        self.sort_edit = QLineEdit(str(frame.sort_key))
        self.order_edit = QLineEdit(str(frame.order))
        self.title_edit = QLineEdit(frame.title)
        self.title_edit.setMaxLength(MAX_FRAME_TITLE)
        self.notes_edit = QPlainTextEdit(frame.notes)
        self.notes_edit.setMinimumHeight(90)
        self.scale_combo = QComboBox()
        for label, key in SCALE_ITEMS:
            self.scale_combo.addItem(label, key)
        self.scale_combo.setCurrentIndex(max(0, self.scale_combo.findData(host.editor.project.timeline.scale)))
        self.scale_hint = QLabel(_scale_hint(host.editor.project.timeline.scale))
        self.scale_hint.setStyleSheet("color:#9EB0C0;font-size:11px")
        self.scale_combo.currentIndexChanged.connect(
            lambda: self.scale_hint.setText(_scale_hint(self.scale_combo.currentData()))
        )

        form.addRow("日期文本 *", self.date_edit)
        form.addRow("时间排序键 *", self.sort_edit)
        form.addRow("同排序键序号", self.order_edit)
        form.addRow("节点标题", self.title_edit)
        form.addRow("时间轴刻度", self.scale_combo)
        form.addRow("", self.scale_hint)
        form.addRow("节点备注", self.notes_edit)
        mlay.addLayout(form)
        save_meta_btn = QPushButton("应用节点元信息（不重绘地图）")
        save_meta_btn.setObjectName("tl-primary")
        save_meta_btn.clicked.connect(self._save_meta)
        mlay.addWidget(save_meta_btn, 0, Qt.AlignmentFlag.AlignRight)
        self.tabs.addTab(meta_tab, "节点元信息")

        # ---- Tab 2: 本年份国名 / 颜色覆写 ----
        ov_tab = QWidget()
        olay = QVBoxLayout(ov_tab)
        info = QLabel("在此为选定国家设置仅在当前时间节点生效的展示国名或地图颜色。\n基准身份（主表国名/颜色/国旗）保持不变；清空两项即可恢复基准身份。")
        info.setWordWrap(True)
        info.setStyleSheet("color:#A6B4C2;font-size:12px")
        olay.addWidget(info)

        self.ov_list = QListWidget()
        self.ov_list.setIconSize(ICON_SIZE)
        self.ov_list.setMaximumHeight(140)
        self.ov_list.currentItemChanged.connect(self._on_ov_selected)
        olay.addWidget(self.ov_list)

        ov_form = QFormLayout()
        ov_form.setSpacing(7)
        self.ov_country_combo = QComboBox()
        for cid, c in host.editor.project.countries.items():
            self.ov_country_combo.addItem(f"{c.name}（基准 {c.color}）", cid)
        self.ov_country_combo.currentIndexChanged.connect(self._load_country_override_inputs)
        self.ov_name_edit = QLineEdit()
        self.ov_name_edit.setMaxLength(80)
        self.ov_name_edit.setPlaceholderText("留空则沿用基准国名")

        col_row = QHBoxLayout()
        self.ov_color_edit = QLineEdit()
        self.ov_color_edit.setPlaceholderText("留空沿用基准色，或填 #RRGGBB")
        pick_btn = QPushButton("选色…")
        pick_btn.clicked.connect(self._pick_color)
        col_row.addWidget(self.ov_color_edit, 1)
        col_row.addWidget(pick_btn)

        ov_form.addRow("选择国家", self.ov_country_combo)
        ov_form.addRow("本年覆写国名", self.ov_name_edit)
        ov_form.addRow("本年覆写颜色", col_row)
        olay.addLayout(ov_form)

        ov_btns = QHBoxLayout()
        self.apply_ov_btn = QPushButton("应用本年覆写")
        self.clear_ov_btn = QPushButton("恢复基准身份")
        self.apply_ov_btn.clicked.connect(self._apply_override)
        self.clear_ov_btn.clicked.connect(self._clear_override)
        ov_btns.addStretch()
        ov_btns.addWidget(self.clear_ov_btn)
        ov_btns.addWidget(self.apply_ov_btn)
        olay.addLayout(ov_btns)
        self.tabs.addTab(ov_tab, "本年份国名 / 颜色覆写")

        close_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_box.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        close_box.rejected.connect(self.accept)
        lay.addWidget(close_box)

        self._refresh_overrides_list()
        if initial_country_id is not None:
            idx = self.ov_country_combo.findData(initial_country_id)
            if idx >= 0:
                self.ov_country_combo.setCurrentIndex(idx)
        self._load_country_override_inputs()
        if initial_tab in (0, 1):
            self.tabs.setCurrentIndex(initial_tab)

    def _current_frame(self):
        return self.host.editor.project.timeline.frames.get(self.frame_id)

    def _save_meta(self):
        frame = self._current_frame()
        if frame is None:
            self.reject()
            return
        try:
            date_text = self.date_edit.text().strip()
            if not date_text:
                raise ValueError("日期文本不能为空")
            sort_key = _parse_int(self.sort_edit.text(), "时间排序键")
            order = _parse_int(self.order_edit.text(), "同排序键序号")
            self.host.map_view.finish_stroke()
            ev = self.host.editor.update_timeline_frame_meta(
                self.frame_id,
                date_text=date_text,
                sort_key=sort_key,
                order=order,
                title=self.title_edit.text().strip(),
                notes=self.notes_edit.toPlainText().strip(),
            )
            self.host._apply_edit(ev)
            new_scale = self.scale_combo.currentData()
            if new_scale != self.host.editor.project.timeline.scale:
                ev2 = self.host.editor.set_timeline_scale(new_scale)
                self.host._apply_edit(ev2)
        except ValueError as exc:
            QMessageBox.warning(self, "保存节点元信息失败", str(exc))
            return
        self.setWindowTitle(f"编辑时间节点 — {date_text}")
        self.host.statusBar().showMessage(f"已更新节点「{date_text}」元信息", 3000)

    def _refresh_overrides_list(self):
        self.ov_list.clear()
        frame = self._current_frame()
        if frame is None:
            return
        p = self.host.editor.project
        dpi = self.devicePixelRatioF()
        for cid, ov in frame.country_overrides.items():
            if cid not in p.countries:
                continue
            base = p.countries[cid]
            parts = []
            if ov.name is not None:
                parts.append(f"国名→{ov.name}")
            if ov.color is not None:
                parts.append(f"颜色→{ov.color}")
            item = QListWidgetItem(
                symbol_icon(ov.color or base.color, base.emblem, dpi),
                f"{base.name}：{' · '.join(parts)}",
            )
            item.setData(ROLE, cid)
            self.ov_list.addItem(item)

    def _on_ov_selected(self, current, _previous):
        if current is None:
            return
        cid = current.data(ROLE)
        idx = self.ov_country_combo.findData(cid)
        if idx >= 0:
            self.ov_country_combo.setCurrentIndex(idx)

    def _load_country_override_inputs(self):
        frame = self._current_frame()
        cid = self.ov_country_combo.currentData()
        has_country = cid is not None and frame is not None
        self.apply_ov_btn.setEnabled(has_country)
        if not has_country:
            self.ov_name_edit.clear()
            self.ov_color_edit.clear()
            self.clear_ov_btn.setEnabled(False)
            return
        ov = frame.country_overrides.get(cid)
        self.ov_name_edit.setText(ov.name if ov and ov.name else "")
        self.ov_color_edit.setText(ov.color if ov and ov.color else "")
        self.clear_ov_btn.setEnabled(ov is not None)

    def _pick_color(self):
        cid = self.ov_country_combo.currentData()
        p = self.host.editor.project
        initial = self.ov_color_edit.text().strip() or (p.countries[cid].color if cid in p.countries else "#597b9b")
        chosen = QColorDialog.getColor(QColor(initial), self, "选择本年份覆写颜色")
        if chosen.isValid():
            self.ov_color_edit.setText(chosen.name().lower())

    def _apply_override(self):
        cid = self.ov_country_combo.currentData()
        if not cid:
            return
        try:
            self.host.map_view.finish_stroke()
            ev = self.host.editor.set_country_era_override(
                cid,
                name=self.ov_name_edit.text().strip() or None,
                color=self.ov_color_edit.text().strip() or None,
                frame_id=self.frame_id,
            )
        except ValueError as exc:
            QMessageBox.warning(self, "年代覆写设置失败", str(exc))
            return
        self.host._apply_edit(ev)
        self._refresh_overrides_list()
        self._load_country_override_inputs()

    def _clear_override(self):
        cid = self.ov_country_combo.currentData()
        if not cid:
            return
        self.host.map_view.finish_stroke()
        ev = self.host.editor.set_country_era_override(cid, name=None, color=None, frame_id=self.frame_id)
        self.host._apply_edit(ev)
        self._refresh_overrides_list()
        self._load_country_override_inputs()


class _SyncFutureDialog(QDialog):
    """将当前帧选中地块归属同步到后续时间节点。"""

    def __init__(self, selected_count: int, future_count: int, frame_date: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("同步选中地块到后续时间节点")
        self.setMinimumWidth(450)
        lay = QVBoxLayout(self)
        head = QLabel(f"当前已选中 {selected_count} 个地块，节点「{frame_date}」之后共有 {future_count} 个后续时间节点。")
        head.setWordWrap(True)
        lay.addWidget(head)

        self.smart_radio = QRadioButton("仅覆盖后续帧中仍与旧归属一致的未分化地块（推荐）")
        self.smart_radio.setChecked(True)
        smart_tip = QLabel("保留后续年份已另行改属他国的地块，避免误覆盖后期疆域演变。")
        smart_tip.setWordWrap(True)
        smart_tip.setStyleSheet("color:#9EB0C0;font-size:11px;margin-left:20px")

        self.force_radio = QRadioButton("强制覆盖全部后续帧对应地块")
        force_tip = QLabel("无论后续帧原归属为何，统一同步为当前帧归属，并自动解绑受影响的首都（整项可撤销）。")
        force_tip.setWordWrap(True)
        force_tip.setStyleSheet("color:#9EB0C0;font-size:11px;margin-left:20px")

        group = QButtonGroup(self)
        group.addButton(self.smart_radio)
        group.addButton(self.force_radio)

        lay.addWidget(self.smart_radio)
        lay.addWidget(smart_tip)
        lay.addSpacing(4)
        lay.addWidget(self.force_radio)
        lay.addWidget(force_tip)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("执行同步")
        btns.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    @property
    def overwrite_all(self) -> bool:
        return self.force_radio.isChecked()


class _EventMarkersStrip(QWidget):
    """紧贴时间轴下缘的历史年表事件标点带，随当前时间节点亮金高亮，悬浮显标题、点击切最近帧并可跳年表/定位地图。"""

    event_clicked = Signal(str, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(20)
        self.setMouseTracking(True)
        self._frames = []
        self._events = []
        self._active_frame_id: str | None = None
        self._active_x: int | None = None
        self._points: list[tuple[int, object, str]] = []
        self._hovered_id: str | None = None

    def set_data(self, frames, events, active_frame_id: str | None = None):
        self._frames = list(frames)
        self._events = [ev for ev in events if ev.sort_key is not None]
        self._active_frame_id = active_frame_id
        self._recompute_points()
        self.setVisible(bool(self._frames and self._events))
        self.update()

    def _recompute_points(self):
        self._points.clear()
        self._active_x = None
        if not self._frames or not self._events:
            return
        w = max(120, self.width())
        pad = 16
        usable = max(20, w - 2 * pad)
        use_ym = any(is_year_month_key(f.sort_key) for f in self._frames) or any(
            is_year_month_key(e.sort_key) for e in self._events if e.sort_key is not None
        )
        all_vals = [time_key_axis_value(f.sort_key, use_year_month=use_ym) for f in self._frames]
        all_vals.extend(time_key_axis_value(e.sort_key, use_year_month=use_ym) for e in self._events if e.sort_key is not None)
        lo, hi = min(all_vals), max(all_vals)
        span = hi - lo

        active_idx = next((i for i, f in enumerate(self._frames) if f.frame_id == self._active_frame_id), 0)
        active_frame = self._frames[active_idx]
        prev_frame = self._frames[active_idx - 1] if active_idx > 0 else None
        active_val = time_key_axis_value(active_frame.sort_key, use_year_month=use_ym)
        active_ratio = ((active_val - lo) / span) if span > 1e-9 else 0.5
        self._active_x = round(pad + active_ratio * usable)

        for idx, ev in enumerate(self._events):
            val = time_key_axis_value(ev.sort_key, use_year_month=use_ym)
            ratio = ((val - lo) / span) if span > 1e-9 else ((idx + 0.5) / max(1, len(self._events)))
            x = round(pad + ratio * usable)
            if not time_key_le(ev.sort_key, active_frame.sort_key):
                state = "future"
            elif prev_frame is None:
                state = "current" if time_key_le(active_frame.sort_key, ev.sort_key) else "past"
            else:
                state = "past" if time_key_le(ev.sort_key, prev_frame.sort_key) else "current"
            self._points.append((x, ev, state))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._recompute_points()

    def _hit(self, pos: QPoint):
        best = None
        best_dist = 10
        for x, ev, _state in self._points:
            d = abs(pos.x() - x)
            if d < best_dist:
                best = ev
                best_dist = d
        return best

    def mouseMoveEvent(self, event):
        hit = self._hit(event.position().toPoint())
        new_id = hit.event_id if hit is not None else None
        if new_id != self._hovered_id:
            self._hovered_id = new_id
            if hit is not None:
                cat = f"（{hit.category}）" if hit.category else ""
                date_prefix = f"[{hit.date_text}] " if hit.date_text else ""
                self.setToolTip(f"{date_prefix}{hit.title}{cat}\n点击切换至对应时间节点，并可跳转年表或定位地图")
                self.setCursor(Qt.CursorShape.PointingHandCursor)
            else:
                self.setToolTip("")
                self.setCursor(Qt.CursorShape.ArrowCursor)
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        if self._hovered_id is not None:
            self._hovered_id = None
            self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            hit = self._hit(event.position().toPoint())
            if hit is not None:
                self.event_clicked.emit(hit.event_id, event.globalPosition().toPoint())
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        if not self._points:
            return
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            mid_y = self.height() // 2
            left_x = 12
            right_x = max(12, self.width() - 12)
            if self._active_x is not None:
                cur_x = max(left_x, min(right_x, self._active_x))
                p.setPen(QPen(QColor("#8E7442"), 2.0))
                p.drawLine(left_x, mid_y, cur_x, mid_y)
                p.setPen(QPen(QColor("#3E4F61"), 1.5))
                p.drawLine(cur_x, mid_y, right_x, mid_y)
                p.setPen(QPen(QColor("#E6BC68"), 1.8))
                p.drawLine(cur_x, mid_y - 6, cur_x, mid_y + 6)
            else:
                p.setPen(QPen(QColor("#3E4F61"), 1.5))
                p.drawLine(left_x, mid_y, right_x, mid_y)

            # 先画未来与已发生事件，再叠画当期高亮与悬停事件，避免高亮菱形被压住
            order_weight = {"future": 0, "past": 1, "current": 2}
            ordered = sorted(
                self._points,
                key=lambda item: (item[1].event_id == self._hovered_id, order_weight.get(item[2], 0)),
            )
            for x, ev, state in ordered:
                hovered = ev.event_id == self._hovered_id
                if hovered:
                    r, color = 6, QColor("#FFE294")
                elif state == "current":
                    r, color = 5, QColor("#F3CE7B")
                elif state == "past":
                    r, color = 4, QColor("#B68E44")
                else:
                    r, color = 3, QColor("#5C6E80")
                diamond = QPolygon([
                    QPoint(x, mid_y - r),
                    QPoint(x + r, mid_y),
                    QPoint(x, mid_y + r),
                    QPoint(x - r, mid_y),
                ])
                p.setPen(QPen(QColor("#1B232C"), 1.0))
                p.setBrush(color)
                p.drawPolygon(diamond)


class _TrackScrollArea(QScrollArea):
    """支持鼠标滚轮横向滚动关键帧卡片轨道。"""

    def wheelEvent(self, event):
        delta = event.angleDelta().y() or event.angleDelta().x()
        if delta:
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() - delta)
            event.accept()
            return
        super().wheelEvent(event)


class TimelineDock(QDockWidget):
    """底部可折叠时间轴工作条：关键帧轨道、播放预览、帧管理与年表联动。"""

    def __init__(self, host):
        super().__init__("时间轴", host)
        self.host = host
        self.setObjectName("timeline-dock")
        self.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.setAllowedAreas(Qt.DockWidgetArea.BottomDockWidgetArea)
        self.setTitleBarWidget(QWidget())  # 紧凑底部条，无需占高标题栏，由顶栏「时间轴」开关显隐
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setStyleSheet(TIMELINE_STYLESHEET)

        self._playing = False
        self._play_timer = QTimer(self)
        self._play_timer.setSingleShot(True)
        self._play_timer.timeout.connect(self._advance_playback)
        self._frame_buttons: dict[str, QPushButton] = {}
        self._active_card_id: str | None = None
        self._track_signature = None

        body = QWidget()
        body.setObjectName("timeline-body")
        self.setWidget(body)
        outer = QVBoxLayout(body)
        outer.setContentsMargins(10, 6, 10, 5)
        outer.setSpacing(4)

        self.stack = QStackedWidget()
        outer.addWidget(self.stack)

        # ---- 页面 0：单帧引导条 ----
        empty_page = QWidget()
        elay = QHBoxLayout(empty_page)
        elay.setContentsMargins(6, 10, 6, 10)
        elay.setSpacing(12)
        guide_lbl = QLabel("当前为单帧地图  ·  启用时间轴可记录不同年代的疆域、阵营、首都与国号演变，并自动联动世界观任期与年表")
        guide_lbl.setObjectName("tl-muted")
        self.enable_btn = QPushButton("启用时间轴（以当前地图为起始帧）")
        self.enable_btn.setObjectName("tl-primary")
        self.enable_btn.clicked.connect(self._enable_timeline_dialog)
        close_guide_btn = QPushButton("收起")
        close_guide_btn.setObjectName("tl-btn")
        close_guide_btn.clicked.connect(self.hide)
        elay.addWidget(guide_lbl, 1)
        elay.addWidget(self.enable_btn)
        elay.addWidget(close_guide_btn)
        self.stack.addWidget(empty_page)

        # ---- 页面 1：时间轴主工作条 ----
        active_page = QWidget()
        alay = QVBoxLayout(active_page)
        alay.setContentsMargins(0, 0, 0, 0)
        alay.setSpacing(4)

        # 顶行控制栏
        ctrl = QHBoxLayout()
        ctrl.setContentsMargins(0, 0, 0, 0)
        ctrl.setSpacing(4)

        self.play_btn = QPushButton("▶ 播放")
        self.play_btn.setObjectName("tl-primary")
        self.play_btn.setToolTip("预览疆域演变（焦点位于时间轴时可按 Space 播放/暂停）")
        self.play_btn.clicked.connect(self.toggle_playback)

        self.speed_combo = QComboBox()
        self.speed_combo.setObjectName("tl-speed")
        for label, ms in SPEED_ITEMS:
            self.speed_combo.addItem(label, ms)
        self.speed_combo.setCurrentIndex(1)
        self.speed_combo.currentIndexChanged.connect(self._on_speed_changed)

        self.loop_btn = QPushButton("循环")
        self.loop_btn.setObjectName("tl-btn")
        self.loop_btn.setCheckable(True)
        self.loop_btn.setChecked(False)
        self.loop_btn.setToolTip("默认播到最后一帧自动停止；勾选后循环播放")

        self.prev_btn = QPushButton("◀")
        self.prev_btn.setObjectName("tl-btn")
        self.prev_btn.setFixedWidth(24)
        self.prev_btn.setToolTip("上一时间节点（Alt+Left）")
        self.prev_btn.clicked.connect(lambda: self.step_frame(-1))

        self.next_btn = QPushButton("▶")
        self.next_btn.setObjectName("tl-btn")
        self.next_btn.setFixedWidth(24)
        self.next_btn.setToolTip("下一时间节点（Alt+Right）")
        self.next_btn.clicked.connect(lambda: self.step_frame(1))

        self.current_badge = QLabel()
        self.current_badge.setObjectName("tl-badge")
        self.current_title_lbl = QLabel()
        self.current_title_lbl.setObjectName("tl-muted")
        self.current_title_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        self.clone_btn = QPushButton("+ 新帧")
        self.clone_btn.setObjectName("tl-btn")
        self.clone_btn.setToolTip("复制当前帧状态为新的历史时间节点（也可右键时间轴卡片）")
        self.clone_btn.clicked.connect(self._clone_frame_dialog)

        self.edit_btn = QPushButton("编辑")
        self.edit_btn.setObjectName("tl-btn")
        self.edit_btn.setToolTip("编辑当前节点日期/标题/备注，或设置本年份国家国名与颜色覆写")
        self.edit_btn.clicked.connect(self._edit_frame_dialog)

        self.sync_btn = QPushButton("同步后续")
        self.sync_btn.setObjectName("tl-btn")
        self.sync_btn.setToolTip("将主地图当前选中地块在本帧的归属同步至后续时间节点")
        self.sync_btn.clicked.connect(self._sync_future_dialog)

        self.delete_btn = QPushButton("删除")
        self.delete_btn.setObjectName("tl-danger")
        self.delete_btn.setToolTip("删除当前时间节点（至少保留 1 帧，可撤销）")
        self.delete_btn.clicked.connect(self._delete_current_frame)

        self.export_anim_btn = QPushButton("导出动画…")
        self.export_anim_btn.setObjectName("tl-btn")
        self.export_anim_btn.setToolTip("导出疆域演变 MP4 视频或无损 PNG 序列帧")
        self.export_anim_btn.clicked.connect(lambda: self._export_animation())

        hide_btn = QPushButton("×")
        hide_btn.setObjectName("tl-btn")
        hide_btn.setFixedWidth(24)
        hide_btn.setToolTip("收起时间轴栏（Ctrl+T 重新打开）")
        hide_btn.clicked.connect(self.hide)

        ctrl.addWidget(self.play_btn)
        ctrl.addWidget(self.speed_combo)
        ctrl.addWidget(self.loop_btn)
        ctrl.addWidget(self.prev_btn)
        ctrl.addWidget(self.next_btn)
        ctrl.addWidget(self.current_badge)
        ctrl.addWidget(self.current_title_lbl, 1)
        ctrl.addWidget(self.clone_btn)
        ctrl.addWidget(self.edit_btn)
        ctrl.addWidget(self.sync_btn)
        ctrl.addWidget(self.delete_btn)
        ctrl.addWidget(self.export_anim_btn)
        ctrl.addWidget(hide_btn)
        alay.addLayout(ctrl)

        # 横向可滚动的关键帧卡片轨道
        self.track_scroll = _TrackScrollArea()
        self.track_scroll.setObjectName("tl-track-scroll")
        self.track_scroll.setWidgetResizable(True)
        self.track_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.track_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.track_scroll.setFixedHeight(44)
        self.track_inner = QWidget()
        self.track_lay = QHBoxLayout(self.track_inner)
        self.track_lay.setContentsMargins(0, 2, 0, 2)
        self.track_lay.setSpacing(6)
        self.track_lay.addStretch()
        self.track_scroll.setWidget(self.track_inner)
        alay.addWidget(self.track_scroll)

        # 底部年表事件标点带
        self.events_strip = _EventMarkersStrip()
        self.events_strip.event_clicked.connect(self._on_event_marker_clicked)
        alay.addWidget(self.events_strip)

        self.stack.addWidget(active_page)
        self.setMinimumHeight(72)
        self.setMaximumHeight(124)
        self.visibilityChanged.connect(self._on_visibility_changed)

    @property
    def is_playing(self) -> bool:
        return self._playing

    def _on_visibility_changed(self, visible: bool):
        if not visible and self._playing:
            self.stop_playback()
        if visible:
            self.refresh()

    def _on_speed_changed(self):
        if self._playing and self._play_timer.isActive():
            self._play_timer.start(int(self.speed_combo.currentData() or 1500))

    def keyPressEvent(self, event):
        # 仅当焦点位于时间轴 Dock 内部时，Space 才触发播放/暂停，绝不冲突主地图空格平移
        if event.key() == Qt.Key.Key_Space and self.host.editor.timeline_enabled:
            self.toggle_playback()
            event.accept()
            return
        super().keyPressEvent(event)

    def toggle_playback(self):
        if self._playing:
            self.stop_playback()
        else:
            self.start_playback()

    def start_playback(self):
        ed = self.host.editor
        if self._playing or not self.host._is_editor_ready() or not ed.timeline_enabled:
            return
        frames = ed.project.timeline.sorted_frames()
        if len(frames) < 2:
            self.host.statusBar().showMessage("至少需要 2 个时间节点才能播放演变预览", 3000)
            return
        if not self.host._prepare_before_frame_switch():
            return
        if hasattr(self.host, "_close_freehand"):
            self.host._close_freehand()
        self._playing = True
        self.host.map_view._timeline_playing = True
        if hasattr(self.host.map_view, "tile_engine"):
            self.host.map_view.tile_engine.shade.cancel()
        self.play_btn.setText("⏸ 暂停")
        self._sync_playback_lock(True)
        # 若当前已停在最后一帧，点击播放自动先回到起始帧再顺序播放
        idx = next((i for i, f in enumerate(frames) if f.frame_id == ed.active_frame_id), 0)
        if idx >= len(frames) - 1:
            self.host.switch_to_timeline_frame(frames[0].frame_id, from_playback=True)
        if self._playing:
            self._play_timer.start(int(self.speed_combo.currentData() or 1500))
            self.host.statusBar().showMessage("时间轴预览播放中（播完自动停止；再次点击暂停）", 3500)

    def stop_playback(self):
        if not self._playing:
            return
        self._playing = False
        self._play_timer.stop()
        self.host.map_view._timeline_playing = False
        self.play_btn.setText("▶ 播放")
        self._sync_playback_lock(False)
        if hasattr(self.host.map_view, "tile_engine") and self.host.map_view.tile_engine.active():
            self.host.map_view.viewport().update()
        self.refresh()

    def _sync_playback_lock(self, locked: bool):
        # 播放预览期间禁用画笔/橡皮擦/切割/城市编辑工具与帧增删改，防止误编辑
        for key in ("brush", "erase", "cut", "city"):
            act = getattr(self.host, "tool_actions", {}).get(key)
            if act is not None:
                act.setEnabled(not locked and self.host._is_editor_ready())
        if locked and self.host.country_panel.mode.currentData() in ("brush", "erase", "city"):
            idx = self.host.country_panel.mode.findData("browse")
            if idx >= 0:
                self.host.country_panel.mode.setCurrentIndex(idx)
        for btn in (self.clone_btn, self.edit_btn, self.sync_btn, self.delete_btn, self.export_anim_btn):
            btn.setEnabled(not locked)

    def _advance_playback(self):
        ed = self.host.editor
        if not self._playing or not ed.timeline_enabled:
            self.stop_playback()
            return
        frames = ed.project.timeline.sorted_frames()
        if len(frames) < 2:
            self.stop_playback()
            return
        idx = next((i for i, f in enumerate(frames) if f.frame_id == ed.active_frame_id), 0)
        if idx >= len(frames) - 1:
            if not self.loop_btn.isChecked():
                self.stop_playback()
                self.host.statusBar().showMessage("已播放至最后一个时间节点", 3000)
                return
            next_idx = 0
        else:
            next_idx = idx + 1
        self.host.switch_to_timeline_frame(frames[next_idx].frame_id, from_playback=True)
        if not self._playing:
            return
        if next_idx >= len(frames) - 1 and not self.loop_btn.isChecked():
            self.stop_playback()
            self.host.statusBar().showMessage(f"已播放至最后一个时间节点 · {frames[next_idx].date_text}", 3500)
            return
        self._play_timer.start(int(self.speed_combo.currentData() or 1500))

    def step_frame(self, delta: int):
        ed = self.host.editor
        if not self.host._is_editor_ready() or not ed.timeline_enabled:
            return
        if self._playing:
            self.stop_playback()
        frames = ed.project.timeline.sorted_frames()
        if len(frames) < 2:
            return
        idx = next((i for i, f in enumerate(frames) if f.frame_id == ed.active_frame_id), 0)
        target = max(0, min(len(frames) - 1, idx + delta))
        if target != idx:
            self.host.switch_to_timeline_frame(frames[target].frame_id)

    def refresh(self):
        ed = self.host.editor
        p = ed.project
        ready = self.host._is_editor_ready() and not ed.stroke_active
        tl = p.timeline
        if tl.is_empty():
            if self._playing:
                self.stop_playback()
            self.stack.setCurrentIndex(0)
            self.enable_btn.setEnabled(ready)
            self.setFixedHeight(64)
            return

        self.stack.setCurrentIndex(1)
        frames = tl.sorted_frames()
        active = tl.active_frame
        dated_events = [ev for ev in p.lore.sorted_events() if ev.sort_key is not None]
        self.setFixedHeight(114 if dated_events else 94)

        idx = next((i for i, f in enumerate(frames) if f.frame_id == tl.active_frame_id), 0)
        self.current_badge.setText(f"{active.date_text} · {idx + 1}/{len(frames)}" if active else "")
        title_text = active.title if active and active.title else (f"排序键 {active.sort_key}" if active else "")
        self.current_title_lbl.setText(title_text)
        self.current_title_lbl.setToolTip(title_text)

        self.play_btn.setEnabled(ready and len(frames) >= 2)
        self.speed_combo.setEnabled(ready)
        self.loop_btn.setEnabled(ready and len(frames) >= 2)
        self.prev_btn.setEnabled(ready and idx > 0)
        self.next_btn.setEnabled(ready and idx < len(frames) - 1)
        self.clone_btn.setEnabled(ready and not self._playing)
        self.edit_btn.setEnabled(ready and not self._playing and active is not None)
        has_future = idx < len(frames) - 1
        selected_cnt = len(self.host.map_view.selected_ids)
        self.sync_btn.setEnabled(ready and not self._playing and has_future and selected_cnt > 0)
        self.sync_btn.setText(f"同步后续({selected_cnt})" if selected_cnt else "同步后续")
        self.delete_btn.setEnabled(ready and not self._playing and len(frames) > 1)
        self.export_anim_btn.setEnabled(ready and not self._playing and len(frames) >= 2)

        sig = (
            id(ed),
            tuple((f.frame_id, f.date_text, f.title, f.sort_key, len(f.ownership), len(f.country_overrides)) for f in frames),
        )
        if sig != self._track_signature:
            self._track_signature = sig
            self._rebuild_track(frames, tl.active_frame_id)
        elif self._active_card_id != tl.active_frame_id:
            self._update_active_card(tl.active_frame_id)

        self.events_strip.set_data(frames, dated_events, active_frame_id=tl.active_frame_id)

    def _update_active_card(self, active_id: str | None):
        old_btn = self._frame_buttons.get(self._active_card_id) if self._active_card_id else None
        if old_btn is not None:
            old_btn.setProperty("active", False)
            old_btn.style().unpolish(old_btn)
            old_btn.style().polish(old_btn)
        new_btn = self._frame_buttons.get(active_id) if active_id else None
        if new_btn is not None:
            new_btn.setProperty("active", True)
            new_btn.style().unpolish(new_btn)
            new_btn.style().polish(new_btn)
            QTimer.singleShot(0, lambda b=new_btn: self._ensure_visible_safe(b))
        self._active_card_id = active_id

    def _rebuild_track(self, frames, active_id: str | None):
        self._frame_buttons.clear()
        self._active_card_id = active_id
        while self.track_lay.count():
            item = self.track_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        active_btn = None
        for idx, frame in enumerate(frames, 1):
            label = f"{frame.date_text}"
            if frame.title:
                short_title = frame.title if len(frame.title) <= 10 else frame.title[:9] + "…"
                label += f" · {short_title}"
            btn = QPushButton(label)
            btn.setObjectName("tl-frame-card")
            btn.setProperty("active", frame.frame_id == active_id)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            ov_tip = f" · 年代覆写 {len(frame.country_overrides)} 国" if frame.country_overrides else ""
            tip = f"#{idx} {frame.date_text}（排序键 {frame.sort_key}）\n{frame.title or '无标题'}\n领土 {len(frame.ownership)} 块{ov_tip}\n右键卡片可快捷克隆、编辑覆写、删除或从此帧导出动画"
            if frame.notes:
                tip += f"\n{frame.notes[:120]}"
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _=False, fid=frame.frame_id: self._on_card_clicked(fid))
            btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            btn.customContextMenuRequested.connect(
                lambda pos, fid=frame.frame_id, b=btn: self._on_card_context_menu(fid, b.mapToGlobal(pos))
            )
            btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            self.track_lay.addWidget(btn)
            self._frame_buttons[frame.frame_id] = btn
            if frame.frame_id == active_id:
                active_btn = btn
        self.track_lay.addStretch()
        if active_btn is not None:
            QTimer.singleShot(0, lambda b=active_btn: self._ensure_visible_safe(b))

    def _ensure_visible_safe(self, btn):
        try:
            if btn and btn.parent() is self.track_inner:
                self.track_scroll.ensureWidgetVisible(btn, 28, 0)
        except RuntimeError:
            pass

    def _on_card_clicked(self, frame_id: str):
        if self._playing:
            self.stop_playback()
        self.host.switch_to_timeline_frame(frame_id)

    def _on_card_context_menu(self, frame_id: str, global_pos: QPoint):
        ed = self.host.editor
        if not self.host._is_editor_ready() or not ed.timeline_enabled:
            return
        if self._playing:
            self.stop_playback()
        frame = ed.project.timeline.frames.get(frame_id)
        if frame is None:
            return
        frames = ed.project.timeline.sorted_frames()
        idx = next((i for i, f in enumerate(frames) if f.frame_id == frame_id), -1)

        def _ensure_frame():
            return True if ed.active_frame_id == frame_id else self.host.switch_to_timeline_frame(frame_id)

        menu = QMenu(self)
        if frame_id != ed.active_frame_id:
            act_switch = menu.addAction(f"切换到「{frame.date_text}」")
            act_switch.triggered.connect(lambda: self.host.switch_to_timeline_frame(frame_id))
            menu.addSeparator()
        act_clone = menu.addAction("基于此节点克隆新帧…")
        act_clone.triggered.connect(lambda: _ensure_frame() and self._clone_frame_dialog())
        act_edit = menu.addAction("编辑节点元信息…")
        act_edit.triggered.connect(lambda: _ensure_frame() and self.open_edit_frame_dialog(initial_tab=0))
        act_ov = menu.addAction("本年份国名 / 颜色覆写…")
        act_ov.triggered.connect(lambda: _ensure_frame() and self.open_edit_frame_dialog(initial_tab=1))
        if len(frames) >= 2 and 0 <= idx < len(frames) - 1:
            act_exp = menu.addAction("从此节点导出演变动画…")
            act_exp.triggered.connect(lambda: self._export_animation(initial_start_frame_id=frame_id))
        menu.addSeparator()
        act_del = menu.addAction("删除此时间节点")
        act_del.setEnabled(len(frames) > 1)
        act_del.triggered.connect(lambda: self._delete_frame_by_id(frame_id))
        menu.exec(global_pos)

    def _on_event_marker_clicked(self, event_id: str, global_pos: QPoint):
        if self._playing:
            self.stop_playback()
        ed = self.host.editor
        ev = ed.project.lore.events.get(event_id)
        if ev is None or ev.sort_key is None or not ed.timeline_enabled:
            return
        frames = ed.project.timeline.sorted_frames()
        target = find_nearest_frame_for_key(frames, ev.sort_key)
        if target is not None and target.frame_id != ed.active_frame_id:
            self.host.switch_to_timeline_frame(target.frame_id)
        date_prefix = f"[{ev.date_text}] " if ev.date_text else ""
        self.host.statusBar().showMessage(f"年表事件：{date_prefix}{ev.title}（已切换至 {target.date_text if target else ''}）", 5000)

        menu = QMenu(self)
        act_open = menu.addAction(f"打开年表详情：{ev.title[:22]}")
        act_open.triggered.connect(lambda: self.host.open_lore_window("event", event_id))
        if ev.city_ids:
            first_city = next((cid for cid in ev.city_ids if cid in ed.project.cities), None)
            if first_city:
                cname = ed.project.cities[first_city].name
                act_city = menu.addAction(f"地图定位关联城市：{cname}")
                act_city.triggered.connect(lambda _=False, cid=first_city: self.host.focus_city_on_map(cid))
        if ev.country_ids:
            first_c = next((cid for cid in ev.country_ids if cid in ed.project.countries), None)
            if first_c:
                cname = ed.project.display_country(first_c).name
                act_country = menu.addAction(f"地图定位关联国家：{cname}")
                act_country.triggered.connect(lambda _=False, cid=first_c: self.host.focus_country_on_map(cid))
        menu.exec(global_pos)

    def _enable_timeline_dialog(self):
        if not self.host._is_editor_ready():
            return
        dlg = _EnableTimelineDialog(self.host, self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.result_data:
            date_text, sort_key, title, notes, scale = dlg.result_data
            self.host.map_view.finish_stroke()
            try:
                _fid, ev = self.host.editor.enable_timeline(
                    date_text, sort_key, title=title, notes=notes, scale=scale
                )
            except ValueError as exc:
                QMessageBox.warning(self, "启用时间轴失败", str(exc))
            else:
                self.host._apply_edit(ev)
                self.host.statusBar().showMessage(f"已启用时间轴（起始节点：{date_text}）", 4000)
        dlg.deleteLater()

    def _clone_frame_dialog(self):
        ed = self.host.editor
        if not self.host._is_editor_ready() or not ed.timeline_enabled:
            return
        if not self.host._prepare_before_frame_switch():
            return
        dlg = _CloneFrameDialog(self.host, ed.active_frame, self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.result_data:
            date_text, sort_key, title, notes = dlg.result_data
            self.host.map_view.finish_stroke()
            try:
                _new_id, ev = ed.clone_timeline_frame(date_text, sort_key, title=title, notes=notes)
            except ValueError as exc:
                QMessageBox.warning(self, "克隆新时间节点失败", str(exc))
            else:
                self.host._apply_edit(ev)
                self.host.statusBar().showMessage(f"已克隆并切换至新时间节点：{date_text}", 4000)
        dlg.deleteLater()

    def open_edit_frame_dialog(self, *, initial_tab=0, initial_country_id=None):
        ed = self.host.editor
        if not self.host._is_editor_ready() or not ed.timeline_enabled or ed.active_frame is None:
            return
        if self._playing:
            self.stop_playback()
        dlg = _EditFrameDialog(self.host, ed.active_frame, self, initial_tab=initial_tab, initial_country_id=initial_country_id)
        dlg.exec()
        dlg.deleteLater()

    def _edit_frame_dialog(self):
        self.open_edit_frame_dialog(initial_tab=0)

    def _sync_future_dialog(self):
        ed = self.host.editor
        selected = set(self.host.map_view.selected_ids)
        if not self.host._is_editor_ready() or not ed.timeline_enabled or not selected:
            return
        frames = ed.project.timeline.sorted_frames()
        idx = next((i for i, f in enumerate(frames) if f.frame_id == ed.active_frame_id), -1)
        future_count = len(frames) - idx - 1 if idx >= 0 else 0
        if future_count <= 0:
            QMessageBox.information(self, "同步到后续帧", "当前已是最后一个时间节点，没有后续帧需要同步。")
            return
        dlg = _SyncFutureDialog(len(selected), future_count, ed.active_frame.date_text, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            overwrite_all = dlg.overwrite_all
            self.host.map_view.finish_stroke()
            try:
                ev, touched_frames, touched_ops = ed.sync_selection_to_future_frames(
                    selected, overwrite_all=overwrite_all
                )
            except ValueError as exc:
                QMessageBox.warning(self, "同步失败", str(exc))
            else:
                if touched_ops == 0:
                    self.host.statusBar().showMessage("后续时间节点无需变更（归属已一致或均已分化）", 4000)
                else:
                    self.host._apply_edit(ev)
                    self.host.statusBar().showMessage(
                        f"已同步至 {touched_frames} 个后续时间节点（共更新 {touched_ops} 处归属，可 Ctrl+Z 整项撤销）",
                        5000,
                    )
        dlg.deleteLater()

    def _export_animation(self, *, initial_start_frame_id: str | None = None):
        if self._playing:
            self.stop_playback()
        from .timeline_export import export_timeline_animation
        export_timeline_animation(self.host, self, initial_start_frame_id=initial_start_frame_id)

    def _delete_current_frame(self):
        ed = self.host.editor
        if ed.active_frame_id:
            self._delete_frame_by_id(ed.active_frame_id)

    def _delete_frame_by_id(self, frame_id: str):
        ed = self.host.editor
        if not self.host._is_editor_ready() or not ed.timeline_enabled:
            return
        if len(ed.project.timeline.frames) <= 1:
            QMessageBox.information(self, "删除时间节点", "时间轴至少需要保留 1 个时间节点。")
            return
        frame = ed.project.timeline.frames.get(frame_id)
        if frame is None:
            return
        if QMessageBox.question(
            self,
            "删除时间节点",
            f"删除时间节点「{frame.date_text}」"
            + (f"（{frame.title}）" if frame.title else "")
            + "？\n该节点的领土/阵营/首都/年代覆写快照将被移除，可执行一次撤销完整恢复。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        self.host.map_view.finish_stroke()
        try:
            ev = ed.delete_timeline_frame(frame.frame_id)
        except ValueError as exc:
            QMessageBox.warning(self, "删除时间节点失败", str(exc))
            return
        self.host._apply_edit(ev)
        self.host.statusBar().showMessage(f"已删除时间节点「{frame.date_text}」（可撤销）", 4000)
