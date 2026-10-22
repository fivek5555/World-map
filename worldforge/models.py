"""Qt-independent geography and extension contracts."""
from dataclasses import dataclass
from typing import Any, Mapping, Protocol

Point = tuple[float, float]
Ring = tuple[Point, ...]
Polygon = tuple[Ring, ...]  # exterior first, followed by holes


@dataclass(frozen=True)
class MapFeature:
    feature_id: str
    name: str
    polygons: tuple[Polygon, ...]
    properties: Mapping[str, Any]
    admin_level: int = 0
    country_name: str = ""
    country_code: str = ""
    source_feature_id: str = ""


class FeatureSource(Protocol):
    """Future admin-1 sources can implement the same loading contract."""

    def load(self) -> tuple[MapFeature, ...]: ...


class FeatureStyle(Protocol):
    """Resolve colors by feature ID; ownership lives in the separate Project."""

    def fill_color(self, feature: MapFeature) -> str: ...
