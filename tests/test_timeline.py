"""WorldForge v1.2.0（阶段一 M1+M2）时间轴核心、增量持久化、跨帧撤销、COW 与世界观联动轻量定向检查。"""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest

from worldforge import __version__
from worldforge import cow, freehand
from worldforge.editing import EditingMixin
from worldforge.loader import ADM1_PATH, ADM1_SHA256
from worldforge.lore import (
    build_city_dossier,
    build_country_dossier,
    build_faction_dossier,
    export_lore_markdown,
    match_terms_for_time,
)
from worldforge.models import MapFeature
from worldforge.project import DatasetRef, Editor, Project
from worldforge.storage import ProjectError, decode_project, encode_project, load_project, save_project
from worldforge.timeline import (
    find_nearest_frame_for_key,
    time_key_ge_start,
    time_key_le,
)

ROOT = Path(__file__).resolve().parents[1]


def _square_feature(fid, x0, y0, size=2.0, name=None):
    ring = ((x0, y0), (x0 + size, y0), (x0 + size, y0 + size), (x0, y0 + size), (x0, y0))
    return MapFeature(
        feature_id=fid,
        name=name or fid,
        country_name="Testland",
        country_code="TST",
        admin_level=1,
        polygons=((ring,),),
        properties={},
    )


def _sample_editor():
    fids = ("f1", "f2", "f3", "f4")
    p = Project(DatasetRef("Natural Earth", "v5.1.2", ADM1_SHA256, "ADM1"))
    ed = Editor(p, fids)
    c1, _ = ed.create_country("西陆联邦", "#336699")
    c2, _ = ed.create_country("南湾王国", "#994433")
    fac1, _ = ed.create_faction("海洋同盟", "#225588")
    fac2, _ = ed.create_faction("大陆协约", "#883322")
    ed.assign_many(("f1", "f2"), c1)
    ed.assign_many(("f3",), c2)
    ed.transfer_members((c1,), fac1)
    city1, _ = ed.create_city("云湾城", 1.0, 1.0, "f1", importance=1, capital=True)
    city2, _ = ed.create_city("北港", 3.0, 1.0, "f2", importance=0)
    city3, _ = ed.create_city("南都", 5.0, 1.0, "f3", importance=1, capital=True)
    ed.mark_saved()
    return ed, {"c1": c1, "c2": c2, "fac1": fac1, "fac2": fac2, "city1": city1, "city2": city2, "city3": city3}


class TimelineCoreAndPersistenceTests(unittest.TestCase):
    def test_version_zero_qt_and_single_frame_byte_compat(self):
        self.assertEqual(__version__, "1.2.0")
        before_qt = any(name.startswith("PySide6") for name in sys.modules)
        import worldforge.timeline  # noqa: F401
        if not before_qt:
            self.assertFalse(any(name.startswith("PySide6") for name in sys.modules))

        # 单帧项目不写出 timeline 字段，且 v1.1.0 旧档正常加载为空时间轴
        ed, _ids = _sample_editor()
        raw = json.loads(encode_project(ed.project).decode("utf-8"))
        self.assertNotIn("timeline", raw["payload"])
        restored = decode_project(encode_project(ed.project), ed.project.dataset, ed.feature_ids)
        self.assertTrue(restored.timeline.is_empty())

        legacy = ROOT / "work" / "examples" / "Westland-Worldbuilding.worldforge.json"
        if legacy.is_file():
            old_proj, _ = load_project(legacy, None, None)
            self.assertTrue(old_proj.timeline.is_empty())

    def test_delta_serialization_roundtrip_and_tamper_rejection(self):
        ed, ids = _sample_editor()
        f1_id, _ = ed.enable_timeline("1949 年 10 月", 194910, title="起始帧", scale="year_month")
        f2_id, _ = ed.clone_timeline_frame("1952 年 2 月", 195202, title="扩张帧")
        ed.assign("f4", ids["c1"])
        ed.transfer_members((ids["c2"],), ids["fac2"])
        ed.set_capital(ids["c1"], ids["city2"])
        ed.set_country_era_override(ids["c1"], name="西陆共和国", color="#228866")

        f3_id, _ = ed.clone_timeline_frame("1955 年 5 月", 195505, title="缩编帧")
        ed.assign("f4", None)
        ed.transfer_members((ids["c2"],), None)
        ed.set_country_era_override(ids["c1"], name=None, color=None)

        encoded = encode_project(ed.project)
        envelope = json.loads(encoded.decode("utf-8"))
        tl_raw = envelope["payload"]["timeline"]
        self.assertEqual(tl_raw["active_frame_id"], f3_id)
        self.assertEqual(tl_raw["scale"], "year_month")
        self.assertEqual(len(tl_raw["frames"]), 3)
        # 第 0 帧全量，第 1/2 帧仅相邻增量 Delta
        self.assertIn("ownership", tl_raw["frames"][0])
        self.assertNotIn("ownership_delta", tl_raw["frames"][0])
        self.assertIn("ownership_delta", tl_raw["frames"][1])
        self.assertEqual(tl_raw["frames"][1]["ownership_delta"], {"f4": ids["c1"]})
        self.assertEqual(tl_raw["frames"][1]["factions_delta"], {ids["c2"]: ids["fac2"]})
        self.assertEqual(tl_raw["frames"][1]["capitals_delta"], {ids["c1"]: ids["city2"]})
        self.assertIn("country_overrides_delta", tl_raw["frames"][1])
        self.assertEqual(tl_raw["frames"][2]["ownership_delta"], {"f4": None})
        self.assertEqual(tl_raw["frames"][2]["factions_delta"], {ids["c2"]: None})
        self.assertEqual(tl_raw["frames"][2]["country_overrides_delta"], {ids["c1"]: None})

        # 完整回放一致性
        reloaded = decode_project(encoded, ed.project.dataset, ed.feature_ids)
        self.assertEqual(reloaded.timeline, ed.project.timeline)
        self.assertEqual(reloaded.ownership, reloaded.timeline.frames[f3_id].ownership)
        self.assertEqual(reloaded.capitals[ids["c1"]], ids["city2"])
        self.assertIsNone(reloaded.countries[ids["c2"]].faction_id)

        # 切到 f2 验证覆写与阵营均完整还原
        reloaded.switch_active_frame(f2_id)
        dc = reloaded.display_country(ids["c1"])
        self.assertEqual(dc.name, "西陆共和国")
        self.assertEqual(dc.color, "#228866")
        self.assertEqual(reloaded.countries[ids["c2"]].faction_id, ids["fac2"])

        # 篡改检测 1：活动帧与顶层 ownership 不一致必须拒载
        import hashlib
        from worldforge.storage import _canonical

        bad_env = deepcopy(envelope)
        bad_env["payload"]["ownership"]["f4"] = ids["c2"]
        bad_env["sha256"] = hashlib.sha256(_canonical(bad_env["payload"])).hexdigest()
        with self.assertRaises(ProjectError):
            decode_project(json.dumps(bad_env).encode("utf-8"), ed.project.dataset, ed.feature_ids)

        # 篡改检测 2：某历史帧首都不在该帧领土内必须拒载
        bad_cap = deepcopy(envelope)
        bad_cap["payload"]["timeline"]["frames"][1]["capitals_delta"][ids["c2"]] = ids["city1"]
        bad_cap["sha256"] = hashlib.sha256(_canonical(bad_cap["payload"])).hexdigest()
        with self.assertRaises(ProjectError):
            decode_project(json.dumps(bad_cap).encode("utf-8"), ed.project.dataset, ed.feature_ids)

    def test_switch_frame_not_dirty_and_cross_frame_undo_auto_jumps(self):
        ed, ids = _sample_editor()
        f1, _ = ed.enable_timeline("1949 年", 1949, scale="year")
        f2, _ = ed.clone_timeline_frame("1955 年", 1955)
        ed.mark_saved()
        self.assertFalse(ed.dirty)
        hist_before = ed.history_position

        # 切帧不入撤销栈、不标脏
        sw = ed.switch_timeline_frame(f1)
        self.assertEqual(sw.switch_to_frame_id, f1)
        self.assertFalse(ed.dirty)
        self.assertEqual(ed.history_position, hist_before)

        # 在 Frame 1 给 f4 划归 c1 -> 切到 Frame 2 浏览 -> Ctrl+Z 必须自动跳回 Frame 1 撤销且不污染 Frame 2
        ed.assign("f4", ids["c1"])
        self.assertEqual(ed.project.timeline.frames[f1].ownership.get("f4"), ids["c1"])
        self.assertIsNone(ed.project.timeline.frames[f2].ownership.get("f4"))

        ed.switch_timeline_frame(f2)
        self.assertEqual(ed.active_frame_id, f2)
        undo_ev = ed.undo()
        self.assertEqual(ed.active_frame_id, f1)
        self.assertEqual(undo_ev.switch_to_frame_id, f1)
        self.assertIsNone(ed.project.timeline.frames[f1].ownership.get("f4"))
        self.assertIsNone(ed.project.timeline.frames[f2].ownership.get("f4"))

        # 切到 Frame 2 再重做 -> 自动跳回 Frame 1 恢复
        ed.switch_timeline_frame(f2)
        redo_ev = ed.redo()
        self.assertEqual(ed.active_frame_id, f1)
        self.assertEqual(redo_ev.switch_to_frame_id, f1)
        self.assertEqual(ed.project.timeline.frames[f1].ownership.get("f4"), ids["c1"])

    def test_shared_identity_edit_never_clobbers_other_frame_faction(self):
        """防双源冲突核心回归：在 Frame 1 改国名，切到 Frame 2 换阵营，再撤销改名绝不能串改 Frame 2 的阵营！"""
        ed, ids = _sample_editor()
        f1, _ = ed.enable_timeline("1949 年", 1949, scale="year")
        f2, _ = ed.clone_timeline_frame("1955 年", 1955)
        # Frame 2 把 c1 转入 fac2；Frame 1 仍是 fac1
        ed.transfer_members((ids["c1"],), ids["fac2"])
        self.assertEqual(ed.project.timeline.frames[f1].factions.get(ids["c1"]), ids["fac1"])
        self.assertEqual(ed.project.timeline.frames[f2].factions.get(ids["c1"]), ids["fac2"])

        # 切回 Frame 1 修改 c1 基准国名与颜色
        ed.switch_timeline_frame(f1)
        ed.update_country(ids["c1"], name="西陆新联邦", color="#114477")
        # 切到 Frame 2 后直接撤销基准国名改动（属于共享身份命令，留在 Frame 2）
        ed.switch_timeline_frame(f2)
        self.assertEqual(ed.project.countries[ids["c1"]].faction_id, ids["fac2"])
        ed.undo()
        self.assertEqual(ed.project.countries[ids["c1"]].name, "西陆联邦")
        # 关键断言：Frame 2 的阵营必须依然是 fac2，绝不能被 Frame 1 的旧 Country.faction_id 覆盖！
        self.assertEqual(ed.project.countries[ids["c1"]].faction_id, ids["fac2"])
        self.assertEqual(ed.project.timeline.frames[f2].factions.get(ids["c1"]), ids["fac2"])
        self.assertEqual(ed.project.timeline.frames[f1].factions.get(ids["c1"]), ids["fac1"])

    def test_sync_selection_to_future_frames_modes_and_capital_cleanup(self):
        ed, ids = _sample_editor()
        f1, _ = ed.enable_timeline("1949 年", 1949, scale="year")
        f2, _ = ed.clone_timeline_frame("1952 年", 1952)
        f3, _ = ed.clone_timeline_frame("1955 年", 1955)
        # 在 Frame 3 把 f3 改成无归属（已分化，与 Frame 2 的 c2 不同）
        ed.assign("f3", None)
        self.assertNotIn(ids["c2"], ed.project.timeline.frames[f3].capitals)

        # 回到 Frame 1 把 f3 从 c2 划给 c1（同时 f3 上原 c2 的首都 city3 在 Frame 1 解绑）
        ed.switch_timeline_frame(f1)
        ed.assign("f3", ids["c1"])
        self.assertNotIn(ids["c2"], ed.project.timeline.frames[f1].capitals)

        # 模式 1（仅覆盖仍为旧归属 c2 的后续帧）：Frame 2(c2) 变为 c1 并解绑 Frame 2 的 c2 首都；Frame 3(None) 保留 None！
        ev, touched_f, touched_ops = ed.sync_selection_to_future_frames(("f3",), overwrite_all=False)
        self.assertEqual((touched_f, touched_ops), (1, 1))
        self.assertEqual(ed.project.timeline.frames[f2].ownership.get("f3"), ids["c1"])
        self.assertNotIn(ids["c2"], ed.project.timeline.frames[f2].capitals)
        self.assertIsNone(ed.project.timeline.frames[f3].ownership.get("f3"))

        # 单次撤销恢复 Frame 2 归属及首都
        ed.undo()
        self.assertEqual(ed.project.timeline.frames[f2].ownership.get("f3"), ids["c2"])
        self.assertEqual(ed.project.timeline.frames[f2].capitals.get(ids["c2"]), ids["city3"])

        # 模式 2（强制覆盖全部后续帧）：Frame 2 和 Frame 3 均变为 c1
        _ev2, touched_f2, touched_ops2 = ed.sync_selection_to_future_frames(("f3",), overwrite_all=True)
        self.assertEqual((touched_f2, touched_ops2), (2, 2))
        self.assertEqual(ed.project.timeline.frames[f2].ownership.get("f3"), ids["c1"])
        self.assertEqual(ed.project.timeline.frames[f3].ownership.get("f3"), ids["c1"])
        self.assertNotIn(ids["c2"], ed.project.timeline.frames[f2].capitals)

    def test_delete_country_faction_city_across_all_frames_and_single_undo_restores(self):
        ed, ids = _sample_editor()
        f1, _ = ed.enable_timeline("1949 年", 1949, scale="year")
        f2, _ = ed.clone_timeline_frame("1955 年", 1955)
        ed.set_country_era_override(ids["c1"], name="西陆帝国")
        ed.set_country_lore(ids["c1"], official_name="西陆全称")
        self.assertEqual(ed.country_frame_count(ids["c1"]), 2)

        before_snap = encode_project(ed.project)
        ed.delete_country(ids["c1"])
        for frame in ed.project.timeline.frames.values():
            self.assertNotIn(ids["c1"], frame.ownership.values())
            self.assertNotIn(ids["c1"], frame.factions)
            self.assertNotIn(ids["c1"], frame.capitals)
            self.assertNotIn(ids["c1"], frame.country_overrides)
        self.assertNotIn(ids["c1"], ed.project.lore.countries)
        # 删国后存档必须严格通过校验（无任何悬空 ID）
        decode_project(encode_project(ed.project), ed.project.dataset, ed.feature_ids)

        # 单次撤销完整恢复所有关键帧领土、阵营、首都、年代覆写与世界观档案
        ed.undo()
        before_proj = decode_project(before_snap, ed.project.dataset, ed.feature_ids)
        after_proj = decode_project(encode_project(ed.project), ed.project.dataset, ed.feature_ids)
        self.assertEqual(after_proj.countries, before_proj.countries)
        self.assertEqual(after_proj.ownership, before_proj.ownership)
        self.assertEqual(after_proj.capitals, before_proj.capitals)
        self.assertEqual(after_proj.current_country_id, before_proj.current_country_id)
        self.assertEqual(after_proj.lore, before_proj.lore)
        self.assertEqual(after_proj.timeline, before_proj.timeline)

        # 删除城市同步清理所有帧首都且单次撤销恢复
        ed.delete_city(ids["city1"])
        for frame in ed.project.timeline.frames.values():
            self.assertNotIn(ids["c1"], frame.capitals)
        ed.undo()
        self.assertEqual(ed.project.timeline.frames[f1].capitals[ids["c1"]], ids["city1"])
        self.assertEqual(ed.project.timeline.frames[f2].capitals[ids["c1"]], ids["city1"])

        # 解散阵营同步清理所有帧成员引用且单次撤销恢复
        ed.delete_faction(ids["fac1"])
        for frame in ed.project.timeline.frames.values():
            self.assertNotIn(ids["fac1"], frame.factions.values())
        ed.undo()
        self.assertEqual(ed.project.timeline.frames[f1].factions[ids["c1"]], ids["fac1"])
        self.assertEqual(ed.project.timeline.frames[f2].factions[ids["c1"]], ids["fac1"])

    def test_cow_upgrade_and_freehand_cut_propagates_to_all_frames_with_single_undo(self):
        base_features = (_square_feature("b1", 0.0, 0.0, 4.0, "原块一"), _square_feature("b2", 4.0, 0.0, 4.0, "原块二"))
        # 使用小型临时 GeoJSON 作为 COW 验证基图
        geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"adm1_code": f.feature_id, "name": f.name, "admin": f.country_name, "adm0_a3": f.country_code},
                    "geometry": {"type": "Polygon", "coordinates": [list(f.polygons[0][0])]},
                }
                for f in base_features
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            gpath = Path(tmp) / "base.geojson"
            gpath.write_text(json.dumps(geojson), encoding="utf-8")
            from worldforge.loader import load_geojson
            loaded = load_geojson(gpath, admin_level=1)
            sha = cow.digest(gpath)
            ref = DatasetRef("Test", "1", sha, "ADM1")
            p = Project(ref)
            ed0 = Editor(p, (f.feature_id for f in loaded))
            c1, _ = ed0.create_country("甲国", "#336699")
            c2, _ = ed0.create_country("乙国", "#993333")
            fid0, fid1 = loaded[0].feature_id, loaded[1].feature_id
            ed0.assign(fid0, c1)
            cap_id, _ = ed0.create_city("甲都", 1.0, 2.0, fid0, capital=True)
            f1, _ = ed0.enable_timeline("1949 年", 1949, scale="year")
            f2, _ = ed0.clone_timeline_frame("1955 年", 1955)
            ed0.assign(fid0, c2)  # Frame 2 里 fid0 易主给乙国！
            ed0.set_capital(c2, cap_id)  # Frame 2 里甲都成为乙国首都

            # 1. 普通项目升级 COW 工作区必须完整继承全部时间轴帧
            cow_proj = cow.new_project(ed0.project, loaded, gpath)
            self.assertEqual(len(cow_proj.timeline.frames), 2)
            ed = Editor(cow_proj, (f.feature_id for f in cow_proj.custom_features))
            # 验证 schema 7 保存与读回完整保留时间轴
            s7_path = Path(tmp) / "cow_tl.json"
            save_project(s7_path, ed.project, overwrite=True)
            s7_loaded, _ = load_project(s7_path, None, None)
            self.assertEqual(s7_loaded.timeline, ed.project.timeline)

            # 2. 在 Frame 2 垂直切割 fid0 (x=2.0，一分为二)
            plan = freehand.plan_cut(ed.project.custom_features, ((2.0, -1.0), (2.0, 5.0)), ed.project.dataset, ed.project.cow)
            children = plan.children[fid0]
            self.assertEqual(len(children), 2)
            freehand.commit_cut(ed, plan)

            # Frame 1 的两个子块必须继承 c1，Frame 2 的两个子块必须继承 c2，且两帧首都均重绑并合法！
            fr1 = ed.project.timeline.frames[f1]
            fr2 = ed.project.timeline.frames[f2]
            self.assertNotIn(fid0, fr1.ownership)
            self.assertNotIn(fid0, fr2.ownership)
            for child in children:
                self.assertEqual(fr1.ownership[child], c1)
                self.assertEqual(fr2.ownership[child], c2)
            self.assertIn(ed.project.cities[cap_id].feature_id, children)
            self.assertEqual(fr1.capitals[c1], cap_id)
            self.assertEqual(fr2.capitals[c2], cap_id)
            # 切割后 schema 7 序列化校验必须通过
            decode_project(encode_project(ed.project), ed.project.dataset)

            # 3. 切到 Frame 1 后按一次 Ctrl+Z -> 自动跳回 Frame 2 且全时间轴完整回滚！
            ed.switch_timeline_frame(f1)
            ev_undo = ed.undo()
            self.assertEqual(ed.active_frame_id, f2)
            self.assertEqual(ev_undo.switch_to_frame_id, f2)
            self.assertEqual(ed.project.timeline.frames[f1].ownership[fid0], c1)
            self.assertEqual(ed.project.timeline.frames[f2].ownership[fid0], c2)
            self.assertEqual(ed.project.cities[cap_id].feature_id, fid0)
            self.assertEqual(ed.project.timeline.frames[f1].capitals[c1], cap_id)
            self.assertEqual(ed.project.timeline.frames[f2].capitals[c2], cap_id)

            # 4. editable_copy 局部手绘副本同样保留并重映射时间轴
            ed0.switch_timeline_frame(f1)
            sub_copy = freehand.editable_copy(ed0.project, (loaded[0],))
            self.assertEqual(len(sub_copy.timeline.frames), 2)
            decode_project(encode_project(sub_copy), sub_copy.dataset)


class TimelineLoreAndPerformanceTests(unittest.TestCase):
    def test_cross_scale_time_comparison_and_leader_matching(self):
        # 4 位年 vs 6 位年月安全对齐（不发生 1953 < 194910 或 194502 > 1949 错乱）
        self.assertTrue(time_key_le(194910, 1949))
        self.assertFalse(time_key_le(195001, 1949))
        self.assertTrue(time_key_ge_start(194910, 1945))
        self.assertTrue(time_key_le(194910, 1953))
        self.assertFalse(time_key_le(195401, 1953))
        # 2 位架空纪年正常按整数比较
        self.assertTrue(time_key_le(12, 28))
        self.assertFalse(time_key_le(29, 28))

        ed, ids = _sample_editor()
        p1, _ = ed.create_person("杜鲁门", country_id=ids["c1"])
        p2, _ = ed.create_person("艾森豪威尔", country_id=ids["c1"])
        p3, _ = ed.create_person("艾奇逊", country_id=ids["c1"])
        # 故意混用 4 位年（不填 end_sort_key，靠同职务下任推算）与 6 位年月！
        ed.create_term(ids["c1"], "总统", person_id=p1, sort_key=1945, start_date="1945", end_date="1953")
        ed.create_term(ids["c1"], "总统", person_id=p2, sort_key=195301, end_sort_key=196101, start_date="1953.01", end_date="1961.01")
        ed.create_term(ids["c1"], "国务卿", person_id=p3, sort_key=1949, end_sort_key=195301, start_date="1949.01", end_date="1953.01")
        ed.create_event("早年条约", date_text="1949 年 4 月", sort_key=194904, country_ids=(ids["c1"],))
        ed.create_event("后期危机", date_text="1956 年 10 月", sort_key=195610, country_ids=(ids["c1"],))

        f1949, _ = ed.enable_timeline("1949 年 10 月", 194910, scale="year_month")
        f1955, _ = ed.clone_timeline_frame("1955 年 5 月", 195505)
        # 在 1955 帧清空 c2 全部领土 -> 验证情报卡历史归档无领土标记
        ed.assign("f3", None)

        # 194910 节点：匹配杜鲁门 + 艾奇逊；开启“截至当前年份”只见 194904 事件
        ed.switch_timeline_frame(f1949)
        d49 = build_country_dossier(ed, ids["c1"], filter_events_until_frame=True)
        self.assertEqual([x.name for x in d49.leaders], ["杜鲁门", "艾奇逊"])
        self.assertEqual(d49.frame_date_text, "1949 年 10 月")
        self.assertEqual(d49.total_event_count, 1)
        self.assertFalse(d49.is_archived_in_frame)

        # 195505 节点：总统自动换为艾森豪威尔，艾奇逊已卸任；c2 显示历史归档
        ed.switch_timeline_frame(f1955)
        d55 = build_country_dossier(ed, ids["c1"], filter_events_until_frame=True)
        self.assertEqual([x.name for x in d55.leaders], ["艾森豪威尔"])
        self.assertEqual(d55.total_event_count, 1)
        d55_all = build_country_dossier(ed, ids["c1"], filter_events_until_frame=False)
        self.assertEqual(d55_all.total_event_count, 2)
        d55_c2 = build_country_dossier(ed, ids["c2"])
        self.assertTrue(d55_c2.is_archived_in_frame)

        # 事件标点跳最近帧（frame.sort_key <= event.sort_key）
        frames = ed.project.timeline.sorted_frames()
        self.assertEqual(find_nearest_frame_for_key(frames, 194910).frame_id, f1949)
        self.assertEqual(find_nearest_frame_for_key(frames, 195202).frame_id, f1949)
        self.assertEqual(find_nearest_frame_for_key(frames, 195610).frame_id, f1955)

        # Markdown 导出追加时间轴疆域演变简表
        md = export_lore_markdown(ed.project)
        self.assertIn("## 七、时间轴疆域演变简表", md)
        self.assertIn("1949 年 10 月", md)
        self.assertIn("1955 年 5 月", md)

    def test_timeline_meta_only_never_triggers_map_redraw(self):
        ed, _ids = _sample_editor()
        f1, _ = ed.enable_timeline("1949 年 10 月", 194910, title="初版")

        calls = {"refresh_features": 0, "set_political_project": 0, "sync_politics": 0, "title": 0, "dock": 0}

        class _DummyAction:
            def setEnabled(self, _v): pass

        class _DummyMapView:
            def refresh_features(self, *a, **kw): calls["refresh_features"] += 1
            def set_political_project(self, *a, **kw): calls["set_political_project"] += 1
            def sync_politics(self, *a, **kw): calls["sync_politics"] += 1

        class _SpyHost(EditingMixin):
            def __init__(self, editor):
                self.editor = editor
                self.map_view = _DummyMapView()
                self.undo_action = _DummyAction()
                self.redo_action = _DummyAction()
                self.lore_window = None
                self.country_card = None
                self.timeline_dock = None

            def _is_editor_ready(self): return True
            def _refresh_title(self): calls["title"] += 1
            def _refresh_timeline_dock(self): calls["dock"] += 1

        host = _SpyHost(ed)
        ev1 = ed.update_timeline_frame_meta(f1, date_text="1949 年 11 月", title="修订版", notes="仅修改元信息")
        self.assertTrue(ev1.timeline_meta_only)
        host._apply_edit(ev1)
        ev2 = ed.set_timeline_scale("year")
        self.assertTrue(ev2.timeline_meta_only)
        host._apply_edit(ev2)
        ev3 = ed.undo()
        self.assertTrue(ev3.timeline_meta_only)
        host._apply_edit(ev3)

        self.assertEqual(calls["refresh_features"], 0)
        self.assertEqual(calls["set_political_project"], 0)
        self.assertEqual(calls["sync_politics"], 0)
        self.assertEqual(calls["title"], 3)
        self.assertEqual(calls["dock"], 3)

    def test_demo_coldwar_timeline_and_offscreen_timeline_dock(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QMainWindow
        from worldforge.timeline_ui import TimelineDock

        demo = ROOT / "work" / "examples" / "ColdWar-Timeline-1949-1958.worldforge.json"
        self.assertTrue(demo.is_file())
        proj, _ = load_project(demo, None, None)
        self.assertEqual(len(proj.timeline.frames), 4)
        fids = set(proj.ownership)
        for frame in proj.timeline.frames.values():
            fids.update(frame.ownership)
        for city in proj.cities.values():
            if city.feature_id:
                fids.add(city.feature_id)
        ed = Editor(proj, fids)

        by_name = {c.name: cid for cid, c in proj.countries.items()}
        frames = proj.timeline.sorted_frames()
        # 1949 帧：利比亚无领土历史归档，美国总统杜鲁门，英国首相艾德礼
        ed.switch_timeline_frame(frames[0].frame_id)
        self.assertTrue(build_country_dossier(ed, by_name["利比亚王国"]).is_archived_in_frame)
        self.assertEqual(build_country_dossier(ed, by_name["美利坚合众国"]).leaders[0].name, "哈里·S·杜鲁门")
        self.assertEqual(build_country_dossier(ed, by_name["联合王国"]).leaders[0].name, "克莱门特·艾德礼")

        # 1952 帧：利比亚建国，英国首相切为丘吉尔，印度覆写为印度共和国
        ed.switch_timeline_frame(frames[1].frame_id)
        self.assertFalse(build_country_dossier(ed, by_name["利比亚王国"]).is_archived_in_frame)
        self.assertEqual(build_country_dossier(ed, by_name["联合王国"]).leaders[0].name, "温斯顿·丘吉尔")
        self.assertEqual(build_country_dossier(ed, by_name["印度自治领"]).name, "印度共和国")

        # 1955 帧：美国总统切为艾森豪威尔，苏联最高领导人切为赫鲁晓夫，西德加入北约
        ed.switch_timeline_frame(frames[2].frame_id)
        self.assertEqual(build_country_dossier(ed, by_name["美利坚合众国"]).leaders[0].name, "德怀特·D·艾森豪威尔")
        self.assertEqual(build_country_dossier(ed, by_name["苏联"]).leaders[0].name, "尼基塔·赫鲁晓夫")
        self.assertEqual(build_country_dossier(ed, by_name["德意志联邦共和国"]).faction_name, "北大西洋公约组织")

        # 1958 帧：埃及覆写为阿拉伯联合共和国，法国覆写为法兰西第五共和国且总统切为戴高乐
        ed.switch_timeline_frame(frames[3].frame_id)
        self.assertEqual(build_country_dossier(ed, by_name["埃及王国"]).name, "阿拉伯联合共和国")
        fr58 = build_country_dossier(ed, by_name["法兰西第四共和国"])
        self.assertEqual(fr58.name, "法兰西第五共和国")
        self.assertEqual(fr58.leaders[0].name, "夏尔·戴高乐")
        # 城市卡与阵营卡在时间轴下均正常组装
        nato_id = next(fid for fid, f in proj.factions.items() if "北大西洋" in f.name)
        self.assertEqual(build_faction_dossier(ed, nato_id).frame_date_text, "1958 年 10 月")
        dc_id = proj.capitals[by_name["美利坚合众国"]]
        self.assertEqual(build_city_dossier(ed, dc_id).frame_date_text, "1958 年 10 月")

        # 离屏构造 TimelineDock 并验证 UI 刷新无异常且无占位动画导出按钮
        app = QApplication.instance() or QApplication([])

        class _DummyView:
            selected_ids = set()
            _timeline_playing = False
            def finish_stroke(self): pass

        class _StubWin(QMainWindow):
            def __init__(self, editor):
                super().__init__()
                self.editor = editor
                self.map_view = _DummyView()
                self.country_panel = type("_P", (), {"mode": type("_M", (), {"currentData": lambda self: "browse"})()})()
            def _is_editor_ready(self): return True
            def _prepare_before_frame_switch(self): return True
            def switch_to_timeline_frame(self, fid, from_playback=False):
                self.editor.switch_timeline_frame(fid, faction_mode=False)
                return True

        # 验证政治地图模式下，仅换阵营/仅改名覆写不会把无关地块纳入瓦片重绘 diff_fids
        from worldforge.timeline import frame_diff_entities
        diff_all, _ = frame_diff_entities(frames[1], frames[2], proj.cities, faction_mode=None)
        diff_pol, _ = frame_diff_entities(frames[1], frames[2], proj.cities, faction_mode=False)
        self.assertLess(len(diff_pol), len(diff_all))
        ed.switch_timeline_frame(frames[0].frame_id, faction_mode=False)

        win = _StubWin(ed)
        dock = TimelineDock(win)
        dock.refresh()
        self.assertEqual(dock.stack.currentIndex(), 1)
        self.assertEqual(len(dock._frame_buttons), 4)
        self.assertFalse(dock.events_strip.isHidden())
        # 阶段二（M3）已正式接入疆域演变动画导出按钮，多帧时启用，且关键帧卡片具备右键菜单
        all_btn_texts = [b.text() for b in dock.findChildren(type(dock.play_btn))]
        self.assertTrue(any("导出动画" in t for t in all_btn_texts))
        self.assertTrue(dock.export_anim_btn.isEnabled())
        from PySide6.QtCore import Qt as _Qt
        for card_btn in dock._frame_buttons.values():
            self.assertEqual(card_btn.contextMenuPolicy(), _Qt.ContextMenuPolicy.CustomContextMenu)

        # 验证事件标点带随当前时间节点划分 past / current / future 状态
        states_1949 = {state for _x, _ev, state in dock.events_strip._points}
        self.assertIn("future", states_1949)
        self.assertIsNotNone(dock.events_strip._active_x)

        # 验证右侧国家栏 0 领土归档标识与「仅在图」筛选开关
        from worldforge.country_panel import CountryPanel
        panel = CountryPanel()
        panel.refresh(ed, True, 0)
        self.assertFalse(panel.hide_archived_btn.isHidden())
        libya_items = [
            panel.countries.item(r)
            for r in range(panel.countries.count())
            if panel.countries.item(r).data(_Qt.ItemDataRole.UserRole) == by_name["利比亚王国"]
        ]
        self.assertEqual(len(libya_items), 1)
        self.assertIn("[归档]", libya_items[0].text())
        self.assertFalse(libya_items[0].isHidden())
        panel.hide_archived_btn.setChecked(True)
        self.assertTrue(libya_items[0].isHidden())
        # 切到 1952 帧（利比亚独立获得 22 块领土）-> 自动取消归档态并显示在列表
        ed.switch_timeline_frame(frames[1].frame_id, faction_mode=False)
        panel.refresh(ed, True, 0)
        self.assertNotIn("[归档]", libya_items[0].text())
        self.assertFalse(libya_items[0].isHidden())
        panel.close()
        ed.switch_timeline_frame(frames[0].frame_id, faction_mode=False)
        dock.refresh()

        # 验证播放完最后一帧默认自动停止，且停在尾帧再点播放自动从第 1 帧开始
        self.assertFalse(dock.loop_btn.isChecked())
        dock.start_playback()
        self.assertTrue(dock.is_playing)
        dock._advance_playback()  # -> frame 1
        self.assertTrue(dock.is_playing)
        dock._advance_playback()  # -> frame 2
        self.assertTrue(dock.is_playing)
        dock._advance_playback()  # -> frame 3（最后一帧，自动停止）
        self.assertFalse(dock.is_playing)
        self.assertEqual(ed.active_frame_id, frames[3].frame_id)

        # 停在最后一帧再次点播放 -> 自动跳回第 1 帧并开始播放
        dock.start_playback()
        self.assertTrue(dock.is_playing)
        self.assertEqual(ed.active_frame_id, frames[0].frame_id)

        # 开启循环开关 -> 播到最后一帧后不停并循环回第 1 帧
        dock.loop_btn.setChecked(True)
        for _ in range(4):
            dock._advance_playback()
        self.assertTrue(dock.is_playing)
        self.assertEqual(ed.active_frame_id, frames[0].frame_id)
        dock.stop_playback()

        dock.close()
        win.close()


if __name__ == "__main__":
    unittest.main()
