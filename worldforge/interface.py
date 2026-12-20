"""Compact shell. Actions always dispatch to the current editor."""
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QDockWidget, QLabel, QToolBar, QToolButton, QMenu
from . import __version__

PALETTE = ('#597B9B','#A86359','#788651','#B39755','#806A93','#568681')


def suggested_color(window):
    v = window.map_view
    p = window.editor.project
    used = [c.color.upper() for c in p.countries.values()]
    nearby = set()
    layer = v.layers.get('ADM1')
    if layer and v.selected_ids:
        from shapely.geometry import box
        v.ensure_hit_index(layer)
        for fid in v.selected_ids:
            for item in layer.items.get(fid,()):
                r = item.path().boundingRect().adjusted(-.01,-.01,.01,.01)
                for hit in v.query_items(layer,box(r.left(),r.top(),r.right(),r.bottom())):
                    owner = p.ownership.get(hit.data(0))
                    if owner:
                        nearby.add(p.countries[owner].color)
    def score(code):
        rgb = QColor(code).getRgb()[:3]
        distance = min((sum((a-b)**2 for a,b in zip(rgb,QColor(c).getRgb()))
                        for c in nearby or used),default=0)
        return distance,-used.count(code)
    return max(PALETTE,key=score)


def icon(path):
    result = QIcon()
    for mode,color in ((QIcon.State.Off,'#E4E9EF'),(QIcon.State.On,'#202831')):
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{path}" stroke="{color}" fill="none" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.7"/></svg>'
        pm = QPixmap(48,48)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        QSvgRenderer(svg.encode()).render(painter)
        painter.end()
        result.addPixmap(pm,QIcon.Mode.Normal,mode)
    return result


def ocean(view,dark):
    view.pan_cache.end()
    view.pan_cache.end_zoom(update=False)
    view.pan_cache.end_overlay(update=False)
    view.setBackgroundBrush(QColor('#33485D' if dark else view.theme.sea))
    view.tile_engine.clear()
    view.viewport().update()


def arrange(w,advanced):
    from .faction_ui import FactionDock
    from .city_ui import CityDock
    panel = w.country_panel
    w.faction_dock = FactionDock(w)
    w.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea,w.faction_dock)
    w.city_dock = CityDock(w)
    w.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea,w.city_dock)
    panel.setWindowTitle('国家')
    panel.setMaximumWidth(278)
    panel.countries.setUniformItemSizes(True)
    panel.countries.setTextElideMode(Qt.TextElideMode.ElideRight)
    panel.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
    for dock in (w.region_dock,w.geography_dock,w.reference_dock):
        dock.hide()
    for dock in (panel,w.region_dock):
        w.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea,dock)
    w.region_dock.setWindowTitle('地区')
    w.tabifyDockWidget(panel,w.region_dock)
    w.region_dock.hide()
    w.tabifyDockWidget(panel,w.faction_dock)
    w.faction_dock.hide()
    w.tabifyDockWidget(panel,w.city_dock)
    w.city_dock.hide()
    panel.show()
    advanced.addAction(w.reference_dock.toggleViewAction())
    layers = QMenu('图层',w)
    themes = layers.addMenu('地图主题')
    for bar in w.findChildren(QToolBar):
        bar.hide()
        if bar.windowTitle()=='Map':
            for a in bar.actions():
                layers.addAction(a)
                w.addAction(a)
        if bar.windowTitle() in ('地图显示','边界细节','编辑单位'):
            layers.addAction(bar.toggleViewAction())
    w.map_view.hydro.add_actions(layers)
    w.map_view.terrain.add_actions(layers)
    w.map_view.ocean.add_actions(layers)
    w.map_view.tile_engine.shade.add_actions(layers)
    layers.addSeparator()
    w.map_view.city_actions = {}
    for title,flag in [('城市标记','markers'),('城市名称','names')]:
        action = layers.addAction(title)
        action.setCheckable(True)
        action.setChecked(True)
        def toggle(on,field=flag):
            overlay = w.map_view.city_overlay
            setattr(overlay,field,on)
            overlay.invalidate()
        action.toggled.connect(toggle)
        w.map_view.city_actions[flag] = action
    layers.addSeparator()
    night = layers.addAction('深色海面')
    night.setCheckable(True)
    from .themes import install
    install(w.map_view,themes,night)
    night.toggled.connect(lambda on:ocean(w.map_view,on))
    label_menu = layers.addMenu('国名显示')
    label_group = QActionGroup(label_menu)
    label_actions = {}
    for idx in range(w.label_selector.count()):
        mode_key = w.label_selector.itemData(idx)
        act = QAction(w.label_selector.itemText(idx), label_menu)
        act.setCheckable(True)
        label_group.addAction(act)
        label_menu.addAction(act)
        label_actions[mode_key] = act
        act.triggered.connect(lambda checked=False, k=mode_key: w.label_selector.setCurrentIndex(w.label_selector.findData(k)))
    w.label_mode_actions = label_actions
    def sync_label_menu():
        act = label_actions.get(w.label_selector.currentData())
        if act is not None and not act.isChecked():
            act.setChecked(True)
    w.label_selector.currentIndexChanged.connect(sync_label_menu)
    from .work_settings import install as install_display
    install_display(w)
    sync_label_menu()
    top = w.addToolBar('项目操作')
    top.setMovable(False)
    top.addWidget(QLabel(f'<span style="font: bold 20px Georgia;color:#ECE6DA"> WorldForge </span>  v{__version__}   '))
    for action,path in [
        (w.project_actions['save'],'M4 3H17L21 7V21H3V3Z M7 3V9H16V3 M7 21V14H17V21'),
        (w.undo_action,'M9 4L3 10L9 16 M3 10H15Q22 10 19 19'),
        (w.redo_action,'M15 4L21 10L15 16 M21 10H9Q2 10 5 19'),
        (w.export_action,'M12 3V16 M6 10L12 16L18 10 M3 16V21H21V16')]:
        action.setIcon(icon(path))
        top.addAction(action)
    top.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    top.addSeparator()
    top.addWidget(w.display_selector)
    top.addAction(w.works_action)
    top.addSeparator()
    for dock in (panel,w.faction_dock,w.region_dock,w.city_dock):
        action = dock.toggleViewAction()
        action.triggered.connect(lambda visible,d=dock: d.raise_() if visible else None)
        top.addAction(action)
    button = QToolButton()
    button.setText('图层')
    button.setMenu(layers)
    button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    top.addWidget(button)
    tools = QToolBar('地图工具',w)
    tools.setMovable(False)
    tools.setIconSize(QSize(24,24))
    w.addToolBar(Qt.ToolBarArea.LeftToolBarArea,tools)
    group = QActionGroup(tools)
    actions = {}
    def choose(key):
        w._close_freehand()
        panel.mode.setCurrentIndex(panel.mode.findData(key))
    for key,title,path in [
        ('select','选择地块','M4 3L20 13L13 14L10 21Z M13 14L19 21'),
        ('browse','平移地图','M8 12V5Q10 2 11 5V11V3Q13 1 14 3V11V5Q17 3 17 6V12V8Q20 6 20 9V16L17 21H10L3 12Q3 9 6 11L8 14'),
        ('brush','领土画笔','M8 14L18 3Q22 1 21 5L11 17Z M8 14Q4 13 4 18L2 21Q12 21 11 17'),
        ('erase','清除归属','M3 14L14 3L21 10L11 20H9Z M7 10L15 18 M10 20H22'),
        ('city','城市标记','M12 22C9 18 4 13 4 9A8 8 0 1 1 20 9C20 13 15 18 12 22Z M9 9A3 3 0 1 0 15 9A3 3 0 1 0 9 9'),
        ('cut','手绘切割','M4 20L20 4 M4 4L9 9 M15 15L20 20 M4 8A3 3 0 1 0 4 2A3 3 0 1 0 4 8')]:
        action = QAction(icon(path),title,tools)
        action.setCheckable(True)
        group.addAction(action)
        actions[key]=action
        tools.addAction(action)
        if key=='cut':
            action.triggered.connect(w.open_freehand)
        elif key=='city':
            action.triggered.connect(w.city_dock.activate_tool)
        else:
            action.triggered.connect(lambda checked=False,k=key:choose(k))
    w.tool_actions=actions
    def sync():
        actions[panel.mode.currentData()].setChecked(True)
    panel.mode.currentIndexChanged.connect(sync)
    sync()
    w.setStyleSheet('''
        QMainWindow, QToolBar, QMenuBar, QStatusBar {background:#202831;color:#E4E9EF}
        QMenuBar::item:selected,QMenu::item:selected {background:#43566a}
        QMenu,QDockWidget,QDockWidget QWidget,QDialog,QDialog QWidget,QToolBar QWidget,QStatusBar QLabel {background:#28323E;color:#E4E9EF}
        QDockWidget::title {background:#28323E;color:#ECE6DA;padding:10px;font-weight:bold}
        QToolBar {border:0;spacing:4px;padding:5px}
        QToolBar QLabel,QToolBar QToolButton {background:#202831}
        QToolButton,QPushButton,QLineEdit,QComboBox {padding:7px;border:1px solid #475669;border-radius:5px}
        QToolButton {border:0;padding:9px}
        QToolButton:hover,QPushButton:hover {background:#405267}
        QToolBar QToolButton:checked,QListWidget::item:selected {background:#E6BC68;color:#202831}
        QDockWidget QPushButton:disabled,QToolBar QToolButton:disabled {color:#83909e}
        QListWidget {border:0;outline:none}
        QListWidget::item {padding:3px 6px;border-radius:4px}
        QScrollBar {background:#202831;border:0}
        QScrollBar::handle {background:#546474;border-radius:4px;min-width:16px;min-height:16px}
        QScrollBar::add-line,QScrollBar::sub-line {width:0;height:0}
        QScrollBar::add-page,QScrollBar::sub-page {background:transparent}
        QDockWidget QLineEdit {background:#202831;border:1px solid #697c90;padding:8px}
        QToolTip {background:#202831;color:#E4E9EF;border:1px solid #697c90}
    ''')
