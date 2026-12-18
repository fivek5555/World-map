"""Read-only global relief pyramid. All pixel processing is offline."""
from hashlib import file_digest, sha256
from pathlib import Path
from math import ceil, log2
import sqlite3
from zlib import crc32

from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage

from .hydro_data import ROOT, LAND, LAKES, SOURCES
from .static_tiles import BLEED, SIDE, TILE_BYTES
from .tile_engine import TILE_SIZE

URL = 'https://naturalearth.s3.amazonaws.com/10m_raster/SR_LR.zip'
SHA256 = 'e3aa47b13aff26e1b4b3792a94100d8667d3147046aeac7840be00a15f839d18'
ARCHIVE = ROOT / 'data' / 'terrain' / 'SR_LR.zip'
WEST, SOUTH, EAST, NORTH = -180, -90, 180, 90
EXTENT = QRectF(WEST, -NORTH, EAST-WEST, NORTH-SOUTH)
DENSITY = 45  # verified in both the world file and GeoTIFF
MAX_Z = round(log2(DENSITY * 180 / TILE_SIZE))
_CONFIG = (SHA256, SOURCES[LAND], SOURCES[LAKES], WEST, SOUTH, EAST, NORTH, TILE_SIZE, BLEED)
VERSION = 'global-plate-carree-v2-' + sha256(repr(_CONFIG).encode()).hexdigest()[:20]
INDEX = ROOT / 'work' / 'cache' / ('terrain-' + VERSION + '.sqlite')


def connect():
    db = sqlite3.connect(INDEX.as_uri() + '?mode=ro&immutable=1', uri=True)
    try:
        db.execute('PRAGMA cache_size=-512')
        if db.execute("SELECT value FROM metadata WHERE name='version'").fetchone() != (VERSION,):
            raise ValueError('地形缓存版本与当前数据不符')
        return db
    except (sqlite3.Error, ValueError):
        db.close()
        raise


def read_tile(db, z, x, y):
    record = db.execute('SELECT pixels,checksum FROM tiles WHERE z=? AND x=? AND y=?',
                        (z, x, y)).fetchone()
    if record is None:
        raise ValueError('缺少地形瓦片')
    data, checksum = record
    if not data and checksum == 0:
        return None
    if len(data) != TILE_BYTES or crc32(data) != checksum:
        raise ValueError('地形瓦片校验失败')
    # Own the pixels before crossing threads or releasing the sqlite row.
    return QImage(data, SIDE, SIDE, SIDE*4, QImage.Format.Format_RGBA8888_Premultiplied).copy()


def _bands(archive):
    """Windowed read for the pinned SR_LR TIFF, one raw gray strip per row."""
    import struct
    import numpy as np
    from pyproj import CRS

    if CRS.from_wkt(archive.read('SR_LR.prj').decode()).to_epsg() != 4326:
        raise ValueError('预期 WGS84 地理坐标')
    dx, rot_y, rot_x, dy, cx, cy = map(float, archive.read('SR_LR.tfw').split())
    # TFW references the centre of the upper-left pixel, GeoTIFF its outer edge.
    x0, y0 = cx-dx/2, cy-dy/2
    if not np.allclose((dx,dy,rot_y,rot_x,x0,y0),
                       (1/DENSITY,-1/DENSITY,0,0,-180,90), atol=1e-10, rtol=0):
        raise ValueError('世界文件配准与预期不符')
    with archive.open('SR_LR.tif') as f:
        magic, ifd = struct.unpack('<4sI', f.read(8))
        if magic != b'II*\x00':
            raise ValueError('预期小端 TIFF')
        f.seek(ifd)
        tags = {}
        for _ in range(struct.unpack('<H', f.read(2))[0]):
            tag, typ, count, value = struct.unpack('<HHII', f.read(12))
            tags[tag] = (typ, count, value)

        def values(tag, fmt):
            typ, count, offset = tags[tag]
            f.seek(offset)
            return struct.unpack('<'+str(count)+fmt, f.read(count*struct.calcsize('<'+fmt)))

        width, height = tags[256][2], tags[257][2]
        if (width,height) != (360*DENSITY,180*DENSITY) or any(
                tags[k][2] != v for k,v in {258:8,259:1,262:1,274:1,277:1,278:1}.items()):
            raise ValueError('影像编码或像元尺寸与 SR_LR 不符')
        counts = values(279,'I')
        offsets = values(273,'I')
        spacing = values(33550,'d')
        tie = values(33922,'d')
        keys = values(34735,'H')
        geo = {keys[i]:keys[i+3] for i in range(4,len(keys),4)}
        if (geo[2048] != 4326 or geo[1025] != 1 or
                not np.allclose(spacing, (dx,-dy,0)) or
                not np.allclose(tie, (0,0,0,x0,y0,0)) or
                len(offsets) != height or set(counts) != {width}):
            raise ValueError('GeoTIFF 与世界文件配准不一致')
        if any(b-a != width for a,b in zip(offsets, offsets[1:])):
            raise ValueError('SR_LR 像元行未连续排列')
        f.seek(offsets[0])
        # One pass through the compressed TIFF. Retain overlapping source
        # rows for Gaussian support (3 + 16 + 8 px) and bilinear resampling.
        step = height / (1 << MAX_Z)
        previous = np.empty((0, width), np.uint8)
        cursor = 0
        for y in range(1 << MAX_Z):
            top = max(0, int(y*step) - HALO)
            bottom = min(height, ceil((y+1)*step) + HALO)
            new = np.frombuffer(f.read((bottom-cursor)*width), np.uint8).reshape(-1,width)
            band = np.concatenate((previous[top-(cursor-len(previous)):], new))
            if len(band) != bottom-top:
                raise ValueError('地形影像行数据不完整')
            yield y, top, band
            previous, cursor = band, bottom


HALO = 32
SUPERSAMPLE = 2


def _rings(name):
    """Compile the dateline-split Natural Earth polygons once, in global pixels."""
    import numpy as np
    from .hydro_data import _features, _parts

    scale = DENSITY * SUPERSAMPLE
    polygons = []
    for _, geom in _features(name):
        for poly in _parts(geom, 'Polygon'):
            rings = []
            for ring in (poly.exterior, *poly.interiors):
                xy = (np.asarray(ring.coords)[:,:2] - [WEST,NORTH])*[scale,-scale] - .5
                rings.append(np.rint(xy*16).astype(np.int32))
            _, south, _, north = poly.bounds
            polygons.append(((NORTH-north)*scale, (NORTH-south)*scale, rings))
    return polygons


def _mask(shape, top, land, lakes):
    """Draw a latitude band, keeping polygon holes and islands in lakes."""
    import cv2
    import numpy as np

    height, width = shape
    start = top * SUPERSAMPLE

    def layer(polygons):
        target = np.zeros((height*SUPERSAMPLE,width*SUPERSAMPLE),np.uint8)
        for first, last, rings in polygons:
            if first <= start+len(target) and last >= start:
                cv2.fillPoly(target, rings, 255, shift=4, offset=(0,-start*16))
        return target

    mask = layer(land)
    mask[layer(lakes) != 0] = 0
    # Across ±180° the opposite shore pixel is our next neighbour.
    mask = np.pad(mask, ((0,0),(1,1)), mode='wrap')
    cv2.erode(mask, np.ones((3,3),np.uint8), dst=mask)
    return cv2.resize(mask[:,1:-1], (width,height), interpolation=cv2.INTER_AREA)


def _relief(gray, mask):
    import numpy as np
    import cv2

    def smooth(t):
        t = np.clip(t,0.,1.)
        return t*t*(3.-2.*t)

    # SR_LR plains sit close to 205. Suppress small fluctuations in low
    # relief areas without flattening long ridges or making hard light bands.
    tone = cv2.GaussianBlur(gray.astype(np.float32),(0,0),.62)
    broad = cv2.GaussianBlur(tone,(0,0),4.)
    rough = cv2.GaussianBlur(np.abs(tone-broad),(0,0),2.)
    weight = .15 + .85*smooth((rough-2.)/10.)
    delta = tone - (.8*204. + .2*broad)
    shadow = np.clip((-delta-3.)/108.,0,1)
    light = np.clip((delta-4.)/50.,0,1)
    alpha = weight*(shadow + .73*light)*(mask/255.)
    result = np.empty((*gray.shape,4),np.uint8)
    result[:,:,3] = np.rint(alpha*255)
    rgb = np.rint(alpha*np.where(delta<0,24,239)).astype(np.uint8)
    result[:,:,:3] = rgb[:,:,None]
    return result


def _aligned_band(gray, mask, y, top):
    """Resample premultiplied blocks on the same global pixel-centre lattice."""
    import cv2
    import numpy as np

    width = TILE_SIZE * (2 << MAX_Z)
    ratio = gray.shape[1] / width
    rows = (y*TILE_SIZE + np.arange(TILE_SIZE) + .5)*ratio - .5 - top
    pixels = np.zeros((TILE_SIZE,width,4),np.uint8)
    coverage = np.zeros((TILE_SIZE,width),np.uint8)
    block = 2*TILE_SIZE
    for x in range(0,width,block):
        left = int(x*ratio)-HALO
        right = ceil((x+block)*ratio)+HALO
        indices = np.arange(left,right) % gray.shape[1]
        land = np.take(mask, indices, axis=1)
        if not land.any():
            continue
        relief = _relief(np.take(gray, indices, axis=1), land)
        cols = (x + np.arange(block) + .5)*ratio - .5 - left
        mx,my = np.meshgrid(cols.astype(np.float32), rows.astype(np.float32))
        pixels[:,x:x+block] = cv2.remap(relief,mx,my,cv2.INTER_LINEAR,
                                         borderMode=cv2.BORDER_REPLICATE)
        coverage[:,x:x+block] = cv2.remap(land,mx,my,cv2.INTER_LINEAR,
                                           borderMode=cv2.BORDER_REPLICATE)
    return pixels,coverage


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
            raise ValueError('地形瓦片行不完整')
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
            raise ValueError('地形瓦片层不完整')
        print(f'z={self.z}: {self.count} nonempty tiles, {2*self.y**2} indexed')


def _pyramid(db, archive):
    import cv2

    db.execute('''CREATE TABLE tiles(z INTEGER, x INTEGER, y INTEGER, pixels BLOB,
                  checksum INTEGER, PRIMARY KEY(z,x,y)) WITHOUT ROWID''')
    db.execute('CREATE TABLE metadata (name TEXT PRIMARY KEY, value TEXT NOT NULL)')
    db.executemany('INSERT INTO metadata VALUES(?,?)', [
        ('version', VERSION), ('projection', 'EPSG:4326 Plate Carree'),
        ('source', SHA256), ('land', SOURCES[LAND]), ('lakes', SOURCES[LAKES]),
        ('tile_size', str(TILE_SIZE)), ('bleed', str(BLEED)), ('max_z', str(MAX_Z))])
    land, lakes = _rings(LAND), _rings(LAKES)
    levels = [_TileRow(z) for z in range(MAX_Z,-1,-1)]
    for y,top,gray in _bands(archive):
        mask = _mask(gray.shape, top, land, lakes)
        pixels,coverage = _aligned_band(gray,mask,y,top)
        for level in levels:
            level.append(db,pixels,coverage)
            # Downsample before applying the land threshold of the next LOD.
            if level.z:
                size = (pixels.shape[1]//2,pixels.shape[0]//2)
                pixels = cv2.resize(pixels,size,interpolation=cv2.INTER_AREA)
                coverage = cv2.resize(coverage,size,interpolation=cv2.INTER_AREA)
        print(f'Global relief: {y+1}/{1 << MAX_Z} bands')
    for level in levels:
        level.finish(db)


def prepare_terrain():
    from tempfile import NamedTemporaryFile
    from zipfile import ZipFile

    with ARCHIVE.open('rb') as f:
        if file_digest(f,'sha256').hexdigest() != SHA256:
            raise ValueError('SR_LR.zip 校验失败，保留已有缓存')
    INDEX.parent.mkdir(exist_ok=True,parents=True)
    with NamedTemporaryFile(dir=INDEX.parent, suffix='.tmp',delete=False) as f:
        temp = Path(f.name)
    try:
        db = sqlite3.connect(temp)
        try:
            with db, ZipFile(ARCHIVE) as archive:
                print('SR_LR package', archive.read('SR_LR.VERSION.txt').decode())
                _pyramid(db,archive)
            if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise ValueError('地形索引校验失败')
        finally:
            db.close()
        temp.replace(INDEX)
    finally:
        temp.unlink(missing_ok=True)
    print('Terrain cache:',INDEX)
