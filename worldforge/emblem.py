"""Portable, immutable and Qt-independent PNG assets."""
import base64
from dataclasses import dataclass, field
from collections import deque
from hashlib import sha256
import struct
import zlib

MAX_SIDE = 512
MAX_BYTES = 1200 * 1024
MAX_TOTAL = 64 * 1024**2


@dataclass(frozen=True)
class Emblem:
    format: str
    width: int
    height: int
    sha256: str
    data: str = field(repr=False)

    def png(self):
        return base64.b64decode(self.data, validate=True)


def from_png(raw, width, height):
    art = Emblem('png', width, height, sha256(raw).hexdigest(),
                 base64.b64encode(raw).decode('ascii'))
    validate(art)
    return art


def read_art(record):
    if 'emblem' not in record:
        return None
    raw = record['emblem']
    if not isinstance(raw, dict) or set(raw) != set(Emblem.__dataclass_fields__):
        raise ValueError('国旗或徽章记录不完整')
    art = Emblem(**raw)
    validate(art)
    return art


def validate(art):
    if (not isinstance(art, Emblem) or art.format != 'png'
            or not all(type(v) is int and 1 <= v <= MAX_SIDE for v in (art.width,art.height))
            or not isinstance(art.sha256, str) or len(art.sha256) != 64
            or not isinstance(art.data, str) or len(art.data) > MAX_BYTES * 4 // 3):
        raise ValueError('国旗或徽章格式、尺寸或大小无效')
    _verify(art)


# Retain fingerprints only. Atomic save verifies the same PNG more than once.
_verified = deque(maxlen=512)


def _verify(art):
    import cv2
    import numpy as np
    try:
        raw = art.png()
    except ValueError as exc:
        raise ValueError('国旗或徽章编码无效') from exc
    if (sha256(raw).hexdigest() != art.sha256 or len(raw) < 45
            or raw[:16] != b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR'
            or struct.unpack('>II', raw[16:24]) != (art.width,art.height)
            or raw[24:29] != b'\x08\x06\0\0\0'):
        raise ValueError('国旗或徽章校验失败，请使用完整的存档或备份')
    # Only accept our own non-interlaced 8-bit RGBA encoding, no metadata.
    if art.sha256 in _verified:
        return
    pos = 8
    while pos+12 <= len(raw):
        n = int.from_bytes(raw[pos:pos+4], 'big')
        kind = raw[pos+4:pos+8]
        end = pos+12+n
        if (end > len(raw) or (pos > 8 and kind not in (b'IDAT', b'IEND'))
                or zlib.crc32(raw[pos+4:end-4]) != int.from_bytes(raw[end-4:end],'big')):
            raise ValueError('国旗或徽章 PNG 数据块无效')
        pos = end
        if kind == b'IEND':
            if pos != len(raw) or n:
                raise ValueError('国旗或徽章 PNG 尾部无效')
            break
    else:
        raise ValueError('国旗或徽章文件不完整')
    try:
        decoded = cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_UNCHANGED)
    except cv2.error as exc:
        raise ValueError('国旗或徽章解码失败') from exc
    if decoded is None or decoded.shape != (art.height,art.width,4):
        raise ValueError('国旗或徽章像素数据无效')
    _verified.append(art.sha256)
