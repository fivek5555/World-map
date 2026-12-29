"""无 Qt 依赖的架空历史世界观档案领域模型、严格校验、持久化与编辑混入。"""
from dataclasses import asdict, dataclass, field, replace
import re
from uuid import UUID, uuid4

from .emblem import Emblem, MAX_TOTAL, read_art, validate as validate_emblem
from .timeline import (
    is_year_month_key,
    sort_key_order_value,
    time_key_ge_start,
    time_key_le,
)

# 数量与长度安全上限
MAX_PEOPLE = 2000
MAX_TERMS = 5000
MAX_EVENTS = 5000
MAX_EVENT_REFS = 100

MAX_SHORT_TEXT = 120
MAX_MEDIUM_TEXT = 160
MAX_MOTTO_TEXT = 240
MAX_CATEGORY_TEXT = 60
MAX_DATE_TEXT = 80
MAX_CHARTER_TEXT = 2000
MAX_TERM_NOTES = 4000
MAX_LONG_TEXT = 20000

MIN_SORT_KEY = -1_000_000
MAX_SORT_KEY = 1_000_000
MAX_ORDER = 100_000

EVENT_CATEGORIES = ("战争", "条约", "政变", "建国", "外交", "经济", "文化", "其他")

_CITY_NE_RE = re.compile(r"ne:place:[1-9][0-9]{0,18}")


def _valid_uuid(value, subject):
    if not isinstance(value, str):
        raise ValueError(f"{subject} ID 无效")
    try:
        if str(UUID(value)) != value:
            raise ValueError(f"{subject} ID 格式无效")
    except ValueError as exc:
        raise ValueError(f"{subject} ID 格式无效") from exc
    return value


def _valid_city_id(value):
    if not isinstance(value, str):
        raise ValueError("城市 ID 无效")
    if _CITY_NE_RE.fullmatch(value):
        return value
    return _valid_uuid(value, "城市")


def _clean_line(value, max_len, subject, *, required=False):
    if not isinstance(value, str):
        raise ValueError(f"{subject}必须为文本")
    text = value.strip()
    if required and not text:
        raise ValueError(f"{subject}不能为空")
    if len(text) > max_len:
        raise ValueError(f"{subject}不能超过 {max_len} 个字符")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise ValueError(f"{subject}包含非法控制字符或换行")
    return text


def _clean_multiline(value, max_len, subject):
    if not isinstance(value, str):
        raise ValueError(f"{subject}必须为文本")
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) > max_len:
        raise ValueError(f"{subject}不能超过 {max_len} 个字符")
    if any((ord(ch) < 32 and ch not in ("\n", "\t")) or ord(ch) == 127 for ch in text):
        raise ValueError(f"{subject}包含非法控制字符")
    return text


def _valid_sort_key(value, subject="排序值"):
    if value is None:
        return None
    if type(value) is not int or not (MIN_SORT_KEY <= value <= MAX_SORT_KEY):
        raise ValueError(f"{subject}须为 {MIN_SORT_KEY} 至 {MAX_SORT_KEY} 之间的整数")
    return value


def _valid_order(value, subject="排序序号"):
    if type(value) is not int or not (0 <= value <= MAX_ORDER):
        raise ValueError(f"{subject}须为 0 至 {MAX_ORDER} 之间的整数")
    return value


def _valid_ref_tuple(values, subject, validator):
    if isinstance(values, (list, tuple)):
        items = tuple(values)
    else:
        raise ValueError(f"{subject}关联列表无效")
    if len(items) > MAX_EVENT_REFS:
        raise ValueError(f"单条事件的{subject}关联不能超过 {MAX_EVENT_REFS} 项")
    seen = set()
    cleaned = []
    for item in items:
        cid = validator(item)
        if cid in seen:
            raise ValueError(f"事件的{subject}关联存在重复 ID")
        seen.add(cid)
        cleaned.append(cid)
    return tuple(cleaned)


@dataclass(frozen=True)
class WorldOverview:
    title: str = ""
    era: str = ""
    divergence: str = ""
    summary: str = ""
    notes: str = ""

    def __post_init__(self):
        object.__setattr__(self, "title", _clean_line(self.title, MAX_SHORT_TEXT, "世界标题"))
        object.__setattr__(self, "era", _clean_line(self.era, MAX_SHORT_TEXT, "架空时期"))
        object.__setattr__(self, "divergence", _clean_multiline(self.divergence, 1000, "历史分歧点"))
        object.__setattr__(self, "summary", _clean_multiline(self.summary, MAX_LONG_TEXT, "世界背景概要"))
        object.__setattr__(self, "notes", _clean_multiline(self.notes, MAX_LONG_TEXT, "世界总览备注"))

    def is_empty(self) -> bool:
        return not (self.title or self.era or self.divergence or self.summary or self.notes)


@dataclass(frozen=True)
class CountryLore:
    country_id: str
    official_name: str = ""
    government: str = ""
    ideology: str = ""
    motto: str = ""
    summary: str = ""
    notes: str = ""

    def __post_init__(self):
        object.__setattr__(self, "country_id", _valid_uuid(self.country_id, "国家"))
        object.__setattr__(self, "official_name", _clean_line(self.official_name, MAX_MEDIUM_TEXT, "国号全称"))
        object.__setattr__(self, "government", _clean_line(self.government, MAX_MEDIUM_TEXT, "政体"))
        object.__setattr__(self, "ideology", _clean_line(self.ideology, MAX_MEDIUM_TEXT, "意识形态"))
        object.__setattr__(self, "motto", _clean_line(self.motto, MAX_MOTTO_TEXT, "国家格言"))
        object.__setattr__(self, "summary", _clean_multiline(self.summary, MAX_LONG_TEXT, "国家简介"))
        object.__setattr__(self, "notes", _clean_multiline(self.notes, MAX_LONG_TEXT, "国家备注"))

    def is_empty(self) -> bool:
        return not (self.official_name or self.government or self.ideology
                    or self.motto or self.summary or self.notes)


@dataclass(frozen=True)
class FactionLore:
    faction_id: str
    official_name: str = ""
    founded: str = ""
    charter: str = ""
    summary: str = ""
    notes: str = ""

    def __post_init__(self):
        object.__setattr__(self, "faction_id", _valid_uuid(self.faction_id, "阵营"))
        object.__setattr__(self, "official_name", _clean_line(self.official_name, MAX_MEDIUM_TEXT, "阵营全称"))
        object.__setattr__(self, "founded", _clean_line(self.founded, MAX_MEDIUM_TEXT, "成立时间或条约"))
        object.__setattr__(self, "charter", _clean_multiline(self.charter, MAX_CHARTER_TEXT, "阵营宗旨"))
        object.__setattr__(self, "summary", _clean_multiline(self.summary, MAX_LONG_TEXT, "阵营简介"))
        object.__setattr__(self, "notes", _clean_multiline(self.notes, MAX_LONG_TEXT, "阵营备注"))

    def is_empty(self) -> bool:
        return not (self.official_name or self.founded or self.charter
                    or self.summary or self.notes)


@dataclass(frozen=True)
class PersonLore:
    person_id: str
    name: str
    title: str = ""
    lifespan: str = ""
    country_id: str | None = None
    faction_id: str | None = None
    summary: str = ""
    notes: str = ""
    portrait: Emblem | None = None

    def __post_init__(self):
        object.__setattr__(self, "person_id", _valid_uuid(self.person_id, "人物"))
        object.__setattr__(self, "name", _clean_line(self.name, MAX_SHORT_TEXT, "人物姓名", required=True))
        object.__setattr__(self, "title", _clean_line(self.title, MAX_MEDIUM_TEXT, "头衔或称谓"))
        object.__setattr__(self, "lifespan", _clean_line(self.lifespan, MAX_SHORT_TEXT, "生卒年或活跃期"))
        if self.country_id is not None:
            object.__setattr__(self, "country_id", _valid_uuid(self.country_id, "关联国家"))
        if self.faction_id is not None:
            object.__setattr__(self, "faction_id", _valid_uuid(self.faction_id, "关联阵营"))
        object.__setattr__(self, "summary", _clean_multiline(self.summary, MAX_LONG_TEXT, "人物简介"))
        object.__setattr__(self, "notes", _clean_multiline(self.notes, MAX_LONG_TEXT, "人物备注"))
        if self.portrait is not None:
            validate_emblem(self.portrait)


@dataclass(frozen=True)
class LeadershipTerm:
    term_id: str
    country_id: str
    office: str
    person_id: str | None = None
    holder_name: str = ""
    start_date: str = ""
    end_date: str = ""
    sort_key: int | None = None
    order: int = 0
    is_current: bool = False
    notes: str = ""
    end_sort_key: int | None = None

    def __post_init__(self):
        object.__setattr__(self, "term_id", _valid_uuid(self.term_id, "任期"))
        object.__setattr__(self, "country_id", _valid_uuid(self.country_id, "任期所属国家"))
        object.__setattr__(self, "office", _clean_line(self.office, MAX_SHORT_TEXT, "职务名称", required=True))
        if self.person_id is not None:
            object.__setattr__(self, "person_id", _valid_uuid(self.person_id, "关联人物"))
        holder = _clean_line(self.holder_name, MAX_SHORT_TEXT, "任职人姓名")
        if self.person_id is None and not holder:
            raise ValueError("任期记录须关联已有的人物，或填写任职人姓名")
        object.__setattr__(self, "holder_name", holder)
        object.__setattr__(self, "start_date", _clean_line(self.start_date, MAX_DATE_TEXT, "任期起始时间"))
        object.__setattr__(self, "end_date", _clean_line(self.end_date, MAX_DATE_TEXT, "任期结束时间"))
        object.__setattr__(self, "sort_key", _valid_sort_key(self.sort_key, "任期排序值"))
        object.__setattr__(self, "end_sort_key", _valid_sort_key(self.end_sort_key, "任期结束排序值"))
        object.__setattr__(self, "order", _valid_order(self.order, "任期序号"))
        if type(self.is_current) is not bool:
            raise ValueError("当前在任标记无效")
        object.__setattr__(self, "notes", _clean_multiline(self.notes, MAX_TERM_NOTES, "任期备注"))


@dataclass(frozen=True)
class TimelineEvent:
    event_id: str
    title: str
    date_text: str = ""
    sort_key: int | None = None
    order: int = 0
    category: str = ""
    description: str = ""
    country_ids: tuple[str, ...] = ()
    faction_ids: tuple[str, ...] = ()
    person_ids: tuple[str, ...] = ()
    city_ids: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "event_id", _valid_uuid(self.event_id, "事件"))
        object.__setattr__(self, "title", _clean_line(self.title, MAX_MEDIUM_TEXT, "事件标题", required=True))
        object.__setattr__(self, "date_text", _clean_line(self.date_text, MAX_SHORT_TEXT, "时间显示文本"))
        object.__setattr__(self, "sort_key", _valid_sort_key(self.sort_key, "事件排序键"))
        object.__setattr__(self, "order", _valid_order(self.order, "同纪年序号"))
        object.__setattr__(self, "category", _clean_line(self.category, MAX_CATEGORY_TEXT, "事件分类"))
        object.__setattr__(self, "description", _clean_multiline(self.description, MAX_LONG_TEXT, "事件详细记述"))
        object.__setattr__(self, "country_ids", _valid_ref_tuple(self.country_ids, "国家", lambda v: _valid_uuid(v, "国家")))
        object.__setattr__(self, "faction_ids", _valid_ref_tuple(self.faction_ids, "阵营", lambda v: _valid_uuid(v, "阵营")))
        object.__setattr__(self, "person_ids", _valid_ref_tuple(self.person_ids, "人物", lambda v: _valid_uuid(v, "人物")))
        object.__setattr__(self, "city_ids", _valid_ref_tuple(self.city_ids, "城市", _valid_city_id))


@dataclass(frozen=True)
class CityLore:
    city_id: str
    aliases: str = ""
    role: str = ""
    summary: str = ""
    history: str = ""
    notes: str = ""

    def __post_init__(self):
        object.__setattr__(self, "city_id", _valid_city_id(self.city_id))
        object.__setattr__(self, "aliases", _clean_line(self.aliases, MAX_MOTTO_TEXT, "城市别名或旧称"))
        object.__setattr__(self, "role", _clean_line(self.role, MAX_MEDIUM_TEXT, "城市定位标签"))
        object.__setattr__(self, "summary", _clean_multiline(self.summary, MAX_LONG_TEXT, "城市简介"))
        object.__setattr__(self, "history", _clean_multiline(self.history, MAX_LONG_TEXT, "城市历史沿革"))
        object.__setattr__(self, "notes", _clean_multiline(self.notes, MAX_LONG_TEXT, "城市备注"))

    def is_empty(self) -> bool:
        return not (self.aliases or self.role or self.summary or self.history or self.notes)


@dataclass
class LoreArchive:
    overview: WorldOverview = field(default_factory=WorldOverview)
    countries: dict[str, CountryLore] = field(default_factory=dict)
    factions: dict[str, FactionLore] = field(default_factory=dict)
    people: dict[str, PersonLore] = field(default_factory=dict)
    terms: dict[str, LeadershipTerm] = field(default_factory=dict)
    events: dict[str, TimelineEvent] = field(default_factory=dict)
    cities: dict[str, CityLore] = field(default_factory=dict)

    def is_empty(self) -> bool:
        return (self.overview.is_empty() and not self.countries and not self.factions
                and not self.people and not self.terms and not self.events and not self.cities)

    def clone(self) -> "LoreArchive":
        return LoreArchive(
            overview=self.overview,
            countries=dict(self.countries),
            factions=dict(self.factions),
            people=dict(self.people),
            terms=dict(self.terms),
            events=dict(self.events),
            cities=dict(self.cities),
        )

    def sorted_terms(self, country_id: str | None = None) -> list[LeadershipTerm]:
        items = [t for t in self.terms.values() if country_id is None or t.country_id == country_id]
        return sorted(items, key=lambda t: (t.country_id, t.order, t.sort_key is None, t.sort_key or 0, t.term_id))

    def sorted_events(self) -> list[TimelineEvent]:
        return sorted(
            self.events.values(),
            key=lambda e: (e.sort_key is None, e.sort_key if e.sort_key is not None else 0, e.order, e.event_id),
        )


def _read_portrait(record):
    if "portrait" not in record:
        return None
    return read_art({"emblem": record["portrait"]})


def write_lore(project, payload):
    """将非空世界观档案写入 payload；空档案不写出多余字段。"""
    lore = getattr(project, "lore", None)
    if lore is None or lore.is_empty():
        return
    block = {}
    if not lore.overview.is_empty():
        block["overview"] = asdict(lore.overview)
    if lore.countries:
        block["countries"] = [asdict(item) for item in lore.countries.values() if not item.is_empty()]
        if not block["countries"]:
            del block["countries"]
    if lore.factions:
        block["factions"] = [asdict(item) for item in lore.factions.values() if not item.is_empty()]
        if not block["factions"]:
            del block["factions"]
    if lore.people:
        people_rows = []
        for person in lore.people.values():
            row = asdict(person)
            if row["portrait"] is None:
                del row["portrait"]
            people_rows.append(row)
        block["people"] = people_rows
    if lore.terms:
        term_rows = []
        for term in lore.terms.values():
            row = asdict(term)
            if row["end_sort_key"] is None:
                del row["end_sort_key"]
            term_rows.append(row)
        block["terms"] = term_rows
    if lore.events:
        event_rows = []
        for ev in lore.events.values():
            row = asdict(ev)
            for key in ("country_ids", "faction_ids", "person_ids", "city_ids"):
                row[key] = list(row[key])
            event_rows.append(row)
        block["events"] = event_rows
    if lore.cities:
        block["cities"] = [asdict(item) for item in lore.cities.values() if not item.is_empty()]
        if not block["cities"]:
            del block["cities"]
    if block:
        payload["lore"] = block


_LORE_TOP_KEYS = {"overview", "countries", "factions", "people", "terms", "events", "cities"}
_OVERVIEW_KEYS = set(WorldOverview.__dataclass_fields__)
_COUNTRY_LORE_KEYS = set(CountryLore.__dataclass_fields__)
_FACTION_LORE_KEYS = set(FactionLore.__dataclass_fields__)
_PERSON_KEYS_REQUIRED = set(PersonLore.__dataclass_fields__) - {"portrait"}
_TERM_KEYS_REQUIRED = set(LeadershipTerm.__dataclass_fields__) - {"end_sort_key"}
_EVENT_KEYS = set(TimelineEvent.__dataclass_fields__)
_CITY_LORE_KEYS = set(CityLore.__dataclass_fields__)


def read_lore(payload, countries, factions, cities, *, art_size=0):
    """严格反序列化并校验世界观档案，校验引用完整性与图片总大小。"""
    if "lore" not in payload:
        return LoreArchive()
    raw = payload["lore"]
    if type(raw) is not dict or set(raw) - _LORE_TOP_KEYS:
        raise ValueError("世界观档案字段无效")

    overview = WorldOverview()
    if "overview" in raw:
        ov = raw["overview"]
        if type(ov) is not dict or set(ov) != _OVERVIEW_KEYS:
            raise ValueError("世界总览字段无效")
        overview = WorldOverview(**ov)

    country_lore = {}
    if "countries" in raw:
        rows = raw["countries"]
        if type(rows) is not list:
            raise ValueError("国家档案列表无效")
        for row in rows:
            if type(row) is not dict or set(row) != _COUNTRY_LORE_KEYS:
                raise ValueError("国家档案字段无效")
            item = CountryLore(**row)
            if item.country_id not in countries:
                raise ValueError("国家档案引用了不存在的国家")
            if item.country_id in country_lore:
                raise ValueError("国家档案存在重复的国家 ID")
            if not item.is_empty():
                country_lore[item.country_id] = item

    faction_lore = {}
    if "factions" in raw:
        rows = raw["factions"]
        if type(rows) is not list:
            raise ValueError("阵营档案列表无效")
        for row in rows:
            if type(row) is not dict or set(row) != _FACTION_LORE_KEYS:
                raise ValueError("阵营档案字段无效")
            item = FactionLore(**row)
            if item.faction_id not in factions:
                raise ValueError("阵营档案引用了不存在的阵营")
            if item.faction_id in faction_lore:
                raise ValueError("阵营档案存在重复的阵营 ID")
            if not item.is_empty():
                faction_lore[item.faction_id] = item

    people = {}
    total_art = art_size
    if "people" in raw:
        rows = raw["people"]
        if type(rows) is not list or len(rows) > MAX_PEOPLE:
            raise ValueError(f"人物列表无效或超过 {MAX_PEOPLE} 人上限")
        for row in rows:
            if type(row) is not dict or set(row) - {"portrait"} != _PERSON_KEYS_REQUIRED:
                raise ValueError("人物档案字段无效")
            portrait = _read_portrait(row)
            if portrait is not None:
                total_art += len(portrait.data)
                if total_art > MAX_TOTAL:
                    raise ValueError("项目嵌入图片（国旗、徽章与肖像）总大小超过 64 MiB 上限")
            params = {k: v for k, v in row.items() if k != "portrait"}
            params["portrait"] = portrait
            person = PersonLore(**params)
            if person.person_id in people:
                raise ValueError("人物 ID 重复")
            if person.country_id is not None and person.country_id not in countries:
                raise ValueError("人物档案引用了不存在的国家")
            if person.faction_id is not None and person.faction_id not in factions:
                raise ValueError("人物档案引用了不存在的阵营")
            people[person.person_id] = person

    terms = {}
    if "terms" in raw:
        rows = raw["terms"]
        if type(rows) is not list or len(rows) > MAX_TERMS:
            raise ValueError(f"领导人任期列表无效或超过 {MAX_TERMS} 条上限")
        for row in rows:
            if type(row) is not dict or set(row) - {"end_sort_key"} != _TERM_KEYS_REQUIRED:
                raise ValueError("领导人任期字段无效")
            term = LeadershipTerm(**row)
            if term.term_id in terms:
                raise ValueError("领导人任期 ID 重复")
            if term.country_id not in countries:
                raise ValueError("领导人任期引用了不存在的国家")
            if term.person_id is not None and term.person_id not in people:
                raise ValueError("领导人任期引用了不存在的人物")
            terms[term.term_id] = term

    events = {}
    if "events" in raw:
        rows = raw["events"]
        if type(rows) is not list or len(rows) > MAX_EVENTS:
            raise ValueError(f"历史年表事件列表无效或超过 {MAX_EVENTS} 条上限")
        for row in rows:
            if type(row) is not dict or set(row) != _EVENT_KEYS:
                raise ValueError("历史年表事件字段无效")
            for list_key in ("country_ids", "faction_ids", "person_ids", "city_ids"):
                if type(row[list_key]) is not list:
                    raise ValueError("历史年表事件关联字段必须为列表")
            ev = TimelineEvent(
                event_id=row["event_id"],
                title=row["title"],
                date_text=row["date_text"],
                sort_key=row["sort_key"],
                order=row["order"],
                category=row["category"],
                description=row["description"],
                country_ids=tuple(row["country_ids"]),
                faction_ids=tuple(row["faction_ids"]),
                person_ids=tuple(row["person_ids"]),
                city_ids=tuple(row["city_ids"]),
            )
            if ev.event_id in events:
                raise ValueError("历史年表事件 ID 重复")
            if any(cid not in countries for cid in ev.country_ids):
                raise ValueError("历史年表事件引用了不存在的国家")
            if any(fid not in factions for fid in ev.faction_ids):
                raise ValueError("历史年表事件引用了不存在的阵营")
            if any(pid not in people for pid in ev.person_ids):
                raise ValueError("历史年表事件引用了不存在的人物")
            if any(cid not in cities for cid in ev.city_ids):
                raise ValueError("历史年表事件引用了不存在的城市")
            events[ev.event_id] = ev

    city_lore = {}
    if "cities" in raw:
        rows = raw["cities"]
        if type(rows) is not list:
            raise ValueError("城市档案列表无效")
        for row in rows:
            if type(row) is not dict or set(row) != _CITY_LORE_KEYS:
                raise ValueError("城市档案字段无效")
            item = CityLore(**row)
            if item.city_id not in cities:
                raise ValueError("城市档案引用了不存在的城市")
            if item.city_id in city_lore:
                raise ValueError("城市档案存在重复的城市 ID")
            if not item.is_empty():
                city_lore[item.city_id] = item

    return LoreArchive(
        overview=overview,
        countries=country_lore,
        factions=faction_lore,
        people=people,
        terms=terms,
        events=events,
        cities=city_lore,
    )


def total_portrait_bytes(lore: LoreArchive, *, exclude_person_id: str | None = None) -> int:
    return sum(
        len(p.portrait.data)
        for pid, p in lore.people.items()
        if pid != exclude_person_id and p.portrait is not None
    )


LORE_COMMAND_KINDS = frozenset({
    "lore_overview",
    "lore_country",
    "lore_faction",
    "lore_person",
    "lore_term",
    "lore_event",
    "lore_city",
})


class LoreEditing:
    """混入 Editor 的世界观档案增删改与实体删除清理方法，全部走统一命令栈。"""

    def _apply_lore_command(self, command, forward):
        from .project import Change
        value = command.after if forward else command.before
        lore = self.project.lore
        kind = command.kind
        if kind == "lore_overview":
            lore.overview = value
            return Change(lore_only=True)
        tables = {
            "lore_country": lore.countries,
            "lore_faction": lore.factions,
            "lore_person": lore.people,
            "lore_term": lore.terms,
            "lore_event": lore.events,
            "lore_city": lore.cities,
        }
        table = tables[kind]
        if value is None:
            table.pop(command.key, None)
        else:
            table[command.key] = value
        return Change(lore_only=True)

    # ---- 世界总览 ----
    def update_world_overview(self, *, title=..., era=..., divergence=..., summary=..., notes=...):
        from .project import Change, Command
        self._ensure_idle()
        old = self.project.lore.overview
        new = WorldOverview(
            title=old.title if title is ... else title,
            era=old.era if era is ... else era,
            divergence=old.divergence if divergence is ... else divergence,
            summary=old.summary if summary is ... else summary,
            notes=old.notes if notes is ... else notes,
        )
        if old == new:
            return Change(lore_only=True)
        return self._execute(Command("lore_overview", "", old, new))

    # ---- 国家档案 ----
    def set_country_lore(self, country_id, *, official_name="", government="", ideology="",
                         motto="", summary="", notes=""):
        from .project import Change, Command
        self._ensure_idle()
        if country_id not in self.project.countries:
            raise ValueError("架空国家不存在")
        old = self.project.lore.countries.get(country_id)
        candidate = CountryLore(
            country_id=country_id,
            official_name=official_name,
            government=government,
            ideology=ideology,
            motto=motto,
            summary=summary,
            notes=notes,
        )
        new = None if candidate.is_empty() else candidate
        if old == new:
            return Change(lore_only=True)
        return self._execute(Command("lore_country", country_id, old, new))

    # ---- 阵营档案 ----
    def set_faction_lore(self, faction_id, *, official_name="", founded="", charter="",
                         summary="", notes=""):
        from .project import Change, Command
        self._ensure_idle()
        if faction_id not in self.project.factions:
            raise ValueError("阵营不存在")
        old = self.project.lore.factions.get(faction_id)
        candidate = FactionLore(
            faction_id=faction_id,
            official_name=official_name,
            founded=founded,
            charter=charter,
            summary=summary,
            notes=notes,
        )
        new = None if candidate.is_empty() else candidate
        if old == new:
            return Change(lore_only=True)
        return self._execute(Command("lore_faction", faction_id, old, new))

    # ---- 城市档案 ----
    def set_city_lore(self, city_id, *, aliases="", role="", summary="", history="", notes=""):
        from .project import Change, Command
        self._ensure_idle()
        if city_id not in self.project.cities:
            raise ValueError("项目城市不存在")
        old = self.project.lore.cities.get(city_id)
        candidate = CityLore(
            city_id=city_id,
            aliases=aliases,
            role=role,
            summary=summary,
            history=history,
            notes=notes,
        )
        new = None if candidate.is_empty() else candidate
        if old == new:
            return Change(lore_only=True)
        return self._execute(Command("lore_city", city_id, old, new))

    # ---- 人物档案 ----
    def _check_person_refs(self, country_id, faction_id, portrait, exclude_person_id=None):
        if country_id is not None and country_id not in self.project.countries:
            raise ValueError("人物关联的国家不存在")
        if faction_id is not None and faction_id not in self.project.factions:
            raise ValueError("人物关联的阵营不存在")
        if portrait is not None:
            self._check_emblem(portrait, exclude_person_id=exclude_person_id)

    def create_person(self, name, *, title="", lifespan="", country_id=None, faction_id=None,
                      summary="", notes="", portrait=None, person_id=None):
        from .project import Command
        self._ensure_idle()
        if len(self.project.lore.people) >= MAX_PEOPLE:
            raise ValueError(f"人物档案最多支持 {MAX_PEOPLE} 条")
        pid = person_id or str(uuid4())
        if pid in self.project.lore.people:
            raise ValueError("人物 ID 已存在")
        self._check_person_refs(country_id, faction_id, portrait)
        person = PersonLore(
            person_id=pid,
            name=name,
            title=title,
            lifespan=lifespan,
            country_id=country_id,
            faction_id=faction_id,
            summary=summary,
            notes=notes,
            portrait=portrait,
        )
        return pid, self._execute(Command("lore_person", pid, None, person))

    def update_person(self, person_id, *, name=..., title=..., lifespan=..., country_id=...,
                      faction_id=..., summary=..., notes=..., portrait=...):
        from .project import Change, Command
        self._ensure_idle()
        old = self.project.lore.people.get(person_id)
        if old is None:
            raise ValueError("人物档案不存在")
        cid = old.country_id if country_id is ... else country_id
        fid = old.faction_id if faction_id is ... else faction_id
        art = old.portrait if portrait is ... else portrait
        self._check_person_refs(cid, fid, art, exclude_person_id=person_id)
        new = PersonLore(
            person_id=person_id,
            name=old.name if name is ... else name,
            title=old.title if title is ... else title,
            lifespan=old.lifespan if lifespan is ... else lifespan,
            country_id=cid,
            faction_id=fid,
            summary=old.summary if summary is ... else summary,
            notes=old.notes if notes is ... else notes,
            portrait=art,
        )
        if old == new:
            return Change(lore_only=True)
        return self._execute(Command("lore_person", person_id, old, new))

    def delete_person(self, person_id):
        from .project import Command, CommandGroup
        self._ensure_idle()
        old_person = self.project.lore.people.get(person_id)
        if old_person is None:
            raise ValueError("人物档案不存在")
        commands = []
        # 清理领导人任期中的人物引用：保留任期历史并兜底保留人名
        for tid, term in sorted(self.project.lore.terms.items()):
            if term.person_id == person_id:
                updated = replace(term, person_id=None, holder_name=term.holder_name or old_person.name)
                commands.append(Command("lore_term", tid, term, updated))
        # 清理历史年表中的人物关联
        for eid, ev in sorted(self.project.lore.events.items()):
            if person_id in ev.person_ids:
                updated = replace(ev, person_ids=tuple(p for p in ev.person_ids if p != person_id))
                commands.append(Command("lore_event", eid, ev, updated))
        commands.append(Command("lore_person", person_id, old_person, None))
        return self._execute(CommandGroup(tuple(commands), "删除人物档案"))

    # ---- 国家领导人任期 ----
    def _next_term_order(self, country_id):
        existing = [t.order for t in self.project.lore.terms.values() if t.country_id == country_id]
        return min(MAX_ORDER, (max(existing) + 1) if existing else 0)

    def _check_term_refs(self, country_id, person_id):
        if country_id not in self.project.countries:
            raise ValueError("任期所属国家不存在")
        if person_id is not None and person_id not in self.project.lore.people:
            raise ValueError("任期关联的人物不存在")

    def create_term(self, country_id, office, *, person_id=None, holder_name="",
                    start_date="", end_date="", sort_key=None, end_sort_key=None, order=None,
                    is_current=False, notes="", term_id=None):
        from .project import Command
        self._ensure_idle()
        if len(self.project.lore.terms) >= MAX_TERMS:
            raise ValueError(f"领导人任期最多支持 {MAX_TERMS} 条")
        tid = term_id or str(uuid4())
        if tid in self.project.lore.terms:
            raise ValueError("任期 ID 已存在")
        self._check_term_refs(country_id, person_id)
        seq = self._next_term_order(country_id) if order is None else order
        term = LeadershipTerm(
            term_id=tid,
            country_id=country_id,
            office=office,
            person_id=person_id,
            holder_name=holder_name,
            start_date=start_date,
            end_date=end_date,
            sort_key=sort_key,
            order=seq,
            is_current=is_current,
            notes=notes,
            end_sort_key=end_sort_key,
        )
        return tid, self._execute(Command("lore_term", tid, None, term))

    def update_term(self, term_id, *, country_id=..., office=..., person_id=...,
                    holder_name=..., start_date=..., end_date=..., sort_key=...,
                    end_sort_key=..., order=..., is_current=..., notes=...):
        from .project import Change, Command
        self._ensure_idle()
        old = self.project.lore.terms.get(term_id)
        if old is None:
            raise ValueError("领导人任期记录不存在")
        cid = old.country_id if country_id is ... else country_id
        pid = old.person_id if person_id is ... else person_id
        self._check_term_refs(cid, pid)
        if order is ...:
            seq = old.order if cid == old.country_id else self._next_term_order(cid)
        else:
            seq = order
        new = LeadershipTerm(
            term_id=term_id,
            country_id=cid,
            office=old.office if office is ... else office,
            person_id=pid,
            holder_name=old.holder_name if holder_name is ... else holder_name,
            start_date=old.start_date if start_date is ... else start_date,
            end_date=old.end_date if end_date is ... else end_date,
            sort_key=old.sort_key if sort_key is ... else sort_key,
            order=seq,
            is_current=old.is_current if is_current is ... else is_current,
            notes=old.notes if notes is ... else notes,
            end_sort_key=old.end_sort_key if end_sort_key is ... else end_sort_key,
        )
        if old == new:
            return Change(lore_only=True)
        return self._execute(Command("lore_term", term_id, old, new))

    def delete_term(self, term_id):
        from .project import Command
        self._ensure_idle()
        old = self.project.lore.terms.get(term_id)
        if old is None:
            raise ValueError("领导人任期记录不存在")
        return self._execute(Command("lore_term", term_id, old, None))

    def reorder_country_terms(self, country_id, ordered_term_ids):
        """按指定顺序重写某国全部任期的 order，作为单次撤销单元。"""
        from .project import Change, Command, CommandGroup
        self._ensure_idle()
        if country_id not in self.project.countries:
            raise ValueError("架空国家不存在")
        current = [t for t in self.project.lore.terms.values() if t.country_id == country_id]
        expected_ids = {t.term_id for t in current}
        if len(ordered_term_ids) != len(expected_ids) or set(ordered_term_ids) != expected_ids:
            raise ValueError("任期排序列表与该国现有任期不匹配")
        commands = []
        for idx, tid in enumerate(ordered_term_ids):
            old = self.project.lore.terms[tid]
            if old.order != idx:
                commands.append(Command("lore_term", tid, old, replace(old, order=idx)))
        if not commands:
            return Change(lore_only=True)
        return self._execute(CommandGroup(tuple(commands), "调整领导人任期顺序"))

    # ---- 历史年表 ----
    def _check_event_refs(self, country_ids, faction_ids, person_ids, city_ids):
        if any(cid not in self.project.countries for cid in country_ids):
            raise ValueError("事件关联了不存在的国家")
        if any(fid not in self.project.factions for fid in faction_ids):
            raise ValueError("事件关联了不存在的阵营")
        if any(pid not in self.project.lore.people for pid in person_ids):
            raise ValueError("事件关联了不存在的人物")
        if any(cid not in self.project.cities for cid in city_ids):
            raise ValueError("事件关联了不存在的城市")

    def _next_event_order(self, sort_key):
        existing = [e.order for e in self.project.lore.events.values() if e.sort_key == sort_key]
        return min(MAX_ORDER, (max(existing) + 1) if existing else 0)

    def create_event(self, title, *, date_text="", sort_key=None, order=None, category="",
                     description="", country_ids=(), faction_ids=(), person_ids=(),
                     city_ids=(), event_id=None):
        from .project import Command
        self._ensure_idle()
        if len(self.project.lore.events) >= MAX_EVENTS:
            raise ValueError(f"历史年表最多支持 {MAX_EVENTS} 条事件")
        eid = event_id or str(uuid4())
        if eid in self.project.lore.events:
            raise ValueError("事件 ID 已存在")
        c_ids = tuple(dict.fromkeys(country_ids))
        f_ids = tuple(dict.fromkeys(faction_ids))
        p_ids = tuple(dict.fromkeys(person_ids))
        city_tuple = tuple(dict.fromkeys(city_ids))
        self._check_event_refs(c_ids, f_ids, p_ids, city_tuple)
        seq = self._next_event_order(sort_key) if order is None else order
        ev = TimelineEvent(
            event_id=eid,
            title=title,
            date_text=date_text,
            sort_key=sort_key,
            order=seq,
            category=category,
            description=description,
            country_ids=c_ids,
            faction_ids=f_ids,
            person_ids=p_ids,
            city_ids=city_tuple,
        )
        return eid, self._execute(Command("lore_event", eid, None, ev))

    def update_event(self, event_id, *, title=..., date_text=..., sort_key=..., order=...,
                     category=..., description=..., country_ids=..., faction_ids=...,
                     person_ids=..., city_ids=...):
        from .project import Change, Command
        self._ensure_idle()
        old = self.project.lore.events.get(event_id)
        if old is None:
            raise ValueError("历史年表事件不存在")
        c_ids = old.country_ids if country_ids is ... else tuple(dict.fromkeys(country_ids))
        f_ids = old.faction_ids if faction_ids is ... else tuple(dict.fromkeys(faction_ids))
        p_ids = old.person_ids if person_ids is ... else tuple(dict.fromkeys(person_ids))
        city_tuple = old.city_ids if city_ids is ... else tuple(dict.fromkeys(city_ids))
        self._check_event_refs(c_ids, f_ids, p_ids, city_tuple)
        sk = old.sort_key if sort_key is ... else sort_key
        if order is ...:
            seq = old.order if sk == old.sort_key else self._next_event_order(sk)
        else:
            seq = order
        new = TimelineEvent(
            event_id=event_id,
            title=old.title if title is ... else title,
            date_text=old.date_text if date_text is ... else date_text,
            sort_key=sk,
            order=seq,
            category=old.category if category is ... else category,
            description=old.description if description is ... else description,
            country_ids=c_ids,
            faction_ids=f_ids,
            person_ids=p_ids,
            city_ids=city_tuple,
        )
        if old == new:
            return Change(lore_only=True)
        return self._execute(Command("lore_event", event_id, old, new))

    def delete_event(self, event_id):
        from .project import Command
        self._ensure_idle()
        old = self.project.lore.events.get(event_id)
        if old is None:
            raise ValueError("历史年表事件不存在")
        return self._execute(Command("lore_event", event_id, old, None))

    def reorder_same_key_events(self, sort_key, ordered_event_ids):
        """微调同一 sort_key 分组内的年表事件先后顺序。"""
        from .project import Change, Command, CommandGroup
        self._ensure_idle()
        group = [e for e in self.project.lore.events.values() if e.sort_key == sort_key]
        expected_ids = {e.event_id for e in group}
        if len(ordered_event_ids) != len(expected_ids) or set(ordered_event_ids) != expected_ids:
            raise ValueError("事件排序列表与同纪年事件分组不匹配")
        commands = []
        for idx, eid in enumerate(ordered_event_ids):
            old = self.project.lore.events[eid]
            if old.order != idx:
                commands.append(Command("lore_event", eid, old, replace(old, order=idx)))
        if not commands:
            return Change(lore_only=True)
        return self._execute(CommandGroup(tuple(commands), "调整年表事件顺序"))

    # ---- 实体删除时的级联清理命令生成 ----
    def _lore_commands_for_deleted_country(self, country_id):
        from .project import Command
        lore = self.project.lore
        commands = []
        if country_id in lore.countries:
            commands.append(Command("lore_country", country_id, lore.countries[country_id], None))
        for pid, person in sorted(lore.people.items()):
            if person.country_id == country_id:
                commands.append(Command("lore_person", pid, person, replace(person, country_id=None)))
        for tid, term in sorted(lore.terms.items()):
            if term.country_id == country_id:
                commands.append(Command("lore_term", tid, term, None))
        for eid, ev in sorted(lore.events.items()):
            if country_id in ev.country_ids:
                updated = replace(ev, country_ids=tuple(c for c in ev.country_ids if c != country_id))
                commands.append(Command("lore_event", eid, ev, updated))
        return tuple(commands)

    def _lore_commands_for_deleted_faction(self, faction_id):
        from .project import Command
        lore = self.project.lore
        commands = []
        if faction_id in lore.factions:
            commands.append(Command("lore_faction", faction_id, lore.factions[faction_id], None))
        for pid, person in sorted(lore.people.items()):
            if person.faction_id == faction_id:
                commands.append(Command("lore_person", pid, person, replace(person, faction_id=None)))
        for eid, ev in sorted(lore.events.items()):
            if faction_id in ev.faction_ids:
                updated = replace(ev, faction_ids=tuple(f for f in ev.faction_ids if f != faction_id))
                commands.append(Command("lore_event", eid, ev, updated))
        return tuple(commands)

    def _lore_commands_for_deleted_city(self, city_id):
        from .project import Command
        lore = self.project.lore
        commands = []
        if city_id in lore.cities:
            commands.append(Command("lore_city", city_id, lore.cities[city_id], None))
        for eid, ev in sorted(lore.events.items()):
            if city_id in ev.city_ids:
                updated = replace(ev, city_ids=tuple(c for c in ev.city_ids if c != city_id))
                commands.append(Command("lore_event", eid, ev, updated))
        return tuple(commands)


@dataclass(frozen=True)
class LeaderCardEntry:
    """国家情报卡片展示的单条领导人/任期条目（无 Qt 依赖）。"""
    term_id: str
    office: str
    name: str
    person_id: str | None = None
    title: str = ""
    lifespan: str = ""
    start_date: str = ""
    end_date: str = ""
    is_current: bool = False
    is_historical_fallback: bool = False
    summary: str = ""
    notes: str = ""
    portrait: Emblem | None = None


@dataclass(frozen=True)
class CountryDossier:
    """HOI4 风格国家情报卡片只读汇总快照（无 Qt 依赖）。"""
    country_id: str
    name: str
    color: str
    emblem: Emblem | None
    official_name: str
    government: str
    ideology: str
    motto: str
    summary: str
    notes: str
    faction_id: str | None
    faction_name: str
    faction_color: str | None
    faction_emblem: Emblem | None
    capital_id: str | None
    capital_name: str
    parcel_count: int
    city_count: int
    leaders: tuple[LeaderCardEntry, ...]
    related_events: tuple[TimelineEvent, ...]
    total_event_count: int
    territory_share: float = 0.0
    frame_date_text: str = ""
    frame_sort_key: int | None = None
    is_archived_in_frame: bool = False
    events_filtered_to_frame: bool = False
    has_era_override: bool = False
    base_name: str = ""


@dataclass(frozen=True)
class FactionMemberSummary:
    """阵营情报卡片中的单个成员国简要信息（无 Qt 依赖）。"""
    country_id: str
    name: str
    color: str
    emblem: Emblem | None
    parcel_count: int
    city_count: int


@dataclass(frozen=True)
class FactionDossier:
    """HOI4 风格阵营情报卡片只读汇总快照（无 Qt 依赖）。"""
    faction_id: str
    name: str
    color: str
    emblem: Emblem | None
    official_name: str
    founded: str
    charter: str
    summary: str
    notes: str
    members: tuple[FactionMemberSummary, ...]
    total_parcels: int
    total_cities: int
    territory_share: float
    related_events: tuple[TimelineEvent, ...]
    total_event_count: int
    frame_date_text: str = ""
    frame_sort_key: int | None = None
    events_filtered_to_frame: bool = False


@dataclass(frozen=True)
class CityDossier:
    """HOI4 风格城市情报卡片只读汇总快照（无 Qt 依赖）。"""
    city_id: str
    name: str
    lon: float
    lat: float
    importance: int
    is_capital: bool
    owner_id: str | None
    owner_name: str
    owner_color: str | None
    owner_emblem: Emblem | None
    aliases: str
    role: str
    summary: str
    history: str
    notes: str
    related_events: tuple[TimelineEvent, ...]
    total_event_count: int
    frame_date_text: str = ""
    frame_sort_key: int | None = None
    events_filtered_to_frame: bool = False


def match_terms_for_time(all_terms: list[LeadershipTerm], at_sort_key: int | None) -> tuple[list[LeadershipTerm], bool]:
    """根据可选时间节点排序键匹配在任领导人列表，跨 4 位年与 6 位年月安全对齐。"""
    if at_sort_key is None:
        current_terms = [t for t in all_terms if t.is_current]
        if current_terms:
            return current_terms, False
        if all_terms:
            return [all_terms[-1]], True
        return [], False

    dated = [t for t in all_terms if t.sort_key is not None]
    if not dated:
        current_terms = [t for t in all_terms if t.is_current]
        if current_terms:
            return current_terms, False
        return ([all_terms[-1]], True) if all_terms else ([], False)

    has_ym = is_year_month_key(at_sort_key) or any(is_year_month_key(t.sort_key) for t in dated)
    by_office: dict[str, list[LeadershipTerm]] = {}
    for term in dated:
        by_office.setdefault(term.office, []).append(term)
    for items in by_office.values():
        items.sort(key=lambda t: (sort_key_order_value(t.sort_key, has_year_month=has_ym), t.order, t.term_id))

    matched_ids: set[str] = set()
    for items in by_office.values():
        office_hits: list[LeadershipTerm] = []
        for idx, term in enumerate(items):
            if not time_key_ge_start(at_sort_key, term.sort_key):
                continue
            if term.end_sort_key is not None:
                if not time_key_le(at_sort_key, term.end_sort_key):
                    continue
            elif idx + 1 < len(items):
                next_term = items[idx + 1]
                if time_key_ge_start(at_sort_key, next_term.sort_key):
                    continue
            office_hits.append(term)
        if office_hits:
            # 若同一职务在交接年份同时命中前后两任，优先采用较晚就职的接任者
            matched_ids.add(office_hits[-1].term_id)

    if matched_ids:
        chosen = [t for t in all_terms if t.term_id in matched_ids]
        return chosen, False

    priors = [t for t in dated if time_key_ge_start(at_sort_key, t.sort_key)]
    if priors:
        priors.sort(key=lambda t: (sort_key_order_value(t.sort_key, has_year_month=has_ym), t.order, t.term_id))
        return [priors[-1]], True
    return [], False


def _resolve_dossier_time(project, at_sort_key: int | None, frame_date_text: str | None) -> tuple[int | None, str]:
    tl = getattr(project, "timeline", None)
    active = tl.active_frame if tl is not None and not tl.is_empty() else None
    key = active.sort_key if (at_sort_key is None and active is not None) else at_sort_key
    date_lbl = (active.date_text if active is not None else "") if frame_date_text is None else frame_date_text
    return key, date_lbl


def _filter_events(events: list[TimelineEvent], at_sort_key: int | None, until_frame: bool, max_events: int) -> tuple[tuple[TimelineEvent, ...], int]:
    filtered = events
    if until_frame and at_sort_key is not None:
        filtered = [ev for ev in events if ev.sort_key is None or time_key_le(ev.sort_key, at_sort_key)]
    shown = tuple(filtered[-max_events:]) if max_events > 0 and len(filtered) > max_events else tuple(filtered)
    return shown, len(filtered)


def build_country_dossier(
    editor,
    country_id: str,
    *,
    max_events: int = 5,
    at_sort_key: int | None = None,
    frame_date_text: str | None = None,
    filter_events_until_frame: bool = False,
) -> CountryDossier:
    """从现有 Editor/Project 实时组装国家情报卡片数据，绝不修改任何业务状态。"""
    project = editor.project
    if country_id not in project.countries:
        raise KeyError(f"架空国家不存在：{country_id}")
    base_country = project.countries[country_id]
    country = project.display_country(country_id)
    lore = project.lore
    cl = lore.countries.get(country_id)
    eff_key, eff_date = _resolve_dossier_time(project, at_sort_key, frame_date_text)
    tl = getattr(project, "timeline", None)
    active_frame = tl.active_frame if tl is not None and not tl.is_empty() else None
    has_override = bool(active_frame is not None and country_id in active_frame.country_overrides)

    faction = project.factions.get(country.faction_id) if country.faction_id else None
    capital_id = project.capitals.get(country_id)
    capital = project.cities.get(capital_id) if capital_id else None
    parcel_count = project.counts()[country_id]
    total_owned = len(project.ownership)
    territory_share = (parcel_count * 100.0 / total_owned) if total_owned > 0 else 0.0
    city_count = sum(1 for cid in project.cities if editor.city_owner(cid) == country_id)

    all_terms = lore.sorted_terms(country_id)
    chosen_terms, fallback = match_terms_for_time(all_terms, eff_key)

    leader_entries = []
    for term in chosen_terms:
        person = lore.people.get(term.person_id) if term.person_id else None
        leader_entries.append(
            LeaderCardEntry(
                term_id=term.term_id,
                office=term.office,
                name=person.name if person is not None else term.holder_name,
                person_id=person.person_id if person is not None else None,
                title=person.title if person is not None else "",
                lifespan=person.lifespan if person is not None else "",
                start_date=term.start_date,
                end_date=term.end_date,
                is_current=term.is_current if eff_key is None else (not fallback),
                is_historical_fallback=fallback,
                summary=person.summary if person is not None else "",
                notes=term.notes,
                portrait=person.portrait if person is not None else None,
            )
        )

    all_events = [ev for ev in lore.sorted_events() if country_id in ev.country_ids]
    shown_events, total_ev_count = _filter_events(all_events, eff_key, filter_events_until_frame, max_events)

    return CountryDossier(
        country_id=country_id,
        name=country.name,
        color=country.color,
        emblem=country.emblem,
        official_name=cl.official_name if cl else "",
        government=cl.government if cl else "",
        ideology=cl.ideology if cl else "",
        motto=cl.motto if cl else "",
        summary=cl.summary if cl else "",
        notes=cl.notes if cl else "",
        faction_id=faction.faction_id if faction else None,
        faction_name=faction.name if faction else "",
        faction_color=faction.color if faction else None,
        faction_emblem=faction.emblem if faction else None,
        capital_id=capital.city_id if capital else None,
        capital_name=capital.name if capital else "",
        parcel_count=parcel_count,
        city_count=city_count,
        leaders=tuple(leader_entries),
        related_events=shown_events,
        total_event_count=total_ev_count,
        territory_share=territory_share,
        frame_date_text=eff_date,
        frame_sort_key=eff_key,
        is_archived_in_frame=bool((eff_key is not None or eff_date) and parcel_count == 0),
        events_filtered_to_frame=bool(filter_events_until_frame and eff_key is not None),
        has_era_override=has_override,
        base_name=base_country.name,
    )


def build_faction_dossier(
    editor,
    faction_id: str,
    *,
    max_events: int = 5,
    at_sort_key: int | None = None,
    frame_date_text: str | None = None,
    filter_events_until_frame: bool = False,
) -> FactionDossier:
    """从现有 Editor/Project 实时组装阵营情报卡片数据，绝不修改任何业务状态。"""
    project = editor.project
    if faction_id not in project.factions:
        raise KeyError(f"阵营不存在：{faction_id}")
    faction = project.factions[faction_id]
    lore = project.lore
    fl = lore.factions.get(faction_id)
    eff_key, eff_date = _resolve_dossier_time(project, at_sort_key, frame_date_text)
    counts = project.counts()
    total_owned = len(project.ownership)

    city_counts: dict[str, int] = {}
    for cid in project.cities:
        owner = editor.city_owner(cid)
        if owner is not None:
            city_counts[owner] = city_counts.get(owner, 0) + 1

    members = []
    for cid in project.countries:
        dc = project.display_country(cid)
        if dc.faction_id == faction_id:
            members.append(
                FactionMemberSummary(
                    country_id=cid,
                    name=dc.name,
                    color=dc.color,
                    emblem=dc.emblem,
                    parcel_count=counts[cid],
                    city_count=city_counts.get(cid, 0),
                )
            )
    members.sort(key=lambda m: (-m.parcel_count, m.name))
    total_parcels = sum(m.parcel_count for m in members)
    total_cities = sum(m.city_count for m in members)
    territory_share = (total_parcels * 100.0 / total_owned) if total_owned > 0 else 0.0

    all_events = [ev for ev in lore.sorted_events() if faction_id in ev.faction_ids]
    shown_events, total_ev_count = _filter_events(all_events, eff_key, filter_events_until_frame, max_events)

    return FactionDossier(
        faction_id=faction_id,
        name=faction.name,
        color=faction.color,
        emblem=faction.emblem,
        official_name=fl.official_name if fl else "",
        founded=fl.founded if fl else "",
        charter=fl.charter if fl else "",
        summary=fl.summary if fl else "",
        notes=fl.notes if fl else "",
        members=tuple(members),
        total_parcels=total_parcels,
        total_cities=total_cities,
        territory_share=territory_share,
        related_events=shown_events,
        total_event_count=total_ev_count,
        frame_date_text=eff_date,
        frame_sort_key=eff_key,
        events_filtered_to_frame=bool(filter_events_until_frame and eff_key is not None),
    )


def build_city_dossier(
    editor,
    city_id: str,
    *,
    max_events: int = 5,
    at_sort_key: int | None = None,
    frame_date_text: str | None = None,
    filter_events_until_frame: bool = False,
) -> CityDossier:
    """从现有 Editor/Project 实时组装项目城市情报卡片数据，绝不修改任何业务状态。"""
    project = editor.project
    if city_id not in project.cities:
        raise KeyError(f"项目城市不存在：{city_id}")
    city = project.cities[city_id]
    lore = project.lore
    cl = lore.cities.get(city_id)
    eff_key, eff_date = _resolve_dossier_time(project, at_sort_key, frame_date_text)
    owner_id = editor.city_owner(city_id)
    owner = project.display_country(owner_id) if owner_id and owner_id in project.countries else None
    is_capital = bool(owner_id and project.capitals.get(owner_id) == city_id)

    all_events = [ev for ev in lore.sorted_events() if city_id in ev.city_ids]
    shown_events, total_ev_count = _filter_events(all_events, eff_key, filter_events_until_frame, max_events)

    return CityDossier(
        city_id=city_id,
        name=city.name,
        lon=city.lon,
        lat=city.lat,
        importance=city.importance,
        is_capital=is_capital,
        owner_id=owner.country_id if owner else None,
        owner_name=owner.name if owner else "",
        owner_color=owner.color if owner else None,
        owner_emblem=owner.emblem if owner else None,
        aliases=cl.aliases if cl else "",
        role=cl.role if cl else "",
        summary=cl.summary if cl else "",
        history=cl.history if cl else "",
        notes=cl.notes if cl else "",
        related_events=shown_events,
        total_event_count=total_ev_count,
        frame_date_text=eff_date,
        frame_sort_key=eff_key,
        events_filtered_to_frame=bool(filter_events_until_frame and eff_key is not None),
    )


def export_lore_markdown(project) -> str:
    """将项目的世界观档案与动态地图摘要导出为结构化 Markdown 设定集。"""
    lore = getattr(project, "lore", None) or LoreArchive()
    ov = lore.overview
    counts = project.counts()
    lines = []

    heading = ov.title or "WorldForge 世界观设定集"
    lines.append(f"# {heading}")
    lines.append("")

    # 世界总览
    if not ov.is_empty():
        lines.append("## 一、世界总览")
        lines.append("")
        if ov.era:
            lines.append(f"- **架空时期 / 年份**：{ov.era}")
        if ov.divergence:
            lines.append(f"- **历史分歧点**：{ov.divergence}")
        if ov.era or ov.divergence:
            lines.append("")
        if ov.summary:
            lines.append("### 世界背景概要")
            lines.append("")
            lines.append(ov.summary)
            lines.append("")
        if ov.notes:
            lines.append("### 补充备注")
            lines.append("")
            lines.append(ov.notes)
            lines.append("")

    # 阵营档案
    if project.factions:
        lines.append("## 二、阵营档案")
        lines.append("")
        for fid, faction in project.factions.items():
            fl = lore.factions.get(fid)
            members = [c for c in project.countries.values() if c.faction_id == fid]
            total_parcels = sum(counts[c.country_id] for c in members)
            lines.append(f"### {faction.name}")
            lines.append("")
            if fl and fl.official_name:
                lines.append(f"- **阵营全称**：{fl.official_name}")
            if fl and fl.founded:
                lines.append(f"- **成立时间 / 条约**：{fl.founded}")
            member_names = "、".join(c.name for c in members) if members else "暂无成员国"
            lines.append(f"- **成员国**：{member_names}（共 {len(members)} 国，{total_parcels} 块领土）")
            if fl and fl.charter:
                lines.append("")
                lines.append("**阵营宗旨**")
                lines.append("")
                lines.append(fl.charter)
            if fl and fl.summary:
                lines.append("")
                lines.append("**背景简介**")
                lines.append("")
                lines.append(fl.summary)
            if fl and fl.notes:
                lines.append("")
                lines.append("**备注**")
                lines.append("")
                lines.append(fl.notes)
            lines.append("")

    # 国家档案
    if project.countries:
        lines.append("## 三、国家档案")
        lines.append("")
        for cid, country in project.countries.items():
            cl = lore.countries.get(cid)
            faction = project.factions.get(country.faction_id) if country.faction_id else None
            cap_id = project.capitals.get(cid)
            cap = project.cities.get(cap_id) if cap_id else None
            city_total = sum(1 for c in project.cities.values() if project.ownership.get(c.feature_id) == cid)
            lines.append(f"### {country.name}")
            lines.append("")
            if cl and cl.official_name:
                lines.append(f"- **国号全称**：{cl.official_name}")
            if cl and cl.government:
                lines.append(f"- **政体**：{cl.government}")
            if cl and cl.ideology:
                lines.append(f"- **意识形态 / 政治倾向**：{cl.ideology}")
            if cl and cl.motto:
                lines.append(f"- **国家格言**：{cl.motto}")
            lines.append(f"- **所属阵营**：{faction.name if faction else '无阵营'}")
            lines.append(f"- **当前首都**：{cap.name if cap else '未设定'}")
            lines.append(f"- **地图概况**：领土 {counts[cid]} 块 · 境内城市 {city_total} 座 · 配色 `{country.color.upper()}`")
            if cl and cl.summary:
                lines.append("")
                lines.append("**历史背景与国情简介**")
                lines.append("")
                lines.append(cl.summary)
            if cl and cl.notes:
                lines.append("")
                lines.append("**备注**")
                lines.append("")
                lines.append(cl.notes)
            c_terms = lore.sorted_terms(cid)
            if c_terms:
                lines.append("")
                lines.append("**领导人任期**")
                lines.append("")
                for term in c_terms:
                    holder = (
                        lore.people[term.person_id].name
                        if term.person_id and term.person_id in lore.people
                        else term.holder_name
                    )
                    span = " — ".join(x for x in (term.start_date, term.end_date) if x)
                    tag = " [当前在任]" if term.is_current else ""
                    extra = f"（{span}）" if span else ""
                    note_part = f"：{term.notes}" if term.notes else ""
                    lines.append(f"- **{term.office}** · {holder}{extra}{tag}{note_part}")
            lines.append("")

    # 人物档案
    if lore.people:
        lines.append("## 四、人物档案")
        lines.append("")
        for person in lore.people.values():
            lines.append(f"### {person.name}")
            lines.append("")
            if person.title:
                lines.append(f"- **头衔 / 称谓**：{person.title}")
            if person.lifespan:
                lines.append(f"- **生卒年 / 活跃期**：{person.lifespan}")
            if person.country_id and person.country_id in project.countries:
                lines.append(f"- **主要关联国家**：{project.countries[person.country_id].name}")
            if person.faction_id and person.faction_id in project.factions:
                lines.append(f"- **主要关联阵营**：{project.factions[person.faction_id].name}")
            if person.summary:
                lines.append("")
                lines.append(person.summary)
            if person.notes:
                lines.append("")
                lines.append(f"> 备注：{person.notes}")
            lines.append("")

    # 历史年表
    sorted_ev = lore.sorted_events()
    if sorted_ev:
        lines.append("## 五、历史年表")
        lines.append("")
        for ev in sorted_ev:
            date_prefix = f"[{ev.date_text}] " if ev.date_text else ""
            cat_suffix = f"（{ev.category}）" if ev.category else ""
            lines.append(f"### {date_prefix}{ev.title}{cat_suffix}")
            lines.append("")
            refs = []
            if ev.country_ids:
                refs.append("国家：" + "、".join(project.countries[c].name for c in ev.country_ids if c in project.countries))
            if ev.faction_ids:
                refs.append("阵营：" + "、".join(project.factions[f].name for f in ev.faction_ids if f in project.factions))
            if ev.person_ids:
                refs.append("人物：" + "、".join(lore.people[p].name for p in ev.person_ids if p in lore.people))
            if ev.city_ids:
                refs.append("城市：" + "、".join(project.cities[c].name for c in ev.city_ids if c in project.cities))
            if refs:
                lines.append("- **关联实体**：" + " ｜ ".join(refs))
                lines.append("")
            if ev.description:
                lines.append(ev.description)
                lines.append("")

    # 城市档案
    if project.cities:
        lines.append("## 六、城市档案")
        lines.append("")
        capitals_set = set(project.capitals.values())
        for cid, city in project.cities.items():
            cl = lore.cities.get(cid)
            owner_id = project.ownership.get(city.feature_id)
            owner = project.countries.get(owner_id) if owner_id else None
            is_cap = cid in capitals_set
            rank = "首都" if is_cap else ("重要城市" if city.importance else "普通城市")
            lines.append(f"### {city.name}")
            lines.append("")
            lines.append(f"- **当前归属**：{owner.name if owner else '未归属'} · {rank} · 坐标 `{city.lon:.4f}°, {city.lat:.4f}°`")
            if cl and cl.aliases:
                lines.append(f"- **别名 / 旧称**：{cl.aliases}")
            if cl and cl.role:
                lines.append(f"- **城市定位**：{cl.role}")
            if cl and cl.summary:
                lines.append("")
                lines.append("**城市简介**")
                lines.append("")
                lines.append(cl.summary)
            if cl and cl.history:
                lines.append("")
                lines.append("**历史沿革**")
                lines.append("")
                lines.append(cl.history)
            if cl and cl.notes:
                lines.append("")
                lines.append("**备注**")
                lines.append("")
                lines.append(cl.notes)
            lines.append("")

    # 七、时间轴疆域演变简表（项目启用时间轴时追加）
    tl = getattr(project, "timeline", None)
    if tl is not None and not tl.is_empty():
        lines.append("## 七、时间轴疆域演变简表")
        lines.append("")
        lines.append(f"- **时间刻度**：`{tl.scale}` · 共 {len(tl.frames)} 个关键帧")
        lines.append("")
        lines.append("| 序号 | 时间节点 | 排序键 | 标题 | 有领土国家 | 已归属地块 | 相对上一帧主要变化 |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        prev_frame = None
        for idx, frame in enumerate(tl.sorted_frames(), 1):
            active_owners = set(frame.ownership.values())
            changes = []
            if prev_frame is None:
                changes.append("起始格局")
            else:
                changed_fids = sum(
                    1 for fid in frame.ownership.keys() | prev_frame.ownership.keys()
                    if frame.ownership.get(fid) != prev_frame.ownership.get(fid)
                )
                if changed_fids:
                    changes.append(f"地块变更 {changed_fids} 处")
                fac_changes = sum(
                    1 for cid in frame.factions.keys() | prev_frame.factions.keys()
                    if frame.factions.get(cid) != prev_frame.factions.get(cid)
                )
                if fac_changes:
                    changes.append(f"阵营变动 {fac_changes} 国")
                cap_changes = sum(
                    1 for cid in frame.capitals.keys() | prev_frame.capitals.keys()
                    if frame.capitals.get(cid) != prev_frame.capitals.get(cid)
                )
                if cap_changes:
                    changes.append(f"首都变动 {cap_changes} 国")
                ov_changes = sum(
                    1 for cid in frame.country_overrides.keys() | prev_frame.country_overrides.keys()
                    if frame.country_overrides.get(cid) != prev_frame.country_overrides.get(cid)
                )
                if ov_changes:
                    changes.append(f"国号/色覆写 {ov_changes} 国")
                if not changes:
                    changes.append("无疆域变动")
            title_cell = (frame.title or "—").replace("|", "｜")
            date_cell = frame.date_text.replace("|", "｜")
            lines.append(
                f"| {idx} | {date_cell} | `{frame.sort_key}` | {title_cell} | {len(active_owners)} 国 | {len(frame.ownership)} 块 | {'、'.join(changes)} |"
            )
            prev_frame = frame
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"
