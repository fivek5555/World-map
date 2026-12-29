"""无 Qt 依赖的多时间节点（Keyframes）时间轴领域模型、增量持久化、时间刻度工具与编辑混入。"""
from dataclasses import dataclass, field, replace
import re
from uuid import UUID, uuid4

MAX_FRAMES = 500
MAX_FRAME_DATE_TEXT = 80
MAX_FRAME_TITLE = 120
MAX_FRAME_NOTES = 4000
MIN_SORT_KEY = -1_000_000
MAX_SORT_KEY = 1_000_000
MAX_ORDER = 100_000

TIMELINE_SCALES = ("year", "year_month", "custom")
TIMELINE_COMMAND_KINDS = frozenset({
    "timeline_enable",
    "timeline_frame",
    "timeline_meta",
    "timeline_scale",
    "era_override",
    "frame_faction",
})

_COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}")


def _valid_uuid(value, subject):
    if not isinstance(value, str):
        raise ValueError(f"{subject} ID 无效")
    try:
        if str(UUID(value)) != value:
            raise ValueError(f"{subject} ID 格式无效")
    except ValueError as exc:
        raise ValueError(f"{subject} ID 格式无效") from exc
    return value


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


def _valid_sort_key(value, subject="时间排序键"):
    if type(value) is not int or not (MIN_SORT_KEY <= value <= MAX_SORT_KEY):
        raise ValueError(f"{subject}须为 {MIN_SORT_KEY} 至 {MAX_SORT_KEY} 之间的整数")
    return value


def _valid_order(value, subject="同节点顺序"):
    if type(value) is not int or not (0 <= value <= MAX_ORDER):
        raise ValueError(f"{subject}须为 0 至 {MAX_ORDER} 之间的整数")
    return value


def _valid_scale(value):
    if not isinstance(value, str) or value not in TIMELINE_SCALES:
        raise ValueError("时间刻度无效（仅支持 year / year_month / custom）")
    return value


# ============================================================================
# 跨量级安全时间刻度比较工具（统一处理 4 位公历年 / 6 位公历年月 / 自由架空纪年）
# ============================================================================
def is_year_month_key(value: int) -> bool:
    """是否为 6 位公历年月（YYYYMM，如 194910）。"""
    return type(value) is int and 100001 <= value <= 999912 and 1 <= (value % 100) <= 12


def is_four_digit_year_key(value: int) -> bool:
    """是否为 4 位公历年份（YYYY，如 1949）。"""
    return type(value) is int and 1000 <= value <= 9999


def infer_timeline_scale(keys) -> str:
    """根据已有非空整数排序键推断最合适的时间刻度。"""
    vals = [k for k in keys if type(k) is int]
    if any(is_year_month_key(v) for v in vals):
        return "year_month"
    if any(is_four_digit_year_key(v) for v in vals):
        return "year"
    return "custom"


def _aligned_intervals(a: int, b: int) -> tuple[tuple[int, int], tuple[int, int]]:
    """当一侧为 4 位公历年、另一侧为 6 位年月时，将 4 位年映射为 [YYYY01, YYYY12] 区间。"""
    if is_four_digit_year_key(a) and is_year_month_key(b):
        return (a * 100 + 1, a * 100 + 12), (b, b)
    if is_year_month_key(a) and is_four_digit_year_key(b):
        return (a, a), (b * 100 + 1, b * 100 + 12)
    return (a, a), (b, b)


def time_key_le(a: int, b: int) -> bool:
    """安全判断时刻/区间 a 是否早于或包含于时刻/区间 b（兼容 4 位年与 6 位年月混用）。"""
    (a_start, _a_end), (_b_start, b_end) = _aligned_intervals(a, b)
    return a_start <= b_end


def time_key_ge_start(at: int, start: int) -> bool:
    """判断观察时刻 at 是否已达到或晚于起始时刻 start（兼容 4 位年与 6 位年月）。"""
    (_at_start, at_end), (s_start, _s_end) = _aligned_intervals(at, start)
    return at_end >= s_start


def time_key_in_span(at: int, start: int | None, end: int | None) -> bool:
    """判断观察时刻 at 是否落在 [start, end] 区间内（跨刻度安全）。"""
    if start is not None and not time_key_ge_start(at, start):
        return False
    if end is not None and not time_key_le(at, end):
        return False
    return True


def time_key_axis_value(value: int, *, use_year_month: bool = False) -> float:
    """将排序键映射为均匀连续的轨道坐标，避免 194912→195001 之间出现 88 单位断层。"""
    if use_year_month:
        if is_year_month_key(value):
            return (value // 100) + ((value % 100) - 1) / 12.0
        if is_four_digit_year_key(value):
            return float(value) + 0.5
    return float(value)


def sort_key_order_value(value: int, *, has_year_month: bool) -> int:
    """用于列表排序的一致整数键（当同集混有 4 位年与 6 位年月时将 4 位年落在该年年初）。"""
    if has_year_month and is_four_digit_year_key(value):
        return value * 100 + 1
    return value


def find_nearest_frame_for_key(frames, target_key: int):
    """返回排序上满足 frame.sort_key <= target_key 的最后一个关键帧；若全部晚于目标则返回首帧。"""
    if not frames:
        return None
    chosen = None
    for frame in frames:
        if time_key_le(frame.sort_key, target_key):
            chosen = frame
    return chosen or frames[0]


# ============================================================================
# 时间轴领域模型
# ============================================================================
@dataclass(frozen=True)
class CountryEraOverride:
    """某国家在特定时间节点的展示国名/配色覆写（不影响主表基准身份）。"""
    name: str | None = None
    color: str | None = None

    def __post_init__(self):
        if self.name is not None:
            object.__setattr__(self, "name", _clean_line(self.name, 80, "年代覆写国名", required=True))
        if self.color is not None:
            if not isinstance(self.color, str) or not _COLOR_RE.fullmatch(self.color):
                raise ValueError("年代覆写颜色必须是 #RRGGBB")
            object.__setattr__(self, "color", self.color.lower())

    def is_empty(self) -> bool:
        return self.name is None and self.color is None

    def to_dict(self) -> dict:
        out = {}
        if self.name is not None:
            out["name"] = self.name
        if self.color is not None:
            out["color"] = self.color
        return out

    @classmethod
    def from_dict(cls, raw) -> "CountryEraOverride":
        if type(raw) is not dict or not raw or set(raw) - {"name", "color"}:
            raise ValueError("国家年代覆写记录字段无效")
        ov = cls(name=raw.get("name"), color=raw.get("color"))
        if ov.is_empty():
            raise ValueError("国家年代覆写记录不能为空")
        return ov


@dataclass(frozen=True)
class FrameMeta:
    """时间节点纯元信息（修改不涉及地图几何与瓦片重绘）。"""
    date_text: str
    sort_key: int
    order: int = 0
    title: str = ""
    notes: str = ""

    def __post_init__(self):
        object.__setattr__(self, "date_text", _clean_line(self.date_text, MAX_FRAME_DATE_TEXT, "节点日期", required=True))
        object.__setattr__(self, "sort_key", _valid_sort_key(self.sort_key, "节点排序键"))
        object.__setattr__(self, "order", _valid_order(self.order, "同节点顺序"))
        object.__setattr__(self, "title", _clean_line(self.title, MAX_FRAME_TITLE, "节点标题"))
        object.__setattr__(self, "notes", _clean_multiline(self.notes, MAX_FRAME_NOTES, "节点备注"))


@dataclass(frozen=True)
class TimelineFrameSnapshot:
    """不可变关键帧完整快照（用于撤销建帧/删帧/启用时间轴）。"""
    frame_id: str
    meta: FrameMeta
    ownership: tuple[tuple[str, str], ...]
    factions: tuple[tuple[str, str], ...]
    capitals: tuple[tuple[str, str], ...]
    country_overrides: tuple[tuple[str, CountryEraOverride], ...]

    def materialize(self) -> "TimelineFrame":
        return TimelineFrame(
            frame_id=self.frame_id,
            date_text=self.meta.date_text,
            sort_key=self.meta.sort_key,
            order=self.meta.order,
            title=self.meta.title,
            notes=self.meta.notes,
            ownership=dict(self.ownership),
            factions=dict(self.factions),
            capitals=dict(self.capitals),
            country_overrides=dict(self.country_overrides),
        )


@dataclass
class TimelineFrame:
    """单个历史时间节点快照。"""
    frame_id: str
    date_text: str
    sort_key: int
    order: int = 0
    title: str = ""
    notes: str = ""
    ownership: dict[str, str] = field(default_factory=dict)
    factions: dict[str, str] = field(default_factory=dict)
    capitals: dict[str, str] = field(default_factory=dict)
    country_overrides: dict[str, CountryEraOverride] = field(default_factory=dict)

    def __post_init__(self):
        self.frame_id = _valid_uuid(self.frame_id, "时间节点")
        meta = FrameMeta(self.date_text, self.sort_key, self.order, self.title, self.notes)
        self.date_text = meta.date_text
        self.sort_key = meta.sort_key
        self.order = meta.order
        self.title = meta.title
        self.notes = meta.notes

    def meta(self) -> FrameMeta:
        return FrameMeta(self.date_text, self.sort_key, self.order, self.title, self.notes)

    def apply_meta(self, meta: FrameMeta):
        self.date_text = meta.date_text
        self.sort_key = meta.sort_key
        self.order = meta.order
        self.title = meta.title
        self.notes = meta.notes

    def snapshot(self) -> TimelineFrameSnapshot:
        return TimelineFrameSnapshot(
            frame_id=self.frame_id,
            meta=self.meta(),
            ownership=tuple(sorted(self.ownership.items())),
            factions=tuple(sorted(self.factions.items())),
            capitals=tuple(sorted(self.capitals.items())),
            country_overrides=tuple(sorted(self.country_overrides.items())),
        )

    def clone(self, *, frame_id: str | None = None, date_text: str | None = None,
              sort_key: int | None = None, order: int | None = None,
              title: str | None = None, notes: str | None = None,
              feature_mapping: dict[str, str] | None = None,
              valid_cities: dict | None = None) -> "TimelineFrame":
        if feature_mapping is None:
            own = dict(self.ownership)
        else:
            own = {feature_mapping[fid]: owner for fid, owner in self.ownership.items() if fid in feature_mapping}
        if valid_cities is None:
            caps = dict(self.capitals)
        else:
            caps = {
                owner: cid for owner, cid in self.capitals.items()
                if cid in valid_cities and own.get(valid_cities[cid].feature_id) == owner
            }
        return TimelineFrame(
            frame_id=frame_id or self.frame_id,
            date_text=self.date_text if date_text is None else date_text,
            sort_key=self.sort_key if sort_key is None else sort_key,
            order=self.order if order is None else order,
            title=self.title if title is None else title,
            notes=self.notes if notes is None else notes,
            ownership=own,
            factions=dict(self.factions),
            capitals=caps,
            country_overrides=dict(self.country_overrides),
        )


@dataclass
class TimelineArchive:
    """项目级时间轴容器；frames 为空时表示单帧模式（与 v1.1.0 零差异）。"""
    frames: dict[str, TimelineFrame] = field(default_factory=dict)
    active_frame_id: str | None = None
    scale: str = "year_month"

    def __post_init__(self):
        self.scale = _valid_scale(self.scale)
        if not self.frames:
            self.active_frame_id = None
        elif self.active_frame_id not in self.frames:
            self.active_frame_id = self.sorted_frames()[0].frame_id

    def is_empty(self) -> bool:
        return not self.frames

    @property
    def active_frame(self) -> TimelineFrame | None:
        if self.active_frame_id is None:
            return None
        return self.frames.get(self.active_frame_id)

    def sorted_frames(self) -> list[TimelineFrame]:
        if not self.frames:
            return []
        has_ym = any(is_year_month_key(f.sort_key) for f in self.frames.values())
        return sorted(
            self.frames.values(),
            key=lambda f: (sort_key_order_value(f.sort_key, has_year_month=has_ym), f.order, f.frame_id),
        )

    def clone(self, *, feature_mapping: dict[str, str] | None = None,
              valid_cities: dict | None = None) -> "TimelineArchive":
        if self.is_empty():
            return TimelineArchive(scale=self.scale)
        cloned = {
            fid: frame.clone(feature_mapping=feature_mapping, valid_cities=valid_cities)
            for fid, frame in self.frames.items()
        }
        return TimelineArchive(frames=cloned, active_frame_id=self.active_frame_id, scale=self.scale)


def frame_diff_entities(
    old_frame: TimelineFrame | None,
    new_frame: TimelineFrame | None,
    cities,
    *,
    faction_mode: bool | None = None,
) -> tuple[frozenset[str], frozenset[str]]:
    """计算两个时间节点之间的精确差异地块集合与差异城市集合，用于切帧局部刷新。

    当 ``faction_mode`` 为 ``False``（政治/行政区地图）时，仅改变国名覆写或仅改变阵营归属
    但未改变地块填色的国家不会进入 ``diff_fids``，避免无谓作废大片瓦片缓存。
    """
    old_own = old_frame.ownership if old_frame is not None else {}
    new_own = new_frame.ownership if new_frame is not None else {}
    old_fac = old_frame.factions if old_frame is not None else {}
    new_fac = new_frame.factions if new_frame is not None else {}
    old_ov = old_frame.country_overrides if old_frame is not None else {}
    new_ov = new_frame.country_overrides if new_frame is not None else {}
    old_cap = old_frame.capitals if old_frame is not None else {}
    new_cap = new_frame.capitals if new_frame is not None else {}

    diff_fids = {fid for fid in old_own.keys() | new_own.keys() if old_own.get(fid) != new_own.get(fid)}
    changed_countries = set()
    for cid in (old_fac.keys() | new_fac.keys() | old_ov.keys() | new_ov.keys()):
        fac_changed = old_fac.get(cid) != new_fac.get(cid)
        o_ov = old_ov.get(cid)
        n_ov = new_ov.get(cid)
        if faction_mode is None:
            if fac_changed or o_ov != n_ov:
                changed_countries.add(cid)
        elif faction_mode:
            if fac_changed:
                changed_countries.add(cid)
        else:
            o_color = o_ov.color if o_ov is not None else None
            n_color = n_ov.color if n_ov is not None else None
            if o_color != n_color:
                changed_countries.add(cid)
    if changed_countries:
        for fid, owner in old_own.items():
            if owner in changed_countries:
                diff_fids.add(fid)
        for fid, owner in new_own.items():
            if owner in changed_countries:
                diff_fids.add(fid)

    diff_cities = set()
    for owner in old_cap.keys() | new_cap.keys():
        if old_cap.get(owner) != new_cap.get(owner):
            if old_cap.get(owner):
                diff_cities.add(old_cap[owner])
            if new_cap.get(owner):
                diff_cities.add(new_cap[owner])
    for cid, city in cities.items():
        if city.feature_id in diff_fids:
            diff_cities.add(cid)
    return frozenset(diff_fids), frozenset(diff_cities)


# ============================================================================
# 紧凑相邻增量 Delta 序列化与严格回放校验
# ============================================================================
def _dict_delta(prev: dict, curr: dict) -> dict:
    delta = {}
    for k in prev.keys() - curr.keys():
        delta[k] = None
    for k, v in curr.items():
        if prev.get(k) != v:
            delta[k] = v
    return delta


def write_timeline(project, payload):
    """将时间轴按第 0 帧全量 + 后续相邻增量 Delta 写入 payload；单帧项目不写出该字段。"""
    tl = getattr(project, "timeline", None)
    if tl is None or tl.is_empty():
        return
    ordered = tl.sorted_frames()
    rows = []
    prev_own: dict[str, str] = {}
    prev_fac: dict[str, str] = {}
    prev_cap: dict[str, str] = {}
    prev_ov: dict[str, CountryEraOverride] = {}

    for idx, frame in enumerate(ordered):
        row = {
            "frame_id": frame.frame_id,
            "date_text": frame.date_text,
            "sort_key": frame.sort_key,
            "order": frame.order,
            "title": frame.title,
            "notes": frame.notes,
        }
        if idx == 0:
            row["ownership"] = dict(frame.ownership)
            row["factions"] = dict(frame.factions)
            row["capitals"] = dict(frame.capitals)
            if frame.country_overrides:
                row["country_overrides"] = {cid: ov.to_dict() for cid, ov in frame.country_overrides.items() if not ov.is_empty()}
        else:
            row["ownership_delta"] = _dict_delta(prev_own, frame.ownership)
            row["factions_delta"] = _dict_delta(prev_fac, frame.factions)
            row["capitals_delta"] = _dict_delta(prev_cap, frame.capitals)
            ov_delta = {}
            for cid in prev_ov.keys() - frame.country_overrides.keys():
                ov_delta[cid] = None
            for cid, ov in frame.country_overrides.items():
                if prev_ov.get(cid) != ov:
                    ov_delta[cid] = ov.to_dict()
            if ov_delta:
                row["country_overrides_delta"] = ov_delta
        rows.append(row)
        prev_own = frame.ownership
        prev_fac = frame.factions
        prev_cap = frame.capitals
        prev_ov = frame.country_overrides

    payload["timeline"] = {
        "active_frame_id": tl.active_frame_id,
        "scale": tl.scale,
        "frames": rows,
    }


_TIMELINE_TOP_KEYS = {"active_frame_id", "scale", "frames"}
_FRAME_COMMON_KEYS = {"frame_id", "date_text", "sort_key", "order", "title", "notes"}
_FRAME0_REQUIRED = _FRAME_COMMON_KEYS | {"ownership", "factions", "capitals"}
_FRAME0_OPTIONAL = {"country_overrides"}
_FRAMEK_REQUIRED = _FRAME_COMMON_KEYS | {"ownership_delta", "factions_delta", "capitals_delta"}
_FRAMEK_OPTIONAL = {"country_overrides_delta"}


def _validate_frame_state(frame: TimelineFrame, dataset, countries, factions, cities, feature_ids):
    from .historical import HistoricalRef
    is_non_cow_hist = isinstance(dataset, HistoricalRef) and not dataset.dataset_id.startswith("user-cow-")
    for fid, cid in frame.ownership.items():
        if not isinstance(fid, str) or not fid or not isinstance(cid, str) or cid not in countries:
            raise ValueError("时间轴关键帧领土引用了无效地块或国家")
        if is_non_cow_hist and not fid.startswith(f"hist:{dataset.dataset_id}:"):
            raise ValueError("时间轴关键帧历史领土引用了其他数据集 ID")
        if feature_ids is not None and fid not in feature_ids:
            raise ValueError(f"时间轴关键帧引用了不存在的行政区：{fid}")
    for cid, fid in frame.factions.items():
        if not isinstance(cid, str) or cid not in countries or not isinstance(fid, str) or fid not in factions:
            raise ValueError("时间轴关键帧阵营关系引用了不存在的国家或阵营")
    for owner, city_id in frame.capitals.items():
        if (not isinstance(owner, str) or owner not in countries
                or not isinstance(city_id, str) or city_id not in cities
                or frame.ownership.get(cities[city_id].feature_id) != owner):
            raise ValueError("时间轴关键帧首都不在该帧所属国家领土内")
    for cid, ov in frame.country_overrides.items():
        if not isinstance(cid, str) or cid not in countries or not isinstance(ov, CountryEraOverride) or ov.is_empty():
            raise ValueError("时间轴关键帧国家年代覆写引用无效")


def _apply_str_delta(base: dict[str, str], delta, subject: str) -> dict[str, str]:
    if type(delta) is not dict:
        raise ValueError(f"{subject}增量必须为对象")
    result = dict(base)
    for k, v in delta.items():
        if not isinstance(k, str) or not k:
            raise ValueError(f"{subject}增量键无效")
        if v is None:
            result.pop(k, None)
        elif isinstance(v, str) and v:
            result[k] = v
        else:
            raise ValueError(f"{subject}增量值无效")
    return result


def read_timeline(payload, dataset, countries, factions, cities, feature_ids, top_ownership, top_capitals) -> TimelineArchive:
    """严格回放并校验时间轴全部关键帧与顶层活动帧一致性。"""
    if "timeline" not in payload:
        return TimelineArchive()
    raw = payload["timeline"]
    if type(raw) is not dict or set(raw) != _TIMELINE_TOP_KEYS:
        raise ValueError("时间轴字段无效")
    scale = _valid_scale(raw["scale"])
    active_id = _valid_uuid(raw["active_frame_id"], "活动时间节点")
    rows = raw["frames"]
    if type(rows) is not list or not (1 <= len(rows) <= MAX_FRAMES):
        raise ValueError(f"时间轴关键帧数量无效（须为 1 至 {MAX_FRAMES} 帧）")

    frames: dict[str, TimelineFrame] = {}
    prev_own: dict[str, str] = {}
    prev_fac: dict[str, str] = {}
    prev_cap: dict[str, str] = {}
    prev_ov: dict[str, CountryEraOverride] = {}

    for idx, row in enumerate(rows):
        if type(row) is not dict:
            raise ValueError("时间轴关键帧记录无效")
        keys = set(row)
        if idx == 0:
            if not _FRAME0_REQUIRED.issubset(keys) or (keys - _FRAME0_REQUIRED - _FRAME0_OPTIONAL):
                raise ValueError("时间轴起始帧字段无效")
            if any(type(row[k]) is not dict for k in ("ownership", "factions", "capitals")):
                raise ValueError("时间轴起始帧映射表无效")
            own = dict(row["ownership"])
            fac = dict(row["factions"])
            cap = dict(row["capitals"])
            ov_raw = row.get("country_overrides", {})
            if type(ov_raw) is not dict:
                raise ValueError("时间轴起始帧国家覆写表无效")
            overrides = {cid: CountryEraOverride.from_dict(v) for cid, v in ov_raw.items()}
        else:
            if not _FRAMEK_REQUIRED.issubset(keys) or (keys - _FRAMEK_REQUIRED - _FRAMEK_OPTIONAL):
                raise ValueError("时间轴增量帧字段无效")
            own = _apply_str_delta(prev_own, row["ownership_delta"], "领土归属")
            fac = _apply_str_delta(prev_fac, row["factions_delta"], "阵营成员")
            cap = _apply_str_delta(prev_cap, row["capitals_delta"], "首都")
            overrides = dict(prev_ov)
            if "country_overrides_delta" in row:
                ov_delta = row["country_overrides_delta"]
                if type(ov_delta) is not dict:
                    raise ValueError("国家覆写增量必须为对象")
                for cid, val in ov_delta.items():
                    if not isinstance(cid, str) or not cid:
                        raise ValueError("国家覆写增量键无效")
                    if val is None:
                        overrides.pop(cid, None)
                    else:
                        overrides[cid] = CountryEraOverride.from_dict(val)

        frame = TimelineFrame(
            frame_id=row["frame_id"],
            date_text=row["date_text"],
            sort_key=row["sort_key"],
            order=row["order"],
            title=row["title"],
            notes=row["notes"],
            ownership=own,
            factions=fac,
            capitals=cap,
            country_overrides=overrides,
        )
        if frame.frame_id in frames:
            raise ValueError("时间轴存在重复的关键帧 ID")
        _validate_frame_state(frame, dataset, countries, factions, cities, feature_ids)
        frames[frame.frame_id] = frame
        prev_own, prev_fac, prev_cap, prev_ov = own, fac, cap, overrides

    if active_id not in frames:
        raise ValueError("活动时间节点 ID 不在关键帧列表中")
    active = frames[active_id]
    top_factions = {cid: c.faction_id for cid, c in countries.items() if c.faction_id is not None}
    if active.ownership != top_ownership or active.capitals != top_capitals or active.factions != top_factions:
        raise ValueError("时间轴活动帧状态与项目顶层地图状态不一致，存档可能已被篡改")

    return TimelineArchive(frames=frames, active_frame_id=active_id, scale=scale)


# ============================================================================
# Editor 时间轴编辑混入（无 Qt 依赖）
# ============================================================================
class TimelineEditing:
    """混入 Editor，提供时间轴启停、关键帧增删改查、跨帧同步与导航方法。"""

    @property
    def timeline_enabled(self) -> bool:
        return not self.project.timeline.is_empty()

    @property
    def active_frame_id(self) -> str | None:
        return self.project.timeline.active_frame_id

    @property
    def active_frame(self) -> TimelineFrame | None:
        return self.project.timeline.active_frame

    def country_frame_count(self, country_id: str) -> int:
        """统计国家在时间轴中有领土、阵营、首都或覆写记录的帧数。"""
        if not self.timeline_enabled:
            return 1 if country_id in self.project.ownership.values() else 0
        count = 0
        for frame in self.project.timeline.frames.values():
            if (country_id in frame.ownership.values()
                    or country_id in frame.factions
                    or country_id in frame.capitals
                    or country_id in frame.country_overrides):
                count += 1
        return count

    def switch_timeline_frame(self, target_frame_id: str, *, faction_mode: bool | None = None):
        """切换当前浏览/编辑的活动时间节点（视图导航：不入撤销栈、不改项目脏状态）。"""
        from .project import Change
        self._ensure_idle()
        tl = self.project.timeline
        if tl.is_empty():
            raise ValueError("当前项目尚未启用时间轴")
        if target_frame_id not in tl.frames:
            raise ValueError("目标时间节点不存在")
        if target_frame_id == tl.active_frame_id:
            return Change()
        old_frame = tl.active_frame
        new_frame = tl.frames[target_frame_id]
        diff_fids, diff_cities = frame_diff_entities(
            old_frame, new_frame, self.project.cities, faction_mode=faction_mode
        )
        self.project.switch_active_frame(target_frame_id)
        return Change(
            feature_ids=diff_fids,
            countries_changed=True,
            city_ids=diff_cities,
            switch_to_frame_id=target_frame_id,
        )

    def enable_timeline(self, date_text: str, sort_key: int, *, title: str = "",
                        notes: str = "", scale: str | None = None):
        """将当前单帧地图升级为时间轴项目的起始帧（可整项撤销退回单帧）。"""
        from .project import Command
        self._ensure_idle()
        if self.timeline_enabled:
            raise ValueError("时间轴已启用")
        p = self.project
        if scale is None:
            keys = [sort_key]
            keys.extend(e.sort_key for e in p.lore.events.values() if e.sort_key is not None)
            keys.extend(t.sort_key for t in p.lore.terms.values() if t.sort_key is not None)
            scale = infer_timeline_scale(keys)
        scale = _valid_scale(scale)
        fid = str(uuid4())
        factions = {cid: c.faction_id for cid, c in p.countries.items() if c.faction_id is not None}
        frame = TimelineFrame(
            frame_id=fid,
            date_text=date_text,
            sort_key=sort_key,
            order=0,
            title=title,
            notes=notes,
            ownership=dict(p.ownership),
            factions=factions,
            capitals=dict(p.capitals),
            country_overrides={},
        )
        return fid, self._execute(Command("timeline_enable", fid, None, (scale, frame.snapshot())))

    def _next_frame_order(self, sort_key: int) -> int:
        existing = [f.order for f in self.project.timeline.frames.values() if f.sort_key == sort_key]
        return min(MAX_ORDER, (max(existing) + 1) if existing else 0)

    def clone_timeline_frame(self, date_text: str, sort_key: int, *, source_frame_id: str | None = None,
                             title: str = "", notes: str = "", order: int | None = None,
                             frame_id: str | None = None):
        """克隆指定关键帧（默认当前帧）为新时间节点，并切换至新帧。"""
        from .project import Command
        self._ensure_idle()
        tl = self.project.timeline
        if tl.is_empty():
            raise ValueError("请先启用时间轴")
        if len(tl.frames) >= MAX_FRAMES:
            raise ValueError(f"时间轴最多支持 {MAX_FRAMES} 个关键帧")
        src_id = source_frame_id or tl.active_frame_id
        if src_id not in tl.frames:
            raise ValueError("源时间节点不存在")
        new_id = frame_id or str(uuid4())
        if new_id in tl.frames:
            raise ValueError("时间节点 ID 已存在")
        seq = self._next_frame_order(sort_key) if order is None else order
        cloned = tl.frames[src_id].clone(
            frame_id=new_id,
            date_text=date_text,
            sort_key=sort_key,
            order=seq,
            title=title,
            notes=notes,
        )
        event = self._execute(Command("timeline_frame", new_id, None, cloned.snapshot(), frame_id=src_id))
        return new_id, event

    def update_timeline_frame_meta(self, frame_id: str, *, date_text=..., sort_key=...,
                                   order=..., title=..., notes=...):
        """仅更新关键帧日期/排序键/标题/备注，返回 timeline_meta_only=True 零地图重绘。"""
        from .project import Change, Command
        self._ensure_idle()
        tl = self.project.timeline
        frame = tl.frames.get(frame_id)
        if frame is None:
            raise ValueError("时间节点不存在")
        old_meta = frame.meta()
        new_sort = old_meta.sort_key if sort_key is ... else sort_key
        if order is ...:
            new_order = old_meta.order if new_sort == old_meta.sort_key else self._next_frame_order(new_sort)
        else:
            new_order = order
        new_meta = FrameMeta(
            date_text=old_meta.date_text if date_text is ... else date_text,
            sort_key=new_sort,
            order=new_order,
            title=old_meta.title if title is ... else title,
            notes=old_meta.notes if notes is ... else notes,
        )
        if old_meta == new_meta:
            return Change(timeline_meta_only=True)
        return self._execute(Command("timeline_meta", frame_id, old_meta, new_meta, frame_id=frame_id))

    def set_timeline_scale(self, scale: str):
        """修改时间轴刻度标识，零地图重绘。"""
        from .project import Change, Command
        self._ensure_idle()
        if not self.timeline_enabled:
            raise ValueError("请先启用时间轴")
        new_scale = _valid_scale(scale)
        old_scale = self.project.timeline.scale
        if old_scale == new_scale:
            return Change(timeline_meta_only=True)
        return self._execute(Command("timeline_scale", "", old_scale, new_scale))

    def delete_timeline_frame(self, frame_id: str):
        """删除指定关键帧（至少保留 1 帧）；撤销后完整恢复该帧并自动切回。"""
        from .project import Command
        self._ensure_idle()
        tl = self.project.timeline
        if frame_id not in tl.frames:
            raise ValueError("时间节点不存在")
        if len(tl.frames) <= 1:
            raise ValueError("时间轴至少需要保留 1 个时间节点")
        ordered = tl.sorted_frames()
        idx = next(i for i, f in enumerate(ordered) if f.frame_id == frame_id)
        fallback_id = ordered[idx - 1].frame_id if idx > 0 else ordered[idx + 1].frame_id
        snap = tl.frames[frame_id].snapshot()
        return self._execute(Command("timeline_frame", frame_id, snap, None, frame_id=fallback_id))

    def set_country_era_override(self, country_id: str, *, name: str | None = None,
                                 color: str | None = None, frame_id: str | None = None):
        """设置或清除某国在指定帧的展示国名/颜色覆写（不修改主表基准身份）。"""
        from .project import Change, Command
        self._ensure_idle()
        tl = self.project.timeline
        if tl.is_empty():
            raise ValueError("请先启用时间轴后再设置年代覆写")
        if country_id not in self.project.countries:
            raise ValueError("架空国家不存在")
        fid = frame_id or tl.active_frame_id
        frame = tl.frames.get(fid)
        if frame is None:
            raise ValueError("时间节点不存在")
        old = frame.country_overrides.get(country_id)
        cand_name = name.strip() if isinstance(name, str) and name.strip() else None
        cand_color = color.strip() if isinstance(color, str) and color.strip() else None
        new = None if (cand_name is None and cand_color is None) else CountryEraOverride(cand_name, cand_color)
        if old == new:
            return Change()
        return self._execute(Command("era_override", country_id, old, new, frame_id=fid))

    def _infer_previous_owners(self, source_frame_id: str, feature_ids) -> dict[str, str | None]:
        """为“仅覆盖未分化地块”模式推断各地块在当前帧修改前的旧归属。"""
        from .project import CommandGroup
        remaining = set(feature_ids)
        inferred: dict[str, str | None] = {}

        def _walk_reversed(node):
            if isinstance(node, CommandGroup):
                for child in reversed(node.commands):
                    yield from _walk_reversed(child)
            else:
                yield node

        # 1. 优先查最近一条作用于当前帧的 owner 撤销历史（支持嵌套 CommandGroup）
        for cmd in reversed(self._commands[: self._index]):
            for ch in _walk_reversed(cmd):
                if ch.kind == "owner" and ch.frame_id == source_frame_id and ch.key in remaining:
                    inferred[ch.key] = ch.before
                    remaining.remove(ch.key)
                    if not remaining:
                        return inferred
        # 2. 若无历史记录（如读档后），回退参考紧邻前一帧（首帧则参考首个后续帧）
        ordered = self.project.timeline.sorted_frames()
        idx = next((i for i, f in enumerate(ordered) if f.frame_id == source_frame_id), -1)
        ref_frame = None
        if idx > 0:
            ref_frame = ordered[idx - 1]
        elif idx >= 0 and idx + 1 < len(ordered):
            ref_frame = ordered[idx + 1]
        for fid in remaining:
            inferred[fid] = ref_frame.ownership.get(fid) if ref_frame is not None else None
        return inferred

    def sync_selection_to_future_frames(self, feature_ids, *, overwrite_all: bool = False,
                                        expected_old: dict[str, str | None] | None = None,
                                        source_frame_id: str | None = None):
        """将选中地块在当前帧的归属同步到所有后续时间节点（单次可撤销 CommandGroup）。"""
        from .project import Change, Command, CommandGroup
        self._ensure_idle()
        tl = self.project.timeline
        if tl.is_empty():
            raise ValueError("请先启用时间轴")
        ids = tuple(sorted(set(feature_ids)))
        if not ids:
            return Change(), 0, 0
        if not set(ids).issubset(self.feature_ids):
            raise ValueError("选中地块包含不属于当前数据集的 ID")
        src_id = source_frame_id or tl.active_frame_id
        ordered = tl.sorted_frames()
        idx = next((i for i, f in enumerate(ordered) if f.frame_id == src_id), -1)
        if idx < 0:
            raise ValueError("当前时间节点不存在")
        future_frames = ordered[idx + 1 :]
        if not future_frames:
            return Change(), 0, 0
        src_own = ordered[idx].ownership
        baseline = None if overwrite_all else (expected_old if expected_old is not None else self._infer_previous_owners(src_id, ids))

        commands = []
        touched_frames = set()
        for frame in future_frames:
            for fid in ids:
                target_owner = src_own.get(fid)
                cur_owner = frame.ownership.get(fid)
                if cur_owner == target_owner:
                    continue
                if not overwrite_all and cur_owner != baseline.get(fid):
                    continue
                commands.append(Command("owner", fid, cur_owner, target_owner, frame_id=frame.frame_id))
                touched_frames.add(frame.frame_id)
        if not commands:
            return Change(), 0, 0
        label = "强制同步选中地块到后续帧" if overwrite_all else "同步未变动地块到后续帧"
        event = self._execute(CommandGroup(tuple(commands), label, origin_frame_id=src_id))
        return event, len(touched_frames), len(commands)

    # ---- 时间轴命令执行与跨帧清理命令生成 ----
    def _timeline_commands_for_deleted_country(self, country_id: str):
        from .project import Command
        if not self.timeline_enabled:
            return ()
        commands = []
        for frame in self.project.timeline.sorted_frames():
            fid_frame = frame.frame_id
            for feat_id, owner in sorted(frame.ownership.items()):
                if owner == country_id:
                    commands.append(Command("owner", feat_id, country_id, None, frame_id=fid_frame))
            if country_id in frame.factions:
                commands.append(Command("frame_faction", country_id, frame.factions[country_id], None, frame_id=fid_frame))
            if country_id in frame.capitals:
                commands.append(Command("capital", country_id, frame.capitals[country_id], None, frame_id=fid_frame))
            if country_id in frame.country_overrides:
                commands.append(Command("era_override", country_id, frame.country_overrides[country_id], None, frame_id=fid_frame))
        return tuple(commands)

    def _timeline_commands_for_deleted_faction(self, faction_id: str):
        from .project import Command
        if not self.timeline_enabled:
            return tuple(
                Command("frame_faction", c.country_id, faction_id, None)
                for c in self.project.countries.values()
                if c.faction_id == faction_id
            )
        commands = []
        for frame in self.project.timeline.sorted_frames():
            for cid, fid in sorted(frame.factions.items()):
                if fid == faction_id:
                    commands.append(Command("frame_faction", cid, faction_id, None, frame_id=frame.frame_id))
        return tuple(commands)

    def _apply_timeline_command(self, command, forward: bool):
        from .project import Change
        p = self.project
        tl = p.timeline

        if command.kind == "timeline_enable":
            if forward:
                scale, snap = command.after
                frame = snap.materialize()
                tl.scale = scale
                tl.frames = {frame.frame_id: frame}
                tl.active_frame_id = frame.frame_id
                p.sync_active_frame()
                return Change(timeline_meta_only=True, switch_to_frame_id=frame.frame_id)
            active = tl.active_frame
            if active is not None:
                p.ownership = dict(active.ownership)
                p.capitals = dict(active.capitals)
                for cid, country in list(p.countries.items()):
                    target_fid = active.factions.get(cid)
                    if country.faction_id != target_fid:
                        p.countries[cid] = replace(country, faction_id=target_fid)
            tl.frames = {}
            tl.active_frame_id = None
            return Change(timeline_meta_only=True)

        if command.kind == "timeline_scale":
            tl.scale = command.after if forward else command.before
            return Change(timeline_meta_only=True)

        if command.kind == "timeline_meta":
            frame = tl.frames[command.key]
            frame.apply_meta(command.after if forward else command.before)
            return Change(timeline_meta_only=True)

        if command.kind == "timeline_frame":
            value = command.after if forward else command.before
            old_active = tl.active_frame
            if value is None:
                # 删除关键帧
                tl.frames.pop(command.key, None)
                if tl.active_frame_id == command.key or tl.active_frame_id not in tl.frames:
                    next_id = command.frame_id if command.frame_id in tl.frames else tl.sorted_frames()[0].frame_id
                    new_active = tl.frames[next_id]
                    diff_fids, diff_cities = frame_diff_entities(old_active, new_active, p.cities)
                    p.switch_active_frame(next_id)
                    return Change(diff_fids, True, city_ids=diff_cities, switch_to_frame_id=next_id)
                return Change(timeline_meta_only=True)
            # 创建或撤销恢复关键帧，并切换至该帧
            restored = value.materialize()
            tl.frames[restored.frame_id] = restored
            diff_fids, diff_cities = frame_diff_entities(old_active, restored, p.cities)
            p.switch_active_frame(restored.frame_id)
            return Change(diff_fids, True, city_ids=diff_cities, switch_to_frame_id=restored.frame_id)

        if command.kind == "era_override":
            value = command.after if forward else command.before
            frame = tl.frames[command.frame_id]
            if value is None:
                frame.country_overrides.pop(command.key, None)
            else:
                frame.country_overrides[command.key] = value
            if command.frame_id == tl.active_frame_id:
                affected = frozenset(fid for fid, owner in frame.ownership.items() if owner == command.key)
                return Change(affected, True)
            return Change(countries_changed=True)

        if command.kind == "frame_faction":
            value = command.after if forward else command.before
            cid = command.key
            if command.frame_id is None:
                if cid in p.countries:
                    p.countries[cid] = replace(p.countries[cid], faction_id=value)
                affected = frozenset(fid for fid, owner in p.ownership.items() if owner == cid)
                return Change(affected, True)
            frame = tl.frames[command.frame_id]
            if value is None:
                frame.factions.pop(cid, None)
            else:
                frame.factions[cid] = value
            if command.frame_id == tl.active_frame_id:
                if cid in p.countries and p.countries[cid].faction_id != value:
                    p.countries[cid] = replace(p.countries[cid], faction_id=value)
                affected = frozenset(fid for fid, owner in frame.ownership.items() if owner == cid)
                return Change(affected, True)
            return Change(countries_changed=True)

        raise ValueError(f"未知的时间轴命令类型：{command.kind}")
