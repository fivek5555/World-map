"""Derived political geometry only. Source features and ownership remain untouched."""
from dataclasses import dataclass

from shapely import make_valid, union_all
from shapely.geometry import GeometryCollection, Polygon
from shapely.ops import polylabel


class PoliticalGeometryError(ValueError):
    pass


def polygon_parts(geometry):
    if geometry.is_empty:
        return ()
    if geometry.geom_type == 'Polygon':
        return (geometry,)
    if geometry.geom_type in {'MultiPolygon','GeometryCollection'}:
        return tuple(part for child in geometry.geoms for part in polygon_parts(child))
    return ()


@dataclass
class CountryShape:
    country_id: str
    members: frozenset[str]
    geometry: object
    components: tuple
    anchors: dict

    def anchor(self,index):
        if index not in self.anchors:
            component=self.components[index]
            width=component.bounds[2]-component.bounds[0]
            height=component.bounds[3]-component.bounds[1]
            tolerance=max(1e-5,min(0.05,max(width,height)/200))
            point=polylabel(component,tolerance=tolerance)
            if not component.contains(point):
                point=component.representative_point()
            self.anchors[index]=point
        return self.anchors[index]


class PoliticalGeometry:
    """Cache feature copies and per-country unions by immutable membership sets."""
    def __init__(self,features):
        self.features=features
        self.feature_cache={}
        self.countries={}
        self.boundary=GeometryCollection()
        self.repaired_ids=set()
        self.union_count=0
        self.dirty_features=set()

    def update_features(self,features,changed):
        self.features=features;self.dirty_features.update(changed)
        for fid in changed:self.feature_cache.pop(fid,None)

    def feature_geometry(self,feature_id):
        if feature_id not in self.feature_cache:
            parts=[]
            for rings in self.features[feature_id].polygons:
                polygon=Polygon(rings[0],rings[1:])
                if not polygon.is_valid:
                    self.repaired_ids.add(feature_id)
                    polygon=make_valid(polygon)
                parts.extend(polygon_parts(polygon))
            if not parts:
                raise PoliticalGeometryError(f'行政区没有可用的面几何：{feature_id}')
            self.feature_cache[feature_id]=union_all(parts)
        return self.feature_cache[feature_id]

    def sync(self,project):
        groups={}
        for fid,country_id in project.ownership.items():
            if fid not in self.features or country_id not in project.countries:
                raise PoliticalGeometryError('政治地图包含无效行政区或国家引用')
            groups.setdefault(country_id,set()).add(fid)
        changed=set(self.countries)-set(groups)
        # Build into a new dictionary; on failure retain the last valid cache.
        countries={}
        try:
            for cid,members in groups.items():
                members=frozenset(members)
                previous=self.countries.get(cid)
                if previous is not None and previous.members==members and not members.intersection(self.dirty_features):
                    countries[cid]=previous
                    continue
                geometry=union_all([self.feature_geometry(fid) for fid in sorted(members)])
                if not geometry.is_valid:
                    geometry=union_all(polygon_parts(make_valid(geometry)))
                parts=tuple(sorted(polygon_parts(geometry),key=lambda p:(-p.area,p.bounds)))
                if not parts:
                    raise PoliticalGeometryError(f'国家没有可用的面几何：{cid}')
                countries[cid]=CountryShape(cid,members,geometry,parts,{})
                self.union_count+=1
                changed.add(cid)
            boundary=union_all([shape.geometry.boundary for shape in countries.values()]) if changed else self.boundary
        except Exception as exc:
            raise PoliticalGeometryError(f'无法合并政治边界：{exc}') from exc
        self.countries=countries
        self.boundary=boundary
        self.dirty_features.clear()
        return changed
