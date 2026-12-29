"""Qt-independent fictional countries, exclusive territory ownership and history."""
from collections import Counter
from dataclasses import dataclass, field, replace
import re
from uuid import uuid4

from .emblem import Emblem, MAX_TOTAL, validate as validate_emblem
from .cities import City, CityEditing
from .lore import LORE_COMMAND_KINDS, LoreArchive, LoreEditing, total_portrait_bytes
from .timeline import TIMELINE_COMMAND_KINDS, TimelineArchive, TimelineEditing
from .regions import Region, dataset_key, validate_regions
from .loader import ADM1_SHA256
from .historical import HistoricalRef
from .historical_registry import HistoricalMetadata
from .georeferencing import ReferenceLayer, validate_reference


@dataclass(frozen=True)
class DatasetRef:
    source: str = "Natural Earth"
    version: str = "v5.1.2"
    sha256: str = ADM1_SHA256
    layer: str = "ADM1"


@dataclass(frozen=True)
class Faction:
    faction_id: str
    name: str
    color: str
    emblem: Emblem | None = None


@dataclass(frozen=True)
class Country:
    country_id: str
    name: str
    color: str
    faction_id: str | None = None
    emblem: Emblem | None = None


def valid_name(value, subject="国家"):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 80:
        raise ValueError(f"{subject}名称须为1至80个字符")
    return value.strip()


def valid_color(value):
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ValueError("颜色必须是 #RRGGBB")
    return value.lower()


@dataclass
class Project:
    dataset: DatasetRef | HistoricalRef = field(default_factory=DatasetRef)
    countries: dict[str, Country] = field(default_factory=dict)
    ownership: dict[str, str] = field(default_factory=dict)
    current_country_id: str | None = None
    geography_metadata: HistoricalMetadata | None = None
    reference_layers: list[ReferenceLayer] = field(default_factory=list)

    regions: dict[str, Region] = field(default_factory=dict)
    custom_features: tuple | None = None
    context_visibility: dict = field(default_factory=dict)
    cow: object | None = None
    factions: dict[str, Faction] = field(default_factory=dict)
    cities: dict[str, City] = field(default_factory=dict)
    capitals: dict[str, str] = field(default_factory=dict)

    display: dict | None = None
    works: dict = field(default_factory=dict)
    lore: LoreArchive = field(default_factory=LoreArchive)
    timeline: TimelineArchive = field(default_factory=TimelineArchive)

    def __post_init__(self):
        if not self.timeline.is_empty():
            self.sync_active_frame()

    def sync_active_frame(self):
        """将当前活动时间节点投影到顶层 ownership/capitals 及各国家 faction_id。"""
        frame = self.timeline.active_frame
        if frame is None:
            return
        self.ownership = frame.ownership
        self.capitals = frame.capitals
        for cid, country in list(self.countries.items()):
            target_fid = frame.factions.get(cid)
            if country.faction_id != target_fid:
                self.countries[cid] = replace(country, faction_id=target_fid)

    def switch_active_frame(self, frame_id: str):
        if frame_id not in self.timeline.frames:
            raise ValueError("目标时间节点不存在")
        self.timeline.active_frame_id = frame_id
        self.sync_active_frame()

    def display_country(self, country_id: str) -> Country:
        """返回应用当前时间节点年代覆写（国名/颜色）后的统一展示国家身份。"""
        base = self.countries[country_id]
        frame = self.timeline.active_frame
        if frame is None:
            return base
        ov = frame.country_overrides.get(country_id)
        if ov is None:
            return base
        return replace(
            base,
            name=ov.name if ov.name is not None else base.name,
            color=ov.color if ov.color is not None else base.color,
        )

    def map_color(self, country_id, faction_mode=False):
        if country_id is None:
            return "#a8a092"
        country = self.display_country(country_id)
        if not faction_mode:
            return country.color
        return self.factions[country.faction_id].color if country.faction_id else "#9b9fa2"

    def counts(self):
        return Counter(self.ownership.values())


@dataclass(frozen=True)
class Change:
    feature_ids: frozenset[str] = frozenset()
    countries_changed: bool = False
    geometry_changed: bool = False
    city_ids: frozenset[str] = frozenset()
    cities_only: bool = False
    art_only: bool = False
    lore_only: bool = False
    timeline_meta_only: bool = False
    switch_to_frame_id: str | None = None


@dataclass(frozen=True)
class Command:
    kind: str
    key: str
    before: object
    after: object
    frame_id: str | None = None


@dataclass(frozen=True)
class CommandGroup:
    """One domain operation, reversible as a unit; no Qt or scenario state."""
    commands: tuple[Command, ...]
    label: str
    restore_current: bool = False
    current_before: str | None = None
    current_after: str | None = None
    origin_frame_id: str | None = None


@dataclass
class Stroke:
    owner: str | None
    before: dict[str, str | None] = field(default_factory=dict)
    seen: set[str] = field(default_factory=set)
    frame_id: str | None = None


class Editor(TimelineEditing, LoreEditing, CityEditing):
    def __init__(self, project: Project, feature_ids):
        self.project = project
        self.feature_ids = frozenset(feature_ids)
        self._commands: list[Command | CommandGroup] = []
        self._index = 0
        self._clean_index: int | None = 0
        self._stroke: Stroke | None = None

    @property
    def dirty(self):
        return self._clean_index != self._index or bool(self._stroke and self._stroke.before)

    @property
    def can_undo(self):
        return not self.stroke_active and self._index > 0

    @property
    def can_redo(self):
        return not self.stroke_active and self._index < len(self._commands)

    @property
    def stroke_active(self):
        return self._stroke is not None

    @property
    def history_position(self):
        return self._index

    def _ensure_idle(self):
        if self.stroke_active:
            raise ValueError("请先完成或取消当前笔划")

    def mark_saved(self):
        self._ensure_idle()
        self._clean_index = self._index

    def mark_unsaved(self):
        self._clean_index = None

    def set_current(self, country_id):
        if country_id is not None and country_id not in self.project.countries:
            raise ValueError("架空国家不存在")
        self.project.current_country_id = country_id

    def _check_emblem(self, art, previous=None, *, exclude_person_id=None):
        if art is None:
            return
        validate_emblem(art)
        p = self.project
        size = sum(len(c.emblem.data) for table in (p.countries, p.factions)
                   for c in table.values() if c is not previous and c.emblem)
        size += total_portrait_bytes(p.lore, exclude_person_id=exclude_person_id)
        if size + len(art.data) > MAX_TOTAL:
            raise ValueError('国旗、徽章与人物肖像编码合计不能超过 64 MiB')

    def create_country(self, name, color, *, emblem=None):
        self._ensure_idle()
        self._check_emblem(emblem)
        country_id = str(uuid4())
        country = Country(country_id, valid_name(name), valid_color(color), emblem=emblem)
        event = self._execute(Command("country", country_id, None, country))
        self.set_current(country_id)
        return country_id, event

    def create_faction(self, name, color, *, emblem=None):
        self._ensure_idle()
        self._check_emblem(emblem)
        fid = str(uuid4())
        faction = Faction(fid, valid_name(name, "阵营"), valid_color(color), emblem)
        return fid, self._execute(Command('faction', fid, None, faction))

    def update_identity(self, key, *, faction=False, name=None, color=None, emblem=...):
        """Commit the entire dialog as one undoable command, retaining membership."""
        self._ensure_idle()
        p = self.project
        old = (p.factions if faction else p.countries)[key]
        art = old.emblem if emblem is ... else emblem
        if art != old.emblem:
            self._check_emblem(art, old)
        new = replace(old, name=old.name if name is None else valid_name(name, '阵营' if faction else '国家'),
                      color=old.color if color is None else valid_color(color), emblem=art)
        if old == new:
            return Change(art_only=True)
        if (old.name, old.color) == (new.name, new.color):
            kind = 'badge' if faction else 'flag'
        else:
            kind = 'faction' if faction else 'country'
        return self._execute(Command(kind, key, old, new))

    def set_emblem(self, key, art, *, faction=False):
        return self.update_identity(key, faction=faction, emblem=art)

    def update_faction(self, fid, *, name=None, color=None):
        return self.update_identity(fid, faction=True, name=name, color=color)

    def transfer_members(self, country_ids, fid):
        self._ensure_idle()
        if fid is not None and fid not in self.project.factions:
            raise ValueError('目标阵营不存在')
        frame_id = self.active_frame_id
        commands = []
        for cid in dict.fromkeys(country_ids):
            if cid not in self.project.countries:
                raise ValueError('成员国不存在')
            c = self.project.countries[cid]
            if c.faction_id != fid:
                commands.append(Command('frame_faction', cid, c.faction_id, fid, frame_id=frame_id))
        return self._execute(CommandGroup(tuple(commands), '调整阵营成员', origin_frame_id=frame_id))

    def delete_faction(self, fid):
        self._ensure_idle()
        faction = self.project.factions[fid]
        commands = list(self._timeline_commands_for_deleted_faction(fid))
        commands.extend(self._lore_commands_for_deleted_faction(fid))
        commands.append(Command('faction', fid, faction, None))
        return self._execute(CommandGroup(tuple(commands), '解散阵营', origin_frame_id=self.active_frame_id))

    def create_region(self, name, members, description=''):
        self._ensure_idle()
        region = Region(str(uuid4()), name.strip(), dataset_key(self.project.dataset), tuple(sorted(set(members))), description)
        validate_regions([*self.project.regions.values(), region], self.project.dataset, self.feature_ids)
        return region.region_id, self._execute(Command('region', region.region_id, None, region))

    def update_region(self, region_id, *, name=None, members=None, description=None):
        self._ensure_idle()
        old = self.project.regions[region_id]
        new = replace(old, name=old.name if name is None else name.strip(),
                      member_feature_ids=old.member_feature_ids if members is None else tuple(sorted(set(members))),
                      description=old.description if description is None else description)
        validate_regions([r for key, r in self.project.regions.items() if key != region_id]+[new], self.project.dataset, self.feature_ids)
        return self._execute(Command('region', region_id, old, new))

    def delete_region(self, region_id):
        return self._execute(Command('region', region_id, self.project.regions[region_id], None))

    def assign_region(self, region_id, country_id):
        validate_regions(self.project.regions.values(), self.project.dataset, self.feature_ids)
        return self.assign_many(self.project.regions[region_id].member_feature_ids, country_id)

    def set_reference_layers(self, layers):
        layers = tuple(validate_reference(layer) for layer in layers)
        if len(layers) > 100:
            raise ValueError('最多支持100个参考层')
        if len({layer.layer_id for layer in layers}) != len(layers):
            raise ValueError('参考图层 ID 重复')
        return self._execute(Command('references', '', tuple(self.project.reference_layers), layers))

    def set_custom_features(self, features):
        from .custom_geography import validate_custom_features
        if self.project.custom_features is None:
            raise ValueError('只能在独立用户历史图层修改地块')
        features = tuple(features)
        ids = (self.project.cow.validate(features,self.project.dataset.dataset_id) if self.project.cow is not None
               else validate_custom_features(features, self.project.dataset))
        if self.timeline_enabled:
            if any(not set(frame.ownership).issubset(ids) for frame in self.project.timeline.frames.values()):
                raise ValueError('请先清除待删除地块在各时间节点上的归属')
        elif not set(self.project.ownership).issubset(ids):
            raise ValueError('请先清除待删除地块的归属')
        validate_regions(self.project.regions.values(), self.project.dataset, ids)
        return self._execute(Command('custom_features', '', self.project.custom_features, features))

    def update_country(self, country_id, *, name=None, color=None):
        return self.update_identity(country_id, name=name, color=color)

    def assign(self, feature_id, country_id):
        return self.assign_many((feature_id,), country_id)

    def assign_many(self, feature_ids, country_id):
        self._ensure_idle()
        ids = frozenset(feature_ids)
        if not ids.issubset(self.feature_ids):
            raise ValueError("批量操作含有不属于当前数据集的行政区ID")
        self._validate_owner(country_id)
        frame_id = self.active_frame_id
        commands = tuple(Command("owner", fid, self.project.ownership.get(fid), country_id, frame_id=frame_id)
                         for fid in sorted(ids) if self.project.ownership.get(fid) != country_id)
        return self._execute(CommandGroup(commands, "批量划归" if country_id else "批量清除", origin_frame_id=frame_id))

    def _validate_owner(self, country_id):
        if country_id is not None and country_id not in self.project.countries:
            raise ValueError("架空国家不存在")

    def delete_country(self, country_id):
        self._ensure_idle()
        if country_id not in self.project.countries:
            raise ValueError("架空国家不存在")
        if self.timeline_enabled:
            territory_cmds = self._timeline_commands_for_deleted_country(country_id)
        else:
            territory_cmds = tuple(
                Command("owner", fid, country_id, None)
                for fid, owner in sorted(self.project.ownership.items())
                if owner == country_id
            )
        commands = (
            territory_cmds
            + self._lore_commands_for_deleted_country(country_id)
            + (Command("country", country_id, self.project.countries[country_id], None),)
        )
        current = self.project.current_country_id
        return self._execute(CommandGroup(
            commands, "删除国家", True, current, None if current == country_id else current,
            origin_frame_id=self.active_frame_id,
        ))

    def begin_stroke(self, country_id):
        self._ensure_idle()
        self._validate_owner(country_id)
        self._stroke = Stroke(country_id, frame_id=self.active_frame_id)

    def paint(self, feature_id):
        if self._stroke is None:
            raise ValueError("没有进行中的笔划")
        if feature_id not in self.feature_ids:
            raise ValueError("行政区ID不属于当前数据集")
        stroke = self._stroke
        if feature_id in stroke.seen:
            return Change()
        stroke.seen.add(feature_id)
        old = self.project.ownership.get(feature_id)
        if old == stroke.owner:
            return Change()
        stroke.before[feature_id] = old
        return self._apply(Command("owner", feature_id, old, stroke.owner, frame_id=stroke.frame_id), True)

    def commit_stroke(self):
        if self._stroke is None:
            return Change()
        stroke, self._stroke = self._stroke, None
        commands = tuple(Command("owner", fid, old, stroke.owner, frame_id=stroke.frame_id)
                         for fid, old in sorted(stroke.before.items()))
        return self._execute(CommandGroup(commands, "画笔笔划" if stroke.owner else "橡皮擦笔划",
                                          origin_frame_id=stroke.frame_id))

    def cancel_stroke(self):
        if self._stroke is None:
            return Change()
        stroke, self._stroke = self._stroke, None
        for fid, old in stroke.before.items():
            self._apply(Command("owner", fid, old, stroke.owner, frame_id=stroke.frame_id), False)
        return Change(frozenset(stroke.before), bool(stroke.before))

    def _apply(self, command, forward):
        if isinstance(command, CommandGroup):
            affected = set()
            city_ids = set()
            has_city = False
            has_art = False
            has_lore = False
            has_tl_meta = False
            has_other = False
            countries_changed = False
            geometry_changed = False
            switched_frame = None
            for child in command.commands if forward else reversed(command.commands):
                event = self._apply(child, forward)
                affected.update(event.feature_ids)
                city_ids.update(event.city_ids)
                countries_changed |= event.countries_changed
                geometry_changed |= event.geometry_changed
                if event.switch_to_frame_id is not None:
                    switched_frame = event.switch_to_frame_id
                if event.cities_only:
                    has_city = True
                elif event.art_only:
                    has_art = True
                elif event.lore_only:
                    has_lore = True
                elif event.timeline_meta_only:
                    has_tl_meta = True
                else:
                    has_other = True
            if command.restore_current:
                self.project.current_country_id = command.current_after if forward else command.current_before
            lore_only = has_lore and not (has_city or has_art or has_tl_meta or has_other)
            timeline_meta_only = has_tl_meta and not (has_city or has_art or has_lore or has_other)
            cities_only = has_city and not (has_art or has_other or switched_frame is not None)
            art_only = has_art and not (has_city or has_other or switched_frame is not None)
            return Change(frozenset(affected), countries_changed, geometry_changed,
                          frozenset(city_ids), cities_only, art_only, lore_only,
                          timeline_meta_only, switched_frame)
        if command.kind in TIMELINE_COMMAND_KINDS:
            return self._apply_timeline_command(command, forward)
        if command.kind in LORE_COMMAND_KINDS:
            return self._apply_lore_command(command, forward)
        value = command.after if forward else command.before
        if command.kind in ('flag', 'badge'):
            if command.kind == 'badge':
                self.project.factions[command.key] = value
            else:
                # 严禁覆盖当前活动帧的国家阵营归属，仅更新共享国旗
                existing = self.project.countries[command.key]
                self.project.countries[command.key] = replace(existing, emblem=value.emblem)
            return Change(art_only=True)
        if command.kind == 'city':
            if value is None:
                self.project.cities.pop(command.key, None)
            else:
                self.project.cities[command.key] = value
            return Change(city_ids=frozenset((command.key,)), cities_only=True)
        if command.kind == 'capital':
            if command.frame_id is not None and self.timeline_enabled:
                table = self.project.timeline.frames[command.frame_id].capitals
                is_active = command.frame_id == self.active_frame_id
            else:
                table = self.project.capitals
                is_active = True
            if value is None:
                table.pop(command.key, None)
            else:
                table[command.key] = value
            if is_active:
                keys = (command.before, command.after)
                return Change(city_ids=frozenset(k for k in keys if k), cities_only=True)
            return Change(cities_only=True)
        if command.kind == 'custom_features':
            from .custom_geography import custom_reference
            previous = self.feature_ids
            old_features={f.feature_id:f for f in self.project.custom_features}
            self.project.custom_features = tuple(value)
            self.feature_ids = frozenset(f.feature_id for f in value)
            ref = self.project.dataset
            if self.project.cow is None:
                self.project.dataset = custom_reference(value, ref.dataset_id, ref.name, ref.year)
            affected=previous|self.feature_ids
            if self.project.cow is not None:
                current={f.feature_id:f for f in value}
                affected=frozenset(fid for fid in old_features.keys()|current.keys() if old_features.get(fid) is not current.get(fid))
            return Change(affected, False, True)
        if command.kind == 'region':
            if value is None:
                self.project.regions.pop(command.key, None)
            else:
                if self.project.cow is not None and value.dataset_id != self.project.dataset.dataset_id:
                    value = replace(value, dataset_id=self.project.dataset.dataset_id)
                self.project.regions[command.key] = value
            return Change()
        if command.kind == 'faction':
            if value is None:
                self.project.factions.pop(command.key, None)
            else:
                self.project.factions[command.key] = value
            if command.before and command.after and command.before.color != command.after.color:
                ids = frozenset(i for i, cid in self.project.ownership.items()
                                if self.project.countries[cid].faction_id == command.key)
                return Change(ids, True)
            return Change()
        if command.kind == 'references':
            self.project.reference_layers = list(value)
            return Change()
        if command.kind == "owner":
            if command.frame_id is not None and self.timeline_enabled:
                table = self.project.timeline.frames[command.frame_id].ownership
                is_active = command.frame_id == self.active_frame_id
            else:
                table = self.project.ownership
                is_active = True
            if value is None:
                table.pop(command.key, None)
            else:
                table[command.key] = value
            if is_active:
                return Change(frozenset((command.key,)), True)
            return Change(countries_changed=True)
        affected = frozenset(fid for fid, owner in self.project.ownership.items() if owner == command.key)
        if value is None:
            self.project.countries.pop(command.key, None)
            if self.project.current_country_id == command.key:
                self.project.current_country_id = None
        else:
            existing = self.project.countries.get(command.key)
            if existing is not None:
                # 共享身份更新（基准国名/颜色/国旗）严禁覆盖当前活动帧的 faction_id
                self.project.countries[command.key] = replace(
                    existing, name=value.name, color=value.color, emblem=value.emblem
                )
            elif self.timeline_enabled:
                active_fid = self.project.timeline.active_frame.factions.get(command.key)
                self.project.countries[command.key] = replace(value, faction_id=active_fid)
            else:
                self.project.countries[command.key] = value
        return Change(affected, True)

    def _has_any_capitals(self) -> bool:
        if self.timeline_enabled:
            return any(bool(f.capitals) for f in self.project.timeline.frames.values())
        return bool(self.project.capitals)

    def _execute(self, command):
        self._ensure_idle()
        if isinstance(command,Command) and command.kind in ('city','capital') and command.before==command.after:
            return Change(cities_only=True)
        if isinstance(command, Command) and command.kind in LORE_COMMAND_KINDS and command.before == command.after:
            return Change(lore_only=True)
        if isinstance(command, Command) and command.kind in ('timeline_meta', 'timeline_scale') and command.before == command.after:
            return Change(timeline_meta_only=True)
        if (isinstance(command, CommandGroup) and not command.commands or
                isinstance(command, Command) and command.before == command.after):
            return Change()
        event = self._apply(command, True)
        if (not event.art_only and not event.lore_only and not event.timeline_meta_only
                and (self._has_any_capitals() or (event.geometry_changed and self.project.cities))):
            steps = [command]
            affected = set(event.city_ids)
            try:
                for change in self._city_consequences(event):
                    affected.update(self._apply(change,True).city_ids)
                    steps.append(change)
            except Exception:
                for step in reversed(steps):
                    self._apply(step,False)
                raise
            if len(steps)>1:
                origin_fid = command.origin_frame_id if isinstance(command, CommandGroup) else (
                    command.frame_id if command.kind in ('owner', 'capital', 'frame_faction', 'era_override') else self.active_frame_id
                )
                command = CommandGroup(tuple(steps),getattr(command,'label','更新城市'), origin_frame_id=origin_fid)
                event = replace(event,city_ids=frozenset(affected))
        if self._clean_index is not None and self._clean_index > self._index:
            self._clean_index = None
        del self._commands[self._index:]
        self._commands.append(command)
        self._index += 1
        return event

    def _command_target_frame(self, command) -> str | None:
        """确定撤销/重做命令应自动回跳的目标时间节点，避免在另一帧静默错改。"""
        if not self.timeline_enabled:
            return None
        tl = self.project.timeline
        if isinstance(command, CommandGroup):
            if command.origin_frame_id and command.origin_frame_id in tl.frames:
                return command.origin_frame_id
            fids = set()
            stack = list(command.commands)
            while stack:
                node = stack.pop()
                if isinstance(node, CommandGroup):
                    if node.origin_frame_id and node.origin_frame_id in tl.frames:
                        fids.add(node.origin_frame_id)
                    stack.extend(node.commands)
                elif node.frame_id is not None:
                    fids.add(node.frame_id)
            if len(fids) == 1:
                only = next(iter(fids))
                return only if only in tl.frames else None
            return None
        if command.kind in ('owner', 'capital', 'frame_faction', 'era_override', 'timeline_meta'):
            if command.frame_id and command.frame_id in tl.frames:
                return command.frame_id
        return None

    def _apply_with_frame_jump(self, command, forward: bool) -> Change:
        target_fid = self._command_target_frame(command)
        switched = None
        if target_fid is not None and target_fid != self.active_frame_id:
            switched = self.switch_timeline_frame(target_fid)
        result = self._apply(command, forward)
        if switched is None:
            return result
        return Change(
            feature_ids=switched.feature_ids | result.feature_ids,
            countries_changed=True,
            geometry_changed=result.geometry_changed,
            city_ids=switched.city_ids | result.city_ids,
            cities_only=False,
            art_only=False,
            lore_only=False,
            timeline_meta_only=False,
            switch_to_frame_id=result.switch_to_frame_id or switched.switch_to_frame_id,
        )

    def undo(self):
        self._ensure_idle()
        if not self.can_undo:
            return Change()
        self._index -= 1
        return self._apply_with_frame_jump(self._commands[self._index], False)

    def redo(self):
        self._ensure_idle()
        if not self.can_redo:
            return Change()
        command = self._commands[self._index]
        self._index += 1
        return self._apply_with_frame_jump(command, True)


class TerritoryStyle:
    """Ownership is independent of source geography; selection remains a UI overlay."""
    def __init__(self, editor):
        self.editor = editor

    faction_mode = False

    def fill_color(self, feature):
        owner = self.editor.project.ownership.get(feature.feature_id)
        return self.editor.project.map_color(owner, self.faction_mode)
