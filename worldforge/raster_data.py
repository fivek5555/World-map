"""Shared on-disk format for immutable, premultiplied geographic rasters."""
from hashlib import file_digest
from pathlib import Path
import sqlite3
from zlib import crc32

from PySide6.QtGui import QImage

from .hydro_data import LAND, LAKES, SOURCES
from .static_tiles import BLEED, SIDE, TILE_BYTES
from .tile_engine import TILE_SIZE


def open_index(index, version):
    db = sqlite3.connect(index.as_uri() + '?mode=ro&immutable=1', uri=True)
    try:
        db.execute('PRAGMA cache_size=-512')
        if db.execute("SELECT value FROM metadata WHERE name='version'").fetchone() != (version,):
            raise ValueError('栅格缓存版本与当前数据不符')
        return db
    except (sqlite3.Error, ValueError):
        db.close()
        raise


def read_tile(db, z, x, y):
    record = db.execute('SELECT pixels,checksum FROM tiles WHERE z=? AND x=? AND y=?',
                        (z, x, y)).fetchone()
    if record is None:
        raise ValueError('缺少栅格瓦片')
    data, checksum = record
    if data == b'' and checksum == 0:
        return None
    if not isinstance(data, bytes) or len(data) != TILE_BYTES or crc32(data) != checksum:
        raise ValueError('栅格瓦片校验失败')
    # Own the pixels before crossing threads or releasing the sqlite row.
    return QImage(data, SIDE, SIDE, SIDE*4, QImage.Format.Format_RGBA8888_Premultiplied).copy()


class _TileRow:
    """One rolling row per zoom. Copy gutters from the actual adjacent cores."""
    def __init__(self,z):
        import numpy as np
        self.z = z
        self.y = 0
        self.used = 0
        self.count = 0
        self.row = np.empty((SIDE,TILE_SIZE*(2 << z),4),np.uint8)

    def append(self,db,pixels,coverage):
        # Each band divides a tile row exactly at every pyramid level.
        band = pixels.copy()
        band[coverage < 192] = 0
        if self.used == TILE_SIZE:
            self.row[-BLEED:] = band[:BLEED]
            self.flush(db)
            self.row[:BLEED] = self.row[TILE_SIZE:TILE_SIZE+BLEED]
        elif self.y == 0 and self.used == 0:
            self.row[:BLEED] = band[0]
        start = BLEED+self.used
        self.row[start:start+len(band)] = band
        self.used += len(band)

    def flush(self,db):
        import numpy as np
        if self.used != TILE_SIZE:
            raise ValueError('栅格瓦片行不完整')
        row = np.pad(self.row, ((0,0),(BLEED,BLEED),(0,0)), mode='wrap')
        for x in range(2 << self.z):
            offset = x*TILE_SIZE
            tile = row[:,offset:offset+SIDE]
            data = np.ascontiguousarray(tile).tobytes() if tile.any() else b''
            db.execute('INSERT INTO tiles VALUES(?,?,?,?,?)',
                       (self.z,x,self.y,data,crc32(data)))
            self.count += bool(data)
        self.y += 1
        self.used = 0

    def finish(self,db):
        self.row[-BLEED:] = self.row[-BLEED-1]
        self.flush(db)
        if self.y != 1 << self.z:
            raise ValueError('栅格瓦片层不完整')
        print(f'z={self.z}: {self.count} nonempty tiles, {2*self.y**2} indexed')


def write_pyramid(db, version, sha, max_z, bands):
    import cv2

    db.execute('''CREATE TABLE tiles(z INTEGER, x INTEGER, y INTEGER, pixels BLOB,
                  checksum INTEGER, PRIMARY KEY(z,x,y)) WITHOUT ROWID''')
    db.execute('CREATE TABLE metadata (name TEXT PRIMARY KEY, value TEXT NOT NULL)')
    db.executemany('INSERT INTO metadata VALUES(?,?)', [
        ('version', version), ('projection', 'EPSG:4326 Plate Carree'),
        ('source', sha), ('land', SOURCES[LAND]), ('lakes', SOURCES[LAKES]),
        ('tile_size', str(TILE_SIZE)), ('bleed', str(BLEED)), ('max_z', str(max_z))])
    levels = [_TileRow(z) for z in range(max_z,-1,-1)]
    for y,(pixels,coverage) in enumerate(bands):
        for level in levels:
            level.append(db,pixels,coverage)
            # Downsample before applying the coverage threshold of the next LOD.
            if level.z:
                size = (pixels.shape[1]//2,pixels.shape[0]//2)
                pixels = cv2.resize(pixels,size,interpolation=cv2.INTER_AREA)
                coverage = cv2.resize(coverage,size,interpolation=cv2.INTER_AREA)
        print(f'Raster: {y+1}/{1 << max_z} bands')
    for level in levels:
        level.finish(db)


def build_index(archive_path, index, version, sha, max_z, make_bands):
    from tempfile import NamedTemporaryFile
    from zipfile import ZipFile

    with archive_path.open('rb') as f:
        if file_digest(f,'sha256').hexdigest() != sha:
            raise ValueError(f'{archive_path.name} 校验失败，保留已有缓存')
    index.parent.mkdir(exist_ok=True,parents=True)
    with NamedTemporaryFile(dir=index.parent, suffix='.tmp',delete=False) as f:
        temp = Path(f.name)
    try:
        db = sqlite3.connect(temp)
        try:
            with db, ZipFile(archive_path) as archive:
                write_pyramid(db, version, sha, max_z, make_bands(archive))
            if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise ValueError('栅格索引校验失败')
        finally:
            db.close()
        temp.replace(index)
    finally:
        temp.unlink(missing_ok=True)
    print('Raster cache:',index)
