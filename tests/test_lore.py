"""WorldForge v1.1.0 世界观档案系统轻量定向检查（核心领域、持久化、COW、撤销闭环与性能隔离）。"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

import cv2
import numpy as np

from worldforge import __version__
from worldforge import cow
from worldforge.editing import EditingMixin
from worldforge.emblem import from_png
from worldforge.loader import ADM1_PATH, ADM1_SHA256
from worldforge.lore import (
    LoreArchive,
    build_city_dossier,
    build_country_dossier,
    build_faction_dossier,
    export_lore_markdown,
)
from worldforge.models import MapFeature
from worldforge.project import DatasetRef, Editor, Project
from worldforge.storage import ProjectError, _canonical, decode_project, encode_project, load_project, save_project

ROOT = Path(__file__).resolve().parents[1]


def _make_sample_png(width=24, height=24, rgba=(180, 140, 80, 255)):
    img = np.zeros((height, width, 4), dtype=np.uint8)
    img[:, :] = rgba
    ok, raw = cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGBA2BGRA), [cv2.IMWRITE_PNG_COMPRESSION, 7])
    assert ok
    return from_png(raw.tobytes(), width, height)


def _re_sign(envelope):
    out = deepcopy(envelope)
    out["sha256"] = hashlib.sha256(_canonical(out["payload"])).hexdigest()
    return json.dumps(out, ensure_ascii=False, allow_nan=False).encode("utf-8")


def _sample_editor():
    fids = ("ne:adm1:TEST-1", "ne:adm1:TEST-2", "ne:adm1:TEST-3")
    ed = Editor(Project(), fids)
    c1, _ = ed.create_country("西陆联邦", "#597b9b")
    c2, _ = ed.create_country("琥珀共和国", "#a86359")
    f1, _ = ed.create_faction("西海公约", "#547f90")
    ed.transfer_members([c1], f1)
    ed.assign("ne:adm1:TEST-1", c1)
    ed.assign("ne:adm1:TEST-2", c2)
    city1, _ = ed.create_city("澄川", 2.35, 48.85, "ne:adm1:TEST-1", importance=1, capital=True)
    city2, _ = ed.create_city("橡山", 13.4, 52.52, "ne:adm1:TEST-2", importance=0, capital=True)
    return ed, {"c1": c1, "c2": c2, "f1": f1, "city1": city1, "city2": city2}


class LoreDomainAndPersistenceTests(unittest.TestCase):
    def test_version_and_no_qt_dependency_in_domain_module(self):
        parts = tuple(int(p) for p in __version__.split(".")[:2])
        self.assertGreaterEqual(parts, (1, 1))
        # 确认 lore.py 源码中无任何 PySide6 / Qt 导入
        lore_src = (ROOT / "worldforge" / "lore.py").read_text(encoding="utf-8")
        self.assertNotIn("PySide6", lore_src)
        self.assertNotIn("QtWidgets", lore_src)

    def test_empty_lore_not_emitted_and_legacy_fixture_loads(self):
        ed, _ = _sample_editor()
        raw = encode_project(ed.project)
        env = json.loads(raw.decode("utf-8"))
        self.assertNotIn("lore", env["payload"])
        restored = decode_project(raw)
        self.assertTrue(restored.lore.is_empty())

        # 旧版 v0.3 schema 1 夹具及 v1.0.0 西陆原档读取兼容
        for path in (ROOT / "tests" / "fixtures" / "v03-project.json", ROOT / "assets" / "Westland.worldforge.json"):
            if path.is_file():
                proj, _ = load_project(path, None, None)
                self.assertTrue(proj.lore.is_empty())

    def test_full_crud_roundtrip_and_markdown_export(self):
        ed, ids = _sample_editor()
        portrait = _make_sample_png()

        ev0 = ed.update_world_overview(
            title="群星纪元测试世界",
            era="群星纪元 34 年",
            divergence="大航海宪章失败",
            summary="大陆均势与海陆对峙。",
            notes="内部测试备注",
        )
        self.assertTrue(ev0.lore_only)

        ev1 = ed.set_country_lore(
            ids["c1"],
            official_name="西陆议会与自由省联邦",
            government="议会联邦制",
            ideology="海洋自由主义",
            motto="航路所至，契约长存",
            summary="海洋强国。",
            notes="国情备注",
        )
        self.assertTrue(ev1.lore_only)

        ev2 = ed.set_faction_lore(
            ids["f1"],
            official_name="西海共同防务公约",
            founded="群星纪元 18 年",
            charter="集体海陆防务",
            summary="海洋同盟。",
            notes="阵营备注",
        )
        self.assertTrue(ev2.lore_only)

        p1, ev3 = ed.create_person(
            "林维尔",
            title="国务总理",
            lifespan="前 19 年—在世",
            country_id=ids["c1"],
            faction_id=ids["f1"],
            summary="稳健派政治家。",
            notes="人物备注",
            portrait=portrait,
        )
        self.assertTrue(ev3.lore_only)

        t1, ev4 = ed.create_term(
            ids["c1"], "国务总理", person_id=p1, start_date="28 年", end_date="至今",
            sort_key=28, is_current=True, notes="现任内阁"
        )
        t2, ev5 = ed.create_term(
            ids["c1"], "前任总理", person_id=None, holder_name="阿登", start_date="16 年", end_date="28 年",
            sort_key=16, is_current=False
        )
        self.assertTrue(ev4.lore_only and ev5.lore_only)
        ev_re = ed.reorder_country_terms(ids["c1"], [t2, t1])
        self.assertTrue(ev_re.lore_only)
        self.assertEqual([t.term_id for t in ed.project.lore.sorted_terms(ids["c1"])], [t2, t1])

        e1, ev6 = ed.create_event(
            "澄川海权条约",
            date_text="群星纪元 18 年",
            sort_key=18,
            category="条约",
            description="确立西海公约。",
            country_ids=(ids["c1"], ids["c2"]),
            faction_ids=(ids["f1"],),
            person_ids=(p1,),
            city_ids=(ids["city1"],),
        )
        e2, ev7 = ed.create_event("同年危机", date_text="群星纪元 18 年冬", sort_key=18, category="外交")
        self.assertTrue(ev6.lore_only and ev7.lore_only)
        self.assertTrue(ed.reorder_same_key_events(18, [e2, e1]).lore_only)
        self.assertEqual([e.event_id for e in ed.project.lore.sorted_events()], [e2, e1])

        ev8 = ed.set_city_lore(
            ids["city1"],
            aliases="旧澄都",
            role="政治中心 · 金融枢纽",
            summary="宽阔河谷首都。",
            history="见证海权条约。",
            notes="城市备注",
        )
        self.assertTrue(ev8.lore_only)

        # 保存再读取一致性
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lore-roundtrip.json"
            save_project(path, ed.project)
            loaded, _ = load_project(path, ed.project.dataset, ed.feature_ids)
        self.assertEqual(loaded.lore, ed.project.lore)

        # Markdown 设定集导出检查
        md = export_lore_markdown(loaded)
        for token in ("群星纪元测试世界", "西陆议会与自由省联邦", "西海共同防务公约", "林维尔", "阿登", "澄川海权条约", "旧澄都"):
            self.assertIn(token, md)

    def test_strict_validation_rejects_malformed_lore_payloads(self):
        ed, ids = _sample_editor()
        ed.update_world_overview(title="校验测试")
        p1, _ = ed.create_person("测试人物", country_id=ids["c1"])
        ed.create_term(ids["c1"], "元首", person_id=p1)
        ed.create_event("事件一", sort_key=1949, country_ids=(ids["c1"],), person_ids=(p1,), city_ids=(ids["city1"],))
        base_env = json.loads(encode_project(ed.project).decode("utf-8"))

        # 1. 顶层未知字段
        bad = deepcopy(base_env)
        bad["payload"]["lore"]["unknown_section"] = []
        with self.assertRaises(ProjectError):
            decode_project(_re_sign(bad))

        # 2. 国家档案悬空 ID
        bad = deepcopy(base_env)
        bad["payload"]["lore"]["countries"] = [{
            "country_id": str(uuid4()),
            "official_name": "幽灵国", "government": "", "ideology": "", "motto": "", "summary": "", "notes": "",
        }]
        with self.assertRaises(ProjectError):
            decode_project(_re_sign(bad))

        # 3. 布尔值冒充整数 sort_key
        bad = deepcopy(base_env)
        bad["payload"]["lore"]["events"][0]["sort_key"] = True
        with self.assertRaises(ProjectError):
            decode_project(_re_sign(bad))

        # 4. 任期既无 person_id 又无 holder_name
        bad = deepcopy(base_env)
        bad["payload"]["lore"]["terms"][0]["person_id"] = None
        bad["payload"]["lore"]["terms"][0]["holder_name"] = "   "
        with self.assertRaises(ProjectError):
            decode_project(_re_sign(bad))

        # 5. 年表引用不存在的人物
        bad = deepcopy(base_env)
        bad["payload"]["lore"]["events"][0]["person_ids"] = [str(uuid4())]
        with self.assertRaises(ProjectError):
            decode_project(_re_sign(bad))

        # 6. 单行字段含非法换行/控制字符
        bad = deepcopy(base_env)
        bad["payload"]["lore"]["overview"]["title"] = "非法\n标题"
        with self.assertRaises(ProjectError):
            decode_project(_re_sign(bad))

        # 7. 非法 UUID 格式
        bad = deepcopy(base_env)
        bad["payload"]["lore"]["people"][0]["person_id"] = "not-a-uuid"
        with self.assertRaises(ProjectError):
            decode_project(_re_sign(bad))

    def test_cow_upgrade_preserves_lore_and_schema7_roundtrip(self):
        # 构造迷你只读基础 GeoJSON 用于验证 cow.new_project 与 schema 7 编解码
        geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"adm1_code": "TST-001", "name": "北境", "admin": "测试国", "iso_a2": "TS"},
                    "geometry": {"type": "Polygon", "coordinates": [[[0.0, 0.0], [4.0, 0.0], [4.0, 4.0], [0.0, 4.0], [0.0, 0.0]]]},
                },
                {
                    "type": "Feature",
                    "properties": {"adm1_code": "TST-002", "name": "南境", "admin": "测试国", "iso_a2": "TS"},
                    "geometry": {"type": "Polygon", "coordinates": [[[4.0, 0.0], [8.0, 0.0], [8.0, 4.0], [4.0, 4.0], [4.0, 0.0]]]},
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            base_path = Path(tmp) / "mini_adm1.geojson"
            base_path.write_text(json.dumps(geojson, ensure_ascii=False), encoding="utf-8")
            sha = cow.digest(base_path)
            from worldforge.loader import load_geojson
            features = load_geojson(base_path, admin_level=1)
            ref = DatasetRef("Custom GeoJSON", base_path.name, sha, "ADM1")
            ed = Editor(Project(ref), (f.feature_id for f in features))
            cid, _ = ed.create_country("北境联盟", "#597b9b")
            fid, _ = ed.create_faction("北极协约", "#547f90")
            ed.transfer_members([cid], fid)
            ed.assign(features[0].feature_id, cid)
            city_id, _ = ed.create_city("北港", 2.0, 2.0, features[0].feature_id, capital=True)
            ed.update_world_overview(title="COW 继承测试", era="新历元年")
            ed.set_country_lore(cid, official_name="北境自由联盟", government="议会制")
            ed.set_faction_lore(fid, founded="新历元年")
            pid, _ = ed.create_person("艾伦", country_id=cid, faction_id=fid)
            ed.create_term(cid, "执政官", person_id=pid, is_current=True)
            ed.create_event("北港建盟", sort_key=1, country_ids=(cid,), faction_ids=(fid,), person_ids=(pid,), city_ids=(city_id,))
            ed.set_city_lore(city_id, role="军港", summary="北境良港")

            upgraded = cow.new_project(ed.project, features, base_path)
            self.assertEqual(upgraded.lore, ed.project.lore)
            self.assertIsNot(upgraded.lore, ed.project.lore)

            raw_s7 = encode_project(upgraded)
            env_s7 = json.loads(raw_s7.decode("utf-8"))
            self.assertEqual(env_s7["schema_version"], 7)
            restored_s7 = decode_project(raw_s7)
            self.assertEqual(restored_s7.lore, ed.project.lore)

    def test_demo_westland_worldbuilding_copy_loads_cleanly(self):
        demo = ROOT / "work" / "examples" / "Westland-Worldbuilding.worldforge.json"
        self.assertTrue(demo.is_file())
        proj, _ = load_project(demo, None, None)
        self.assertEqual(proj.lore.overview.title, "西陆与南湾：群星纪元")
        self.assertEqual(len(proj.lore.countries), 5)
        self.assertEqual(len(proj.lore.factions), 2)
        self.assertEqual(len(proj.lore.people), 6)
        self.assertEqual(len(proj.lore.terms), 7)
        self.assertEqual(len(proj.lore.events), 8)
        self.assertEqual(len(proj.lore.cities), 5)


class LoreUndoAndCascadeConsistencyTests(unittest.TestCase):
    def _build_linked_project(self):
        ed, ids = _sample_editor()
        ed.update_world_overview(title="联动测试")
        ed.set_country_lore(ids["c1"], official_name="西陆全称")
        ed.set_faction_lore(ids["f1"], official_name="西海全称")
        ed.set_city_lore(ids["city1"], role="首都")
        p1, _ = ed.create_person("林维尔", country_id=ids["c1"], faction_id=ids["f1"])
        t1, _ = ed.create_term(ids["c1"], "总理", person_id=p1, start_date="28 年", is_current=True)
        e1, _ = ed.create_event(
            "条约签署",
            sort_key=18,
            country_ids=(ids["c1"], ids["c2"]),
            faction_ids=(ids["f1"],),
            person_ids=(p1,),
            city_ids=(ids["city1"], ids["city2"]),
        )
        ids.update(p1=p1, t1=t1, e1=e1)
        return ed, ids

    def test_delete_person_cascades_with_fallback_and_single_undo_restores(self):
        ed, ids = self._build_linked_project()
        before = ed.project.lore.clone()

        ev = ed.delete_person(ids["p1"])
        self.assertTrue(ev.lore_only)
        self.assertNotIn(ids["p1"], ed.project.lore.people)
        term = ed.project.lore.terms[ids["t1"]]
        self.assertIsNone(term.person_id)
        self.assertEqual(term.holder_name, "林维尔")
        self.assertNotIn(ids["p1"], ed.project.lore.events[ids["e1"]].person_ids)
        # 删除后必须能够通过严格序列化/反序列化校验（零悬空引用）
        decode_project(encode_project(ed.project))

        undo_ev = ed.undo()
        self.assertTrue(undo_ev.lore_only)
        self.assertEqual(ed.project.lore, before)

    def test_delete_country_cascades_and_single_undo_restores(self):
        ed, ids = self._build_linked_project()
        before_lore = ed.project.lore.clone()

        ed.delete_country(ids["c1"])
        self.assertNotIn(ids["c1"], ed.project.lore.countries)
        self.assertIsNone(ed.project.lore.people[ids["p1"]].country_id)
        self.assertNotIn(ids["t1"], ed.project.lore.terms)
        self.assertEqual(ed.project.lore.events[ids["e1"]].country_ids, (ids["c2"],))
        decode_project(encode_project(ed.project))

        ed.undo()
        self.assertIn(ids["c1"], ed.project.countries)
        self.assertEqual(ed.project.lore, before_lore)

    def test_delete_faction_cascades_and_single_undo_restores(self):
        ed, ids = self._build_linked_project()
        before_lore = ed.project.lore.clone()

        ed.delete_faction(ids["f1"])
        self.assertNotIn(ids["f1"], ed.project.lore.factions)
        self.assertIsNone(ed.project.lore.people[ids["p1"]].faction_id)
        self.assertEqual(ed.project.lore.events[ids["e1"]].faction_ids, ())
        decode_project(encode_project(ed.project))

        ed.undo()
        self.assertIn(ids["f1"], ed.project.factions)
        self.assertEqual(ed.project.lore, before_lore)

    def test_delete_city_cascades_and_territory_change_preserves_city_lore(self):
        ed, ids = self._build_linked_project()
        # 领土改属他国时，保留城市档案与年表关联，归属动态更新
        ed.assign("ne:adm1:TEST-1", ids["c2"])
        self.assertEqual(ed.city_owner(ids["city1"]), ids["c2"])
        self.assertIn(ids["city1"], ed.project.lore.cities)
        self.assertIn(ids["city1"], ed.project.lore.events[ids["e1"]].city_ids)

        before_lore = ed.project.lore.clone()
        ev = ed.delete_city(ids["city1"])
        self.assertTrue(ev.cities_only)
        self.assertNotIn(ids["city1"], ed.project.lore.cities)
        self.assertEqual(ed.project.lore.events[ids["e1"]].city_ids, (ids["city2"],))
        decode_project(encode_project(ed.project))

        ed.undo()
        self.assertIn(ids["city1"], ed.project.cities)
        self.assertEqual(ed.project.lore, before_lore)


class LorePerformanceIsolationTests(unittest.TestCase):
    def test_lore_only_edit_never_touches_map_rendering_or_tiles(self):
        ed, ids = _sample_editor()
        calls = {"refresh_features": 0, "set_political_project": 0, "refresh_editor_ui": 0, "title": 0, "lore_win": 0}

        class _DummyAction:
            def __init__(self):
                self.enabled = None

            def setEnabled(self, value):
                self.enabled = value

        class _DummyMapView:
            def refresh_features(self, *args, **kwargs):
                calls["refresh_features"] += 1

            def set_political_project(self, *args, **kwargs):
                calls["set_political_project"] += 1

        class _DummyHost(EditingMixin):
            def __init__(self, editor):
                self.editor = editor
                self.map_view = _DummyMapView()
                self.undo_action = _DummyAction()
                self.redo_action = _DummyAction()

            def _is_editor_ready(self):
                return True

            def _refresh_title(self):
                calls["title"] += 1

            def _refresh_lore_window(self):
                calls["lore_win"] += 1

            def _refresh_editor_ui(self):
                calls["refresh_editor_ui"] += 1

        host = _DummyHost(ed)
        ev1 = ed.update_world_overview(title="零侵入性能测试")
        host._apply_edit(ev1)
        pid, ev2 = ed.create_person("测试将领", country_id=ids["c1"])
        host._apply_edit(ev2)
        ev3 = ed.delete_person(pid)
        host._apply_edit(ev3)
        ev4 = ed.undo()
        host._apply_edit(ev4)

        self.assertEqual(calls["refresh_features"], 0)
        self.assertEqual(calls["set_political_project"], 0)
        self.assertEqual(calls["refresh_editor_ui"], 0)
        self.assertEqual(calls["title"], 4)
        self.assertEqual(calls["lore_win"], 4)
        self.assertTrue(host.undo_action.enabled)
        self.assertTrue(host.redo_action.enabled)


class CountryDossierCardTests(unittest.TestCase):
    def test_1949_historical_dossier_assembly_multi_single_and_minimal_countries(self):
        path = ROOT / "work" / "examples" / "1949-ColdWar-Historical.worldforge.json"
        self.assertTrue(path.is_file())
        proj, _ = load_project(path, None, None)
        fids = set(proj.ownership) | {c.feature_id for c in proj.cities.values() if c.feature_id}
        ed = Editor(proj, fids)
        by_name = {c.name: cid for cid, c in proj.countries.items()}

        # 多名在任领导人国家（美国 / 民主德国 / 中华人民共和国）
        for cname in ("美利坚合众国", "德意志民主共和国", "中华人民共和国"):
            d = build_country_dossier(ed, by_name[cname])
            self.assertGreaterEqual(len(d.leaders), 2, cname)
            self.assertTrue(all(x.is_current and not x.is_historical_fallback for x in d.leaders))
            self.assertLessEqual(len(d.related_events), 5)

        # 单名在任领导人国家（苏联 / 联合王国）
        for cname, expected_leader in (("苏联", "约瑟夫·斯大林"), ("联合王国", "克莱门特·艾德礼")):
            d = build_country_dossier(ed, by_name[cname])
            self.assertEqual(len(d.leaders), 1)
            self.assertEqual(d.leaders[0].name, expected_leader)
            self.assertFalse(d.leaders[0].is_historical_fallback)

        # 无详细档案与无任期的小国（冰岛 / 卢森堡）
        for cname in ("冰岛", "卢森堡"):
            d = build_country_dossier(ed, by_name[cname])
            self.assertEqual(d.leaders, ())
            self.assertEqual(d.summary, "")
            self.assertEqual(d.faction_name, "北大西洋公约组织")
            self.assertGreater(d.parcel_count, 0)
            self.assertTrue(d.capital_name)

        # 无现任时自动回退展示最近一条历任记录
        usa_id = by_name["美利坚合众国"]
        usa_dossier = build_country_dossier(ed, usa_id)
        self.assertGreater(usa_dossier.territory_share, 0.0)
        for term in list(ed.project.lore.sorted_terms(usa_id)):
            if term.is_current:
                ed.update_term(term.term_id, is_current=False)
        fallback_dossier = build_country_dossier(ed, usa_id)
        self.assertEqual(len(fallback_dossier.leaders), 1)
        self.assertTrue(fallback_dossier.leaders[0].is_historical_fallback)

        # 阵营情报卡片数据组装（成员按领土降序、总领土/城市与占比正确）
        nato_id = next(fid for fid, f in proj.factions.items() if "北大西洋" in f.name)
        fd = build_faction_dossier(ed, nato_id)
        self.assertGreaterEqual(len(fd.members), 10)
        self.assertEqual(fd.total_parcels, sum(m.parcel_count for m in fd.members))
        self.assertGreater(fd.territory_share, 0.0)
        self.assertEqual([m.parcel_count for m in fd.members], sorted((m.parcel_count for m in fd.members), reverse=True))

        # 城市情报卡片数据组装（首都、实时归属、定位与简介）
        dc_id = proj.capitals[usa_id]
        cd = build_city_dossier(ed, dc_id)
        self.assertTrue(cd.is_capital)
        self.assertEqual(cd.owner_id, usa_id)
        self.assertEqual(cd.owner_name, "美利坚合众国")
        self.assertTrue(cd.summary)

    def test_card_portrait_upload_undo_lore_only_and_delete_country_hides_card(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QApplication, QWidget
        from worldforge.lore_ui import open_city_card, open_country_card, open_faction_card

        app = QApplication.instance() or QApplication([])
        ed, ids = _sample_editor()
        p1, _ = ed.create_person("林维尔", title="总理", country_id=ids["c1"], summary="A" * 120)
        p2, _ = ed.create_person("副总理甲", title="副总理", country_id=ids["c1"])
        ed.create_term(ids["c1"], "总理", person_id=p1, start_date="28 年", is_current=True)
        ed.create_term(ids["c1"], "副总理", person_id=p2, start_date="28 年", is_current=True)
        ed.set_country_lore(ids["c1"], summary="B" * 120)
        ed.set_faction_lore(ids["f1"], official_name="西方海洋联盟", charter="共同防务", summary="联盟简介")
        ed.set_city_lore(ids["city1"], aliases="云湾老城", role="首都与海港", summary="繁荣港口都市")

        map_calls = {"refresh_features": 0, "set_political_project": 0}

        class _DummyAction:
            def setEnabled(self, _v): pass

        class _DummyMapView:
            def finish_stroke(self): pass
            def refresh_features(self, *a, **kw): map_calls["refresh_features"] += 1
            def set_political_project(self, *a, **kw): map_calls["set_political_project"] += 1

        class _StubHost(EditingMixin, QWidget):
            def __init__(self, editor):
                super().__init__()
                self.editor = editor
                self.map_view = _DummyMapView()
                self.undo_action = _DummyAction()
                self.redo_action = _DummyAction()
                self.lore_window = None
                self.country_card = None
                self._closing = False

            def _is_editor_ready(self): return True
            def _refresh_title(self): pass
            def _refresh_editor_ui(self): self._refresh_lore_window()
            def _selection_changed(self, _f): pass

        host = _StubHost(ed)
        card = open_country_card(host, ids["c1"], QPoint(200, 200))
        self.assertIsNotNone(card)
        self.assertTrue(card.isVisible())
        self.assertEqual(card.current_mode(), "country")
        self.assertEqual(card.current_country_id(), ids["c1"])
        # 悬停肖像操作条默认隐藏，不破坏大战略视觉
        self.assertFalse(card.portrait_frame.overlay.isVisible())
        # 超长简介默认折叠并支持展开/收起
        self.assertTrue(card.leader_bio_lbl.text().endswith("…"))
        self.assertTrue(card.country_bio_lbl.text().endswith("…"))
        card._toggle_country_bio()
        self.assertEqual(card.country_bio_lbl.text(), "B" * 120)

        # 国家卡点击阵营胶囊 -> 原地切换至阵营卡 -> 点返回退回国家卡
        card._on_header_badge_clicked()
        self.assertEqual(card.current_mode(), "faction")
        self.assertEqual(card.current_entity_id(), ids["f1"])
        self.assertIsNone(card.current_country_id())
        self.assertTrue(card.back_btn.isVisible())
        card._go_back()
        self.assertEqual(card.current_mode(), "country")
        self.assertEqual(card.current_country_id(), ids["c1"])
        self.assertFalse(card.back_btn.isVisible())

        # 打开阵营卡、城市卡并在城市卡点击归属国跳回国家卡
        open_faction_card(host, ids["f1"], QPoint(220, 220))
        self.assertEqual(card.current_mode(), "faction")
        open_city_card(host, ids["city1"], QPoint(240, 240))
        self.assertEqual(card.current_mode(), "city")
        self.assertEqual(card.current_entity_id(), ids["city1"])
        card._on_header_badge_clicked()
        self.assertEqual(card.current_mode(), "country")
        self.assertEqual(card.current_country_id(), ids["c1"])

        # 多现任领导人切换
        card._step_leader(1)
        self.assertEqual(card._active_leader().person_id, p2)
        card._step_leader(-1)
        self.assertEqual(card._active_leader().person_id, p1)

        # 上传与清除人物肖像走 Editor 撤销栈且零地图重绘
        sample_png = _make_sample_png()
        ev_up = ed.update_person(p1, portrait=sample_png)
        self.assertTrue(ev_up.lore_only)
        host._apply_edit(ev_up)
        self.assertEqual(card._active_leader().portrait, sample_png)

        card._clear_leader_portrait()
        self.assertIsNone(ed.project.lore.people[p1].portrait)
        self.assertIsNone(card._active_leader().portrait)

        # 撤销清除 -> 恢复肖像；再撤销上传 -> 恢复无肖像
        host._apply_edit(ed.undo())
        self.assertEqual(card._active_leader().portrait, sample_png)
        host._apply_edit(ed.undo())
        self.assertIsNone(card._active_leader().portrait)
        self.assertEqual(map_calls["refresh_features"], 0)
        self.assertEqual(map_calls["set_political_project"], 0)

        # 城市卡展示期间删除该城市 -> 自动隐藏不报异常
        open_city_card(host, ids["city1"], QPoint(240, 240))
        ed.delete_city(ids["city1"])
        host._refresh_lore_window()
        self.assertFalse(card.isVisible())

        # 重新打开国家卡并删除该国 -> 自动隐藏且不报 Qt 异常
        open_country_card(host, ids["c1"], QPoint(200, 200))
        ed.delete_country(ids["c1"])
        host._refresh_lore_window()
        self.assertFalse(card.isVisible())
        self.assertIsNone(card.current_country_id())

        card.close()
        host.close()

    def test_lore_window_unsaved_draft_detected_for_save_guard(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from unittest.mock import patch
        from PySide6.QtWidgets import QApplication, QMessageBox, QWidget
        from worldforge.lore_ui import open_lore

        app = QApplication.instance() or QApplication([])
        ed, _ids = _sample_editor()

        class _DummyAction:
            def setEnabled(self, _v): pass

        class _DummyMapView:
            def finish_stroke(self): pass

        class _StubHost(EditingMixin, QWidget):
            def __init__(self, editor):
                super().__init__()
                self.editor = editor
                self.map_view = _DummyMapView()
                self.undo_action = _DummyAction()
                self.redo_action = _DummyAction()
                self.lore_window = None
                self.country_card = None
                self._closing = False

            def _is_editor_ready(self): return True
            def _refresh_title(self): pass

        host = _StubHost(ed)
        win = open_lore(host, section="overview")
        self.assertFalse(host._has_lore_unsaved_draft())
        win.overview_page.title_edit.setText("草稿世界标题")
        self.assertTrue(host._has_lore_unsaved_draft())

        # 用户点「取消」时阻断保存且不写入项目
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel):
            self.assertFalse(host._resolve_lore_drafts_before_save())
        self.assertEqual(ed.project.lore.overview.title, "")

        # 用户点「保存（应用并继续）」时自动应用草稿到项目并清除草稿脏态
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Save):
            self.assertTrue(host._resolve_lore_drafts_before_save())
        self.assertEqual(ed.project.lore.overview.title, "草稿世界标题")
        self.assertFalse(host._has_lore_unsaved_draft())

        # 主窗口直接点 × 退出（confirm_exit）：即使编辑器原本未脏，也能拦截世界观草稿
        from types import SimpleNamespace
        from worldforge.exit_flow import confirm_exit
        from worldforge.lore_ui import _color_dot_icon
        from PySide6.QtGui import QIcon

        ed.mark_saved()
        self.assertFalse(ed.dirty)
        host.geographies = {"modern": SimpleNamespace(editor=ed)}
        host._remember_geography = lambda: None
        win.overview_page.title_edit.setText("关窗前的草稿")
        self.assertTrue(host._has_lore_unsaved_draft())

        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel):
            self.assertFalse(confirm_exit(host))
        self.assertEqual(ed.project.lore.overview.title, "草稿世界标题")

        # 关窗时先应用草稿，再触发主窗口退出保存框（模拟选放弃退出）
        answers = iter([QMessageBox.StandardButton.Save, QMessageBox.StandardButton.Discard])
        with patch.object(QMessageBox, "question", side_effect=lambda *a, **kw: next(answers)):
            self.assertTrue(confirm_exit(host))
        self.assertEqual(ed.project.lore.overview.title, "关窗前的草稿")
        self.assertTrue(ed.dirty)

        # 禁用态阵营圆点图标保留原色而非被 Qt 自动灰化
        dot = _color_dot_icon("#a8423b", 12)
        disabled_img = dot.pixmap(12, 12, QIcon.Mode.Disabled).toImage()
        center = disabled_img.pixelColor(6, 6)
        self.assertGreater(center.red() - center.blue(), 40)

        win._skip_close_prompt = True
        win.close()
        host.close()


if __name__ == "__main__":
    unittest.main()
