"""Validated GeoJSON Polygon/MultiPolygon loading, independent of Qt."""
import json
import hashlib
from dataclasses import dataclass
from collections import OrderedDict
_RECENT_VERIFIED=OrderedDict()

def recent_verified(path,sha256):
    return _RECENT_VERIFIED.get((str(Path(path).resolve()),sha256,1))
from pathlib import Path

from .models import MapFeature, Polygon
from .projection import project

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "ne_110m_admin_0_countries.geojson"
ADM1_PATH = DATA_PATH.with_name("ne_10m_admin_1_states_provinces.geojson")
ADM1_SHA256 = "22d0e3ad85eb3e27f17cabf8ba2d50e554fbc27a87796ff891d958185da62fb5"


class MapDataError(ValueError):
    pass


def _polygon(coordinates: list) -> Polygon:
    if not isinstance(coordinates, list) or not coordinates:
        raise MapDataError("Polygon must have an exterior ring")
    rings = []
    for ring in coordinates:
        if not isinstance(ring, list) or len(ring) < 4:
            raise MapDataError("A linear ring needs at least four positions")
        points = []
        for position in ring:
            if not isinstance(position, list) or len(position) < 2:
                raise MapDataError("Invalid longitude/latitude position")
            lon, lat = position[:2]
            if any(isinstance(v, bool) or not isinstance(v, (float, int)) for v in (lon, lat)):
                raise MapDataError("Coordinates must be numbers")
            project(lon, lat)  # validate; preserve geographic coordinates in model
            points.append((float(lon), float(lat)))
        if points[0] != points[-1]:
            raise MapDataError("GeoJSON linear rings must be closed")
        rings.append(tuple(points))
    return tuple(rings)


def load_geojson(path: Path = DATA_PATH, *, admin_level: int = 0) -> tuple[MapFeature, ...]:
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(document, dict) or document.get("type") != "FeatureCollection":
            raise MapDataError("Expected a GeoJSON FeatureCollection")
        if "crs" in document:
            crs_name = document["crs"].get("properties", {}).get("name", "")
            if crs_name not in ("urn:ogc:def:crs:OGC:1.3:CRS84", "EPSG:4326", "urn:ogc:def:crs:EPSG::4326"):
                raise MapDataError("Only WGS84 longitude/latitude is supported")
        raw_features = document.get("features")
        if not isinstance(raw_features, list) or not raw_features:
            raise MapDataError("FeatureCollection is empty or invalid")
        features, ids = [], set()
        for index, raw in enumerate(raw_features):
            if raw.get("type") != "Feature":
                raise MapDataError(f"Entry {index} is not a Feature")
            geometry = raw.get("geometry") or {}
            kind = geometry.get("type")
            if kind not in ("Polygon", "MultiPolygon"):
                raise MapDataError(f"Feature {index}: unsupported geometry {kind!r}")
            coords = geometry["coordinates"]
            polygons = [_polygon(coords)] if kind == "Polygon" else [_polygon(p) for p in coords]
            if not polygons:
                raise MapDataError(f"Feature {index}: empty geometry")
            props = raw.get("properties") or {}
            if admin_level == 1:
                source_id = props.get("adm1_code") or props.get("ne_id") or raw.get("id")
                if source_id is None or str(source_id).strip() in ("", "-1"):
                    raise MapDataError(f"Feature {index}: no stable ADM1 ID")
                feature_id = f"ne:adm1:{source_id}"
            else:
                source_id = raw.get("id", props.get("ADM0_A3", f"feature-{index}"))
                feature_id = str(source_id)
            if feature_id in ids:
                raise MapDataError(f"Duplicate feature ID: {feature_id}")
            ids.add(feature_id)
            name = str(props.get("name_zh") or props.get("name_en") or props.get("NAME_EN") or props.get("name") or props.get("ADMIN") or feature_id)
            features.append(MapFeature(feature_id, name, tuple(polygons), props, admin_level,
                str(props.get("admin") or props.get("ADMIN") or ""),
                str(props.get("adm0_a3") or props.get("ADM0_A3") or ""), str(source_id)))
        return tuple(features)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        raise MapDataError(f"Cannot load {path}: {exc}") from exc


class GeoJSONSource:
    def __init__(self, path: Path = DATA_PATH, admin_level: int = 0, expected_sha256: str | None = None):
        self.path, self.admin_level = path, admin_level
        self.expected_sha256 = expected_sha256

    def load(self) -> tuple[MapFeature, ...]:
        try:
            with self.path.open('rb') as f:before=hashlib.file_digest(f,'sha256').hexdigest()
            if self.expected_sha256 and before!=self.expected_sha256:raise MapDataError(f'SHA256 mismatch: {self.path}')
            features=load_geojson(self.path,admin_level=self.admin_level)
            with self.path.open('rb') as f:after=hashlib.file_digest(f,'sha256').hexdigest()
            if before!=after:raise MapDataError('GeoJSON changed while reading')
            self.verified_load=_VerifiedLoad(str(self.path.resolve()),after,features,self.admin_level)
            key=(self.verified_load.path,after,self.admin_level)
            _RECENT_VERIFIED[key]=self.verified_load;_RECENT_VERIFIED.move_to_end(key)
            while len(_RECENT_VERIFIED)>2:_RECENT_VERIFIED.popitem(last=False)
            return features
        except OSError as exc:raise MapDataError(f'Cannot read {self.path}: {exc}') from exc

@dataclass(frozen=True)
class _VerifiedLoad:
    path:str
    sha256:str
    features:tuple
    admin_level:int
