"""Embedded, explicitly user-extracted geography; never a formal GIS registration."""
from dataclasses import asdict, dataclass, replace
import hashlib
import json
import re
from uuid import UUID, uuid4

from shapely import union_all
from shapely.geometry import Polygon, MultiPolygon
from .historical import HistoricalRef
from .historical_registry import HistoricalMetadata
from .models import MapFeature
from .projection import project

SOURCE = 'User-assisted extraction from georeferenced user raster'
LICENSE = 'Original image rights retained; extraction grants no redistribution permission'
VERSION = 'WorldForge raster extraction 1'
MAPPING_SHA = hashlib.sha256(VERSION.encode()).hexdigest()


def geometry(feature):
    return union_all([Polygon(rings[0], rings[1:]) for rings in feature.polygons])


def fingerprint(features):
    return hashlib.sha256(json.dumps([asdict(f) for f in features], ensure_ascii=False,
                         sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()


def custom_reference(features, dataset_id, name, year):
    if features:
        bounds = union_all([geometry(f) for f in features]).bounds
    else: bounds = (-180., -90., 180., 90.)
    free=dataset_id.startswith('user-freehand-')
    return HistoricalRef('User freehand edits of source geography' if free else SOURCE, 'WorldForge freehand 1' if free else VERSION, fingerprint(features), 'user-polygons', dataset_id,
                         name, year, 'Source dataset licenses retained; user geometry edits' if free else LICENSE, tuple(bounds), 'OGC:CRS84', 'strict', hashlib.sha256(b'WorldForge freehand 1').hexdigest() if free else MAPPING_SHA)


def new_custom_project(name, year):
    from .project import Project
    key = 'user-extracted-' + str(uuid4())
    ref = custom_reference((), key, name, year)
    meta = HistoricalMetadata(key, name, year, 'user-extracted', 'user-polygons', SOURCE,
                              LICENSE, True, status='experimental',
                              coverage_note='用户从参考图片人工确认的局部轮廓，非完整历史GIS数据。')
    return Project(ref, geography_metadata=meta, custom_features=())


def validate_custom_features(features, ref):
    free=isinstance(ref,HistoricalRef) and ref.dataset_id.startswith('user-freehand-')
    if (not isinstance(ref, HistoricalRef) or not ref.dataset_id.startswith(('user-extracted-','user-freehand-'))
            or ref.source != ('User freehand edits of source geography' if free else SOURCE) or ref.version != ('WorldForge freehand 1' if free else VERSION) or ref.layer != 'user-polygons'):
        raise ValueError('用户提取图层的数据集声明无效')
    UUID(ref.dataset_id.removeprefix('user-freehand-' if free else 'user-extracted-'))
    if len(features) > 2000: raise ValueError('用户提取图层最多2000个地块')
    ids, shapes = set(), []
    vertices = 0
    for feature in features:
        prefix = f'hist:{ref.dataset_id}:'
        if (not isinstance(feature, MapFeature) or not feature.feature_id.startswith(prefix)
                or feature.feature_id in ids or not isinstance(feature.name, str)
                or not 1 <= len(feature.name.strip()) <= 120 or not feature.polygons):
            raise ValueError('用户历史地块ID、名称或面数据无效')
        UUID(feature.feature_id.removeprefix(prefix))
        for rings in feature.polygons:
            if not rings: raise ValueError('地块缺少外环')
            for ring in rings:
                if len(ring) < 4 or ring[0] != ring[-1]: raise ValueError('地块环未闭合')
                vertices += len(ring)
                if vertices > 500000: raise ValueError('提取地块总顶点过多')
                for x, y in ring:
                    if type(x) not in (int, float) or type(y) not in (int, float): raise ValueError('地块坐标类型无效')
                    project(x, y)
            polygon = Polygon(rings[0], rings[1:])
            if not polygon.is_valid or polygon.area <= 1e-12: raise ValueError('提取地块几何无效')
        provenance = feature.properties
        valid_free=(free and isinstance(provenance,dict) and provenance.get('manual_edit') is True
                    and isinstance(provenance.get('source_feature_id'),str) and isinstance(provenance.get('source_dataset'),dict))
        if free and not valid_free:raise ValueError('手绘地块缺少明确源数据和人工编辑标记')
        if not free and (not isinstance(provenance, dict) or provenance.get('manual_extraction') is not True
                or not re.fullmatch('[0-9a-f]{64}', str(provenance.get('image_sha256', '')))
                or type(provenance.get('year')) is not int or provenance['year'] != ref.year):
            raise ValueError('地块缺少人工提取和原图SHA256来源标记')
        shape = geometry(feature)
        if not MultiPolygon([Polygon(rings[0], rings[1:]) for rings in feature.polygons]).is_valid:
            raise ValueError('地块各部分发生自重叠')
        if any(shape.intersection(other).area > 1e-9 for other in shapes):
            raise ValueError('提取地块与已有地块发生面积重叠；请取消或重新识别')
        shapes.append(shape)
        ids.add(feature.feature_id)
    return ids


def feature_from_candidate(candidate, ref, layer, seeds, options, coefficients, name):
    parts = candidate.geography.geoms if candidate.geography.geom_type == 'MultiPolygon' else (candidate.geography,)
    polygons = tuple((tuple(part.exterior.coords), *(tuple(ring.coords) for ring in part.interiors)) for part in parts)
    provenance = {'manual_extraction': True, 'algorithm': VERSION, 'source_layer_id': layer.layer_id,
                  'image_sha256': layer.image_sha256, 'image_name': layer.name, 'year': layer.year,
                  'seeds': [list(seed) for seed in seeds], 'parameters': asdict(options),
                  'effective_pixel_to_scene': list(coefficients), 'warnings': list(candidate.warnings)}
    return MapFeature(f'hist:{ref.dataset_id}:{uuid4()}', name.strip(), polygons, provenance, 1,
                      ref.name, '', '')


@dataclass(frozen=True)
class UserDataset:
    reference: HistoricalRef
    metadata: HistoricalMetadata
    features: tuple


def user_dataset(project):
    return UserDataset(project.dataset, project.geography_metadata, project.custom_features)
