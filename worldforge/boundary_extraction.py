"""Qt-free seeded raster segmentation. Every result requires human confirmation."""
from dataclasses import dataclass
from math import isfinite

import cv2
import numpy as np
from shapely import union_all
from shapely.affinity import affine_transform
from shapely.geometry import MultiPolygon, Polygon


@dataclass(frozen=True)
class ExtractionOptions:
    tolerance: float = 20
    radius: int = 512
    closing: int = 1
    text_hole_area: int = 64
    simplify: float = .75

    def validate(self):
        if (type(self.tolerance) not in (int, float) or not isfinite(self.tolerance)
                or not 0 <= self.tolerance <= 100 or type(self.radius) is not int
                or not 20 <= self.radius <= 1000 or type(self.closing) is not int
                or not 0 <= self.closing <= 5 or type(self.text_hole_area) is not int
                or not 0 <= self.text_hole_area <= 20000 or type(self.simplify) not in (int, float)
                or not isfinite(self.simplify) or not 0 <= self.simplify <= 5):
            raise ValueError('识别参数超出安全范围')


@dataclass(frozen=True)
class ExtractionCandidate:
    pixel_geometry: object
    geography: object
    pixel_count: int
    components: int
    filled_holes: int
    warnings: tuple[str, ...]


def extract_boundary(rgb, seeds, coefficients, options=ExtractionOptions()):
    """Lab color distance, 4-connected components, bounded closing and contours.

    coefficients map raw image pixels to the *effective* Qt scene, including
    registration and manual adjustment. Output is WGS84 lon/lat, not scene y.
    """
    options.validate()
    if (not isinstance(rgb, np.ndarray) or rgb.dtype != np.uint8 or rgb.ndim != 3
            or rgb.shape[2] != 3 or len(coefficients) != 6
            or any(type(v) not in (int, float) or not isfinite(v) for v in coefficients)):
        raise ValueError('需要RGB图片和有效的当前仿射变换')
    a, b, c, d, e, f = coefficients
    if abs(a * e - b * d) < 1e-14: raise ValueError('当前图片变换退化')
    if not 1 <= len(seeds) <= 16: raise ValueError('请提供1至16个区域内部种子')
    height, width = rgb.shape[:2]
    points = []
    for x, y in seeds:
        if not (isfinite(x) and isfinite(y) and 0 <= x < width and 0 <= y < height):
            raise ValueError('种子超出原始图片范围')
        points.append((int(x), int(y)))
    left = max(0, min(x for x, _ in points) - options.radius)
    top = max(0, min(y for _, y in points) - options.radius)
    right = min(width, max(x for x, _ in points) + options.radius + 1)
    bottom = min(height, max(y for _, y in points) + options.radius + 1)
    if (right - left) * (bottom - top) > 4_000_000:
        raise ValueError('识别窗口超过400万像素；缩小范围或减少远距离岛屿种子')
    crop = np.ascontiguousarray(rgb[top:bottom, left:right])
    lab = cv2.cvtColor(crop, cv2.COLOR_RGB2LAB).astype(np.int16)
    sx, sy = points[0][0] - left, points[0][1] - top
    color = lab[sy, sx].astype(np.float32)
    distance = np.sum((lab.astype(np.float32) - color) ** 2, axis=2)
    mask = (distance <= options.tolerance ** 2).astype(np.uint8)
    if options.closing:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * options.closing + 1,) * 2)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    selected = np.zeros_like(mask)
    for x, y in points:
        u, v = x - left, y - top
        if not mask[v, u]: raise ValueError('追加种子与首个种子颜色不符；降低差异或分别提取')
        flood = mask.copy()
        cv2.floodFill(flood, None, (u, v), 2, flags=4)
        selected[flood == 2] = 1
    if (selected[0].any() or selected[-1].any() or selected[:, 0].any() or selected[:, -1].any()):
        raise ValueError('候选触及图片或识别窗口边缘；可能泄漏到背景。扩大范围或降低容差后重试')
    count = int(selected.sum())
    if count < 9: raise ValueError('区域过小，可能点中了文字、边界线或噪点')
    if count > selected.size * .85: raise ValueError('候选占满大部分识别窗口，无法可靠区分背景')
    return vectorize_mask(selected, (left, top), coefficients, options)


def vectorize_mask(selected, offset, coefficients, options):
    """Shared contour/holes/affine validation for seed and batch components.

    The caller validates ROI/background rules. This function owns its local mask
    and may fill small holes; it never touches the original raster.
    """
    left, top = offset
    a, b, c, d, e, f = coefficients
    count = int(selected.sum())
    filled = 0
    if options.text_hole_area:
        n, labels, stats, _ = cv2.connectedComponentsWithStats(1 - selected, connectivity=4)
        outside = set(np.unique(np.concatenate((labels[0], labels[-1], labels[:, 0], labels[:, -1]))))
        for label in range(1, n):
            if label not in outside and stats[label, cv2.CC_STAT_AREA] <= options.text_hole_area:
                selected[labels == label] = 1
                filled += 1
    contours, hierarchy = cv2.findContours(selected, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    polygons = []
    if hierarchy is None: raise ValueError('未找到可矢量化轮廓')
    hierarchy = hierarchy[0]
    def ring(contour):
        return [(float(point[0][0] + left), float(point[0][1] + top)) for point in contour]
    for index, contour in enumerate(contours):
        if hierarchy[index][3] != -1: continue
        if len(contour) < 3 or cv2.contourArea(contour) < 2:
            raise ValueError('存在退化轮廓；请调整容差或小孔参数')
        holes = []
        child = hierarchy[index][2]
        while child != -1:
            if len(contours[child]) >= 3: holes.append(ring(contours[child]))
            child = hierarchy[child][0]
        polygon = Polygon(ring(contour), holes)
        if not polygon.is_valid: raise ValueError('轮廓自交或有接触孔洞；请调整参数后重新预览')
        polygons.append(polygon)
    pixels = union_all(polygons).simplify(options.simplify, preserve_topology=True)
    if pixels.is_empty or not pixels.is_valid or not isinstance(pixels, (Polygon, MultiPolygon)):
        raise ValueError('无法形成有效面轮廓')
    geography = affine_transform(pixels, [a, b, -d, -e, c, -f])
    west, south, east, north = geography.bounds
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90) or east - west > 180:
        raise ValueError('轮廓超出WGS84范围或跨日期变更线；本版拒绝该候选')
    if not geography.is_valid or geography.area <= 1e-12: raise ValueError('地理轮廓无效')
    notes = ['颜色连通并不证明真实历史边界；确认前请人工检查整段轮廓。',
             '栅格轮廓存在约1像素边缘误差；配准与简化误差另外累积。']
    if filled: notes.append(f'填补了{filled}个小孔，可能同时填掉真实小孔，请检查。')
    if options.closing: notes.append('闭运算可能跨越细窄边界，邻区同色时请降低闭运算半径。')
    return ExtractionCandidate(pixels, geography, count, len(polygons), filled, tuple(notes))
