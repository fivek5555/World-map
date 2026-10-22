"""Plate carree: degrees as scene units, north upwards (Qt y down)."""
from math import isfinite


def project(longitude: float, latitude: float) -> tuple[float, float]:
    if not (isfinite(longitude) and isfinite(latitude)):
        raise ValueError("Coordinates must be finite")
    if not (-180 <= longitude <= 180 and -90 <= latitude <= 90):
        raise ValueError("Expected WGS84 longitude/latitude in degrees")
    return longitude, -latitude
