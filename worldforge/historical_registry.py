"""Explicit, Qt-free historical catalogue. File discovery never grants trust.

Entity nodes describe context, not invented polygons. A missing parent layer may
remain in the tree, but must never be replaced by a child's narrower geography.
"""
from dataclasses import dataclass
import json
from pathlib import Path
import re

from .loader import MapDataError

CATALOG_PATH = Path(__file__).resolve().parents[1] / 'data/historical/registry.json'
LEVELS = {'entity', 'states', 'provinces', 'districts', 'outline', 'user-polygons'}
ALIASES = {'state': 'states', 'province': 'provinces', 'district': 'districts', 'empire-outline': 'outline'}


@dataclass(frozen=True)
class HistoricalMetadata:
    dataset_id: str
    display_name: str
    year: int
    geographic_scope: str
    admin_level: str
    source: str
    license: str
    editable: bool
    parent_id: str | None = None
    status: str = 'experimental'
    coverage_note: str = ''

    @classmethod
    def from_dict(cls, raw, *, legacy=False):
        required = {'dataset_id', 'display_name', 'year', 'geographic_scope', 'admin_level', 'source', 'license', 'editable'}
        if legacy and not required <= raw.keys():
            if {'display_name', 'geographic_scope', 'admin_level', 'editable'} & raw.keys():
                raise MapDataError('新历史元数据不完整；不会将部分字段退回旧版默认值')
            # Legacy v0.6 files remain readable, but have no editing authority.
            return cls(raw['dataset_id'], raw['name'], raw['year'], 'unspecified',
                       ALIASES.get(raw['level'], raw['level']), raw['source'], raw['license'], False,
                       coverage_note='旧清单缺少明确范围或启用状态，仅可预览；补全元数据后才能启用编辑。')
        if not required <= raw.keys():
            raise MapDataError('历史注册元数据缺少 display_name/year/geographic_scope/admin_level/source/license/editable')
        for key in required - {'year', 'editable'}:
            if not isinstance(raw[key], str) or not raw[key].strip():
                raise MapDataError(f'历史注册字段无效：{key}')
        if not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,100}', raw['dataset_id']) or raw['dataset_id'] == 'modern':
            raise MapDataError('历史数据集 ID 无效或使用保留 ID')
        if type(raw['year']) is not int or not -10000 <= raw['year'] <= 10000 or type(raw['editable']) is not bool:
            raise MapDataError('历史年份或 editable 类型无效')
        if raw['admin_level'] not in LEVELS:
            raise MapDataError('历史 admin_level 必须明确为 entity/states/provinces/districts/outline')
        status = raw.get('status', 'experimental')
        if not isinstance(raw.get('coverage_note', ''), str):
            raise MapDataError('历史覆盖说明无效')
        if status not in {'enabled', 'disabled', 'unavailable', 'experimental', 'context'}:
            raise MapDataError('历史数据启用状态无效')
        parent = raw.get('parent_id')
        if parent is not None and (not isinstance(parent, str) or not parent):
            raise MapDataError('历史父节点 ID 无效')
        if raw['admin_level'] == 'entity' and raw['editable']:
            raise MapDataError('结构实体不是可编辑地块')
        return cls(**{k: raw[k] for k in required}, parent_id=parent, status=status,
                   coverage_note=raw.get('coverage_note', ''))


@dataclass(frozen=True)
class RegistryEntry:
    metadata: HistoricalMetadata
    manifest: Path | None
    expected_feature_count: int | None = None
    expected_source_name: str | None = None


class HistoricalRegistry:
    def __init__(self, entries):
        entries = tuple(entries)
        self.entries = {}
        for entry in entries:
            key = entry.metadata.dataset_id
            if key in self.entries:
                raise MapDataError(f'历史注册 ID 重复：{key}')
            self.entries[key] = entry
        for entry in entries:
            meta = entry.metadata
            seen = {meta.dataset_id}
            while meta.parent_id:
                if meta.parent_id not in self.entries or meta.parent_id in seen:
                    raise MapDataError('历史层级包含缺失父节点或循环')
                seen.add(meta.parent_id)
                parent = self.entries[meta.parent_id].metadata
                if parent.year != meta.year:
                    raise MapDataError('父子历史层级年份不同；不能把不同时期层级连接起来')
                if meta.admin_level == 'provinces' and parent.admin_level != 'entity':
                    raise MapDataError('行省层必须隶属于明确的国家/邦实体节点')
                if parent.admin_level == 'entity' and meta.admin_level in {'provinces', 'districts'} and meta.geographic_scope != parent.geographic_scope:
                    raise MapDataError('子层范围与父级实体不一致')
                meta = parent

    @classmethod
    def load(cls, path=CATALOG_PATH):
        path = Path(path).resolve()
        try:
            raw = json.loads(path.read_text(encoding='utf8'))
            if raw.get('format') != 'WorldForgeHistoricalRegistry' or raw.get('version') != 1 or not isinstance(raw.get('entries'), list):
                raise MapDataError('历史注册目录格式无效')
            entries = []
            for item in raw['entries']:
                meta = HistoricalMetadata.from_dict(item)
                manifest = None
                if item.get('manifest'):
                    manifest = (path.parent / item['manifest']).resolve()
                    if not manifest.is_relative_to(path.parent):
                        raise MapDataError('正式历史清单必须位于注册目录内；imports/examples 不会自动成为正式层')
                if meta.status == 'enabled' and manifest is None:
                    raise MapDataError('已启用历史数据缺少清单')
                if meta.status in {'context', 'unavailable', 'disabled'} and meta.editable:
                    raise MapDataError('未启用数据不能声明为可编辑')
                entries.append(RegistryEntry(meta, manifest, item.get('expected_feature_count'), item.get('expected_source_name')))
            return cls(entries)
        except (OSError, TypeError, ValueError, KeyError) as exc:
            raise MapDataError(f'历史注册目录读取失败：{exc}') from exc

    def lineage(self, dataset_id):
        result = []
        meta = self.entries[dataset_id].metadata
        while True:
            result.append(meta)
            if meta.parent_id is None:
                return tuple(reversed(result))
            meta = self.entries[meta.parent_id].metadata

    def load_dataset(self, dataset_id):
        from .historical import load_historical
        if dataset_id not in self.entries:
            raise MapDataError(f'未知历史数据集：{dataset_id}；不会自动选择替代层')
        entry = self.entries[dataset_id]
        if entry.metadata.status != 'enabled' or entry.manifest is None:
            raise MapDataError(f'{entry.metadata.display_name}：未启用或缺少边界；不会使用子层顶替。{entry.metadata.coverage_note}')
        dataset = load_historical(entry.manifest)
        if dataset.metadata != entry.metadata:
            raise MapDataError('正式目录与清单的名称、年份、范围、层级、来源或启用信息不一致')
        if entry.expected_feature_count is not None and len(dataset.features) != entry.expected_feature_count:
            raise MapDataError('正式历史要素数量与核验记录不一致')
        if entry.expected_source_name and any(f.properties.get('source_name') != entry.expected_source_name for f in dataset.features):
            raise MapDataError('正式历史数据混入其他时期或来源的要素')
        for feature in dataset.features:
            start, end = feature.properties.get('start_date'), feature.properties.get('end_date')
            if start and end and not start <= f'{entry.metadata.year:04d}-07-01' <= end:
                raise MapDataError('正式历史数据的有效时间不覆盖所声明年份')
        return dataset
