"""Map-only image rendering. Never grabs widgets or alters selection/project data."""
import os
from dataclasses import asdict
import json
from pathlib import Path
import tempfile

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor,QImage,QPainter,QPen,QTransform

from .political_view import border_pen,paint_text_ink,paint_fixed_label
from .faction_map import label_weight
from .city_view import city_lod_visible, reserve_fixed, reserve_word


def set_metadata(image,view):
    project = view.political.project
    if project is not None:
        reference = project.dataset
        image.setText('WorldForge dataset', json.dumps(asdict(reference), ensure_ascii=False, sort_keys=True))
        if project.geography_metadata is not None:
            image.setText('WorldForge historical scope', json.dumps(asdict(project.geography_metadata), ensure_ascii=False, sort_keys=True))
        image.setText('Source', reference.source)
        if getattr(reference, 'license', None):
            image.setText('License', reference.license)


def prepare_labels(view, source, width, height, zoom=None):
    """One output-space placement pass shared by all strips."""
    from .map_view import WORLD_RECT
    scale = height/source.height() if height>width else width/source.width()
    transform = QTransform(scale,0,0,scale,-source.left()*scale,-source.top()*scale)
    fixed, words, cities, reserved = [], [], [], []
    overlay = view.political
    city = view.city_overlay
    visible = city_lod_visible(source.width()) and city.project is not None and city.records
    reserve = visible and city.names
    if overlay.labels_visible():
        band = overlay.label_band()
        if band == 'fixed':
            visible_scale = (zoom or view.transform().m11()) if source != WORLD_RECT else min(scale,12.)
            for label in overlay.fixed_labels():
                if not source.intersects(label.path.boundingRect().translated(label.anchor)):
                    continue
                fixed.append((label,label_weight(label.layout_kind,visible_scale,label.fade_at)))
                if reserve:
                    reserve_fixed(reserved,label,transform,visible_scale,export=True)
        else:
            words = list(overlay.layout_labels(source,scale,width,height,band=band))
            if reserve:
                for placement in words:
                    reserve_word(reserved,placement,placement.pixel_center)
    if visible and (city.markers or city.names):
        cities = city.layout(transform,QRectF(0,0,width,height),scale,False,reserved)
    return fixed, words, cities


def render_map(view,source,width=2400,*,offset=0,rows=None,plan=None):
    extent = QRectF(source)
    if plan is None:
        plan = {}
    if view._painting:
        raise ValueError('请先完成当前笔划再导出')
    if not isinstance(width,int) or not 1<=width<=16384 or source.width()<=0 or source.height()<=0:
        raise ValueError('导出宽度须为1至16384像素，范围须有效')
    references = getattr(view, 'references', None)
    if references and references.layers and 'references' not in plan:
        plan['references'] = True
        references.sync(references.layers, reload=True)
        unavailable = [layer.name for layer in references.layers if layer.visible and layer.transform
                       and layer.layer_id not in references.items]
        if unavailable:
            raise ValueError('参考图片缺失或不可用，未导出；请重新定位图片或隐藏该层：' + '、'.join(unavailable))
    scale=width/source.width()
    height=plan.get("height",max(1,round(source.height()*scale)))
    if height>width and "height" in plan:
        scale = height/source.height()
    rows = height if rows is None else rows
    if height>16384 or offset<0 or rows<1 or offset+rows>height or width*rows>33554432:
        raise ValueError('图片尺寸过大，请降低导出宽度')
    source=QRectF(extent.x(),extent.y()+offset/scale,extent.width(),rows/scale)
    image=QImage(width,rows,QImage.Format.Format_ARGB32)
    if image.isNull(): raise ValueError('无法分配导出图像内存')
    image.fill(view.backgroundBrush().color())
    set_metadata(image,view)
    painter=QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setTransform(QTransform(scale,0,0,scale,-source.left()*scale,-extent.top()*scale-offset))
        view.ocean.export(painter, source, width)
        detail = getattr(view, 'lod', None)
        lod_active = bool(detail and detail.active())
        context = view.context
        if not plan.get("synced"):
            context.sync()
        if context.custom_active:
            base = view.layers.get('ADM0')
            if base and base.visible and not lod_active:
                painter.setPen(QPen(Qt.PenStyle.NoPen))
                for fid, items in base.items.items():
                    painter.setBrush(QColor(base.style.fill_color(base.features[fid])))
                    for item in items:
                        if source.intersects(item.boundingRect()): painter.drawPath(item.path())
            context.paint(painter, 'modern', outlines=False, source=source)
            if references:
                references.paint(painter, 'below')
                references.paint(painter, 'above')
            context.paint(painter, 'modern', outlines=True, source=source)
        if lod_active:
            if not plan.get("synced"):
                detail.sync()
            detail.paint(painter, source=source)
        political=view.political_appearance()
        references = getattr(view, 'references', None)
        outlines = []
        for layer_id in ('ADM0','ADM1'):
            if context.custom_active and layer_id == 'ADM0': continue
            if layer_id == 'ADM1' and references and not context.custom_active:
                references.paint(painter, 'below')
            if lod_active and (layer_id != 'ADM1' or detail.level != 2): continue
            layer=view.layers.get(layer_id)
            if not layer or not layer.visible: continue
            pen=QPen(Qt.PenStyle.NoPen) if political and not lod_active else QPen(QColor(view.theme.fine),0.55 if layer_id=='ADM1' else 0.7)
            pen.setCosmetic(True)
            if lod_active and layer_id=='ADM1':
                pen=detail.fine_pen
            painter.setPen(pen)
            entries = (detail.source_items_in_rect(source, scale) if lod_active and layer_id == 'ADM1'
                       else layer.items.items())
            for fid,items in entries:
                items = [item for item in items if source.intersects(item.boundingRect())]
                if not items: continue
                color=view.theme.land if political and layer_id=='ADM0' else view.feature_fill(layer.style,layer.features[fid])
                grouped = view.region_mode and not lod_active and fid in view.region_overlay.members
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(color))
                for item in items:
                    path = item.path()
                    painter.drawPath(path)
                    if not grouped and pen.style() != Qt.PenStyle.NoPen:
                        outlines.append((pen,path))
        overlay=view.political
        if lod_active:
            detail.paint(painter, countries=True, source=source)
        if political and overlay.active():
            if not plan.get("synced"):
                overlay.sync()
                view.sync_regions()
            painter.setPen(Qt.PenStyle.NoPen)
            for cid,path in ({} if lod_active else overlay.paths).items():
                if not source.intersects(path.boundingRect()): continue
                painter.setBrush(QColor(overlay.project.map_color(cid,view.display_mode=='faction')))
                painter.drawPath(path)
        plan["synced"] = True
        view.tile_engine.shade.export(painter, extent, scale, source)
        view.terrain.export(painter, source, width)
        view.hydro.export(painter, source, width)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for pen,path in outlines:
            painter.setPen(pen)
            painter.drawPath(path)
        if lod_active:
            detail.paint(painter, above=True, source=source)
        else:
            if political and overlay.active():
                painter.setPen(view.lod.border_line_pen)
                painter.drawPath(overlay.border_item.path())
            if view.region_mode:
                view.region_overlay.paint(painter)
        if references and not context.custom_active:
            references.paint(painter, 'above')
        if not context.custom_active:
            context.paint(painter, 'historical', source=source)
        if "labels" not in plan:
            plan["labels"] = prepare_labels(view, extent, width, height, plan.get("zoom"))
        fixed, words, cities = plan["labels"]
        for label, weight in fixed:
            painter.save()
            painter.setOpacity(weight)
            painter.translate(label.anchor)
            paint_fixed_label(painter,label.path,label.geo_height,scale,for_export=True)
            painter.restore()
        painter.resetTransform()
        painter.translate(0,-offset)
        for placement in words:
            painter.save()
            painter.translate(placement.pixel_center)
            paint_text_ink(painter,placement.path)
            painter.restore()
        if cities:
            view.city_overlay.draw(painter,cities)
    finally:
        painter.end()
    return image


def save_png(image,path,*,overwrite=False):
    path=Path(path)
    if path.suffix.lower()!='.png': raise ValueError('地图导出文件须使用.png扩展名')
    if path.exists() and not overwrite: raise ValueError('目标PNG已存在，请确认覆盖或另存为')
    descriptor,name=tempfile.mkstemp(prefix=f'.{path.name}.',suffix='.tmp',dir=path.parent)
    temporary=Path(name)
    os.close(descriptor)
    try:
        if not image.save(str(temporary),'PNG'): raise ValueError('PNG编码失败')
        if overwrite: os.replace(temporary,path)
        else: os.rename(temporary,path)
    finally:
        temporary.unlink(missing_ok=True)
