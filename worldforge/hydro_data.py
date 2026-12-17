"""Build a local, read-only spatial index for Natural Earth WGS84 water features.

Only scripts/download_data.py runs the GEOS work. No project geometry enters
this pipeline. Paths in the index use scene XY (longitude, -latitude).
"""
from hashlib import sha256
from pathlib import Path
import sqlite3

from PySide6.QtCore import QByteArray, QDataStream, QIODevice, Qt
from PySide6.QtGui import QPainterPath

ROOT = Path(__file__).resolve().parents[1]
RIVERS = 'ne_10m_rivers_lake_centerlines.geojson'
LAKES = 'ne_10m_lakes.geojson'
LAND = 'ne_10m_land.geojson'
SOURCES = {
    RIVERS: 'bb854a900ecbd3b408df46d5e16e3e0f974ba55993f9d8b5c26e855273c0905a',
    LAKES: '2d036f53dedec578001c5c30c2959ee7d4eebc1306900fa4367c49929ec8f2d9',
    LAND: '1ac90796408bc6ad6911d69448485d3c4dbf2190370080368a09976e1c9f7416',
}
# Maximum rank for rivers, lakes. LOD depends on visible longitude, not DPI.
RANKS = ((1, 1), (3, 3), (5, 5), (7, 7), (10, 9))
TOLERANCES = (.045, .021, .009, .003, 0.)
VERSION = 'plate-carree-v1-' + sha256(''.join(SOURCES.values()).encode()).hexdigest()[:20]
INDEX = ROOT / 'work' / 'cache' / ('hydro-' + VERSION + '.sqlite')


def level_for(span):
    return sum(span <= threshold + 1e-9 for threshold in (190., 120., 55., 22.))


def _path_data(geom):
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.OddEvenFill)
    polygon = geom.geom_type == 'Polygon'
    for line in ([geom.exterior, *geom.interiors] if polygon else [geom]):
        coords = iter(line.coords)
        x, y = next(coords)[:2]
        path.moveTo(x, -y)
        for x, y, *_ in coords:
            path.lineTo(x, -y)
        if polygon:
            path.closeSubpath()
    data = QByteArray()
    stream = QDataStream(data, QIODevice.OpenModeFlag.WriteOnly)
    stream.setVersion(QDataStream.Version.Qt_6_0)
    stream << path
    return bytes(data)


def read_path(blob):
    stream = QDataStream(QByteArray(blob))
    stream.setVersion(QDataStream.Version.Qt_6_0)
    path = QPainterPath()
    stream >> path
    if stream.status() != QDataStream.Status.Ok:
        raise ValueError('水系缓存损坏，请重新运行 scripts/download_data.py')
    return path


def _parts(geom, kind):
    if geom.is_empty:
        return
    if geom.geom_type == kind:
        yield geom
    elif hasattr(geom, 'geoms'):
        for part in geom.geoms:
            yield from _parts(part, kind)


def _features(filename):
    import json
    import shapely as sh
    raw = (ROOT / 'data' / filename).read_bytes()
    if sha256(raw).hexdigest() != SOURCES[filename]:
        raise ValueError(f'水系原始数据校验失败 {filename}')
    for f in json.loads(raw)['features']:
        geom = sh.geometry.shape(f['geometry'])
        if not geom.is_valid:
            geom = sh.make_valid(geom)
        yield f['properties'], geom


def _build(db):
    import shapely as sh
    db.executescript("""
        CREATE VIRTUAL TABLE lakes USING rtree(id, west, east, south, north);
        CREATE VIRTUAL TABLE rivers USING rtree(id, west, east, south, north);
        CREATE TABLE water(id INTEGER PRIMARY KEY, rank INTEGER, until_level INTEGER,
                           p0 BLOB, p1 BLOB, p2 BLOB, p3 BLOB, p4 BLOB);
    """)

    def store(kind, rank, geom, until_level=len(RANKS)):
        # Simplify whole lines/rings before tiling. Preserve islands and endpoints.
        blobs = []
        for level, eps in enumerate(TOLERANCES):
            max_river, max_lake = RANKS[level]
            if rank > (max_lake if kind == 'lakes' else max_river):
                blobs.append(None)
                continue
            simple = geom.simplify(eps, preserve_topology=True) if eps else geom
            if kind == 'lakes' and len(simple.interiors) != len(geom.interiors):
                simple = geom
            blobs.append(_path_data(simple))
        row = db.execute('INSERT INTO water VALUES(NULL,?,?,?,?,?,?,?)',
                         (rank, until_level, *blobs))
        x0, y0, x1, y1 = geom.bounds
        db.execute(f'INSERT INTO {kind} VALUES(?,?,?,?,?)', (row.lastrowid,x0,x1,y0,y1))

    land = [poly for props, geom in _features(LAND) if props['featurecla'] != 'Null island'
            for poly in _parts(geom, 'Polygon')]
    coast = sh.STRtree(land)
    # The Caspian Sea is an interior ring of the Eurasian landmass in this release.
    seed = sh.Point(51, 42)
    sea = next(sh.Polygon(ring) for poly in land for ring in poly.interiors
               if sh.Polygon(ring).contains(seed))
    islands = [land[i] for i in coast.query(sea, predicate='contains')]
    sea = sea.difference(sh.union_all(islands))
    lakes = [(0, sea)]
    for props, geom in _features(LAKES):
        lakes.extend((int(props['scalerank']), poly) for poly in _parts(geom, 'Polygon'))
    for rank, poly in lakes:
        store('lakes', rank, poly)
    water = sh.STRtree([g for _,g in lakes])
    print('Lake polygons:', len(lakes), 'Caspian islands:', len(islands), flush=True)

    # Clip against only local coastline fragments, including estuaries. The source
    # includes connectors across reservoirs. Keep submerged sections only
    # below the lake's visibility threshold so a hidden reservoir cannot
    # leave a gap in a visible river. No tile boundary cuts source geometry.
    for props, geom in _features(RIVERS):
        rank = int(props['scalerank'])
        x0,y0,x1,y1 = geom.bounds
        fragments = [sh.clip_by_rect(land[i],x0-.01,y0-.01,x1+.01,y1+.01)
                     for i in coast.query(geom)]
        mask = sh.union_all([g if g.is_valid else sh.make_valid(g)
                             for g in fragments if not g.is_empty])
        river = geom.intersection(mask)
        hits = water.query(river, predicate='intersects')
        for i in sorted(hits, key=lambda idx: lakes[idx][0]):
            lake_rank, lake = lakes[i]
            first_lake = next(j for j, (_,limit) in enumerate(RANKS) if limit >= lake_rank)
            if first_lake and rank <= RANKS[first_lake-1][0]:
                for part in _parts(river.intersection(lake), 'LineString'):
                    if part.length > 1e-7:
                        store('rivers', rank, part, until_level=first_lake)
            river = river.difference(lake)
        for part in _parts(river, 'LineString'):
            if part.length > 1e-7:
                store('rivers', rank, part)
    print('Indexed water parts:', db.execute('SELECT count(*) FROM water').fetchone()[0])


def prepare_hydrography():
    import os
    from tempfile import NamedTemporaryFile
    INDEX.parent.mkdir(exist_ok=True, parents=True)
    with NamedTemporaryFile(dir=INDEX.parent, suffix='.tmp', delete=False) as tmp:
        target = Path(tmp.name)
    try:
        db = sqlite3.connect(target)
        try:
            with db:
                _build(db)
            if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise ValueError('水系索引校验失败')
        finally:
            db.close()
        os.replace(target, INDEX)
    finally:
        target.unlink(missing_ok=True)
    print('Hydrography index:', INDEX)


def query(db, rect, kind, level, *, exact=False):
    """Query only visible features, selecting full curves for print output."""
    if kind not in ('rivers','lakes') or level not in range(len(RANKS)):
        raise ValueError('无效的水系图层或精度等级')
    column = 'p4' if exact else f'p{level}'
    sql = f"""SELECT w.rank,w.{column} FROM {kind} b CROSS JOIN water w
              WHERE b.west<=? AND b.east>=? AND b.south<=? AND b.north>=?
              AND w.id=b.id AND w.until_level>? AND w.rank<=? ORDER BY w.rank DESC,w.id"""
    max_river, max_lake = RANKS[level]
    limit = max_lake if kind == 'lakes' else max_river
    args = (rect.right(), rect.left(), -rect.top(), -rect.bottom(), level, limit)
    for rank, blob in db.execute(sql, args):
        yield rank, read_path(blob)
