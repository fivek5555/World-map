"""Read-only Natural Earth gazetteer. No project state or inferred sovereignty."""
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
from math import floor
from pathlib import Path

from .runtime import ROOT,index,FROZEN,FIX
SOURCE = ROOT/'data/ne_10m_populated_places.geojson'
SHA256 = '9b8e3de09048ef00dfc70357dbb9fa324493f214b5e0ae4daf1aa79a8d10116b'
CACHE = index('places-5.1.2-v1.json')
CACHE_SHA = 'b5fef603f8b3444b3d64bf1d52466d88ea07d49f2a4d43f10857d4a78e04075a'


@dataclass(frozen=True,slots=True)
class Place:
    city_id: str
    original: str
    chinese: str
    lon: float
    lat: float
    rank: int
    population_rank: int
    capital: bool
    region: str
    aliases: str

    @property
    def name(self):
        return self.chinese or self.original


def prepare_places():
    raw = SOURCE.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=SHA256:
        raise ValueError('Natural Earth 城市数据校验失败，请运行 scripts/download_data.py')
    records = []
    for feature in json.loads(raw)['features']:
        p = feature['properties']
        aliases = ' '.join(p.get(k) or '' for k in ('NAMEASCII','NAME_EN','NAMEALT','NAME_ZHT','NAME_RU'))
        records.append(['ne:place:'+str(p['NE_ID']), p['NAME'],p['NAME_ZH'] or '',
                        p['LONGITUDE'],p['LATITUDE'],p['SCALERANK'],p['RANK_MAX'],
                        bool(p['ADM0CAP']), p['ADM0NAME'] or '',aliases])
    records.sort(key=lambda r:(r[5],-r[6],r[0]))
    if len(records)!=7342 or len({r[0] for r in records})!=len(records):
        raise ValueError('城市底库 ID 或条目数异常')
    payload = json.dumps(records,ensure_ascii=False,separators=(',',':')).encode('utf8')
    if hashlib.sha256(payload).hexdigest()!=CACHE_SHA:
        raise ValueError('城市底库生成结果校验失败')
    CACHE.parent.mkdir(exist_ok=True,parents=True)
    temp = CACHE.with_suffix('.tmp')
    temp.write_bytes(payload)
    temp.replace(CACHE)
    return payload


class PointGrid:
    """Incremental lon/lat buckets. Query a viewport without scanning the catalogue."""
    def __init__(self):
        self.cells = defaultdict(dict)

    @staticmethod
    def cell(c):
        return floor(c.lon/5),floor(c.lat/5)

    def add(self,c):
        self.cells[self.cell(c)][c.city_id] = c

    def remove(self,c):
        cell = self.cell(c)
        self.cells[cell].pop(c.city_id,None)
        if not self.cells[cell]:
            del self.cells[cell]

    def visible(self,left,bottom,right,top):
        x0,x1 = max(-36,floor(left/5)),min(36,floor(right/5))
        y0,y1 = max(-18,floor(bottom/5)),min(18,floor(top/5))
        if (x1-x0+1)*(y1-y0+1)>len(self.cells):
            buckets = self.cells.values()
        else:
            buckets = (self.cells.get((x,y)) for x in range(x0,x1+1) for y in range(y0,y1+1))
        for bucket in buckets:
            if bucket:
                for c in bucket.values():
                    if left<=c.lon<=right and bottom<=c.lat<=top:
                        yield c


class Catalogue:
    def __init__(self,rows):
        self.by_id = {}
        self.grids = defaultdict(PointGrid)
        self.search = {}
        for row in rows:
            city = Place(*row)
            self.by_id[city.city_id] = city
            self.grids[city.rank].add(city)
            terms = ' '.join((city.original,city.chinese,city.aliases,city.region))
            self.search[city.city_id] = ' '.join(terms.casefold().split())

    def visible(self, bounds, max_rank):
        for rank in sorted(self.grids):
            if rank>max_rank:
                break
            yield from self.grids[rank].visible(*bounds)


@lru_cache(maxsize=1)
def catalogue():
    data = CACHE.read_bytes() if CACHE.exists() else b''
    if hashlib.sha256(data).hexdigest()!=CACHE_SHA:
        if FROZEN:
            raise ValueError('内置城市库缺失或损坏。'+FIX)
        data = prepare_places()
    return Catalogue(json.loads(data))
