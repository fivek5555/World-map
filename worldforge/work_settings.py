"""Portable display settings and presentation-only project mutations."""
from dataclasses import asdict
from PySide6.QtCore import QSignalBlocker
from .themes import Theme, apply_theme
from .atlas import Layout, Label


def theme_dict(theme):
    return {k:list(v) if isinstance(v,tuple) else v for k,v in asdict(theme).items()}


def capture(host):
    v = host.map_view
    t = theme_dict(v.theme)
    for k,layer in [('terrain',v.terrain),('ocean',v.ocean),('shade',v.tile_engine.shade)]:
        t[k] = [layer.enabled,layer.strength]
    return dict(theme=t, mode=v.display_mode,names=host.label_selector.currentData(),
                markers=v.city_overlay.markers,cities=v.city_overlay.names,
                rivers=v.hydro.rivers,lakes=v.hydro.lakes,night=v.night_action.isChecked())


def apply_view(v,d):
    theme = Theme(**{k:tuple(x) if type(x) is list else x for k,x in d['theme'].items()})
    if v.display_mode!=d['mode']:
        v.set_display_mode(d['mode'])
    apply_theme(v,theme)
    for k in ('rivers','lakes'):
        v.hydro.actions[k].setChecked(d[k])
    v.political.set_label_mode(d['names'])
    v.city_overlay.markers = d['markers']
    v.city_overlay.names = d['cities']
    v.city_overlay.invalidate()


def dirty(host):
    host.editor.mark_unsaved()
    host._refresh_title()


def remember(host):
    if getattr(host,'_restoring',False) or getattr(host,'_style_editor',None) is not host.editor:
        return
    data = capture(host)
    p = host.editor.project
    if (p.display or host.default_display)!=data:
        p.display = data
        dirty(host)


def restore(host,data,*,commit=False):
    v = host.map_view
    if capture(host)!=data:
        host._restoring = True
        host.setUpdatesEnabled(False)
        try:
            apply_view(v,data)
            for k,action in v.city_actions.items():
                action.setChecked(data['cities' if k=='names' else k])
            v.night_action.setChecked(data['night'])
            for box,key in [(host.label_selector,'names'),(host.display_selector,'mode')]:
                if key=='names' and box.currentData()!=data[key]:
                    with QSignalBlocker(box):
                        box.setCurrentIndex(box.findData(data[key]))
                    host.label_mode_actions[data[key]].setChecked(True)
                else:
                    box.setCurrentIndex(box.findData(data[key]))
            for act in v.theme_group.actions():
                act.setChecked(act.text()==v.theme.name)
        finally:
            host.setUpdatesEnabled(True)
            host._restoring = False
    if commit:
        remember(host)


def bind(host):
    if not hasattr(host,'default_display') or host._style_editor is host.editor:
        return
    host._style_editor = host.editor
    restore(host,host.editor.project.display or host.default_display)


def install(host):
    host._style_editor = None
    host.default_display = dict(capture(host),names='fixed')
    v = host.map_view
    update = lambda *_: remember(host)
    v.remember_style = update
    host.display_selector.currentIndexChanged.connect(update)
    host.label_selector.currentIndexChanged.connect(update)
    for act in [*v.city_actions.values(),*v.hydro.actions.values(),v.night_action]:
        act.toggled.connect(update)
    for layer in (v.terrain,v.ocean,v.tile_engine.shade):
        layer.action.toggled.connect(update)
        layer.slider.valueChanged.connect(update)


def print_camera(view,rect,scope):
    """Keep saved frames independent of the editor window and of output DPI."""
    if scope=='viewport':
        return view.lod.level,view.transform().m11()
    from .lod import DetailPolicy
    policy = DetailPolicy()
    policy.update(min(360/rect.width(),180/rect.height()))
    return policy.level, min(1200/rect.width(),660/rect.height())


def freeze(spec,rect):
    d = asdict(spec)
    d['excluded'] = sorted(spec.excluded)
    d['bounds'] = [max(-180.,rect.left()),min(180.,rect.right()),max(-90.,-rect.bottom()),min(90.,-rect.top())]
    if d['scope']!='world':
        d['scope'] = 'custom'
    return d


def thaw(layout):
    d = dict(layout,excluded=set(layout['excluded']))
    for key in ('title','subtitle','author','date'):
        d[key] = Label(**d[key])
    return Layout(**d)
