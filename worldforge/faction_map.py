"""Faction outlines and geographic label groups, never used for editing."""
from shapely import union_all
from shapely.errors import GEOSException
from .label_territory import land_groups, spine
from .political_geometry import CountryShape, PoliticalGeometryError, polygon_parts


class FactionGeometry:
    def __init__(self):
        self.sources = {}
        self.shapes = {}
        self.groups = {}
        self.labels = {}

    def sync(self, countries, project):
        # Object identity changes even when a cut keeps the same political extent.
        members = {}
        for cid, shape in sorted(countries.items()):
            fid = project.display_country(cid).faction_id
            if fid:
                members.setdefault(fid, []).append(shape)
        for fid in self.shapes.keys() - members.keys():
            self.sources.pop(fid)
            self.shapes.pop(fid)
            self.groups.pop(fid, None)
            self.labels.pop(fid, None)
        for fid, shapes in members.items():
            old = self.sources.get(fid, ())
            if len(old) == len(shapes) and all(a is b for a,b in zip(old,shapes)):
                continue
            try:
                geom = shapes[0].geometry if len(shapes)==1 else union_all([s.geometry for s in shapes])
                parts = tuple(sorted(polygon_parts(geom), key=lambda p:-p.area))
                if not parts or not geom.is_valid:
                    raise PoliticalGeometryError('阵营边界无效，已保留原国家和地块')
            except GEOSException as exc:
                raise PoliticalGeometryError('无法生成阵营外界：'+str(exc)) from exc
            self.shapes[fid] = CountryShape('bloc-'+fid, frozenset(s.country_id for s in shapes),
                                             geom, parts, {})
            self.sources[fid] = shapes
            self.groups.pop(fid, None)
            self.labels.pop(fid, None)

    def banners(self, overlay):
        for fid, shape in self.shapes.items():
            name = overlay.project.factions[fid].name
            if fid not in self.groups:
                self.groups[fid] = tuple(label_groups(shape, self.sources[fid]))
            if fid not in self.labels or self.labels[fid][0] != name:
                labels = []
                for index, group in enumerate(self.groups[fid]):
                    label = overlay.banner_label(group, name)
                    if index == 0 or label.geo_height >= 1.65:
                        labels.append(label)
                self.labels[fid] = name, labels
            yield from self.labels[fid][1]

    def member_fade(self, fid):
        # A small banner must become legible before its member names fade in.
        entry = self.labels.get(fid)
        return entry[1][0].fade_at if entry and entry[1] else 18.


def label_groups(shape, countries):
    """Choose the heartland first. Repeat only over substantial independent land."""
    groups = land_groups(shape, countries)
    largest = max(group.area for group in groups)
    for index, group in enumerate(groups):
        if index:
            # 65 equatorial square degrees is roughly 800,000 km². Penalise
            # fragmentation, but allow another continental-scale stronghold.
            floor = max(65., min(180., largest*.20))
            if group.area*(.5+.5*group.continuity) < floor:
                continue
        route = spine(group)
        if index and (route is None or route.span < 9 or route.width < 2.5):
            continue
        yield shape.country_id+'-'+str(index), group, route


def label_weight(kind, scale, fade_at=18.):
    """Independent from LOD. Fade to member names as the map gets closer."""
    if kind not in ('banner','member','neutral'):
        return 1.
    near = min(1.,max(0.,(scale-fade_at)/(fade_at*8/9)))
    near = near*near*(3.-2.*near)
    if kind == 'banner':
        return 1.-near
    return near if kind=='member' else .32+.68*near
