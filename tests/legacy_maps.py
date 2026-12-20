# Model fixtures for pre-1.0.1 projects. No raster recognition is required.
from pathlib import Path
from uuid import uuid4

from worldforge.custom_geography import custom_reference, SOURCE, LICENSE, VERSION
from worldforge.historical_registry import HistoricalMetadata
from worldforge.models import MapFeature
from worldforge.reference_view import read_reference_image, reference_transform
from worldforge.georeferencing import ReferenceLayer


def install_reference(window, path, year=1914):
    image, digest = read_reference_image(path)
    layer = ReferenceLayer(str(Path(path).resolve()), Path(path).stem, year,
                           image_sha256=digest, width=image.width(), height=image.height())
    window._apply_edit(window.editor.set_reference_layers([*window.editor.project.reference_layers, layer]))
    return layer


def new_custom_project(name, year):
    from worldforge.project import Project
    key = 'user-extracted-' + str(uuid4())
    ref = custom_reference((), key, name, year)
    meta = HistoricalMetadata(key, name, year, 'user-extracted', 'user-polygons', SOURCE,
                              LICENSE, True, status='experimental',
                              coverage_note='用户从参考图片人工确认的局部轮廓，非完整历史GIS数据。')
    return Project(ref, geography_metadata=meta, custom_features=())


def effective_coefficients(layer):
    transform = reference_transform(layer)
    return (transform.m11(), transform.m21(), transform.dx(),
            transform.m12(), transform.m22(), transform.dy())


def legacy_feature(shape, ref, layer, name):
    parts = shape.geoms if shape.geom_type == 'MultiPolygon' else (shape,)
    polygons = tuple((tuple(part.exterior.coords), *(tuple(ring.coords) for ring in part.interiors)) for part in parts)
    provenance = {'manual_extraction': True, 'algorithm': VERSION, 'source_layer_id': layer.layer_id,
                  'image_sha256': layer.image_sha256, 'image_name': layer.name, 'year': layer.year,
                  'seeds': [[20,140]], 'parameters': {},
                  'effective_pixel_to_scene': list(effective_coefficients(layer)), 'warnings': []}
    return MapFeature(f'hist:{ref.dataset_id}:{uuid4()}', name.strip(), polygons, provenance, 1,
                      ref.name, '', '')
