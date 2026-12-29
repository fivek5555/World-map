"""Pure, project-local splitting. Source geography is never mutated."""
from dataclasses import asdict,replace,dataclass
from uuid import uuid4
from math import isfinite
from shapely import STRtree,union_all
from shapely.geometry import LineString,Polygon,MultiPolygon
from shapely.ops import split
from .custom_geography import geometry,custom_reference,validate_custom_features
from .historical_registry import HistoricalMetadata
from .project import Project,Command,CommandGroup
from .regions import dataset_key,validate_regions


def editable_copy(project,features):
    """Explicit selected-source copy, including ownership and applicable Region members."""
    features=tuple(features)
    if not features or len(features)>200:raise ValueError('请选择1至200个地块建立独立手绘层')
    if any(abs(a[0]-b[0])>180 for f in features for part in f.polygons for ring in part for a,b in zip(ring,ring[1:])):
        raise ValueError('MVP暂不支持跨日期变更线的源几何，请选择其他地块')
    key='user-freehand-'+str(uuid4());mapping={f.feature_id:f'hist:{key}:{uuid4()}' for f in features}
    copied=tuple(replace(f,feature_id=mapping[f.feature_id],properties={**f.properties,
        'manual_edit':True,'source_feature_id':f.feature_id,'source_dataset':asdict(project.dataset)}) for f in features)
    ref=custom_reference(copied,key,'自由手绘地块',0)
    meta=HistoricalMetadata(key,ref.name,0,'user-freehand','user-polygons',ref.source,ref.license,True,
        status='experimental',coverage_note='用户所选源地块的独立副本；0表示未指定历史年份。')
    regions={r.region_id:replace(r,dataset_id=key,member_feature_ids=tuple(mapping[fid] for fid in r.member_feature_ids if fid in mapping))
             for r in project.regions.values() if set(r.member_feature_ids)&mapping.keys()}
    result=Project(ref,countries=dict(project.countries),ownership={mapping[fid]:owner for fid,owner in project.ownership.items() if fid in mapping},
        current_country_id=project.current_country_id,geography_metadata=meta,regions=regions,custom_features=copied,factions=dict(project.factions))
    result.cities = {k:replace(c,feature_id=mapping[c.feature_id])
                     for k,c in project.cities.items() if c.feature_id in mapping}
    result.display, result.works = project.display, dict(project.works)
    result.capitals = {owner:k for owner,k in project.capitals.items() if k in result.cities}
    cloned_lore = project.lore.clone()
    if cloned_lore.cities:
        cloned_lore.cities = {cid: item for cid, item in cloned_lore.cities.items() if cid in result.cities}
    if cloned_lore.events:
        cloned_lore.events = {
            eid: replace(ev, city_ids=tuple(c for c in ev.city_ids if c in result.cities))
            for eid, ev in cloned_lore.events.items()
        }
    result.lore = cloned_lore
    if not project.timeline.is_empty():
        result.timeline = project.timeline.clone(feature_mapping=mapping, valid_cities=result.cities)
        result.sync_active_frame()
    validate_custom_features(copied,ref)
    return result


@dataclass(frozen=True)
class CutPlan:
    before:tuple
    after:tuple
    children:dict


def plan_cut(features,path,dataset,cow=None):
    coords=tuple(tuple(p) for p in path)
    if not 2<=len(coords)<=10000 or any(len(p)!=2 or any(type(v) not in (int,float) or not isfinite(v) for v in p) or not(-180<=p[0]<=180 and -90<=p[1]<=90) for p in coords):
        raise ValueError('绘线需要2至10000个有效经纬度点')
    cutter=LineString(coords)
    if any(abs(a[0]-b[0])>180 for a,b in zip(coords,coords[1:])):raise ValueError('MVP不支持跨日期变更线的绘线')
    if cutter.length<1e-9 or not cutter.is_simple or cutter.is_ring:raise ValueError('绘线退化、自相交或闭合；请画一条不自交的开放边界')
    if cow is None:
        shapes = [geometry(f) for f in features]
        hits=set(map(int,STRtree(shapes).query(cutter)))
    else:
        positions={f.feature_id:i for i,f in enumerate(features)}
        hits={positions[cow.features[int(i)].feature_id] for i in cow.tree.query(cutter) if cow.features[int(i)].feature_id in positions}
        extra=[i for i,f in enumerate(features) if f.feature_id not in cow.by_id]
        shapes = {i:geometry(features[i]) for i in extra}
        if extra:hits.update(extra[int(i)] for i in STRtree([shapes[j] for j in extra]).query(cutter))
    if len(hits)>50:raise ValueError('单次切割涉及超过50个候选地块，请缩小范围')
    output=[];children={}
    for i,f in enumerate(features):
        if i not in hits:output.append(f);continue
        shape = cow.shape_by_id[f.feature_id] if cow is not None and f.feature_id in cow.by_id else shapes[i]
        if not shape.is_valid:raise ValueError('相交源地块几何无效，拒绝自动修复')
        parts=list(shape.geoms) if isinstance(shape,MultiPolygon) else [shape]
        pieces=[];changed=False
        for part in parts:
            cut=list(split(part,cutter).geoms)
            changed|=len(cut)>1;pieces.extend(cut)
        if not changed:output.append(f);continue
        if len(pieces)>64 or any(not isinstance(p,Polygon) or not p.is_valid or p.area<=1e-10 for p in pieces):
            raise ValueError('切割产生过小、过多或无效区域，已拒绝整次操作')
        if shape.symmetric_difference(union_all(pieces)).area>1e-8:raise ValueError('切割覆盖不一致，已拒绝')
        ids=[]
        for n,p in enumerate(sorted(pieces,key=lambda p:(p.bounds,-p.area)),1):
            fid=f'hist:{dataset.dataset_id}:{uuid4()}';ids.append(fid)
            polygons=((tuple(p.exterior.coords),*(tuple(r.coords) for r in p.interiors)),)
            output.append(replace(f,feature_id=fid,name=f'{f.name[:110]} · {n}',polygons=polygons,
                properties={**f.properties,'parent_feature_id':f.feature_id,'split_method':'freehand-v1',
                            **({'base_feature_id':f.properties.get('base_feature_id',f.feature_id)} if cow is not None and (f.feature_id in cow.by_id or 'base_feature_id' in f.properties) else {})}))
        children[f.feature_id]=tuple(ids)
    if not children:raise ValueError('绘线未形成有效切割；请从地块边界外穿过并离开地块')
    if cow is not None:output.sort(key=lambda f:f.feature_id not in cow.by_id)
    result=tuple(output)
    if cow is not None:cow.validate(result,dataset.dataset_id)
    else:validate_custom_features(result,dataset)
    return CutPlan(tuple(features),result,children)


def commit_cut(editor,plan):
    editor._ensure_idle();p=editor.project
    if p.custom_features is not plan.before:raise ValueError('当前地块已变化，请重新预览')
    ids=p.cow.validate(plan.after,p.dataset.dataset_id) if p.cow is not None else validate_custom_features(plan.after,p.dataset)
    regions={key:replace(r,member_feature_ids=tuple(child for fid in r.member_feature_ids for child in plan.children.get(fid,(fid,)))) for key,r in p.regions.items()}
    validate_regions(regions.values(),p.dataset,ids)
    commands=[Command('custom_features','',plan.before,plan.after)]
    if getattr(editor, 'timeline_enabled', False):
        for frame in p.timeline.sorted_frames():
            for parent,children in plan.children.items():
                owner=frame.ownership.get(parent)
                if owner:
                    commands.append(Command('owner',parent,owner,None,frame_id=frame.frame_id))
                    commands.extend(Command('owner',fid,None,owner,frame_id=frame.frame_id) for fid in children)
    else:
        for parent,children in plan.children.items():
            owner=p.ownership.get(parent)
            if owner:
                commands.append(Command('owner',parent,owner,None))
                commands.extend(Command('owner',fid,None,owner) for fid in children)
    commands.extend(Command('region',key,p.regions[key],r) for key,r in regions.items() if r!=p.regions[key])
    return editor._execute(CommandGroup(tuple(commands),'自由手绘切割',origin_frame_id=getattr(editor, 'active_frame_id', None)))
