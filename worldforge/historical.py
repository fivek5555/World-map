"""Versioned local historical geography. No Qt or ownership state.

Manifests reference original files; coordinates are transformed only in memory.
Unknown CRS, missing provenance, duplicate identifiers and invalid geometry fail closed.
"""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import quote

from pyproj import CRS, Transformer
from shapely import STRtree, make_valid, union_all
from shapely.affinity import translate
from shapely.geometry import Polygon, MultiPolygon, box, shape
from shapely import transform

from .loader import MapDataError
from .models import MapFeature
from .historical_registry import HistoricalMetadata, ALIASES


@dataclass(frozen=True)
class HistoricalRef:
    source: str
    version: str
    sha256: str
    layer: str
    dataset_id: str
    name: str
    year: int
    license: str
    bounds: tuple[float, float, float, float]
    crs: str
    geometry_policy: str = 'strict'
    mapping_sha256: str = ''


@dataclass(frozen=True)
class HistoricalDataset:
    reference: HistoricalRef
    features: tuple[MapFeature, ...]
    manifest_path: Path
    source_paths: tuple[Path, ...]
    report: dict
    metadata: HistoricalMetadata


def file_digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def source_files(path):
    path = Path(path)
    if path.suffix.lower() != '.shp':
        return (path,)
    required = tuple(path.with_suffix(ext) for ext in ('.shp', '.shx', '.dbf', '.prj'))
    if any(not p.is_file() for p in required):
        raise MapDataError('Shapefile 必须包含同名 .shp/.shx/.dbf/.prj 文件')
    return required + tuple(p for ext in ('.cpg',) if (p := path.with_suffix(ext)).exists())


def source_digest(path):
    files = source_files(path)
    if len(files) == 1:
        return file_digest(files[0])
    # Include every component and its suffix; independent of directory and basename.
    return hashlib.sha256(json.dumps([(p.suffix.lower(), file_digest(p)) for p in files],
                                    separators=(',', ':')).encode()).hexdigest()


def _parts(geometry):
    if geometry.geom_type == 'Polygon':
        return [geometry]
    if geometry.geom_type in {'MultiPolygon', 'GeometryCollection'}:
        return [p for g in geometry.geoms for p in _parts(g)]
    return []


def _dateline(geometry, repair=False):
    """Unwrap short edges, align holes, cut at 180, wrap complete polygon pieces."""
    def unwrap(coords, anchor=None):
        result = []
        for x, y, *_ in coords:
            if result:
                while x-result[-1][0] > 180: x -= 360
                while x-result[-1][0] < -180: x += 360
            result.append((x, y))
        if anchor is not None:
            shift = round((anchor-result[0][0])/360)*360
            result = [(x+shift, y) for x, y in result]
        return result
    pieces = []
    for polygon in _parts(geometry):
        outer = unwrap(polygon.exterior.coords)
        holes = [unwrap(r.coords, outer[0][0]) for r in polygon.interiors]
        unwrapped = Polygon(outer, holes)
        if not unwrapped.is_valid:
            if not repair:
                raise MapDataError('历史多边形拓扑无效；须明确使用 geometry_policy=make_valid 才允许派生几何修复')
            unwrapped = make_valid(unwrapped)
        left, _, right, _ = unwrapped.bounds
        for band in range(int((left+180)//360), int((right+180)//360)+1):
            clipped = unwrapped.intersection(box(-180+band*360, -90, 180+band*360, 90))
            pieces.extend(translate(p, xoff=-band*360) for p in _parts(clipped) if p.area > 0)
    if not pieces:
        raise MapDataError('历史多边形为空')
    return MultiPolygon(pieces) if len(pieces) > 1 else pieces[0]


def feature_geometry(feature):
    polygons = [make_valid(Polygon(p[0], p[1:])) for p in feature.polygons]
    return union_all(polygons)


def coverage_report(features, reference_features=None):
    """Area units are square degrees, diagnostics only, never claim historical truth.

    Gaps only have meaning against a supplied, independently sourced coverage mask.
    Modern comparisons report differences, not corrections to historical borders.
    """
    geoms = [feature_geometry(f) for f in features]
    tree = STRtree(geoms)
    overlaps = []
    for i, geom in enumerate(geoms):
        for j in tree.query(geom, predicate='intersects'):
            if j > i:
                area = geom.intersection(geoms[j]).area
                if area > 1e-9:
                    overlaps.append({'a': features[i].feature_id, 'b': features[j].feature_id, 'area_deg2': area})
    merged = union_all(geoms)
    report = {'feature_count': len(features), 'bounds': list(merged.bounds),
              'overlaps': overlaps, 'internal_holes': sum(len(p.interiors) for p in _parts(merged)),
              'gap_status': '未知：未提供可信覆盖掩膜；内环可能为湖泊或飞地，不自动填补'}
    if reference_features is not None:
        reference = union_all([feature_geometry(f) for f in reference_features])
        report['comparison'] = {'intersection_deg2': merged.intersection(reference).area,
                                'reference_only_deg2': reference.difference(merged).area,
                                'dataset_only_deg2': merged.difference(reference).area,
                                'note': '两个来源的覆盖差异，不代表应修复的历史缺口'}
    return report


def load_historical(manifest_path):
    try:
        return _load_historical(Path(manifest_path).resolve())
    except MapDataError:
        raise
    except Exception as exc:
        raise MapDataError(f'历史数据加载失败：{exc}') from exc


def _load_historical(manifest_path):
    metadata = json.loads(manifest_path.read_text(encoding='utf-8-sig'))
    required = {'dataset_id', 'name', 'year', 'source', 'license', 'version', 'sha256',
                'file', 'id_field', 'name_field', 'level'}
    if not isinstance(metadata, dict) or not required <= metadata.keys():
        raise MapDataError('历史数据清单缺少来源、许可、版本、字段或 SHA256')
    for key in required-{'year'}:
        if not isinstance(metadata[key], str) or not metadata[key].strip():
            raise MapDataError(f'历史数据清单字段无效：{key}')
    if type(metadata['year']) is not int or not -10000 <= metadata['year'] <= 10000:
        raise MapDataError('历史数据年份无效')
    descriptor = HistoricalMetadata.from_dict(metadata, legacy=True)
    if descriptor.admin_level != ALIASES.get(metadata['level'], metadata['level']):
        raise MapDataError('清单 admin_level 与旧版 level 不一致')
    namespace = metadata['dataset_id']
    if not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,100}', namespace):
        raise MapDataError('数据集 ID 只能包含小写字母、数字、点、下划线和连字符')
    policy = metadata.get('geometry_policy', 'strict')
    if policy not in {'strict', 'make_valid'}:
        raise MapDataError('未知的历史几何处理策略')
    path = (manifest_path.parent / metadata['file']).resolve()
    digest = source_digest(path)
    if digest != metadata['sha256']:
        raise MapDataError('历史数据 SHA256 不匹配；未加载修改过或不完整的文件')
    if path.suffix.lower() == '.shp':
        import shapefile
        crs = CRS.from_wkt(path.with_suffix('.prj').read_text(encoding='utf-8-sig'))
        if metadata.get('crs') and not crs.equals(CRS.from_user_input(metadata['crs']), ignore_axis_order=True):
            raise MapDataError('清单 CRS 与 Shapefile .prj 不一致')
        encoding = metadata.get('encoding')
        if not encoding and path.with_suffix('.cpg').exists():
            encoding = path.with_suffix('.cpg').read_text().strip()
        with shapefile.Reader(str(path), encoding=encoding or 'utf-8') as reader:
            records = [(sr.record.as_dict(), sr.shape.__geo_interface__, None) for sr in reader.iterShapeRecords()]
    elif path.suffix.lower() in {'.json', '.geojson'}:
        raw = json.loads(path.read_text(encoding='utf-8-sig'))
        if raw.get('type') != 'FeatureCollection' or not isinstance(raw.get('features'), list):
            raise MapDataError('历史 GeoJSON 必须是 FeatureCollection')
        declared = raw.get('crs', {}).get('properties', {}).get('name')
        if 'crs' in raw and (raw['crs'].get('type') != 'name' or not isinstance(declared, str) or not declared):
            raise MapDataError('GeoJSON CRS 声明无效；不支持外部链接 CRS')
        crs = CRS.from_user_input(declared or metadata.get('crs', 'OGC:CRS84'))
        if declared and metadata.get('crs') and not crs.equals(CRS.from_user_input(metadata['crs']), ignore_axis_order=True):
            raise MapDataError('GeoJSON CRS 与清单不一致')
        records = [(f.get('properties') or {}, f.get('geometry'), f.get('id')) for f in raw['features']]
    else:
        raise MapDataError('仅支持 GeoJSON 或本地解压的 Shapefile')
    if not (crs.is_projected or crs.is_geographic) or len(crs.axis_info) != 2:
        raise MapDataError('仅支持明确的二维地理或投影 CRS')
    converter = Transformer.from_crs(crs, 'EPSG:4326', always_xy=True, allow_ballpark=False)
    features = []
    seen = set()
    repaired = []
    for props, geometry, raw_id in records:
        source_id = raw_id if metadata['id_field'] == '$id' else props.get(metadata['id_field'])
        if isinstance(source_id, bool) or not isinstance(source_id, (str, int)) or str(source_id).strip() == '':
            raise MapDataError('历史要素缺少稳定 ID；不会使用行号代替')
        fid = f"hist:{namespace}:{quote(str(source_id), safe='')}"
        if fid in seen:
            raise MapDataError(f'历史要素 ID 重复：{fid}')
        seen.add(fid)
        if not isinstance(geometry, dict) or geometry.get('type') not in {'Polygon', 'MultiPolygon'}:
            raise MapDataError('历史要素必须是 Polygon/MultiPolygon')
        coordinates = geometry.get('coordinates')
        groups = [coordinates] if geometry['type'] == 'Polygon' else coordinates
        if not isinstance(groups, (list, tuple)) or not groups:
            raise MapDataError('历史多边形坐标为空')
        for polygon in groups:
            if not isinstance(polygon, (list, tuple)) or not polygon:
                raise MapDataError('历史多边形缺少外环')
            for ring in polygon:
                if not isinstance(ring, (list, tuple)) or len(ring) < 4 or ring[0] != ring[-1]:
                    raise MapDataError('历史多边形环必须至少四个位置且显式闭合')
                for point in ring:
                    if (not isinstance(point, (list, tuple)) or len(point) < 2
                            or any(type(v) not in (int,float) or not __import__('math').isfinite(v) for v in point[:2])):
                        raise MapDataError('历史多边形包含无效坐标')
        geom = shape(geometry)
        if geom.geom_type not in {'Polygon', 'MultiPolygon'} or geom.is_empty:
            raise MapDataError('历史要素必须是非空 Polygon/MultiPolygon')
        geom = transform(geom, lambda x, y: converter.transform(x, y, errcheck=True), interleaved=False)
        bounds = geom.bounds
        if not all(__import__('math').isfinite(v) for v in bounds) or bounds[0] < -180 or bounds[2] > 180 or bounds[1] < -90 or bounds[3] > 90:
            raise MapDataError('转换后的坐标超出 WGS84 范围')
        # Record repairs explicitly; original files and source hashes stay unchanged.
        raw_invalid = not geom.is_valid
        geom = _dateline(geom, repair=policy == 'make_valid')
        if raw_invalid:
            if policy == 'strict' and not geom.is_valid:
                raise MapDataError('历史 MultiPolygon 拓扑无效')
            if policy == 'make_valid':
                geom = make_valid(geom)
                repaired.append(fid)
        polygons = tuple(tuple(tuple((float(x), float(y)) for x, y, *_ in ring.coords)
                               for ring in (p.exterior, *p.interiors)) for p in _parts(geom))
        if not polygons:
            raise MapDataError('历史要素修复后没有可用面，未创建虚假地块')
        name = props.get(metadata['name_field'])
        if not isinstance(name, str) or not name.strip():
            raise MapDataError('历史要素缺少名称')
        level = {'state': 1, 'province': 2, 'provinces': 2,
                 'district': 3, 'districts': 3, 'empire-outline': 0}.get(metadata['level'], 1)
        features.append(MapFeature(fid, name, polygons, dict(props), level,
                                   str(props.get(metadata.get('parent_field', ''), metadata.get('country_name', metadata['name']))),
                                   '', str(source_id)))
    if not features:
        raise MapDataError('历史数据集为空')
    report = coverage_report(tuple(features))
    report['geometry_policy'] = policy
    report['repaired_feature_ids'] = repaired
    mapping = {key: metadata.get(key) for key in ('id_field', 'name_field', 'parent_field',
                                                'country_name', 'encoding')}
    mapping.update(crs=crs.to_wkt(), geometry_policy=policy, pipeline_version=1)
    mapping_sha = hashlib.sha256(json.dumps(mapping,sort_keys=True,separators=(',',':'),
                                           ensure_ascii=False).encode()).hexdigest()
    ref = HistoricalRef(metadata['source'], metadata['version'], digest, metadata['level'],
                        namespace, metadata['name'], metadata['year'], metadata['license'],
                        tuple(report['bounds']), crs.to_string(), policy, mapping_sha)
    return HistoricalDataset(ref, tuple(features), manifest_path, source_files(path), report, descriptor)
