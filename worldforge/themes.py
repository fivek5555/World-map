"""View-local styles. Projects keep all their original political colours."""
from dataclasses import dataclass, replace

from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtGui import QActionGroup, QColor
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QPushButton, QColorDialog


@dataclass(frozen=True)
class Theme:
    name: str
    sea: str
    land: str
    border: str
    fine: str
    region: str
    water: tuple
    terrain: tuple
    ocean: tuple
    shade: tuple


CLASSIC = Theme('经典战略','#4A627A','#A8A092','#302B2B','#76504a42','#625950',
                ('#466E89','#6B8FA5','#52718A','#33485D'),(False,20),(False,70),(False,10))
THEMES = (CLASSIC,
          Theme('复古历史','#7B8989','#C4B9A1','#44362c','#80574938','#79644e',
                ('#496976','#758c8e','#82999a','#506568'),(True,16),(False,30),(True,10)),
          Theme('简约图册','#B2C8D1','#D2CABB','#384557','#69435566','#73808a',
                ('#5b899f','#86acbd','#a2bfcc','#7396a8'),(False,12),(False,15),(False,6)))


def _pen(item, color):
    pen = item.pen()
    if pen.style() != Qt.NoPen:
        pen.setColor(QColor(color))
        item.setPen(pen)


def apply_theme(view, theme, *, layers=True, night_mode=False):
    view.finish_stroke()
    view.pan_cache.end()
    view.pan_cache.end_zoom(update=False)
    view.pan_cache.end_overlay(update=False)
    view.setUpdatesEnabled(False)
    try:
        view.theme = theme
        night = getattr(view,'night_action',None)
        if night:
            with QSignalBlocker(night):
                night.setChecked(night_mode)
        view.setBackgroundBrush(QColor('#33485D' if night_mode else theme.sea))
        lod = view.lod
        lod.fine_pen.setColor(QColor(theme.fine))
        lod.unit_pen.setColor(QColor(theme.region))
        lod.border_line_pen.setColor(QColor(theme.border))
        _pen(view.political.border_item,theme.border)
        for key,item in lod.items.items():
            if key == 'coast':
                item.setBrush(QColor(theme.land))
            elif key.startswith('border:'):
                _pen(item,theme.border)
            elif key.startswith(('aggregate:','unit:','regions')):
                _pen(item,theme.region)
        for layer_id,layer in view.layers.items():
            for fid,items in layer.items.items():
                if layer_id == 'ADM1' and (fid in view.selected_ids or fid in view._stroke_preview_ids):
                    continue
                fill = QColor(view.feature_fill(layer.style,layer.features[fid]))
                for item in items:
                    if item.brush().color() != fill:
                        item.setBrush(fill)
                    _pen(item,theme.fine)
        for key,items in view.context.items.items():
            engine = view.context.engines[key]
            owned = {fid for shape in engine.countries.values() for fid in shape.members}
            for item in items:
                if item.brush().style() != Qt.NoBrush and item.data(0) not in owned:
                    item.setBrush(QColor(theme.land))
                _pen(item,theme.fine)
            for name,item in view.context.details[key].items():
                if name == 'land':
                    item.setBrush(QColor(theme.land))
                if name in ('political','regions'):
                    _pen(item,theme.border if name=='political' else theme.region)

        view.hydro.tiles.cancel()
        if layers:
            for source, (on,strength) in ((view.terrain,theme.terrain),(view.ocean,theme.ocean),
                                          (view.tile_engine.shade,theme.shade)):
                source.slider.setValue(strength)
                source.action.setChecked(on)
        view.tile_engine.invalidate_all(keep_fallback=False)
        view.sync_regions()
    finally:
        view.setUpdatesEnabled(True)
        view.viewport().update()
    if hasattr(view,"remember_style"):
        view.remember_style()


def customize(view):
    dlg = QDialog(view)
    dlg.setWindowTitle('自定义地图配色')
    layout = QFormLayout(dlg)
    t = view.theme
    sea = '#33485D' if view.night_action.isChecked() else t.sea
    values = [sea,t.land,t.border,t.fine,t.region,*t.water]
    def add(i, title):
        button = QPushButton()
        def display():
            c = QColor(values[i])
            button.setText(values[i].upper())
            button.setStyleSheet(f'background:{c.name()};color:{"#15212f" if c.lightness()>150 else "white"};padding:5px;min-width:145px')
        def choose():
            options = QColorDialog.ShowAlphaChannel if i==3 else QColorDialog.ColorDialogOption(0)
            color = QColorDialog.getColor(QColor(values[i]),dlg,title,options)
            if color.isValid():
                values[i] = color.name(QColor.HexArgb if i==3 else QColor.HexRgb)
                display()
        display()
        button.clicked.connect(choose)
        layout.addRow(title,button)
    for idx,title in enumerate(('海洋','未归属陆地','政治国界','行政区界','地区边界','主要河流','次级河流','湖面','湖岸')):
        add(idx,title)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    layout.addRow(buttons)
    if dlg.exec():
        apply_theme(view,replace(t,name='自定义',sea=values[0],land=values[1],border=values[2],
                                 fine=values[3],region=values[4],water=tuple(values[5:])),layers=False)
    dlg.deleteLater()


def install(view, menu, night):
    view.night_action = night
    group = view.theme_group = QActionGroup(menu)
    for t in THEMES:
        act = menu.addAction(t.name)
        act.setCheckable(True)
        act.setChecked(t == CLASSIC)
        group.addAction(act)
        act.triggered.connect(lambda checked=False,theme=t:apply_theme(view,theme))
    menu.addSeparator()
    def edit():
        customize(view)
        if view.theme.name=='自定义' and group.checkedAction():
            group.checkedAction().setChecked(False)
    menu.addAction('自定义配色…',edit)
