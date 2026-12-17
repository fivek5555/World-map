"""Cached, display-only country label routes derived from owned polygon geometry."""
from dataclasses import dataclass
from math import atan2, cos, degrees, hypot, pi, sin, sqrt

import numpy as np
from shapely import contains_xy, prepare
from shapely.geometry import LineString, Point


@dataclass(frozen=True)
class TerritoryRoute:
    center: tuple[float, float]
    axis: tuple[float, float]
    span: float
    stations: tuple[tuple[float, float], ...]  # projected distance, perpendicular offset
    curved: bool
    turn: float = 0.

    def point(self, along, *, curve=False, shift=0.0):
        # Use one circular arc for the entire viewport-dependent label too.
        # A straight candidate shares a single direction for every glyph.
        u,v = self.axis
        offset = self.stations[len(self.stations)//2][1] + shift
        angle = atan2(v,u)
        delta = self.turn * along / self.span if curve else 0.
        half = delta*.5
        chord = along * sin(half)/half if half else along
        return ((self.center[0]-v*offset + chord*cos(angle+half),
                 self.center[1]+u*offset + chord*sin(angle+half)),
                -degrees(angle+delta))


def _lines(geometry):
    if geometry.geom_type=='LineString':
        return (geometry,) if geometry.length else ()
    if hasattr(geometry,'geoms'):
        return tuple(line for child in geometry.geoms for line in _lines(child))
    return ()


def analyze_component(polygon):
    """Area-sampled PCA plus interior cross sections; never edits source geometry."""
    left,bottom,right,top=polygon.bounds
    width,height=right-left,top-bottom
    prepare(polygon)
    ys = bottom + height * (np.arange(17, dtype=np.float64) + 0.5) / 17.0
    xs = left + width * (np.arange(23, dtype=np.float64) + 0.5) / 23.0
    gx, gy = np.meshgrid(xs, ys)
    fx, fy = gx.ravel(), gy.ravel()
    mask = contains_xy(polygon, fx, fy)
    samples = list(zip(fx[mask].tolist(), fy[mask].tolist()))
    if len(samples)>=8:
        x=sum(p[0] for p in samples)/len(samples)
        y=sum(p[1] for p in samples)/len(samples)
        xx=sum((p[0]-x)**2 for p in samples)/len(samples)
        yy=sum((p[1]-y)**2 for p in samples)/len(samples)
        xy=sum((p[0]-x)*(p[1]-y) for p in samples)/len(samples)
        angle=atan2(2*xy,xx-yy)/2 if abs(xx-yy)+abs(xy)>1e-10 else 0.0
        if max(xx,yy)<1.3*min(xx,yy): angle=0.0
    else:
        # A thin shape can fall between grid samples; its rotated rectangle
        # provides a stable direction without relying on dense coastline vertices.
        corners=list(polygon.minimum_rotated_rectangle.exterior.coords)
        edges=[(hypot(corners[i+1][0]-corners[i][0],corners[i+1][1]-corners[i][1]),i)
               for i in range(4)]
        _,index=max(edges)
        angle=atan2(corners[index+1][1]-corners[index][1],
                    corners[index+1][0]-corners[index][0])
        x,y=polygon.representative_point().coords[0]
    u,v=cos(angle),sin(angle)
    if u<0 or abs(u)<1e-6 and v<0: u,v=-u,-v
    # Actual exterior projections exclude bounding-box corners not in the land.
    coords=list(polygon.exterior.coords)
    step=max(1,len(coords)//3000)
    projected=[(px-x)*u+(py-y)*v for px,py in coords[::step]]
    first,last=min(projected),max(projected)
    span=last-first
    if span<=0: return None
    reach=max(width,height)*3+1
    sections=[]
    for fraction in (.15,.25,.35,.45,.55,.65,.75,.85):
        along=first+span*fraction
        px,py=x+u*along,y+v*along
        section=polygon.intersection(LineString(((px-v*reach,py+u*reach),
                                                 (px+v*reach,py-u*reach))))
        segments=_lines(section)
        if not segments: continue
        best=max(segments,key=lambda segment:segment.length)
        midpoint=best.interpolate(.5,normalized=True)
        offset=(midpoint.x-px)*(-v)+(midpoint.y-py)*u
        sections.append((along,offset))
    if len(sections)<3: return None
    # Three-point smoothing prevents sharp single-section kinks. Final glyph
    # footprints are validated against the original polygon before display.
    smooth=[]
    for index,(along,offset) in enumerate(sections):
        if 0<index<len(sections)-1:
            offset=(sections[index-1][1]+2*offset+sections[index+1][1])/4
        smooth.append((along,offset))
    offsets=[value for _,value in smooth]
    curved=max(offsets)-min(offsets)>span*.025
    turn = 0.
    if curved:
        stations = np.array([pos/span for pos,_ in smooth])
        bend = np.polyfit(stations,offsets,2)[0]
        turn = float(np.clip(2*bend/span, -pi/6, pi/6))
    return TerritoryRoute((x,y),(u,v),span,tuple(smooth),curved,turn)
