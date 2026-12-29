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
from .models import MapFeature
from .custom_geography import custom_reference, validate_custom_features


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


def _write_map_entities(project, payload):
    from .cities import write_cities
    write_cities(project,payload)
    from .presentation import write
    write(project,payload)
    from .lore import write_lore
    write_lore(project,payload)
    from .timeline import write_timeline
    write_timeline(project,payload)
    # Keep legacy records byte-compatible when the project has no factions.
    for country in payload['countries']:
        if country['faction_id'] is None:
            del country['faction_id']
    if project.factions:
        payload['factions'] = [asdict(f) for f in project.factions.values()]
    for table in ('countries','factions'):
        for entry in payload.get(table, ()):
            if entry['emblem'] is None:
                del entry['emblem']


def _validate_payload(payload, expected_dataset=None, feature_ids=None, *, allow_cow=False):
    fields = {"dataset", "countries", "ownership", "current_country_id"}
    if not isinstance(payload, dict) or not fields.issubset(payload) or set(payload)-fields-{'geography_metadata', 'reference_layers', 'regions', 'custom_features', 'context_visibility', 'factions','cities','capitals','works','display','lore','timeline'}:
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
    if isinstance(dataset,HistoricalRef) and dataset.dataset_id.startswith('user-cow-') and not allow_cow:
        raise ProjectError('COW数据集必须使用schema 7及经过校验的完整基础数据')
    custom_features = None
    if 'custom_features' in payload:
        raw_features = payload['custom_features']
        try:
            if not isinstance(raw_features, list) or len(raw_features) > 2000:
                raise ValueError('用户历史地块列表无效')
            parsed = []
            for raw in raw_features:
                if not isinstance(raw, dict) or set(raw) != set(MapFeature.__dataclass_fields__):
                    raise ValueError('用户历史地块字段无效')
                polygons = tuple(tuple(tuple(tuple(point) for point in ring) for ring in rings)
                                 for rings in raw['polygons'])
                parsed.append(MapFeature(**dict(raw, polygons=polygons)))
            custom_features = tuple(parsed)
            feature_ids = validate_custom_features(custom_features, dataset)
            if custom_reference(custom_features, dataset.dataset_id, dataset.name, dataset.year) != dataset:
                raise ValueError('内嵌地块与数据集SHA256或覆盖范围不一致')
        except (ValueError, TypeError, AttributeError, IndexError) as exc:
            raise ProjectError(f'用户历史地理数据无效：{exc}') from exc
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
    from .project import Faction
    from .emblem import MAX_TOTAL, read_art
    art_size = 0
    def image(record):
        nonlocal art_size
        try:
            art = read_art(record)
            if art:
                art_size += len(art.data)
                if art_size > MAX_TOTAL:
                    raise ValueError('国旗与徽章总大小超限')
            return art
        except ValueError as exc:
            raise ProjectError(str(exc)) from exc
    factions = {}
    records = payload.get('factions', [])
    if not isinstance(records, list):
        raise ProjectError('阵营列表无效')
    for record in records:
        if not isinstance(record, dict) or set(record)-{'emblem'} != {'faction_id','name','color'}:
            raise ProjectError('阵营记录无效')
        fid = record['faction_id']
        try:
            if not isinstance(fid, str) or str(UUID(fid)) != fid or fid in factions:
                raise ValueError('阵营 ID 无效或重复')
            factions[fid] = Faction(fid,valid_name(record['name'], '阵营'),valid_color(record['color']),image(record))
        except ValueError as exc:
            raise ProjectError(str(exc)) from exc
    countries = {}
    if not isinstance(payload["countries"],list):
        raise ProjectError("国家列表无效")
    for item in payload["countries"]:
        if not isinstance(item,dict) or set(item)-{"faction_id","emblem"} != {"country_id","name","color"}:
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
        fid = item.get('faction_id')
        if fid is not None and (not isinstance(fid,str) or fid not in factions):
            raise ProjectError('国家引用了不存在的阵营')
        countries[cid] = Country(cid,name,color,fid,image(item))
    owners = payload["ownership"]
    if not isinstance(owners,dict):
        raise ProjectError("领土归属表无效")
    for fid,cid in owners.items():
        if not isinstance(fid,str) or not fid or not isinstance(cid,str) or cid not in countries:
            raise ProjectError("领土引用了无效行政区或国家")
        if isinstance(dataset, HistoricalRef) and not dataset.dataset_id.startswith('user-cow-') and not fid.startswith(f'hist:{dataset.dataset_id}:'):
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
    if custom_features is not None and geography is None:
        raise ProjectError('用户提取图层缺少来源和人工范围元数据')
    if custom_features is not None and (geography.geographic_scope != ('user-freehand' if dataset.dataset_id.startswith('user-freehand-') else 'user-extracted')
            or geography.admin_level != 'user-polygons' or not geography.editable
            or geography.status != 'experimental' or geography.parent_id is not None):
        raise ProjectError('用户提取地块只能作为独立、非正式的局部历史图层')
    visibility = payload.get('context_visibility', {})
    if (not isinstance(visibility, dict) or set(visibility) - {'modern', 'historical'}
            or any(type(value) is not bool for value in visibility.values())):
        raise ProjectError('地理参考图层显示设置无效')
    from .cities import read_cities
    try:
        cities,capitals = read_cities(payload,countries,owners,feature_ids)
    except (TypeError,ValueError,OverflowError) as exc:
        raise ProjectError(str(exc)) from exc
    from .presentation import validate
    validate(payload,countries,factions)
    from .lore import read_lore
    try:
        lore = read_lore(payload,countries,factions,cities,art_size=art_size)
    except (TypeError,ValueError,OverflowError) as exc:
        raise ProjectError(str(exc)) from exc
    from .timeline import read_timeline
    try:
        timeline = read_timeline(payload,dataset,countries,factions,cities,feature_ids,dict(owners),capitals)
    except (TypeError,ValueError,OverflowError) as exc:
        raise ProjectError(str(exc)) from exc
    return Project(dataset,countries,dict(owners),current,geography,references,{r.region_id:r for r in regions},custom_features,dict(visibility),factions=factions,cities=cities,capitals=capitals,
                   display=payload.get("display"),works=payload.get("works",{}),lore=lore,timeline=timeline)


def encode_project(project):
    if project.cow is not None:
        from .cow import encode
        return (json.dumps(encode(project),ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf-8')
    payload = {"dataset":asdict(project.dataset), "countries":[asdict(c) for c in project.countries.values()],
               "ownership":dict(project.ownership), "current_country_id":project.current_country_id}
    if project.geography_metadata is not None:
        payload['geography_metadata'] = asdict(project.geography_metadata)
    if project.context_visibility:
        payload['context_visibility'] = dict(project.context_visibility)
    if project.reference_layers:
        payload['reference_layers'] = [asdict(layer) for layer in project.reference_layers]
    if project.regions:
        payload['regions'] = [asdict(r) for r in project.regions.values()]
        # asdict retains tuples; JSON's on-disk representation uses arrays.
        for raw in payload['regions']:
            raw['member_feature_ids'] = list(raw['member_feature_ids'])
    if project.custom_features is not None:
        payload['custom_features'] = [asdict(feature) for feature in project.custom_features]
    _write_map_entities(project,payload)
    _validate_payload(payload)
    envelope = {"format":"WorldForgeProject", "schema_version":6 if project.custom_features is not None else 5 if project.regions else 4 if project.reference_layers else (3 if project.geography_metadata else (2 if isinstance(project.dataset, HistoricalRef) else 1)), "payload":payload,
                "sha256":hashlib.sha256(_canonical(payload)).hexdigest()}
    return (json.dumps(envelope,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode("utf-8")


def decode_project(data, expected_dataset=None, feature_ids=None):
    try:
        envelope = json.loads(data.decode("utf-8-sig"),object_pairs_hook=_pairs,
                              parse_constant=lambda value: (_ for _ in ()).throw(ProjectError("非法JSON数值")))
        if not isinstance(envelope,dict) or set(envelope) != {"format","schema_version","payload","sha256"}:
            raise ProjectError("不是完整的WorldForge项目文件")
        if envelope['format']=='WorldForgeProject' and type(envelope['schema_version']) is int and envelope['schema_version']==7:
            from .cow import decode
            try:return decode(envelope,expected_dataset)
            except (ValueError,OSError,KeyError,TypeError,AttributeError,IndexError) as exc:
                raise ProjectError(f'schema 7无法恢复，基础数据必须可用且指纹匹配：{exc}') from exc
        if envelope["format"] != "WorldForgeProject" or type(envelope["schema_version"]) is not int or envelope["schema_version"] not in {1, 2, 3, 4, 5, 6}:
            raise ProjectError("不支持的项目格式或版本")
        if (envelope['schema_version'] == 6) != ('custom_features' in envelope.get('payload', {})):
            raise ProjectError('存档版本与内嵌用户历史地块不一致')
        if envelope['schema_version'] not in {4, 5, 6} and (envelope['schema_version'] in {2, 3}) != ('dataset_id' in envelope.get('payload', {}).get('dataset', {})):
            raise ProjectError('存档版本与地理数据类型不一致')
        if envelope['schema_version'] not in {4, 5, 6} and (envelope['schema_version'] == 3) != ('geography_metadata' in envelope.get('payload', {})):
            raise ProjectError('存档版本与历史范围元数据不一致')
        if envelope['schema_version'] != 6 and (envelope['schema_version'] == 5) != ('regions' in envelope.get('payload', {})):
            raise ProjectError('存档版本与地区字段不一致')
        if envelope['schema_version'] not in {5, 6} and (envelope['schema_version'] == 4) != ('reference_layers' in envelope.get('payload', {})):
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
        project.reference_layers = [_recover_garbled_reference(layer, Path(path).resolve().parent)
                                    for layer in project.reference_layers]
        return project,hashlib.sha256(data).hexdigest()
    except OSError as exc:
        raise ProjectError(f"无法读取项目：{exc}") from exc


def _recover_garbled_reference(layer, project_directory):
    """Irreversible replacement characters need hash matching, not guessed decoding.

    Search only existing local parent directories, nonrecursively, with bounded
    candidates/bytes. Normal missing paths still require explicit relinking.
    """
    original = Path(layer.image_path)
    if '\ufffd' not in layer.image_path or original.exists(): return layer
    matches, inspected, total = [], set(), 0
    try:
        for directory in (original.parent, project_directory):
            if not directory.is_dir(): continue
            for candidate in directory.iterdir():
                if candidate in inspected or candidate.suffix.lower() not in {'.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.webp'}:
                    continue
                if not candidate.is_file(): continue
                inspected.add(candidate)
                size = candidate.stat().st_size
                total += size
                if len(inspected) > 32 or total > 256_000_000: return layer
                with candidate.open('rb') as stream:
                    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                if digest == layer.image_sha256: matches.append(candidate)
    except OSError:
        return layer
    return replace(layer, image_path=str(matches[0].resolve())) if len(matches) == 1 else layer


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
    if project.cow is not None and path.exists():
        try:
            if json.loads(path.read_text(encoding='utf-8-sig')).get('schema_version')==6:
                raise ProjectError('禁止用schema 7覆盖schema 6原档；请选择新文件')
        except (UnicodeError,json.JSONDecodeError):pass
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
