"""Verified read-only base + persisted geometry deltas. No source writes."""
from dataclasses import dataclass,asdict,replace
from pathlib import Path
from uuid import uuid4,UUID
import hashlib
from collections import OrderedDict
from collections.abc import Mapping
from shapely import STRtree,union_all
from shapely.geometry import Polygon,MultiPolygon
from .loader import load_geojson, ADM1_SHA256
from .custom_geography import geometry
from .historical import HistoricalRef
from .historical_registry import HistoricalMetadata
from .project import Project,DatasetRef

def digest(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

_BASE_CACHE=OrderedDict()

def verified_base(path,reference,expected=None,verified_input=None):
    """Bounded process-only cache. Every use rehashes bytes, never trusts mtime."""
    path=str(Path(path).resolve())
    if Path(path).stat().st_size>512*1024*1024:raise ValueError('基础GeoJSON超过512MiB安全上限')
    actual=digest(path);key=(path,reference)
    if actual!=reference.sha256:
        for k in list(_BASE_CACHE):
            if k[0]==path:_BASE_CACHE.pop(k)
        raise ValueError('基础地图SHA256不一致；缓存已失效')
    base=_BASE_CACHE.get(key)
    if base is not None:
        _BASE_CACHE.move_to_end(key)
        if expected is not None and base.features!=tuple(expected):raise ValueError('运行时基础数据与已验证数据不一致')
        return base
    from .loader import _VerifiedLoad,recent_verified,ADM1_PATH
    verified_path=path
    if verified_input is None:
        verified_input=recent_verified(path,actual)
        # The archived project may reference a byte-identical installed copy.
        # The requested file still has to exist and pass both digest checks.
        if verified_input is None and actual==ADM1_SHA256 and expected is None:
            verified_path=str(ADM1_PATH.resolve())
            verified_input=recent_verified(verified_path,actual)
        if expected is None and verified_input is not None:expected=verified_input.features
    if (isinstance(verified_input,_VerifiedLoad) and verified_input.path==verified_path
            and verified_input.admin_level==1
            and verified_input.sha256==actual and expected is not None
            and len(verified_input.features)==len(expected)
            and all(a is b for a,b in zip(verified_input.features,expected))):
        loaded=verified_input.features
    else:loaded=load_geojson(Path(path),admin_level=1)
    if digest(path)!=actual:raise ValueError('基础数据在读取期间变化')
    if expected is not None and loaded!=tuple(expected):raise ValueError('基础地图稳定ID或几何与当前集合不一致')
    base=BaseMap(path,reference,tuple(expected) if expected is not None else loaded)
    _BASE_CACHE[key]=base
    while len(_BASE_CACHE)>2:_BASE_CACHE.popitem(last=False)
    return base

class _ExactShapes(Mapping):
    """Cache exact source geometry only when a candidate is actually needed."""
    def __init__(self, features):
        self.features = features
        self.cache = {}

    def __getitem__(self, fid):
        if fid not in self.cache:
            self.cache[fid] = geometry(self.features[fid])
        return self.cache[fid]

    def __iter__(self):
        return iter(self.features)

    def __len__(self):
        return len(self.features)

    def __contains__(self, fid):
        return fid in self.features


def _source_bounds(feature):
    # Include every ring and island. STRtree is only a candidate filter.
    from shapely import box
    xs, ys = zip(*(point for poly in feature.polygons for ring in poly for point in ring))
    return box(min(xs), min(ys), max(xs), max(ys))


@dataclass
class BaseMap:
    path:str
    reference:DatasetRef
    features:tuple
    def __post_init__(self):
        if len(self.features)>20000 or sum(len(r) for f in self.features for p in f.polygons for r in p)>5000000:
            raise ValueError('只读基础数据超过2万地块/500万节点安全上限')
        self.by_id={f.feature_id:f for f in self.features}
        self.lazy = self.reference.sha256 == ADM1_SHA256 and len(self.features) >= 200
        if self.lazy:
            self.shape_by_id = _ExactShapes(self.by_id)
            self.tree = STRtree([_source_bounds(f) for f in self.features])
        else:
            self.shape_by_id = {fid:geometry(f) for fid,f in self.by_id.items()}
            self.tree = STRtree(self.shapes)

    @property
    def shapes(self):
        return tuple(self.shape_by_id[f.feature_id] for f in self.features)

    def validate(self,effective,key):
        ids=[f.feature_id for f in effective]
        if len(set(ids))!=len(ids):raise ValueError('有效集合含重复ID')
        edits=[]
        for f in effective:
            if f.feature_id in self.by_id:
                if f is not self.by_id[f.feature_id] and f!=self.by_id[f.feature_id]:raise ValueError('基础地块不能原位改写')
                continue
            prefix=f'hist:{key}:'
            if not f.feature_id.startswith(prefix):raise ValueError('子地块命名空间错误')
            UUID(f.feature_id.removeprefix(prefix));edits.append(f)
        if len(edits)>2000 or sum(len(r) for f in edits for p in f.polygons for r in p)>500000:raise ValueError('修改几何超过2000地块/50万节点限制；基础数据不计入')
        removed=set(self.by_id)-set(ids);children={parent:[] for parent in removed};shapes=[]
        for f in edits:
            if not 1<=len(f.name.strip())<=120:raise ValueError('子地块名称无效')
            for p in f.polygons:
                for ring in p:
                    if len(ring)<4 or ring[0]!=ring[-1]:raise ValueError('修改几何环未闭合')
                    for x,y in ring:
                        if not (-180<=x<=180 and -90<=y<=90):raise ValueError('修改坐标无效')
            shape=geometry(f)
            if not shape.is_valid or shape.area<=1e-10 or not MultiPolygon([Polygon(p[0],p[1:]) for p in f.polygons]).is_valid:raise ValueError('修改几何无效')
            parent=f.properties.get('base_feature_id')
            if parent is not None:
                if parent not in children:raise ValueError('替代关系含未知或仍有效的父地块')
                children[parent].append(shape)
            elif f.properties.get('independent_custom') is not True:raise ValueError('自定义地块缺少明确来源')
            for i in self.tree.query(shape):
                other=self.features[int(i)]
                if other.feature_id not in removed and shape.intersection(self.shape_by_id[other.feature_id]).area>1e-9:raise ValueError('修改地块与基础地块重叠')
            if any(shape.intersection(s).area>1e-9 for s in shapes):raise ValueError('子地块相互重叠')
            shapes.append(shape)
        for parent,parts in children.items():
            if not parts or union_all(parts).symmetric_difference(self.shape_by_id[parent]).area>1e-8:raise ValueError('替代子地块未完整覆盖父地块')
        return set(ids)

def new_project(source,features,path,verified_input=None):
    path=Path(path).resolve()
    if path.stat().st_size>512*1024*1024:raise ValueError('基础GeoJSON超过512MiB安全上限')
    base=verified_base(path,source.dataset,features,verified_input);key='user-cow-'+str(uuid4())
    ref=HistoricalRef('WorldForge COW','1',source.dataset.sha256,'user-polygons',key,'完整手绘工作区',0,
        'Source dataset licenses retained',(-180.,-90.,180.,90.),'OGC:CRS84','strict',hashlib.sha256(b'cow-v1').hexdigest())
    meta=HistoricalMetadata(key,ref.name,0,'user-cow','user-polygons',ref.source,ref.license,True,status='experimental')
    return Project(ref,dict(source.countries),dict(source.ownership),source.current_country_id,meta,
        list(source.reference_layers),{rid:replace(r,dataset_id=key) for rid,r in source.regions.items()},base.features,dict(source.context_visibility),base,dict(source.factions),
        dict(source.cities),dict(source.capitals),source.display,dict(source.works),lore=source.lore.clone(),timeline=source.timeline.clone())

def encode(project):
    from .storage import _validate_payload,_canonical
    base=project.cow;ids=base.validate(project.custom_features,project.dataset.dataset_id)
    business={'dataset':asdict(project.dataset),'countries':[asdict(c) for c in project.countries.values()],
        'ownership':dict(project.ownership),'current_country_id':project.current_country_id,
        'geography_metadata':asdict(project.geography_metadata),'regions':[asdict(r) for r in project.regions.values()],
        'reference_layers':[asdict(r) for r in project.reference_layers],'context_visibility':dict(project.context_visibility)}
    for r in business['regions']:r['member_feature_ids']=list(r['member_feature_ids'])
    from .storage import _write_map_entities
    _write_map_entities(project,business)
    _validate_payload(business,feature_ids=ids,allow_cow=True)
    edits=[asdict(f) for f in project.custom_features if f.feature_id not in base.by_id]
    removed=sorted(set(base.by_id)-ids)
    payload={'business':business,'base':{'path':base.path,'dataset':asdict(base.reference),'id_sha256':hashlib.sha256(_canonical(sorted(base.by_id))).hexdigest()},
        'replacements':{fid:[f['feature_id'] for f in edits if f['properties'].get('base_feature_id')==fid] for fid in removed},'features':edits,'engine':'cow-v1'}
    return {'format':'WorldForgeProject','schema_version':7,'payload':payload,'sha256':hashlib.sha256(_canonical(payload)).hexdigest()}

def decode(envelope,expected=None):
    from .storage import _canonical,_validate_payload
    from .models import MapFeature
    import hmac
    raw=envelope['payload']
    if not hmac.compare_digest(envelope['sha256'],hashlib.sha256(_canonical(raw)).hexdigest()):raise ValueError('schema 7完整性校验失败')
    if set(raw)!={'business','base','replacements','features','engine'} or raw['engine']!='cow-v1':raise ValueError('schema 7字段无效')
    b=raw['base'];ref=DatasetRef(**b['dataset'])
    if not Path(b['path']).is_absolute():raise ValueError('基础数据路径必须明确指向绝对路径')
    from .runtime import FROZEN
    from .loader import ADM1_PATH
    # A moved project may still point at the author's original installation.
    # Rebind only an identical official base. verified_base also checks every byte.
    if FROZEN and ref==DatasetRef():
        b = dict(b,path=str(ADM1_PATH))
    if Path(b['path']).stat().st_size>512*1024*1024:raise ValueError('基础GeoJSON超过512MiB安全上限')
    base=verified_base(b['path'],ref);features=base.features
    if hashlib.sha256(_canonical(sorted(base.by_id))).hexdigest()!=b['id_sha256']:raise ValueError('基础稳定ID集合不一致')
    if len(raw['features'])>2000:raise ValueError('修改几何过多')
    edits=tuple(MapFeature(**dict(f,polygons=tuple(tuple(tuple(tuple(p) for p in r) for r in part) for part in f['polygons']))) for f in raw['features'])
    replaced=raw['replacements']
    if not set(replaced)<=base.by_id.keys():raise ValueError('替代关系引用未知基础ID')
    for parent,children in replaced.items():
        if sorted(children)!=sorted(f.feature_id for f in edits if f.properties.get('base_feature_id')==parent):raise ValueError('替代关联不一致')
    effective=tuple(f for f in features if f.feature_id not in replaced)+edits
    key=raw['business']['dataset']['dataset_id']
    if not key.startswith('user-cow-'):raise ValueError('COW工作区标识无效')
    UUID(key.removeprefix('user-cow-'))
    ids=base.validate(effective,key);p=_validate_payload(raw['business'],expected,ids,allow_cow=True)
    if p.dataset.sha256!=ref.sha256:raise ValueError('工作区与基础数据指纹不一致')
    p.custom_features=effective;p.cow=base
    return p
