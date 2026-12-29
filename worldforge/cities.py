"""Project cities are snapshots. Country membership follows the effective parcel."""
from dataclasses import dataclass, replace, asdict
from math import isfinite
import re
from uuid import UUID, uuid4


@dataclass(frozen=True)
class City:
    city_id: str
    name: str
    lon: float
    lat: float
    importance: int = 0
    feature_id: str | None = None

    def __post_init__(self):
        if not isinstance(self.city_id, str) or not (
                re.fullmatch(r'ne:place:[1-9][0-9]{0,18}', self.city_id)
                or str(UUID(self.city_id)) == self.city_id):
            raise ValueError('城市 ID 无效')
        if not isinstance(self.name, str) or not 1 <= len(self.name.strip()) <= 80:
            raise ValueError('城市名称须为 1 至 80 个字符')
        if any(type(v) not in (int,float) or not isfinite(v) or abs(v)>limit
               for v,limit in ((self.lon,180),(self.lat,90))):
            raise ValueError('城市位置超出经纬度范围')
        if type(self.importance) is not int or self.importance not in (0,1):
            raise ValueError('城市等级无效')
        if self.feature_id is not None and (not isinstance(self.feature_id,str) or not self.feature_id):
            raise ValueError('城市地块无效')


def write_cities(project, payload):
    if project.cities or project.capitals:
        payload['cities'] = [asdict(c) for c in project.cities.values()]
        payload['capitals'] = dict(project.capitals)


def read_cities(payload, countries, ownership, ids):
    cities = {}
    rows = payload.get('cities', [])
    capitals = payload.get('capitals', {})
    if not isinstance(rows,list) or not isinstance(capitals,dict):
        raise ValueError('城市或首都记录无效')
    for row in rows:
        if not isinstance(row,dict) or row.keys()!=City.__dataclass_fields__.keys():
            raise ValueError('城市字段无效')
        city = City(**row)
        if city.city_id in cities:
            raise ValueError('城市 ID 重复')
        if ids is not None and city.feature_id is not None and city.feature_id not in ids:
            raise ValueError('城市引用了不存在的地块')
        cities[city.city_id] = city
    for owner,key in capitals.items():
        if (owner not in countries or not isinstance(key,str) or key not in cities
                or ownership.get(cities[key].feature_id)!=owner):
            raise ValueError('首都不在所属国家领土内')
    return cities,dict(capitals)


def rebind(features, cities, removed):
    """Resolve only replacements/additions using exact polygons, including holes."""
    from shapely import STRtree, Point, Polygon, make_valid
    shapes, ids = [], []
    for f in features:
        for rings in f.polygons:
            shape = Polygon(rings[0],rings[1:])
            shapes.append(shape if shape.is_valid else make_valid(shape))
            ids.append(f.feature_id)
    tree = STRtree(shapes)
    for c in cities:
        if c.feature_id is not None and c.feature_id not in removed:
            continue
        hits = tree.query(Point(c.lon,c.lat),predicate='covered_by')
        fid = min((ids[i] for i in hits),default=None)
        if fid != c.feature_id:
            yield replace(c,feature_id=fid)


class CityEditing:
    def city_owner(self, key):
        return self.project.ownership.get(self.project.cities[key].feature_id)

    def _check_city(self, city):
        if city.feature_id is not None and city.feature_id not in self.feature_ids:
            raise ValueError('城市不在当前地块集合中')

    def create_city(self, name, lon, lat, feature_id=None, *, city_id=None, importance=0, capital=False):
        from .project import Command, CommandGroup
        key = city_id or str(uuid4())
        if key in self.project.cities:
            raise ValueError('该城市已在项目中')
        city = City(key,name.strip(),lon,lat,importance,feature_id)
        self._check_city(city)
        commands = [Command('city',key,None,city)]
        frame_id = getattr(self, 'active_frame_id', None)
        if capital:
            owner = self.project.ownership.get(feature_id)
            if not owner:
                raise ValueError('城市尚未归属架空国家，请先划归领土')
            commands.append(Command('capital',owner,self.project.capitals.get(owner),key,frame_id=frame_id))
        return key,self._execute(CommandGroup(tuple(commands),'加入城市',origin_frame_id=frame_id))

    def update_city(self, key, *, name=None, importance=None, position=None):
        from .project import Command
        old = self.project.cities[key]
        lon,lat,fid = position if position is not None else (old.lon,old.lat,old.feature_id)
        city = City(key,old.name if name is None else name.strip(),lon,lat,
                    old.importance if importance is None else importance,fid)
        self._check_city(city)
        return self._execute(Command('city',key,old,city))

    def delete_city(self, key):
        from .project import Command, CommandGroup
        old = self.project.cities[key]
        lore_cmds = self._lore_commands_for_deleted_city(key) if hasattr(self, '_lore_commands_for_deleted_city') else ()
        if lore_cmds:
            return self._execute(CommandGroup((Command('city', key, old, None), *lore_cmds), '删除城市',
                                              origin_frame_id=getattr(self, 'active_frame_id', None)))
        return self._execute(Command('city', key, old, None))

    def set_capital(self, owner, key):
        from .project import Command
        if owner not in self.project.countries or (key is not None and
                (key not in self.project.cities or self.city_owner(key)!=owner)):
            raise ValueError('首都必须位于该国当前领土内')
        return self._execute(Command('capital',owner,self.project.capitals.get(owner),key,
                                     frame_id=getattr(self, 'active_frame_id', None)))

    def _city_consequences(self, event):
        # Called once after the *whole* edit, never for intermediate stroke hits
        # or the temporary parent removal in a cut. Store the inverse in history.
        from .project import Command
        p = self.project
        if event.geometry_changed and p.cities:
            changed = (f for f in p.custom_features if f.feature_id in event.feature_ids)
            for c in rebind(changed,p.cities.values(),event.feature_ids):
                yield Command('city',c.city_id,p.cities[c.city_id],c)
        if getattr(self, 'timeline_enabled', False):
            for frame in p.timeline.sorted_frames():
                for owner, key in list(frame.capitals.items()):
                    if key not in p.cities or frame.ownership.get(p.cities[key].feature_id) != owner:
                        yield Command('capital', owner, key, None, frame_id=frame.frame_id)
            return
        for owner,key in list(p.capitals.items()):
            if key not in p.cities or self.city_owner(key)!=owner:
                yield Command('capital',owner,key,None)
