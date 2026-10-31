"""Logical user regions, independent of source geometry and country ownership."""
from dataclasses import dataclass
from uuid import UUID


def dataset_key(dataset):
    # Modern/custom datasets have no explicit ID; include the complete dependency.
    if hasattr(dataset, 'dataset_id'):
        return dataset.dataset_id
    import hashlib
    import json
    from dataclasses import asdict
    return 'modern:' + hashlib.sha256(json.dumps(asdict(dataset), sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class Region:
    region_id: str
    name: str
    dataset_id: str
    member_feature_ids: tuple[str, ...]
    description: str = ''


def validate_regions(regions, dataset, feature_ids=None):
    seen_ids, seen_members = set(), set()
    for r in regions:
        if not isinstance(r.region_id, str) or str(UUID(r.region_id)) != r.region_id or r.region_id in seen_ids:
            raise ValueError('地区 ID 无效或重复')
        if not isinstance(r.name, str) or not 1 <= len(r.name.strip()) <= 120:
            raise ValueError('地区名称须为1至120个字符')
        if not isinstance(r.description, str) or len(r.description) > 4000:
            raise ValueError('地区描述无效或过长')
        if r.dataset_id != dataset_key(dataset):
            raise ValueError('地区属于其他地理数据集，禁止跨数据集分组')
        members = r.member_feature_ids
        if not members or any(not isinstance(fid, str) or not fid for fid in members):
            raise ValueError('地区必须包含有效成员；移除全部成员请删除地区')
        if len(set(members)) != len(members) or seen_members.intersection(members):
            raise ValueError('成员已经属于其他地区或存在重复成员')
        if feature_ids is not None and not set(members).issubset(feature_ids):
            raise ValueError('地区含有当前数据集不存在的地块')
        if hasattr(dataset, 'dataset_id') and not dataset.dataset_id.startswith('user-cow-') and any(not fid.startswith(f'hist:{dataset.dataset_id}:') for fid in members):
            raise ValueError('历史地区含有其他数据集的地块')
        seen_ids.add(r.region_id)
        seen_members.update(members)


def ownership_status(region, project):
    owners = {project.ownership.get(fid) for fid in region.member_feature_ids}
    if len(owners) > 1:
        return '混合归属'
    owner = next(iter(owners))
    return project.countries[owner].name if owner else '无归属'
