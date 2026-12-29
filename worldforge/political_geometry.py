"""Derived political geometry only. Source features and ownership remain untouched."""
from collections import OrderedDict
from dataclasses import dataclass, field

from shapely import make_valid, prepare, union_all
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
    _boundary: object = field(default=None, repr=False, compare=False)

    @property
    def boundary(self):
        if self._boundary is None:
            self._boundary = self.geometry.boundary
        return self._boundary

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
        self._shape_cache=OrderedDict()
        self._shape_cache_limit=128
        self._boundary=GeometryCollection()
        self._boundary_dirty=False
        self.repaired_ids=set()
        self.revision = 0
        self.union_count=0
        self.dirty_features=set()

    @property
    def boundary(self):
        if self._boundary_dirty:
            self._boundary = (union_all([shape.boundary for shape in self.countries.values()])
                              if self.countries else GeometryCollection())
            self._boundary_dirty = False
        return self._boundary

    @boundary.setter
    def boundary(self, value):
        self._boundary = value
        self._boundary_dirty = False

    def update_features(self,features,changed):
        self.features=features;self.dirty_features.update(changed)
        for fid in changed:self.feature_cache.pop(fid,None)
        if changed and self._shape_cache:
            stale = [key for key in self._shape_cache if key[1].intersection(changed)]
            for key in stale:
                self._shape_cache.pop(key, None)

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
                cache_key=(cid, members)
                cached_shape=self._shape_cache.get(cache_key) if not members.intersection(self.dirty_features) else None
                if cached_shape is not None:
                    self._shape_cache.move_to_end(cache_key)
                    countries[cid]=cached_shape
                    changed.add(cid)
                    continue
                geometry=union_all([self.feature_geometry(fid) for fid in sorted(members)])
                if not geometry.is_valid:
                    geometry=union_all(polygon_parts(make_valid(geometry)))
                parts=tuple(sorted(polygon_parts(geometry),key=lambda p:(-p.area,p.bounds)))
                if not parts:
                    raise PoliticalGeometryError(f'国家没有可用的面几何：{cid}')
                for part in parts:
                    prepare(part)
                shape=CountryShape(cid,members,geometry,parts,{})
                countries[cid]=shape
                self._shape_cache[cache_key]=shape
                while len(self._shape_cache) > self._shape_cache_limit:
                    self._shape_cache.popitem(last=False)
                self.union_count+=1
                changed.add(cid)
        except Exception as exc:
            raise PoliticalGeometryError(f'无法合并政治边界：{exc}') from exc
        self.countries=countries
        if changed:
            self.revision += 1
            self._boundary_dirty=True
        self.dirty_features.clear()
        return changed
