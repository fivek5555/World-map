"""Strict JSON project validation, checksums, backups and guarded atomic saves."""
from dataclasses import asdict, replace
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import tempfile
from uuid import UUID

from .regions import Region, validate_regions
from .project import Country, DatasetRef, Project, valid_color, valid_name
from .historical import HistoricalRef
from .historical_registry import HistoricalMetadata, ALIASES
from .georeferencing import ControlPoint, ReferenceLayer, validate_reference


class ProjectError(ValueError):
    pass


class SaveConflict(ProjectError):
    pass


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ProjectError(f"存档包含重复字段：{key}")
        result[key] = value
    return result


def _validate_payload(payload, expected_dataset=None, feature_ids=None):
    fields = {"dataset", "countries", "ownership", "current_country_id"}
    if not isinstance(payload, dict) or not fields.issubset(payload) or set(payload)-fields-{'geography_metadata', 'reference_layers', 'regions'}:
        raise ProjectError("项目字段不完整或无法识别")
    metadata = payload["dataset"]
    if not isinstance(metadata, dict):
        raise ProjectError("缺少行政区数据版本信息")
    if 'dataset_id' in metadata:
        if set(metadata) != set(HistoricalRef.__dataclass_fields__):
            raise ProjectError('历史数据集版本字段无效')
        strings = set(metadata)-{'year', 'bounds'}
        if any(not isinstance(metadata[k], str) or not metadata[k].strip() for k in strings):
            raise ProjectError('历史数据集元数据无效')
        if (type(metadata['year']) is not int or not -10000 <= metadata['year'] <= 10000
                or not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,100}', metadata['dataset_id'])
                or not re.fullmatch(r'[0-9a-f]{64}', metadata['sha256'])):
            raise ProjectError('历史数据集 ID、年份或 SHA256 无效')
        if metadata['geometry_policy'] not in {'strict', 'make_valid'}:
            raise ProjectError('历史几何处理策略无效')
        if not re.fullmatch(r'[0-9a-f]{64}', metadata['mapping_sha256']):
            raise ProjectError('历史数据字段映射指纹无效')
        bounds = metadata['bounds']
        if (not isinstance(bounds, (list, tuple)) or len(bounds) != 4
                or any(type(v) not in (int, float) or not __import__('math').isfinite(v) for v in bounds)
                or not -180 <= bounds[0] < bounds[2] <= 180 or not -90 <= bounds[1] < bounds[3] <= 90):
            raise ProjectError('历史数据覆盖范围无效')
        metadata = dict(metadata, bounds=tuple(bounds))
        dataset = HistoricalRef(**metadata)
    else:
        if set(metadata) != {"source", "version", "sha256", "layer"}:
            raise ProjectError("缺少行政区数据版本信息")
        if any(not isinstance(v,str) or not v for v in metadata.values()) or metadata["layer"] != "ADM1" or not re.fullmatch(r"[0-9a-f]{64}",metadata["sha256"]):
            raise ProjectError("行政区数据版本信息无效")
        dataset = DatasetRef(**metadata)
    if expected_dataset is not None and dataset != expected_dataset:
        raise ProjectError("存档的行政区数据版本或SHA256与当前数据不一致；未加载存档")
    geography = None
    if 'geography_metadata' in payload:
        try:
            raw = payload['geography_metadata']
            if not isinstance(raw, dict) or set(raw) != set(HistoricalMetadata.__dataclass_fields__):
                raise ValueError('历史范围元数据字段无效')
            geography = HistoricalMetadata.from_dict(raw)
            if (not isinstance(dataset, HistoricalRef) or geography.dataset_id != dataset.dataset_id
                    or geography.year != dataset.year or geography.source != dataset.source
                    or geography.license != dataset.license
                    or geography.admin_level != ALIASES.get(dataset.layer, dataset.layer)):
                raise ValueError('存档范围、年份、层级或来源与地理依赖不一致')
        except ValueError as exc:
            raise ProjectError(str(exc)) from exc
    countries = {}
    if not isinstance(payload["countries"],list):
        raise ProjectError("国家列表无效")
    for item in payload["countries"]:
        if not isinstance(item,dict) or set(item) != {"country_id","name","color"}:
            raise ProjectError("国家记录无效")
        cid = item["country_id"]
        try:
            if not isinstance(cid,str) or str(UUID(cid)) != cid:
                raise ValueError("国家ID无效")
            name, color = valid_name(item["name"]), valid_color(item["color"])
        except (ValueError, AttributeError) as exc:
            raise ProjectError(str(exc)) from exc
        if cid in countries:
            raise ProjectError("国家ID重复")
        countries[cid] = Country(cid,name,color)
    owners = payload["ownership"]
    if not isinstance(owners,dict):
        raise ProjectError("领土归属表无效")
    for fid,cid in owners.items():
        if not isinstance(fid,str) or not fid or not isinstance(cid,str) or cid not in countries:
            raise ProjectError("领土引用了无效行政区或国家")
        if isinstance(dataset, HistoricalRef) and not fid.startswith(f'hist:{dataset.dataset_id}:'):
            raise ProjectError('历史领土引用了其他数据集的 ID；不会自动转换现代归属')
        if feature_ids is not None and fid not in feature_ids:
            raise ProjectError(f"当前数据集缺少存档行政区：{fid}")
    current = payload["current_country_id"]
    if current is not None and (not isinstance(current,str) or current not in countries):
        raise ProjectError("当前编辑国家ID无效")
    references = []
    raw_layers = payload.get('reference_layers', [])
    if not isinstance(raw_layers, list) or len(raw_layers) > 100:
        raise ProjectError('参考图层列表无效（最多100层）')
    try:
        for item in raw_layers:
            if not isinstance(item, dict) or set(item) not in (set(ReferenceLayer.__dataclass_fields__), set(ReferenceLayer.__dataclass_fields__)-{'adjustment'}):
                raise ValueError('参考图层字段无效')
            raw = dict(item)
            raw['adjustment'] = tuple(raw.get('adjustment', (0, 0, 0, 1)))
            raw['control_points'] = tuple(ControlPoint(**p) for p in raw['control_points'])
            raw['transform'] = tuple(raw['transform']) if raw['transform'] is not None else None
            references.append(validate_reference(ReferenceLayer(**raw)))
        if len({r.layer_id for r in references}) != len(references):
            raise ValueError('参考图层 ID 重复')
    except (ValueError, TypeError, AttributeError) as exc:
        raise ProjectError(f'参考图层无效：{exc}') from exc
    raw_regions = payload.get('regions', [])
    if not isinstance(raw_regions, list):
        raise ProjectError('地区列表无效')
    regions = []
    try:
        for raw in raw_regions:
            if not isinstance(raw, dict) or set(raw) != set(Region.__dataclass_fields__) or not isinstance(raw['member_feature_ids'], list):
                raise ValueError('地区记录字段无效')
            regions.append(Region(**dict(raw, member_feature_ids=tuple(raw['member_feature_ids']))))
        validate_regions(regions, dataset, feature_ids)
    except (ValueError, TypeError, AttributeError) as exc:
        raise ProjectError(f'地区数据无效：{exc}') from exc
    return Project(dataset,countries,dict(owners),current,geography,references,{r.region_id:r for r in regions})


def encode_project(project):
    payload = {"dataset":asdict(project.dataset), "countries":[asdict(c) for c in project.countries.values()],
               "ownership":dict(project.ownership), "current_country_id":project.current_country_id}
    if project.geography_metadata is not None:
        payload['geography_metadata'] = asdict(project.geography_metadata)
    if project.reference_layers:
        payload['reference_layers'] = [asdict(layer) for layer in project.reference_layers]
    if project.regions:
        payload['regions'] = [asdict(r) for r in project.regions.values()]
        # asdict retains tuples; JSON's on-disk representation uses arrays.
        for raw in payload['regions']:
            raw['member_feature_ids'] = list(raw['member_feature_ids'])
    _validate_payload(payload)
    envelope = {"format":"WorldForgeProject", "schema_version":5 if project.regions else 4 if project.reference_layers else (3 if project.geography_metadata else (2 if isinstance(project.dataset, HistoricalRef) else 1)), "payload":payload,
                "sha256":hashlib.sha256(_canonical(payload)).hexdigest()}
    return (json.dumps(envelope,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode("utf-8")


def decode_project(data, expected_dataset=None, feature_ids=None):
    try:
        envelope = json.loads(data.decode("utf-8-sig"),object_pairs_hook=_pairs,
                              parse_constant=lambda value: (_ for _ in ()).throw(ProjectError("非法JSON数值")))
        if not isinstance(envelope,dict) or set(envelope) != {"format","schema_version","payload","sha256"}:
            raise ProjectError("不是完整的WorldForge项目文件")
        if envelope["format"] != "WorldForgeProject" or type(envelope["schema_version"]) is not int or envelope["schema_version"] not in {1, 2, 3, 4, 5}:
            raise ProjectError("不支持的项目格式或版本")
        if envelope['schema_version'] not in {4, 5} and (envelope['schema_version'] in {2, 3}) != ('dataset_id' in envelope.get('payload', {}).get('dataset', {})):
            raise ProjectError('存档版本与地理数据类型不一致')
        if envelope['schema_version'] not in {4, 5} and (envelope['schema_version'] == 3) != ('geography_metadata' in envelope.get('payload', {})):
            raise ProjectError('存档版本与历史范围元数据不一致')
        if (envelope['schema_version'] == 5) != ('regions' in envelope.get('payload', {})):
            raise ProjectError('存档版本与地区字段不一致')
        if envelope['schema_version'] != 5 and (envelope['schema_version'] == 4) != ('reference_layers' in envelope.get('payload', {})):
            raise ProjectError('存档版本与参考图层字段不一致')
        digest = envelope["sha256"]
        if not isinstance(digest,str) or not re.fullmatch(r"[0-9a-f]{64}",digest) or not hmac.compare_digest(digest,hashlib.sha256(_canonical(envelope["payload"])).hexdigest()):
            raise ProjectError("存档完整性校验失败，文件可能已损坏")
        return _validate_payload(envelope["payload"],expected_dataset,feature_ids)
    except ProjectError:
        raise
    except (UnicodeError, ValueError, TypeError, AttributeError, RecursionError) as exc:
        raise ProjectError(f"无法解析存档：{exc}") from exc


def load_project(path, expected_dataset, feature_ids):
    try:
        data = Path(path).read_bytes()
        project = decode_project(data,expected_dataset,feature_ids)
        project.reference_layers = [replace(layer, image_path=str((Path(path).resolve().parent / layer.image_path).resolve()))
                                    for layer in project.reference_layers]
        return project,hashlib.sha256(data).hexdigest()
    except OSError as exc:
        raise ProjectError(f"无法读取项目：{exc}") from exc


def _write_temp(path, data):
    descriptor, filename = tempfile.mkstemp(prefix=f".{path.name}.",suffix=".tmp",dir=path.parent)
    temporary = Path(filename)
    try:
        with os.fdopen(descriptor,"wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        return temporary
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def save_project(path, project, *, expected_token=None, overwrite=False):
    path = Path(path)
    if path.suffix.lower() != ".json":
        raise ProjectError("项目存档必须使用.json扩展名；不会覆盖GeoJSON地图")
    references = []
    for layer in project.reference_layers:
        image_path = Path(layer.image_path)
        if not image_path.is_absolute():
            image_path = image_path.resolve()
        try:
            stored_path = os.path.relpath(image_path, path.resolve().parent)
        except ValueError:  # Different Windows drive: keep an absolute path.
            stored_path = str(image_path)
        references.append(replace(layer, image_path=stored_path))
    data = encode_project(replace(project, reference_layers=references))
    decode_project(data,project.dataset)
    temporary = None
    backup_temp = None
    try:
        old = path.read_bytes() if path.exists() else None
        actual_token = hashlib.sha256(old).hexdigest() if old is not None else None
        if expected_token is not None and expected_token != actual_token:
            raise SaveConflict("存档已被外部修改或删除；请另存为，避免覆盖")
        if old is not None and expected_token is None and not overwrite:
            raise SaveConflict("目标文件已存在，需要明确确认覆盖")
        temporary = _write_temp(path,data)
        # Verify the exact bytes written before replacing anything.
        decode_project(temporary.read_bytes(),project.dataset)
        if old is not None:
            backup_temp = _write_temp(path,old)
            os.replace(backup_temp,path.with_name(path.name+".bak"))
            backup_temp = None
        current = path.read_bytes() if path.exists() else None
        if current != old:
            raise SaveConflict("保存期间目标文件发生变化；请另存为")
        if old is None:
            # On Windows rename refuses an unexpected existing destination.
            os.rename(temporary,path)
        else:
            os.replace(temporary,path)
        temporary = None
        return hashlib.sha256(data).hexdigest()
    except OSError as exc:
        raise ProjectError(f"保存失败，原文件未主动删除：{exc}") from exc
    finally:
        for leftover in (temporary,backup_temp):
            if leftover is not None:
                leftover.unlink(missing_ok=True)
