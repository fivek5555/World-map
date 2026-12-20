"""Offline Natural Earth bathymetry. Depth is interpolated for display only."""
from hashlib import sha256

from .hydro_data import ROOT, LAND, LAKES, SOURCES
from .raster_data import build_index, open_index
from .static_tiles import BLEED
from .tile_engine import TILE_SIZE

URL = 'https://naturalearth.s3.amazonaws.com/10m_physical/ne_10m_bathymetry_all.zip'
SHA256 = '9c5ea31402e5eb322a49f56136bfdc2732ab4e60c85720a4f83606f08088e5c2'
ARCHIVE = ROOT / 'data' / 'ocean' / 'ne_10m_bathymetry_all.zip'
MAX_Z = 3
HEIGHT = TILE_SIZE << MAX_Z
WIDTH = 2 * HEIGHT
DEPTHS = (0, 200, 1000, 2000, 3000, 4000, 5000, 6000, 7000, 8000, 9000, 10000)
# Control points at actual depth thresholds, plus a terminal deep-trench shade.
COLORS = ('607F94', '536F85', '4F6980', '4C657D', '4A627A', '465F76',
          '40596F', '3E566C', '3D546A', '3C5369', '3B5268', '3B5268', '3B5268')
_CONFIG = (SHA256, SOURCES[LAND], SOURCES[LAKES], DEPTHS, COLORS, MAX_Z, TILE_SIZE, BLEED)
VERSION = 'ocean-plate-carree-v1-' + sha256(repr(_CONFIG).encode()).hexdigest()[:20]
from .runtime import index
INDEX = index(VERSION + '.sqlite')


def connect():
    return open_index(INDEX, VERSION)


def _points(coords, scale=1):
    import numpy as np
    xy = (np.asarray(coords)[:, :2] - [-180, 90]) * [1, -1]
    return np.rint((xy * (HEIGHT * scale / 180) - .5) * 16).astype(np.int32)


def _ranks(archive):
    """Paint each feature separately so nested holes and islands survive."""
    from io import BytesIO
    import cv2
    import numpy as np
    import shapefile
    from pyproj import CRS

    rank = np.zeros((HEIGHT, WIDTH), np.uint8)
    for i, (letter, depth) in enumerate(zip('LKJIHGFEDCBA', DEPTHS, strict=True), 1):
        name = f'ne_10m_bathymetry_{letter}_{depth}'
        if (archive.read(name + '.VERSION.txt').strip() != b'4.1.0' or
                CRS.from_wkt(archive.read(name + '.prj').decode()).to_epsg() != 4326):
            raise ValueError(f'等深面版本或坐标系不符 {name}')
        with shapefile.Reader(shp=BytesIO(archive.read(name + '.shp')),
                              dbf=BytesIO(archive.read(name + '.dbf'))) as features:
            for feature in features.iterShapeRecords():
                shape = feature.shape
                if feature.record['depth'] != depth or shape.shapeType != shapefile.POLYGON:
                    raise ValueError(f'等深面属性不符 {name}')
                points = _points(shape.points)
                parts = list(shape.parts) + [len(points)]
                rings = [points[a:b] for a,b in zip(parts, parts[1:])]
                cv2.fillPoly(rank, rings, i, shift=4)
        if depth == 0:
            footprint = rank != 0
    # Generalization can push a deeper polygon outside the 0 m footprint.
    rank[~footprint] = 0
    return rank


def _ocean_mask(rank):
    """Intersect the 0 m footprint with ocean outside land and inland water."""
    import cv2
    import numpy as np
    from .hydro_data import _features, _parts

    # Exterior land rings also exclude the Caspian, a hole in Eurasia.
    blocked = np.zeros((HEIGHT*2, WIDTH*2), np.uint8)
    for name in (LAND, LAKES):
        for props, geom in _features(name):
            if props.get('featurecla') == 'Null island':
                continue
            for poly in _parts(geom, 'Polygon'):
                cv2.fillPoly(blocked, [_points(poly.exterior.coords, 2)], 255, shift=4)
    mask = cv2.resize(blocked, (WIDTH, HEIGHT), interpolation=cv2.INTER_AREA)
    del blocked
    mask = 255 - mask
    mask[rank == 0] = 0
    rank[mask < 128] = 0
    return mask


# A bounded distance field allows identical results across band boundaries.
# Longitude wraps, polar edges are extended independently.
REACH = 112
HALO = REACH + 40


def _tones(ranks):
    import cv2
    import numpy as np

    def distance(inside):
        d = cv2.distanceTransform(inside.view(np.uint8), cv2.DIST_L2, 5)
        return np.clip(d - .5, 0, REACH, out=d)

    # Within a depth interval interpolate between its two *real* contours.
    # On the shelf those are the coast and the 200 m edge, not a coast buffer.
    tone = np.zeros(ranks.shape, np.float32)
    for i in range(1, len(DEPTHS)+1):
        select = ranks == i
        if not select.any():
            continue
        a = distance(ranks >= i)[select]
        b = distance(ranks <= i)[select]
        tone[select] = (i-1) + a / (a+b)

    # Normalize by ocean coverage to avoid inventing light fringes along land.
    wet = (ranks != 0).astype(np.float32)
    def smooth(sigma):
        num = cv2.GaussianBlur(tone, (0,0), sigma)
        den = cv2.GaussianBlur(wet, (0,0), sigma)
        return cv2.divide(num, np.maximum(den, 1e-6))

    return .68 * smooth(2.3) + .32 * smooth(8.0)


def _ocean_bands(archive):
    import numpy as np

    ranks = _ranks(archive)
    mask = _ocean_mask(ranks)
    colors = np.array([list(bytes.fromhex(c)) for c in COLORS], np.float32)
    indices = np.arange(-HALO, WIDTH+HALO) % WIDTH
    for top in range(0, HEIGHT, TILE_SIZE):
        rows = np.arange(top-HALO, top+TILE_SIZE+HALO).clip(0, HEIGHT-1)
        block = ranks[np.ix_(rows, indices)]
        field = _tones(block)[HALO:-HALO, HALO:-HALO]
        coverage = mask[top:top+TILE_SIZE]
        pixels = np.empty((*field.shape, 4), np.uint8)
        pixels[:,:,3] = coverage
        for c in range(3):
            value = np.interp(field, np.arange(len(colors)), colors[:,c])
            pixels[:,:,c] = np.rint(value * (coverage/255.))
        yield pixels, coverage


def prepare_ocean():
    build_index(ARCHIVE, INDEX, VERSION, SHA256, MAX_Z, _ocean_bands)
