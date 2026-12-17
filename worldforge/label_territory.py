"""View-independent geography for fixed country and alliance lettering."""
from dataclasses import dataclass
from math import atan2, cos, degrees, hypot, radians, sin, sqrt

import numpy as np
from shapely import STRtree, contains_xy, prepare, simplify
from shapely.ops import nearest_points


# One area unit is a square equatorial degree, about 12,360 km².
def land_area(polygon):
    """Integrate longitude against sin(latitude), subtracting lakes and holes."""
    def integral(ring):
        points = np.asarray(ring.coords)
        y = np.sin(np.radians(points[:, 1]))
        return abs(degrees(float(np.sum(np.diff(points[:, 0]) * (y[1:] + y[:-1])))) * .5)

    return max(0., integral(polygon.exterior) - sum(integral(h) for h in polygon.interiors))


@dataclass(frozen=True)
class LandGroup:
    parts: tuple
    area: float
    continuity: float
    homes: int

    @property
    def priority(self):
        # Prefer a coalition's contiguous heartland over a single overseas member.
        return self.area * (.65 + .35*self.continuity) * (1 + .28*min(6, max(0, self.homes-1)))


def _largest(parts):
    # CountryShape components are ordered by descending projected area.
    best, size = parts[0], 0.
    for p in parts:
        if p.area < size:
            break
        estimate = p.area*cos(radians(p.centroid.y))
        if estimate > size:
            best, size = p, estimate
    return best, size


def land_groups(shape, countries=()):
    """Only significant nearby islands influence a baseline. Never bridge map edges."""
    polygons = shape.components
    homes = {}
    if countries:
        tree = STRtree(polygons)
        for country in countries:
            main, _ = _largest(country.components)
            for i in tree.query(main.representative_point(), predicate='within'):
                homes[int(i)] = homes.get(int(i), 0) + 1

    dominant, largest = _largest(polygons)
    threshold = largest * (.018 if countries else .022)
    parts, areas, counts = [], [], []
    for i, p in enumerate(polygons):
        if i not in homes and p.area < threshold:
            continue
        area = land_area(p)
        if i not in homes and area < threshold and p is not dominant:
            continue
        tol = min(.035, sqrt(p.area)*.01)
        parts.append(simplify(p, tol, preserve_topology=True) if len(p.exterior.coords)>120 else p)
        areas.append(area)
        counts.append(homes.get(i, 0))

    tree = STRtree(parts)
    remaining = set(range(len(parts)))
    groups = []
    while remaining:
        seed = min(remaining)
        remaining.remove(seed)
        queue, cluster = [seed], []
        while queue:
            k = queue.pop()
            cluster.append(k)
            for raw in tree.query(parts[k], predicate='dwithin', distance=7.):
                i = int(raw)
                if i not in remaining:
                    continue
                a, b = nearest_points(parts[k], parts[i])
                dx = (a.x-b.x)*cos(radians((a.y+b.y)*.5))
                if 111*hypot(dx,a.y-b.y) <= (240 if countries else 105):
                    queue.append(i)
                    remaining.remove(i)
        cluster.sort(key=lambda i: -areas[i])
        total = sum(areas[i] for i in cluster)
        groups.append(LandGroup(tuple(parts[i] for i in cluster), total,
                                areas[cluster[0]] / max(total, 1e-12),
                                sum(counts[i] for i in cluster)))
    return sorted(groups, key=lambda g: -g.priority)


def _mask(parts, x, y):
    mask = np.zeros(x.shape, dtype=bool)
    for p in parts:
        prepare(p)
        mask |= contains_xy(p, x, y)
    return mask


def _axis(parts, coords):
    # Measure the occupied land, not the convex envelope across a bay.
    left, bottom = coords.min(axis=0)
    right, top = coords.max(axis=0)
    x, y = np.meshgrid(np.linspace(left, right, 41), np.linspace(bottom, top, 41))
    inside = _mask(parts, x, y)
    if inside.sum() > 6:
        xx, xy, yy = np.cov(x[inside], y[inside]).flat[[0,1,3]]
        angle = atan2(2*xy, xx-yy)*.5
        if hypot(2*xy, xx-yy) < .19*(xx+yy):
            angle = 0.
    else:
        angle = 0. if right-left >= top-bottom else radians(-90)
    if len(parts) > 1:
        # Keep lettering over both sides of a strait even for a nearly square group.
        a,b = parts[:2]
        if b.area >= .18*a.area and (len(parts)==2 or parts[2].area < .5*b.area):
            p,q = a.centroid,b.centroid
            if p.distance(q) > .3*sqrt(a.area):
                angle = atan2(q.y-p.y,q.x-p.x)
    u,v = cos(angle),sin(angle)
    vertical = abs(v) > .89
    if (vertical and v>0) or (not vertical and u<0):
        u,v = -u,-v
    return u,v,vertical


@dataclass(frozen=True)
class Spine:
    parts: tuple
    center: tuple[float, float]
    angle: float
    span: float
    width: float
    area: float
    vertical: bool
    turn: float  # signed change of tangent over the entire baseline, radians


def spine(group):
    """Sample cross sections of real coastlines once, then smooth in geographic space."""
    parts = group.parts
    coords = np.concatenate([np.asarray(p.exterior.coords)[:,:2] for p in parts])
    u,v,vertical = _axis(parts, coords)
    along = coords[:,0]*u + coords[:,1]*v
    across = coords[:,1]*u - coords[:,0]*v
    s = np.linspace(along.min(),along.max(),37)
    t = np.linspace(across.min(),across.max(),97)
    a,b = np.meshgrid(s,t,indexing='ij')
    inside = _mask(parts,u*a-v*b,v*a+u*b)
    rows, centers, widths = [], [], []
    for i,row in enumerate(inside):
        edges = np.flatnonzero(np.diff(np.r_[False,row,False]))
        if not len(edges):
            continue
        # Prefer the widest continuous piece rather than a midpoint out at sea.
        start,end = max(edges.reshape(-1,2),key=lambda pair:pair[1]-pair[0])
        rows.append(i)
        centers.append((t[start]+t[end-1])*.5)
        widths.append((end-start)*(t[1]-t[0]))
    if len(rows)<4:
        return None
    width = float(np.median(widths))
    length = float(s[-1]-s[0])
    offsets = np.interp(np.arange(len(s)),rows,centers)
    # Smooth over a wider interval on broad continental outlines. Interpolate
    # across short gaps without using a polygon union or adding fictional land.
    slender = length > 3.6*width
    sigma = 2.1 if slender and length < 80 else 4.2
    grid = np.arange(len(s))
    weights = np.exp(-.5*((grid[:,None]-grid)/sigma)**2)
    smooth = (weights @ offsets) / weights.sum(axis=1)
    # Regress over the entire land group. A coast with alternating bends
    # (e.g. the English Channel to Italy) should not make the text undulate.
    mid = (s[0]+s[-1])*.5
    t = (s-mid)/length
    slope, base = np.polyfit(t, smooth, 1)
    residual = smooth - (base+slope*t)
    turn = 0.
    if slender and length < 80:
        # Compare a single bow against the straight fit. Symmetric samples
        # make this quadratic term independent of translation and tilt.
        bow = t*t - np.mean(t*t)
        bend = float(residual @ bow / (bow @ bow))
        explained = bend*bend*(bow @ bow) / max(1e-12, residual @ residual)
        if abs(bend)*.25 > .04*length and explained > .30:
            turn = float(np.clip(2*bend/length, -radians(36), radians(36)))
    center = (float(u*mid-v*base), float(v*mid+u*base))
    return Spine(parts, center, atan2(v,u)+atan2(slope,length),
                 hypot(length,slope), width, group.area, vertical, turn)


def _place(route, positions, tilt, side, turn):
    """Exact arc-length sampling of a straight line or one circular arc."""
    direction = route.angle + tilt
    delta = turn * positions / route.span
    # The chord to each station bisects its change of tangent. sinc(0)=1
    # gives a straight baseline without a separate small-radius special case.
    chord = positions * np.sinc(delta/(2*np.pi))
    normal = side - turn*route.span/24
    x = route.center[0] - normal*np.sin(direction) + chord*np.cos(direction+delta*.5)
    y = route.center[1] + normal*np.cos(direction) + chord*np.sin(direction+delta*.5)
    # North-to-south CJK labels use the vertical axis of each em box.
    rotation = -np.degrees(direction + delta) - (90. if route.vertical else 0.)
    return x, y, rotation


def lettering(route, advances, banner):
    """Return the font height and equally scaled glyph positions in map degrees."""
    n = len(advances)
    length = route.span
    slender = length > 3.6*route.width
    target = length * ((.68 if n==2 else .75) if slender else (.72 if banner else .68))
    # Width is measured on the displayed map; area is latitude corrected.
    # Only the spacing should keep growing on transcontinental baselines.
    cap = 13. if banner else 10.
    area_limit = sqrt(route.area) * (.37 if banner else .29)
    width_limit = route.width * (.82 if slender else .69)
    min_gap = .24 if slender or route.vertical else .13
    height = min(cap,area_limit,width_limit,target/(sum(advances)+min_gap*(n-1)))
    # Very thin coasts can be narrower than one legible line of type.
    if slender:
        height = max(height,min(length*.062,area_limit,1.45,target/(sum(advances)+min_gap*(n-1))))
    advances = np.asarray(advances, dtype=float)
    widths = advances*height
    if n < 2:
        return float(height), ((route.center[0],route.center[1],0.),)

    if not slender and not banner:
        target = min(target, widths.sum() + height*1.25*(n-1))
    # All alternatives operate on the complete line. Test the full-size
    # straight baseline first, then adjust tilt, offset, spacing or size.
    turns = [0.]
    if route.turn and n >= 3:
        limit = radians(8)*(n-1)/.75
        turns.append(float(np.clip(route.turn,-limit,limit)))
    variants = []
    for turn in turns:
        for size, stretch in ((1.,1.),(1.,.96),(.9,.94)):
            for tilt in (0.,-radians(4),radians(4)):
                for shift in (0.,-.04,.04):
                    for side in (0.,-.026,.026):
                        variants.append((turn,size,stretch,tilt,shift,side))

    def evaluate(options):
        turn,size,stretch,tilt,shift,side = options.T
        cells = widths[None,:]*size[:,None]
        total = np.maximum(target*stretch, cells.sum(axis=1)+min_gap*height*size*(n-1))
        gap = (total-cells.sum(axis=1))/(n-1)
        stations = np.cumsum(cells,axis=1) - .5*cells + gap[:,None]*np.arange(n)
        stations += (shift*length - total*.5)[:,None]
        x,y,rotation = _place(route, stations, tilt[:,None], (side*length)[:,None],turn[:,None])
        radius = (height*size*.31)[:,None,None]
        land = _mask(route.parts, x[...,None]+radius*np.array([0,1,-1,0,0]),
                     y[...,None]+radius*np.array([0,0,0,1,-1]))
        score = max(6.,n*.9)*land[:,:,0].sum(axis=1) + .32*land[:,:,1:].sum(axis=(1,2))
        score -= (abs(shift)*15 + abs(side)*25 + abs(tilt)*8 + (1-size)*9
                  + (1-stretch)*6 + abs(turn)*1.2)
        best = int(score.argmax())
        return (score[best], land[best,:,0].all(), options[best], float(height*size[best]),
                tuple(zip(x[best],y[best],rotation[best])))

    # A perfect straight line cannot be improved by moving or shrinking it.
    best = evaluate(np.asarray(variants[:1]))
    if best[0] < n*(max(6.,n*.9)+1.28) - 1e-8:
        best = evaluate(np.asarray(variants))
    if not best[1]:
        # Narrow coasts can lie between sample positions. Refine the complete
        # baseline locally, without moving any individual character.
        turn,size,stretch,tilt,shift,side = best[2]
        nearby = np.array([(turn,size,stretch,tilt+angle,shift+along,side+across)
                           for angle in (-radians(2),0.,radians(2))
                           for along in (-.02,0.,.02)
                           for across in (-.013,0.,.013)])
        best = evaluate(nearby)
    return best[3], best[4]
