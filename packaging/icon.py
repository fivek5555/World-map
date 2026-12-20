"""Compile the original vector at native Windows shell icon sizes."""
from pathlib import Path
import struct
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

svg = QSvgRenderer('assets/WorldForge.svg')
assert svg.isValid()
sizes = (16,20,24,32,40,48,64,96,128,256)
header = bytearray(struct.pack('<HHH',0,1,len(sizes)))
payload = bytearray()
for size in sizes:
    image = QImage(size,size,QImage.Format_ARGB32_Premultiplied)
    image.fill(0)
    with QPainter(image) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        svg.render(painter)
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    if not image.save(buffer,'PNG'):
        raise ValueError('icon')
    png = bytes(buffer.data())
    header.extend(struct.pack('<BBBBHHII',size%256,size%256,0,0,1,32,len(png),6+16*len(sizes)+len(payload)))
    payload.extend(png)
Path('assets/WorldForge.ico').write_bytes(header+payload)
