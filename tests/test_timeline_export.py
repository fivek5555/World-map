"""WorldForge v1.2.0 M3 疆域演变动画导出（MP4 / PNG 序列帧）定向测试。"""
import json
import os
from pathlib import Path
import tempfile
import unittest

from worldforge.timeline_export import (
    _bgra_with_overlays_to_bgr,
    _publish_mp4,
    _publish_png_sequence,
    _qimage_to_bgra,
    compute_canvas_size,
    even_dimension,
    expected_mp4_frame_count,
    frame_subtitle_text,
    safe_frame_filename,
    smoothstep,
    validate_animation_params,
)


class TimelineExportUnitTests(unittest.TestCase):
    def test_params_validation_even_dimensions_and_smoothstep(self):
        # 帧数不足 2 帧必须拒绝
        with self.assertRaises(ValueError):
            validate_animation_params(["only-one"], "mp4", 30, 1.5, 0.5)
        with self.assertRaises(ValueError):
            validate_animation_params(["a", "b"], "avi", 30, 1.5, 0.5)
        with self.assertRaises(ValueError):
            validate_animation_params(["a", "b"], "mp4", 60, 1.5, 0.5)

        fps, hold, fade = validate_animation_params(["a", "b", "c", "d"], "mp4", 30, 1.5, 0.5, end_hold_sec=1.0)
        self.assertEqual((fps, hold, fade), (30, 45, 15))
        self.assertEqual(expected_mp4_frame_count(4, hold, fade), 4 * 45 + 3 * 15)
        self.assertEqual(expected_mp4_frame_count(4, hold, fade, 30), 4 * 45 + 3 * 15 + 30)
        with self.assertRaises(ValueError):
            validate_animation_params(["a", "b"], "mp4", 30, 1.5, 0.5, end_hold_sec=-0.5)

        # 偶数像素规整与分辨率预设
        self.assertEqual(even_dimension(1281) % 2, 0)
        self.assertEqual(even_dimension(3839), 3840)
        self.assertEqual(compute_canvas_size(360.0, 180.0, "720p", 1280, require_even=True), (1280, 720))
        w, h = compute_canvas_size(100.0, 61.0, "fit", 1001, require_even=True)
        self.assertEqual(w % 2, 0)
        self.assertEqual(h % 2, 0)

        # smoothstep 边界与单调性
        self.assertEqual(smoothstep(-1.0), 0.0)
        self.assertEqual(smoothstep(0.0), 0.0)
        self.assertAlmostEqual(smoothstep(0.5), 0.5)
        self.assertEqual(smoothstep(1.0), 1.0)
        self.assertEqual(smoothstep(2.0), 1.0)
        self.assertLess(smoothstep(0.25), smoothstep(0.75))

        # 跨平台安全文件名
        fname = safe_frame_filename(1, 194910, "1949 年 10 月:冷战/初始")
        self.assertTrue(fname.startswith("0001_194910_"))
        self.assertTrue(fname.endswith(".png"))
        for bad in '\\/:*?"<>|':
            self.assertNotIn(bad, fname)

    def test_publish_protection_preserves_existing_target_on_conflict_or_nonempty_dir(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            target = root / "existing.mp4"
            target.write_bytes(b"original-video-content")
            tmp_mp4 = root / "new.mp4"
            tmp_mp4.write_bytes(b"new-video-content")
            # 模拟导出期间外部篡改导致 version 令牌不匹配 -> 拒绝覆盖且原文件完好
            with self.assertRaises(ValueError):
                _publish_mp4(tmp_mp4, target, previous=(0, 0, 0, 0))
            self.assertEqual(target.read_bytes(), b"original-video-content")

            # 非空目标文件夹拒绝发布序列帧
            non_empty = root / "seq"
            non_empty.mkdir()
            (non_empty / "keep.txt").write_text("keep", encoding="utf-8")
            src_seq = root / "src_seq"
            src_seq.mkdir()
            (src_seq / "0001.png").write_bytes(b"png")
            with self.assertRaises(ValueError):
                _publish_png_sequence(src_seq, non_empty)
            self.assertTrue((non_empty / "keep.txt").exists())


class TimelineExportPipelineTests(unittest.TestCase):
    def test_coldwar_demo_exports_png_sequence_and_decodable_720p_mp4_via_worker(self):
        demo = Path(__file__).resolve().parents[1] / "work" / "examples" / "ColdWar-Timeline-1949-1958.worldforge.json"
        if not demo.is_file():
            self.skipTest("本地 1949-1958 冷战演示副本不存在")

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import cv2
        from PySide6.QtCore import QRectF
        from PySide6.QtWidgets import QApplication
        from worldforge.export_worker import bind
        from worldforge.loader import GeoJSONSource
        from worldforge.map_view import MapView
        from worldforge.storage import decode_project
        from worldforge.timeline_export import run_timeline_animation_worker
        from worldforge.work_settings import print_camera

        app = QApplication.instance() or QApplication([])
        project = decode_project(demo.read_bytes())
        frames = project.timeline.sorted_frames()
        frame_ids = [f.frame_id for f in frames]
        self.assertEqual(len(frame_ids), 4)

        # 验证事件字幕优先命中贴近当前帧的最近 2 条事件（1955 年 5 月应命中西德入约/华约，不再被更早的 1953 年初事件顶掉）
        sub_1955 = frame_subtitle_text(project, frames, 2)
        self.assertIn("西德", sub_1955)
        self.assertIn("华沙条约", sub_1955)
        self.assertNotIn("艾森豪威尔", sub_1955)

        # 验证 ARGB32 -> BGRA -> BGR 通道保真，且绘制进度条后角标背景仍保持深色（防 QPainter brush 污染）
        from PySide6.QtGui import QColor, QImage
        probe = QImage(640, 360, QImage.Format.Format_ARGB32)
        probe.fill(QColor(210, 60, 30))  # R=210, G=60, B=30
        bgra = _qimage_to_bgra(probe)
        bgr_plain = _bgra_with_overlays_to_bgr(
            bgra, "", "", show_date=False, corner="top_left",
            show_subtitle=False, show_progress=False, progress=0.0, keyframe_count=0,
        )
        self.assertEqual(tuple(int(x) for x in bgr_plain[180, 320]), (30, 60, 210))
        bgr_ov = _bgra_with_overlays_to_bgr(
            bgra, "1955", "Title", show_date=True, corner="top_left",
            show_subtitle=True, show_progress=True, progress=0.5, keyframe_count=4,
        )
        # 左上角标内边距处像素应为深蓝灰底（非亮黄色）
        px_b, px_g, px_r = (int(v) for v in bgr_ov[22, 22])
        self.assertLess(px_r, 90)
        self.assertLess(px_g, 90)

        source_rect = QRectF(-18.0, -68.0, 170.0, 62.0)  # 覆盖欧亚与北非主舞台
        view = MapView(GeoJSONSource().load())
        try:
            view.resize(1280, 720)
            level, zoom = print_camera(view, source_rect, "custom")
            display = deepcopy_display = dict(project.display) if project.display else {
                "theme": {
                    "name": "经典战略",
                    "sea": "#4a627a",
                    "land": "#a8a092",
                    "border": "#2a2722",
                    "fine": "#686257",
                    "region": "#4b453b",
                    "water": ["#4a627a", "#3d546b", "#5c758d", "#4a627a"],
                    "terrain": [False, 20],
                    "ocean": [False, 70],
                    "shade": [False, 10],
                },
                "mode": "political",
                "names": "fixed",
                "markers": True,
                "cities": True,
                "rivers": False,
                "lakes": False,
                "night": False,
            }
            base_job = {
                "mode": "timeline_animation",
                "display": deepcopy_display,
                "rect": list(source_rect.getRect()),
                "edge": 1280,
                "size": [1280, 720],
                "layout": None,
                "level": level,
                "lod": True,
                "zoom": zoom,
                "regions": False,
                "adm0": False,
                "adm1": True,
                "custom": False,
                "visibility": {},
                "context": {},
                "features": None,
            }

            with tempfile.TemporaryDirectory() as td:
                folder = Path(td)
                bind(view, project, base_job, folder)

                # 1. 测试 PNG 序列帧导出（含底部时间进度条与尾帧停留建议）
                png_dest = folder / "out_png"
                png_dest.mkdir()
                png_job = dict(
                    base_job,
                    animation={
                        "frame_ids": frame_ids,
                        "format": "png_sequence",
                        "preset": "720p",
                        "edge": 1280,
                        "fps": 24,
                        "hold_sec": 1.0,
                        "fade_sec": 0.0,
                        "end_hold_sec": 1.0,
                        "show_date": True,
                        "date_corner": "top_left",
                        "show_subtitle": True,
                        "show_progress": True,
                    },
                )
                events = []
                run_timeline_animation_worker(view, project, png_job, png_dest, lambda s, p, sz=None: events.append((s, p)))
                self.assertTrue(any(p == 99 for _, p in events))
                seq_dir = png_dest / "frames"
                manifest = json.loads((seq_dir / "manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(manifest["frame_count"], 4)
                self.assertEqual(manifest["frames"][0]["suggested_hold_sec"], 1.0)
                self.assertEqual(manifest["frames"][-1]["suggested_hold_sec"], 2.0)
                for item in manifest["frames"]:
                    fpath = seq_dir / item["file"]
                    self.assertTrue(fpath.is_file())
                    raw = fpath.read_bytes()
                    self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))
                    self.assertTrue(raw.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82"))

                # 2. 测试 720p MP4 视频导出（含无重影淡入过渡、底部进度条与末帧 +0.5s 额外停留），并实测解码帧数
                mp4_dest = folder / "out_mp4"
                mp4_dest.mkdir()
                mp4_job = dict(
                    base_job,
                    animation={
                        "frame_ids": frame_ids,
                        "format": "mp4",
                        "preset": "720p",
                        "edge": 1280,
                        "fps": 24,
                        "hold_sec": 0.5,
                        "fade_sec": 0.25,
                        "end_hold_sec": 0.5,
                        "show_date": True,
                        "date_corner": "top_left",
                        "show_subtitle": True,
                        "show_progress": True,
                    },
                )
                mp4_events = []
                run_timeline_animation_worker(view, project, mp4_job, mp4_dest, lambda s, p, sz=None: mp4_events.append((s, p)))
                self.assertTrue(any(p == 99 for _, p in mp4_events))
                mp4_path = mp4_dest / "result.mp4"
                self.assertTrue(mp4_path.is_file())
                self.assertGreater(mp4_path.stat().st_size, 10_000)

                cap = cv2.VideoCapture(str(mp4_path))
                self.assertTrue(cap.isOpened())
                decoded = 0
                first_shape = None
                while True:
                    ok, frm = cap.read()
                    if not ok:
                        break
                    if first_shape is None:
                        first_shape = frm.shape
                    decoded += 1
                cap.release()
                # 4 * (0.5*24=12) + 3 * (0.25*24=6) + 末帧(0.5*24=12) = 48 + 18 + 12 = 78 帧
                self.assertEqual(first_shape, (720, 1280, 3))
                self.assertEqual(decoded, 78)
        finally:
            view.close()


if __name__ == "__main__":
    unittest.main()
