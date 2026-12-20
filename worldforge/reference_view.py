"""Passive raster items shared by scene display and map-only export."""
import hashlib
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImageReader, QPixmap, QTransform
from PySide6.QtWidgets import QGraphicsItem, QGraphicsPixmapItem


def reference_digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read_reference_image(path):
    path = Path(path)
    reader = QImageReader(str(path))
    reader.setAutoTransform(False)  # Control points use the raw decoded pixel axes.
    size = reader.size()
    if not size.isValid() or size.width()*size.height() > 40_000_000:
        raise ValueError('图片不可读或超过4000万像素；请另存较小副本后导入')
    image = reader.read()
    if image.isNull():
        raise ValueError(f'无法读取图片：{reader.errorString()}')
    return image, reference_digest(path)


def qt_transform(values):
    a, b, c, d, e, f = values
    return QTransform(a, d, b, e, c, f)


def reference_transform(layer):
    base = qt_transform(layer.transform)
    center = base.map(QPointF(layer.width/2, layer.height/2))
    dx, dy, angle, scale = layer.adjustment
    manual = QTransform()
    manual.translate(center.x()+dx, center.y()+dy)
    manual.rotate(angle)
    manual.scale(scale, scale)
    manual.translate(-center.x(), -center.y())
    return base * manual


class ReferenceOverlay:
    def __init__(self, view):
        self.view = view
        self.layers = []
        self.items = {}
        self.status = {}
        self._sources = {}
        self.source_paths = set()

    def sync(self, layers, *, reload=False):
        self.layers = list(layers)
        ids = {layer.layer_id for layer in layers}
        for key in set(self.items)-ids:
            self.view.scene().removeItem(self.items.pop(key))
        for key in set(self._sources)-ids:
            self._sources.pop(key)
            self.status.pop(key, None)
        for index, layer in enumerate(layers):
            self.source_paths.add(Path(layer.image_path).resolve())
            key = layer.layer_id
            source = (layer.image_path, layer.image_sha256, layer.width, layer.height)
            if reload or self._sources.get(key) != source:
                previous = self.items.get(key) if self._sources.get(key) == source else None
                if previous is None and key in self.items:
                    self.view.scene().removeItem(self.items.pop(key))
                self._sources[key] = source
                try:
                    if previous is not None:
                        # Export must still verify file contents; identical bytes
                        # can reuse the decoded pixmap without a second raster copy.
                        if reference_digest(layer.image_path) != layer.image_sha256:
                            raise ValueError('图片内容已改变；请重新定位原图')
                    else:
                        image, digest = read_reference_image(layer.image_path)
                        if digest != layer.image_sha256 or (image.width(), image.height()) != (layer.width, layer.height):
                            raise ValueError('图片内容或尺寸已改变；请重新定位原图')
                        item = QGraphicsPixmapItem(QPixmap.fromImage(image))
                        item.setData(1, 'REFERENCE')
                        item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                        item.setAcceptHoverEvents(False)
                        item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
                        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
                        self.view.scene().addItem(item)
                        self.items[key] = item
                    self.status[key] = '已配准' if layer.transform else '旧档无配准信息，无法叠加'
                except (ValueError, OSError) as exc:
                    if key in self.items:
                        self.view.scene().removeItem(self.items.pop(key))
                    self.status[key] = f'图片缺失或不可用：{exc}'
            elif key in self.items:
                self.status[key] = '已配准' if layer.transform else '旧档无配准信息，无法叠加'
            item = self.items.get(key)
            if item is not None:
                item.setOpacity(layer.opacity)
                item.setZValue(((-9 if layer.stack == 'above' else -10) if self.view.context.custom_active
                                else (15 if layer.stack == 'above' else 5)) + index/1000)
                item.setVisible(layer.visible and layer.transform is not None)
                if layer.transform:
                    item.setTransform(reference_transform(layer))
        tile_engine = getattr(self.view, 'tile_engine', None)
        if tile_engine is not None and tile_engine.active():
            self.view.viewport().update()

    def paint(self, painter, stack):
        for layer in self.layers:
            item = self.items.get(layer.layer_id)
            if layer.stack != stack or item is None or not item.isVisible():
                continue
            painter.save()
            painter.setOpacity(layer.opacity)
            painter.setTransform(item.transform(), True)
            painter.drawPixmap(QPointF(0, 0), item.pixmap())
            painter.restore()
