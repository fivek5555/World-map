"""Flag and badge import, aspect-preserving thumbnails and editor."""
from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout,
                               QLabel, QMessageBox, QPushButton, QVBoxLayout, QLineEdit, QColorDialog)

from .emblem import MAX_SIDE, from_png


def import_image(path):
    import cv2
    import numpy as np
    with Path(path).open('rb') as stream:
        data = stream.read(16*1024**2 + 1)
    if not data or len(data) > 16*1024**2:
        raise ValueError('请选择不超过 16 MiB 的有效图片')
    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    fmt = bytes(reader.format()).lower()
    if fmt not in (b'png',b'jpeg',b'jpg'):
        raise ValueError('仅支持 PNG、JPG 或 JPEG 图片')
    if (fmt == b'png' and not data.endswith(b'\x00\x00\x00\x00IEND\xaeB\x60\x82')
            or fmt != b'png' and not data.rstrip().endswith(b'\xff\xd9')):
        raise ValueError('图片数据不完整，请重新导出 PNG 或 JPEG')
    size = reader.size()
    if size.isEmpty() or max(size.width(),size.height()) > 16384 or size.width()*size.height() > 24000000:
        raise ValueError('图片尺寸无效或超过 2400 万像素、单边 16384 像素的限制')
    reader.setAutoTransform(True)
    image = reader.read()
    if image.isNull():
        raise ValueError('图片解码失败，请检查原始文件')
    image.setDevicePixelRatio(1)
    if max(image.width(), image.height()) > MAX_SIDE:
        image = image.scaled(MAX_SIDE,MAX_SIDE,Qt.KeepAspectRatio,Qt.SmoothTransformation)
    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    pixels = np.frombuffer(image.constBits(),np.uint8).reshape(image.height(),image.width(),4)
    if not pixels[:,:,3].any():
        raise ValueError('图片完全透明，请选择有效图案')
    ok, raw = cv2.imencode('.png',cv2.cvtColor(pixels,cv2.COLOR_RGBA2BGRA),
                            [cv2.IMWRITE_PNG_COMPRESSION,7])
    if not ok:
        raise ValueError('图片压缩失败')
    return from_png(raw.tobytes(),image.width(),image.height())


_images = OrderedDict()
_icons = OrderedDict()
_thumbs = OrderedDict()
ICON_SIZE = QSize(58,24)


def image_for(art):
    key = art.sha256
    if key not in _images:
        image = QImage.fromData(art.png(), 'PNG')
        if image.isNull():
            raise ValueError('无法读取嵌入图像')
        _images[key] = image
        if len(_images)>16:
            _images.popitem(last=False)
    _images.move_to_end(key)
    return _images[key]


def thumbnail(art):
    key = art.sha256
    if key not in _thumbs:
        _thumbs[key] = image_for(art).scaled(144,108,Qt.KeepAspectRatio,Qt.SmoothTransformation)
        if len(_thumbs)>256:
            _thumbs.popitem(last=False)
    _thumbs.move_to_end(key)
    return _thumbs[key]


def fit_image(painter, rect, image):
    ratio = min(rect.width()/image.width(),rect.height()/image.height())
    w,h = image.width()*ratio, image.height()*ratio
    dest = QRectF(0,0,w,h)
    dest.moveCenter(rect.center())
    painter.drawImage(dest,image)


def symbol_icon(color, art, dpi):
    key = (color,art.sha256 if art else None,dpi)
    if key not in _icons:
        pm = QPixmap(round(58*dpi),round(24*dpi))
        pm.setDevicePixelRatio(dpi)
        pm.fill(Qt.transparent)
        with QPainter(pm) as painter:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            if art:
                fit_image(painter,QRectF(0,0,34,24),thumbnail(art))
            painter.fillRect(QRectF(39 if art else 1,4,16,16),QColor(color))
        icon = QIcon(pm)
        icon.addPixmap(pm,QIcon.Mode.Selected)
        _icons[key] = icon
        if len(_icons)>384:
            _icons.popitem(last=False)
    _icons.move_to_end(key)
    return _icons[key]


def edit_identity(host, key=None, *, faction=False):
    """Edit a local draft. Only a successful Apply touches the project."""
    if not host._is_editor_ready():
        return
    from .interface import PALETTE, suggested_color
    host.map_view.finish_stroke()
    editor = host.editor
    p = editor.project
    entity = (p.factions if faction else p.countries).get(key)
    if key is not None and entity is None:
        return
    kind = '阵营' if faction else '国家'
    label = '阵营徽章' if faction else '国旗'
    art = entity.emblem if entity else None
    color = entity.color if entity else (PALETTE[len(p.factions) % len(PALETTE)]
                                         if faction else suggested_color(host))
    dlg = QDialog(host)
    dlg.setWindowTitle(('编辑' if entity else '创建') + kind)
    form = QVBoxLayout(dlg)
    form.setContentsMargins(18, 16, 18, 16)
    form.setSpacing(10)
    form.addWidget(QLabel(kind + '名称'))
    line = QHBoxLayout()
    name = QLineEdit(entity.name if entity else '')
    name.setPlaceholderText('请输入' + kind + '名称')
    name.setMaxLength(80)
    name.selectAll()
    swatch = QPushButton()
    swatch.setMinimumWidth(118)
    swatch.setToolTip('选择' + kind + '颜色')
    def update_swatch():
        contrast = '#142131' if QColor(color).lightness() > 145 else 'white'
        swatch.setText('颜色  ' + color.upper())
        swatch.setStyleSheet(f'background:{color};color:{contrast};border:1px solid #71808e')
    def recolor():
        nonlocal color
        chosen = QColorDialog.getColor(QColor(color), dlg, kind + '颜色')
        if chosen.isValid():
            color = chosen.name().upper()
            update_swatch()
    update_swatch()
    swatch.clicked.connect(recolor)
    line.addWidget(name, 1)
    line.addWidget(swatch)
    form.addLayout(line)
    preview = QLabel()
    preview.setAlignment(Qt.AlignCenter)
    preview.setMinimumSize(360,200)
    preview.setStyleSheet('background:#17212d;border:1px solid #445464;border-radius:6px')
    form.addWidget(preview)
    info = QLabel()
    form.addWidget(info)
    row = QHBoxLayout()
    form.addLayout(row)
    choose, remove = QPushButton(), QPushButton('移除')
    row.addWidget(choose)
    row.addWidget(remove)
    def show():
        choose.setText(('更换' if art else '导入') + label + '…')
        remove.setEnabled(art is not None)
        if art:
            d = dlg.devicePixelRatioF()
            pix = QPixmap.fromImage(image_for(art)).scaled(round(330*d),round(174*d),
                                                             Qt.KeepAspectRatio,Qt.SmoothTransformation)
            pix.setDevicePixelRatio(d)
            preview.setPixmap(pix)
            info.setText(f'PNG · {art.width} × {art.height} 像素 · 随项目保存')
        else:
            preview.setText('未设置'+label)
            info.setText('支持 PNG、JPEG · 保留透明度和比例 · 最长边 512 像素')
    def pick():
        nonlocal art
        path,_ = QFileDialog.getOpenFileName(dlg,'选择'+label,'','图片 (*.png *.jpg *.jpeg *.PNG *.JPG *.JPEG)')
        if path:
            try:
                art = import_image(path)
            except (ValueError,OSError) as exc:
                QMessageBox.warning(dlg,'导入失败',str(exc))
                return
            show()
    def clear():
        nonlocal art
        art = None
        show()
    choose.clicked.connect(pick)
    remove.clicked.connect(clear)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Ok).setText('应用')
    buttons.button(QDialogButtonBox.Cancel).setText('取消')
    form.addWidget(buttons)
    def submit():
        nonlocal key
        if host.editor is not editor:
            dlg.reject()
            return
        try:
            if entity is None:
                create = editor.create_faction if faction else editor.create_country
                key, event = create(name.text(), color, emblem=art)
            else:
                event = editor.update_identity(key, faction=faction, name=name.text(),
                                               color=color, emblem=art)
        except ValueError as exc:
            QMessageBox.warning(dlg, '无法保存' + kind, str(exc))
            return
        if not faction and entity is None:
            host.country_panel.search.clear()
        host._apply_edit(event)
        dlg.accept()
    for button in (swatch, choose, remove):
        button.setAutoDefault(False)
    buttons.button(QDialogButtonBox.Ok).setDefault(True)
    buttons.accepted.connect(submit)
    buttons.rejected.connect(dlg.reject)
    show()
    name.setFocus()
    accepted = dlg.exec() == QDialog.Accepted
    dlg.deleteLater()
    return key if accepted else None
