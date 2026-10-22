"""Qt-free raster references and affine least-squares registration in scene degrees."""
from dataclasses import dataclass, field
from math import hypot, isfinite, sqrt
from uuid import uuid4

from .projection import project


@dataclass(frozen=True)
class ControlPoint:
    pixel_x: float
    pixel_y: float
    longitude: float
    latitude: float


@dataclass(frozen=True)
class AffineFit:
    # x = a*u + b*v + c; y = d*u + e*v + f; scene y points south.
    coefficients: tuple[float, ...]
    residuals: tuple[float, ...]
    rms: float

    def map(self, u, v):
        a, b, c, d, e, f = self.coefficients
        return a*u + b*v + c, d*u + e*v + f


def fit_affine(points):
    """Normalized QR fit, without adding a scientific-stack runtime dependency."""
    points = tuple(points)
    if len(points) < 3:
        raise ValueError('至少需要3组不共线控制点；推荐4组以上')
    for point in points:
        if any(type(v) not in (int, float) or not isfinite(v) for v in
               (point.pixel_x, point.pixel_y, point.longitude, point.latitude)):
            raise ValueError('控制点必须是有限数值')
        if max(abs(point.pixel_x), abs(point.pixel_y)) > 1e12:
            raise ValueError('图片像素坐标过大')
        project(point.longitude, point.latitude)
    n = len(points)
    cx = sum(p.pixel_x for p in points)/n
    cy = sum(p.pixel_y for p in points)/n
    spread = sqrt(sum((p.pixel_x-cx)**2+(p.pixel_y-cy)**2 for p in points)/n)
    if spread < 1e-10:
        raise ValueError('图片控制点重复或过于集中')
    columns = [[(p.pixel_x-cx)/spread for p in points],
               [(p.pixel_y-cy)/spread for p in points], [1.0]*n]
    q, r = [], [[0.0]*3 for _ in range(3)]
    for j, column in enumerate(columns):
        vector = column[:]
        for i in range(j):
            r[i][j] = sum(a*b for a, b in zip(q[i], vector))
            vector = [a-r[i][j]*b for a, b in zip(vector, q[i])]
        r[j][j] = sqrt(sum(v*v for v in vector))
        if r[j][j] < 1e-8*sqrt(n):
            raise ValueError('图片控制点共线或接近共线，请分散到地图各处')
        q.append([v/r[j][j] for v in vector])

    def solve(values):
        rhs = [sum(a*b for a, b in zip(column, values)) for column in q]
        result = [0.0]*3
        for i in (2, 1, 0):
            result[i] = (rhs[i]-sum(r[i][j]*result[j] for j in range(i+1, 3)))/r[i][i]
        a, b = result[0]/spread, result[1]/spread
        return a, b, result[2]-a*cx-b*cy

    coefficients = solve([p.longitude for p in points]) + solve([-p.latitude for p in points])
    a, b, _, d, e, _ = coefficients
    if abs(a*e-b*d) <= 1e-10 * max(a*a+b*b+d*d+e*e, 1e-30):
        raise ValueError('地理控制点共线或变换退化')
    fit = AffineFit(coefficients, (), 0.0)
    residuals = tuple(hypot(fit.map(p.pixel_x, p.pixel_y)[0]-p.longitude,
                            fit.map(p.pixel_x, p.pixel_y)[1]+p.latitude) for p in points)
    return AffineFit(coefficients, residuals, sqrt(sum(v*v for v in residuals)/n))


@dataclass(frozen=True)
class ReferenceLayer:
    image_path: str
    name: str
    year: int = 1914
    layer_id: str = field(default_factory=lambda: str(uuid4()))
    image_sha256: str = ''
    width: int = 0
    height: int = 0
    control_points: tuple[ControlPoint, ...] = ()
    transform: tuple[float, ...] | None = None
    opacity: float = 0.5
    visible: bool = True
    stack: str = 'above'  # above political boundaries or below editable territories
    adjustment: tuple[float, ...] = (0.0, 0.0, 0.0, 1.0)  # scene dx/dy, degrees, scale


def validate_reference(layer):
    import re
    from uuid import UUID
    if not isinstance(layer, ReferenceLayer):
        raise ValueError('参考图层类型无效')
    if (len(layer.adjustment) != 4 or any(type(v) not in (int, float) or not isfinite(v) for v in layer.adjustment)
            or not .01 <= layer.adjustment[3] <= 100 or max(abs(v) for v in layer.adjustment[:3]) > 1000000):
        raise ValueError('参考图层微调参数无效')
    if not isinstance(layer.layer_id, str) or str(UUID(layer.layer_id)) != layer.layer_id:
        raise ValueError('参考图层 ID 无效')
    if (not isinstance(layer.image_path, str) or not layer.image_path.strip() or '\0' in layer.image_path
            or not isinstance(layer.name, str) or not 1 <= len(layer.name.strip()) <= 120):
        raise ValueError('参考图片路径或名称无效')
    if type(layer.year) is not int or not -10000 <= layer.year <= 10000:
        raise ValueError('参考年份无效')
    if not isinstance(layer.image_sha256, str) or not re.fullmatch('[0-9a-f]{64}', layer.image_sha256):
        raise ValueError('参考图片 SHA256 无效')
    if any(type(v) is not int or not 1 <= v <= 100000 for v in (layer.width, layer.height)):
        raise ValueError('参考图片尺寸无效')
    if (type(layer.opacity) not in (int, float) or not isfinite(layer.opacity) or not 0 <= layer.opacity <= 1
            or type(layer.visible) is not bool or layer.stack not in {'above', 'below'}):
        raise ValueError('参考图层显示参数无效')
    if len(layer.control_points) > 1000:
        raise ValueError('控制点过多（最多1000组）')
    for p in layer.control_points:
        if not isinstance(p, ControlPoint) or any(type(v) not in (int, float) or not isfinite(v)
               for v in (p.pixel_x, p.pixel_y, p.longitude, p.latitude)):
            raise ValueError('控制点无效')
        if not 0 <= p.pixel_x <= layer.width or not 0 <= p.pixel_y <= layer.height:
            raise ValueError('控制点超出图片范围')
        project(p.longitude, p.latitude)
    if layer.transform is not None:
        if len(layer.transform) != 6 or any(type(v) not in (int, float) or not isfinite(v) for v in layer.transform):
            raise ValueError('仿射变换参数无效')
        fitted = fit_affine(layer.control_points).coefficients
        if any(abs(a-b) > 1e-8*max(1, abs(b)) for a, b in zip(layer.transform, fitted)):
            raise ValueError('配准参数与控制点不一致，请重新拟合')
    return layer
