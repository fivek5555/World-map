"""时间轴疆域演变动画导出（MP4 视频与无损 PNG 序列帧，复用独立后台导出子进程）。"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from PySide6.QtCore import QPointF, QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .atlas import compose, entries, font as atlas_font, page_plan, source_rect
from .export_task import Progress, snapshot, version
from .map_export import prepare_labels, render_map
from .map_view import WORLD_RECT
from .runtime import CACHE, documents
from .timeline import frame_diff_entities, time_key_le
from .work_settings import apply_view, freeze, thaw

MAX_ANIMATION_EDGE = 3840
MIN_ANIMATION_EDGE = 640
VALID_FPS = (24, 30)

RESOLUTION_PRESETS = (
    ("720p (1280 × 720)", "720p", (1280, 720)),
    ("1080p (1920 × 1080，推荐)", "1080p", (1920, 1080)),
    ("2K (2560 × 1440)", "2k", (2560, 1440)),
    ("4K (3840 × 2160)", "4k", (3840, 2160)),
    ("按取景比例自适应长边", "fit", None),
)

CORNER_ITEMS = (
    ("左上角", "top_left"),
    ("右上角", "top_right"),
    ("左下角", "bottom_left"),
    ("右下角", "bottom_right"),
)

VIEW_MODE_ITEMS = (
    ("保持当前视图", "current"),
    ("政治地图（国家配色）", "political"),
    ("阵营地图（阵营配色）", "faction"),
)

EXPORT_DIALOG_STYLE = """
QDialog#timeline-export-dialog {
    background: #202831;
    color: #E4E9EF;
}
QDialog#timeline-export-dialog QWidget {
    color: #E4E9EF;
}
QFrame#te-card {
    background: #26313D;
    border: 1px solid #3D4D5E;
    border-radius: 6px;
}
QLabel#te-head {
    color: #E6BC68;
    font-weight: bold;
    font-size: 13px;
}
QLabel#te-muted {
    color: #9EB0C0;
    font-size: 12px;
}
QComboBox, QSpinBox, QDoubleSpinBox {
    background: #1B232C;
    border: 1px solid #526478;
    border-radius: 4px;
    padding: 4px 8px;
}
QPushButton {
    background: #2D3947;
    border: 1px solid #4B5D70;
    border-radius: 4px;
    padding: 6px 12px;
}
QPushButton:hover {
    background: #3C4D60;
}
QPushButton#te-primary {
    background: #E6BC68;
    color: #1B232C;
    border-color: #E6BC68;
    font-weight: bold;
}
QPushButton#te-primary:hover {
    background: #F1CB7D;
}
"""


def smoothstep(t: float) -> float:
    """平滑过渡曲线 t*t*(3-2*t)，自动钳位至 [0, 1]。"""
    x = max(0.0, min(1.0, float(t)))
    return x * x * (3.0 - 2.0 * x)


def even_dimension(value: int, *, minimum: int = 64, maximum: int = MAX_ANIMATION_EDGE) -> int:
    """将像素宽高规范为满足 H.264/MP4V 编码器要求的偶数尺寸。"""
    clamped = max(minimum, min(maximum, int(round(value))))
    if clamped % 2 != 0:
        clamped = clamped + 1 if clamped < maximum else clamped - 1
    return clamped


def compute_canvas_size(rect_w: float, rect_h: float, preset: str, edge: int, *, require_even: bool) -> tuple[int, int]:
    """根据分辨率预设或自适应长边计算输出画幅尺寸。"""
    if rect_w <= 0 or rect_h <= 0:
        raise ValueError("地图取景范围无效")
    for _, key, fixed in RESOLUTION_PRESETS:
        if key == preset and fixed is not None:
            return fixed
    if not (MIN_ANIMATION_EDGE <= int(edge) <= MAX_ANIMATION_EDGE):
        raise ValueError(f"自适应输出长边须在 {MIN_ANIMATION_EDGE} 至 {MAX_ANIMATION_EDGE} 像素之间")
    scale = float(edge) / max(rect_w, rect_h)
    w = max(64, round(rect_w * scale))
    h = max(64, round(rect_h * scale))
    if require_even:
        w = even_dimension(w)
        h = even_dimension(h)
    return w, h


def validate_animation_params(
    frame_ids: list[str],
    fmt: str,
    fps: int,
    hold_sec: float,
    fade_sec: float,
    end_hold_sec: float = 0.0,
) -> tuple[int, int, int]:
    """校验动画参数并返回 (fps, hold_frames, fade_frames)。"""
    if len(frame_ids) < 2:
        raise ValueError("导出演变动画至少需要选择 2 个时间节点")
    if fmt not in ("mp4", "png_sequence"):
        raise ValueError("不支持的演变动画输出格式")
    if fmt == "png_sequence":
        return 30, 1, 0
    if fps not in VALID_FPS:
        raise ValueError("视频帧率仅支持 24 或 30 fps")
    if not (0.2 <= float(hold_sec) <= 10.0):
        raise ValueError("每关键帧停留时长须在 0.2 至 10.0 秒之间")
    if not (0.0 <= float(fade_sec) <= 3.0):
        raise ValueError("帧间淡入过渡时长须在 0.0 至 3.0 秒之间")
    if not (0.0 <= float(end_hold_sec) <= 10.0):
        raise ValueError("末帧额外停留时长须在 0.0 至 10.0 秒之间")
    hold_frames = max(1, round(float(hold_sec) * fps))
    fade_frames = max(0, round(float(fade_sec) * fps))
    return fps, hold_frames, fade_frames


def expected_mp4_frame_count(
    num_keyframes: int,
    hold_frames: int,
    fade_frames: int,
    extra_end_frames: int = 0,
) -> int:
    """精确计算 MP4 总输出帧数：K * hold + (K - 1) * fade + extra_end。"""
    if num_keyframes < 2:
        return 0
    return num_keyframes * hold_frames + (num_keyframes - 1) * fade_frames + max(0, int(extra_end_frames))


def detect_video_encoder() -> tuple[str, str | None]:
    """检测可用 MP4 编码后端：优先系统 ffmpeg (H.264)，不可用则回退 OpenCV MP4V。"""
    ffmpeg_path = shutil.which("ffmpeg")
    if ffmpeg_path:
        return "FFmpeg (H.264)", ffmpeg_path
    return "OpenCV (MP4V)", None


def safe_frame_filename(index: int, sort_key: int, date_text: str) -> str:
    """生成跨平台安全且按序排列的 PNG 序列帧文件名。"""
    slug = re.sub(r'[\\/:*?"<>|\s]+', "_", date_text.strip()).strip("_")
    slug = slug[:32] if slug else "frame"
    return f"{index:04d}_{sort_key}_{slug}.png"


def frame_subtitle_text(project, frames, idx: int) -> str:
    """组合当前帧标题与落入上一帧至当前帧区间（优先最贴近当前帧的最近 2 条）的历史年表事件摘要。"""
    frame = frames[idx]
    prev_frame = frames[idx - 1] if idx > 0 else None
    parts = []
    if frame.title:
        parts.append(frame.title)
    matched = []
    for ev in project.lore.sorted_events():
        if ev.sort_key is None:
            continue
        if not time_key_le(ev.sort_key, frame.sort_key):
            continue
        if prev_frame is not None:
            if time_key_le(ev.sort_key, prev_frame.sort_key):
                continue
        else:
            # 首帧仅匹配与首帧同纪年/同期的事件
            if not time_key_le(frame.sort_key, ev.sort_key):
                continue
        matched.append(ev.title)
    if matched:
        ev_text = " · ".join(matched[-2:])
        if ev_text not in parts:
            parts.append(ev_text)
    return "  |  ".join(parts)


def _expand_rect_to_aspect(source: QRectF, target_w: int, target_h: int) -> QRectF:
    """在纯地图固定画幅预设下，在 WORLD_RECT 范围内居中扩展经纬度以铺满画面，消除上下/左右纯色空带。"""
    if source.isEmpty() or target_w <= 0 or target_h <= 0:
        return QRectF(source)
    target_ratio = target_w / float(target_h)
    cur_ratio = source.width() / source.height()
    if abs(cur_ratio - target_ratio) < 1e-3:
        return QRectF(source)
    cx, cy = source.center().x(), source.center().y()
    if cur_ratio > target_ratio:
        # 源范围偏宽：优先上下扩展纬度
        new_h = min(WORLD_RECT.height(), source.width() / target_ratio)
        new_w = source.width()
    else:
        # 源范围偏高：优先左右扩展经度
        new_w = min(WORLD_RECT.width(), source.height() * target_ratio)
        new_h = source.height()
    x0 = max(WORLD_RECT.left(), min(WORLD_RECT.right() - new_w, cx - new_w / 2.0))
    y0 = max(WORLD_RECT.top(), min(WORLD_RECT.bottom() - new_h, cy - new_h / 2.0))
    return QRectF(x0, y0, new_w, new_h).intersected(WORLD_RECT)


def _fit_image_to_canvas(src: QImage, canvas_w: int, canvas_h: int, bg_color: QColor, *, align_top: bool = False) -> QImage:
    """将源图等比嵌入固定画幅，避免拉伸变形或奇像素编码失败。"""
    if src.width() == canvas_w and src.height() == canvas_h:
        return src.convertToFormat(QImage.Format.Format_ARGB32)
    out = QImage(canvas_w, canvas_h, QImage.Format.Format_ARGB32)
    if out.isNull():
        raise MemoryError("无法分配动画帧画布内存")
    out.fill(bg_color)
    ratio = min(canvas_w / max(1, src.width()), canvas_h / max(1, src.height()))
    dw = max(1, round(src.width() * ratio))
    dh = max(1, round(src.height() * ratio))
    dx = (canvas_w - dw) / 2.0
    dy = 0.0 if align_top else (canvas_h - dh) / 2.0
    with QPainter(out) as p:
        p.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.Antialiasing)
        p.drawImage(QRectF(dx, dy, dw, dh), src)
    return out


def _draw_overlays(
    image: QImage,
    date_text: str,
    subtitle: str,
    *,
    show_date: bool,
    corner: str,
    show_subtitle: bool,
    show_progress: bool = False,
    progress: float = 0.0,
    keyframe_count: int = 0,
):
    """在纯地图动画帧上叠加暗金年份角标、底部标题/事件字幕条与极细纪录片时间进度条。"""
    w, h = image.width(), image.height()
    draw_bar = bool(show_progress and keyframe_count >= 2)
    if not show_date and not (show_subtitle and subtitle) and not draw_bar:
        return
    with QPainter(image) as p:
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        margin = max(16, round(min(w, h) * 0.028))

        # 底部极细时间进度条（先绘制并计算给底部字幕/底角角标预留的安全抬升高度）
        bottom_lift = 0.0
        if draw_bar:
            bar_pill_h = max(12.0, h * 0.015)
            bar_y = h - max(14.0, h * 0.018)
            bar_top = bar_y - bar_pill_h / 2.0
            x0 = float(margin)
            x1 = float(w - margin)
            span = max(1.0, x1 - x0)
            prog = max(0.0, min(1.0, float(progress)))
            cur_x = x0 + span * prog

            bg_box = QRectF(x0 - 8.0, bar_top, span + 16.0, bar_pill_h)
            bg_path = QPainterPath()
            bg_path.addRoundedRect(bg_box, bar_pill_h / 2.0, bar_pill_h / 2.0)
            p.fillPath(bg_path, QColor(18, 25, 34, 178))

            track_w = max(2.0, h * 0.0026)
            track_pen = QPen(QColor(122, 138, 156, 175), track_w)
            track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(track_pen)
            p.drawLine(QPointF(x0, bar_y), QPointF(x1, bar_y))

            active_pen = QPen(QColor("#E6BC68"), track_w + 0.6)
            active_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(active_pen)
            p.drawLine(QPointF(x0, bar_y), QPointF(cur_x, bar_y))

            if keyframe_count <= 40:
                p.setPen(QPen(QColor("#1B232C"), max(1.0, h * 0.0012)))
                for i in range(keyframe_count):
                    frac = i / float(keyframe_count - 1)
                    tx = x0 + span * frac
                    passed = frac <= prog + 1e-6
                    r = max(3.0, h * 0.0038) if passed else max(2.4, h * 0.0030)
                    p.setBrush(QColor("#E6BC68") if passed else QColor("#7E91A3"))
                    p.drawEllipse(QPointF(tx, bar_y), r, r)

            head_r = max(4.2, h * 0.0052)
            p.setPen(QPen(QColor("#1B232C"), max(1.2, h * 0.0016)))
            p.setBrush(QColor("#F8E2A6"))
            p.drawEllipse(QPointF(cur_x, bar_y), head_r, head_r)
            p.setBrush(Qt.BrushStyle.NoBrush)
            bottom_lift = (h - bar_top) + max(8.0, h * 0.010)

        subtitle_top_y = h - bottom_lift if draw_bar else (h - margin)
        if show_subtitle and subtitle:
            pt = max(13, round(h * 0.020))
            f = atlas_font(pt, serif=False, bold=False)
            fm = QFontMetricsF(f)
            max_text_w = w - margin * 4
            shown = fm.elidedText(subtitle, Qt.TextElideMode.ElideRight, max_text_w)
            tw = fm.horizontalAdvance(shown)
            th = fm.height()
            pad_x = max(16, round(pt * 0.9))
            pad_y = max(7, round(pt * 0.38))
            bw = min(w - margin * 2, tw + pad_x * 2)
            bh = th + pad_y * 2
            bx = (w - bw) / 2.0
            by = (h - bottom_lift - bh) if draw_bar else (h - margin - bh)
            subtitle_top_y = by
            box = QRectF(bx, by, bw, bh)
            path = QPainterPath()
            path.addRoundedRect(box, 6.0, 6.0)
            p.fillPath(path, QColor(20, 27, 36, 212))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(158, 131, 75, 175), 1.0))
            p.drawPath(path)
            p.setFont(f)
            p.setPen(QColor("#ECE6DA"))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, shown)

        if show_date and date_text:
            pt = max(16, round(h * 0.030))
            f = atlas_font(pt, serif=True, bold=True)
            fm = QFontMetricsF(f)
            tw = fm.horizontalAdvance(date_text)
            th = fm.height()
            pad_x = max(14, round(pt * 0.72))
            pad_y = max(8, round(pt * 0.36))
            bw = tw + pad_x * 2
            bh = th + pad_y * 2
            bottom_base_y = (
                subtitle_top_y - max(10.0, h * 0.012) - bh
                if (show_subtitle and subtitle)
                else ((h - bottom_lift - bh) if draw_bar else (h - margin - bh))
            )
            if corner == "top_right":
                bx, by = w - margin - bw, margin
            elif corner == "bottom_left":
                bx, by = margin, bottom_base_y
            elif corner == "bottom_right":
                bx, by = w - margin - bw, bottom_base_y
            else:
                bx, by = margin, margin
            box = QRectF(bx, by, bw, bh)
            path = QPainterPath()
            path.addRoundedRect(box, 8.0, 8.0)
            p.fillPath(path, QColor(20, 27, 36, 222))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor("#E6BC68"), max(1.2, h * 0.0018)))
            p.drawPath(path)
            p.setFont(f)
            p.setPen(QColor("#F3EDE0"))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, date_text)


def _qimage_to_bgra(image: QImage):
    """将 QImage 转为独立拥有的连续 uint8 BGRA numpy 数组（与 Windows 小端 ARGB32 原生内存一致）。"""
    import numpy as np

    argb = image.convertToFormat(QImage.Format.Format_ARGB32)
    w, h = argb.width(), argb.height()
    stride = argb.bytesPerLine()
    buf = np.frombuffer(argb.constBits(), dtype=np.uint8, count=stride * h).reshape((h, stride))
    return np.array(buf[:, : w * 4].reshape((h, w, 4)), dtype=np.uint8, order="C", copy=True)


def _bgra_with_overlays_to_bgr(
    base_bgra,
    date_text: str,
    subtitle: str,
    *,
    show_date: bool,
    corner: str,
    show_subtitle: bool,
    show_progress: bool,
    progress: float,
    keyframe_count: int,
):
    """在已混合的纯地图 BGRA 帧上叠加锐利无重影的 Qt 动态角标、字幕与进度条，并输出 BGR。"""
    import cv2

    if not show_date and not (show_subtitle and subtitle) and not (show_progress and keyframe_count >= 2):
        return cv2.cvtColor(base_bgra, cv2.COLOR_BGRA2BGR)
    work = base_bgra.copy()
    h, w = work.shape[:2]
    qimg = QImage(work.data, w, h, w * 4, QImage.Format.Format_ARGB32)
    try:
        _draw_overlays(
            qimg,
            date_text,
            subtitle,
            show_date=show_date,
            corner=corner,
            show_subtitle=show_subtitle,
            show_progress=show_progress,
            progress=progress,
            keyframe_count=keyframe_count,
        )
    finally:
        del qimg
    return cv2.cvtColor(work, cv2.COLOR_BGRA2BGR)


def _qimage_to_bgr(image: QImage):
    """将 ARGB32/RGBA8888 QImage 转为连续 uint8 BGR numpy 数组（供 FFmpeg / OpenCV 写入）。"""
    import cv2
    import numpy as np

    rgba = image.convertToFormat(QImage.Format.Format_RGBA8888)
    w, h = rgba.width(), rgba.height()
    stride = rgba.bytesPerLine()
    buf = np.frombuffer(rgba.constBits(), dtype=np.uint8, count=stride * h).reshape((h, stride))
    arr = buf[:, : w * 4].reshape((h, w, 4))
    return cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)


class _Mp4Sink:
    """MP4 视频流写入器：优先 FFmpeg H.264，不可用或失败时自动回退 OpenCV MP4V。"""

    def __init__(self, target_path: Path, width: int, height: int, fps: int):
        self.target_path = Path(target_path)
        self.width = width
        self.height = height
        self.fps = fps
        self.encoder_label = ""
        self._proc = None
        self._cv_writer = None
        self.frames_written = 0
        self._open()

    def _open(self):
        ffmpeg_bin = shutil.which("ffmpeg")
        if ffmpeg_bin:
            cmd = [
                ffmpeg_bin,
                "-y",
                "-loglevel",
                "error",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "bgr24",
                "-s",
                f"{self.width}x{self.height}",
                "-r",
                str(self.fps),
                "-i",
                "-",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "18",
                "-movflags",
                "+faststart",
                str(self.target_path),
            ]
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
                self._proc = proc
                self.encoder_label = "FFmpeg (H.264)"
                return
            except OSError:
                self._proc = None

        import cv2

        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(str(self.target_path), fourcc, float(self.fps), (self.width, self.height))
        if not writer.isOpened():
            raise ValueError("无法初始化 MP4 视频编码器（OpenCV MP4V 与 FFmpeg 均不可用）")
        self._cv_writer = writer
        self.encoder_label = "OpenCV (MP4V)"

    def write(self, bgr_frame):
        if self._proc is not None:
            try:
                self._proc.stdin.write(bgr_frame.tobytes())
            except BrokenPipeError as exc:
                err = self._proc.stderr.read().decode("utf8", "replace") if self._proc.stderr else ""
                raise ValueError(f"FFmpeg 编码失败：{err or exc}") from exc
        else:
            self._cv_writer.write(bgr_frame)
        self.frames_written += 1

    def close(self):
        if self._proc is not None:
            proc, self._proc = self._proc, None
            try:
                if proc.stdin:
                    proc.stdin.close()
                code = proc.wait(timeout=120)
                err = proc.stderr.read().decode("utf8", "replace") if proc.stderr else ""
                if code != 0:
                    raise ValueError(f"FFmpeg 编码退出异常（code={code}）：{err[:300]}")
            finally:
                if proc.stderr:
                    proc.stderr.close()
        if self._cv_writer is not None:
            writer, self._cv_writer = self._cv_writer, None
            writer.release()

    def abort(self):
        if self._proc is not None:
            proc, self._proc = self._proc, None
            try:
                if proc.stdin:
                    proc.stdin.close()
                proc.kill()
                proc.wait(timeout=5)
            except Exception:
                pass
            if proc.stderr:
                try:
                    proc.stderr.close()
                except Exception:
                    pass
        if self._cv_writer is not None:
            writer, self._cv_writer = self._cv_writer, None
            writer.release()


def _sync_view_to_frame(view, project, old_frame, target_frame_id: str):
    """在已绑定的子进程 MapView 中增量切换到指定关键帧。"""
    if project.timeline.active_frame_id == target_frame_id:
        return
    new_frame = project.timeline.frames[target_frame_id]
    faction_mode = view.display_mode == "faction"
    diff_fids, diff_cities = frame_diff_entities(old_frame, new_frame, project.cities, faction_mode=faction_mode)
    project.switch_active_frame(target_frame_id)
    if diff_cities:
        view.city_overlay.change(diff_cities)
    if diff_fids:
        view.refresh_features("ADM1", diff_fids)
    view.lod.sync()
    view.political.sync()


def run_timeline_animation_worker(view, project, job: dict, destination: Path, notify):
    """在独立导出子进程内执行：单次加载底图后逐关键帧增量渲染，输出 MP4 或 PNG 序列帧。"""
    import cv2

    anim = job["animation"]
    frame_ids = list(anim["frame_ids"])
    fmt = anim["format"]
    end_hold_sec = float(anim.get("end_hold_sec", 0.0))
    fps, hold_frames, fade_frames = validate_animation_params(
        frame_ids,
        fmt,
        int(anim.get("fps", 30)),
        float(anim.get("hold_sec", 1.5)),
        float(anim.get("fade_sec", 0.5)),
        end_hold_sec=end_hold_sec,
    )
    extra_end_frames = max(0, round(end_hold_sec * fps)) if fmt == "mp4" else 0
    tl = project.timeline
    if tl.is_empty():
        raise ValueError("项目未启用时间轴，无法导出演变动画")
    ordered_all = tl.sorted_frames()
    by_id = {f.frame_id: f for f in ordered_all}
    selected_frames = [by_id[fid] for fid in frame_ids if fid in by_id]
    if len(selected_frames) < 2:
        raise ValueError("所选时间节点数量不足 2 个")

    source = QRectF(*job["rect"])
    preset = anim.get("preset", "1080p")
    edge = int(anim.get("edge", 1920))
    show_date = bool(anim.get("show_date", True))
    date_corner = str(anim.get("date_corner", "top_left"))
    show_subtitle = bool(anim.get("show_subtitle", True))
    show_progress = bool(anim.get("show_progress", False))
    spec = thaw(job["layout"]) if job.get("layout") else None

    # 若基于地图作品排版导出，预扫描所有选定帧锁定统一画幅（防视频画面跳动）
    work_bg = QColor(spec.background) if (spec and spec.paper) else QColor(view.backgroundBrush().color())
    locked_page_size = None
    if spec is not None:
        notify("预扫描各年份图例以锁定统一画幅…", 10)
        max_w, max_h = 0, 0
        for f in selected_frames:
            _sync_view_to_frame(view, project, tl.active_frame, f.frame_id)
            frame_spec = deepcopy(spec)
            frame_spec.date.text = f.date_text
            frame_spec.date.show = True
            cat = entries(view, source)
            pplan = page_plan(view, frame_spec, source, cat)
            max_w = max(max_w, pplan.size[0])
            max_h = max(max_h, pplan.size[1])
        locked_page_size = (max_w, max_h)
        canvas_w, canvas_h = compute_canvas_size(max_w, max_h, preset, edge, require_even=(fmt == "mp4"))
    else:
        canvas_w, canvas_h = compute_canvas_size(
            source.width(), source.height(), preset, edge, require_even=(fmt == "mp4")
        )
        if preset != "fit":
            source = _expand_rect_to_aspect(source, canvas_w, canvas_h)

    # 纯地图直接按适配目标画幅的精确像素尺寸渲染，免二次缩放模糊
    if spec is None:
        scale_fit = min(canvas_w / source.width(), canvas_h / source.height())
        render_w = max(64, round(source.width() * scale_fit))
        render_h = max(64, round(source.height() * scale_fit))
    else:
        render_w, render_h = locked_page_size

    sink = None
    seq_dir = None
    manifest_frames = []
    prev_bgr = None
    prev_bgra = None
    prev_date = ""
    prev_subtitle = ""
    total_k = len(selected_frames)
    encoder_name = "PNG 序列帧"

    try:
        if fmt == "mp4":
            sink = _Mp4Sink(destination / "result.mp4", canvas_w, canvas_h, fps)
            encoder_name = sink.encoder_label
        else:
            seq_dir = destination / "frames"
            seq_dir.mkdir(parents=True, exist_ok=True)

        for idx, frame in enumerate(selected_frames):
            pct_base = 12 + int(82 * idx / total_k)
            notify(f"渲染第 {idx + 1}/{total_k} 帧 · {frame.date_text}", pct_base, (canvas_w, canvas_h))
            _sync_view_to_frame(view, project, tl.active_frame, frame.frame_id)

            # 匹配全图下标，用于事件字幕
            all_idx = next((i for i, f in enumerate(ordered_all) if f.frame_id == frame.frame_id), 0)
            subtitle = frame_subtitle_text(project, ordered_all, all_idx)
            frame_progress = idx / float(total_k - 1)

            if spec is not None:
                frame_spec = deepcopy(spec)
                frame_spec.date.text = frame.date_text
                frame_spec.date.show = True
                cat = entries(view, source)
                pplan = page_plan(view, frame_spec, source, cat)
                plan = {"labels": prepare_labels(view, source, pplan.mw, pplan.mh), "height": pplan.mh}
                raw_img = compose(view, frame_spec, source, cat, page=pplan, plan=plan)
                # 先在锁定作品最大画布上顶部对齐（地图框零跳动），再等比适配输出分辨率
                if raw_img.size().width() != locked_page_size[0] or raw_img.size().height() != locked_page_size[1]:
                    padded = QImage(locked_page_size[0], locked_page_size[1], QImage.Format.Format_ARGB32)
                    padded.fill(work_bg)
                    with QPainter(padded) as p:
                        p.drawImage(QPointF((locked_page_size[0] - raw_img.width()) / 2.0, 0.0), raw_img)
                    raw_img = padded
                final_img = _fit_image_to_canvas(raw_img, canvas_w, canvas_h, work_bg, align_top=False)
            else:
                plan = {"labels": prepare_labels(view, source, render_w, render_h), "height": render_h}
                raw_img = render_map(view, source, render_w, plan=plan)
                final_img = _fit_image_to_canvas(raw_img, canvas_w, canvas_h, QColor(view.backgroundBrush().color()))

            if fmt == "png_sequence":
                if spec is None:
                    _draw_overlays(
                        final_img,
                        frame.date_text,
                        subtitle,
                        show_date=show_date,
                        corner=date_corner,
                        show_subtitle=show_subtitle,
                        show_progress=show_progress,
                        progress=frame_progress,
                        keyframe_count=total_k,
                    )
                fname = safe_frame_filename(idx + 1, frame.sort_key, frame.date_text)
                if not final_img.save(str(seq_dir / fname), "PNG"):
                    raise ValueError(f"无法保存序列帧图片：{fname}")
                suggested_hold = float(anim.get("hold_sec", 1.5)) + (end_hold_sec if idx == total_k - 1 else 0.0)
                manifest_frames.append(
                    {
                        "index": idx + 1,
                        "file": fname,
                        "frame_id": frame.frame_id,
                        "date_text": frame.date_text,
                        "sort_key": frame.sort_key,
                        "title": frame.title,
                        "notes": frame.notes,
                        "subtitle": subtitle,
                        "suggested_hold_sec": round(suggested_hold, 3),
                    }
                )
            else:
                hold_this = hold_frames + (extra_end_frames if idx == total_k - 1 else 0)
                if spec is None:
                    # 纯地图：先对裸地图做平滑淡入，再叠加锐利无重影的年份角标/字幕与动态推进进度条
                    curr_bgra = _qimage_to_bgra(final_img)
                    if prev_bgra is not None and fade_frames > 0:
                        notify(
                            f"编码第 {idx}/{total_k - 1} 段淡入过渡…",
                            min(95, pct_base + int(40 / total_k)),
                            (canvas_w, canvas_h),
                        )
                        for step in range(1, fade_frames + 1):
                            alpha = smoothstep(step / float(fade_frames + 1))
                            blended_bgra = cv2.addWeighted(prev_bgra, 1.0 - alpha, curr_bgra, alpha, 0.0)
                            ov_date = frame.date_text if alpha >= 0.5 else prev_date
                            ov_sub = subtitle if alpha >= 0.5 else prev_subtitle
                            step_prog = ((idx - 1) + alpha) / float(total_k - 1)
                            sink.write(
                                _bgra_with_overlays_to_bgr(
                                    blended_bgra,
                                    ov_date,
                                    ov_sub,
                                    show_date=show_date,
                                    corner=date_corner,
                                    show_subtitle=show_subtitle,
                                    show_progress=show_progress,
                                    progress=step_prog,
                                    keyframe_count=total_k,
                                )
                            )
                    hold_bgr = _bgra_with_overlays_to_bgr(
                        curr_bgra,
                        frame.date_text,
                        subtitle,
                        show_date=show_date,
                        corner=date_corner,
                        show_subtitle=show_subtitle,
                        show_progress=show_progress,
                        progress=frame_progress,
                        keyframe_count=total_k,
                    )
                    for _ in range(hold_this):
                        sink.write(hold_bgr)
                    prev_bgra = curr_bgra
                    prev_date = frame.date_text
                    prev_subtitle = subtitle
                else:
                    curr_bgr = _qimage_to_bgr(final_img)
                    if prev_bgr is not None and fade_frames > 0:
                        notify(
                            f"编码第 {idx}/{total_k - 1} 段淡入过渡…",
                            min(95, pct_base + int(40 / total_k)),
                            (canvas_w, canvas_h),
                        )
                        for step in range(1, fade_frames + 1):
                            alpha = smoothstep(step / float(fade_frames + 1))
                            blended = cv2.addWeighted(prev_bgr, 1.0 - alpha, curr_bgr, alpha, 0.0)
                            sink.write(blended)
                    for _ in range(hold_this):
                        sink.write(curr_bgr)
                    prev_bgr = curr_bgr

        if fmt == "png_sequence":
            manifest = {
                "format": "WorldForgeTimelineSequence",
                "version": 1,
                "canvas": [canvas_w, canvas_h],
                "frame_count": len(manifest_frames),
                "frames": manifest_frames,
            }
            (seq_dir / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            meta = {"format": fmt, "encoder": encoder_name, "canvas": [canvas_w, canvas_h], "frames": len(manifest_frames)}
        else:
            notify("封装 MP4 视频文件…", 96, (canvas_w, canvas_h))
            sink.close()
            mp4_file = destination / "result.mp4"
            if not mp4_file.is_file() or mp4_file.stat().st_size <= 0:
                raise ValueError("MP4 输出文件为空，请重试或更换输出目录")
            meta = {
                "format": fmt,
                "encoder": encoder_name,
                "canvas": [canvas_w, canvas_h],
                "fps": fps,
                "video_frames": sink.frames_written,
                "keyframes": total_k,
            }
            sink = None

        (destination / "export_meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        notify("演变动画导出完成", 99, (canvas_w, canvas_h))
    except BaseException:
        if sink is not None:
            sink.abort()
        raise


def _publish_mp4(temp_mp4: Path, target: Path, previous):
    if version(target) != previous:
        raise ValueError("导出期间目标文件已变化，已保留该文件，请另存为")
    if not temp_mp4.is_file() or temp_mp4.stat().st_size <= 0:
        raise ValueError("MP4 文件未完整生成")
    if previous:
        os.replace(temp_mp4, target)
    else:
        if os.name == "nt":
            os.rename(temp_mp4, target)
        else:
            os.link(temp_mp4, target)


def _publish_png_sequence(temp_frames_dir: Path, target_dir: Path):
    if target_dir.exists():
        if not target_dir.is_dir():
            raise ValueError("目标路径不是文件夹")
        if any(target_dir.iterdir()):
            raise ValueError("目标序列帧文件夹非空，已取消发布以防覆盖已有文件")
    else:
        target_dir.mkdir(parents=True, exist_ok=True)
    for item in sorted(temp_frames_dir.iterdir()):
        shutil.move(str(item), str(target_dir / item.name))


def _open_output_location(target: Path, *, is_file: bool):
    """在系统文件管理器中定位导出的视频文件或打开 PNG 序列帧目录。"""
    resolved = target.resolve()
    if os.name == "nt":
        try:
            args = ["explorer", "/select,", str(resolved)] if is_file else ["explorer", str(resolved)]
            subprocess.Popen(args)
            return
        except OSError:
            pass
    folder = resolved.parent if is_file else resolved
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


class TimelineExportDialog(QDialog):
    """疆域演变动画导出配置窗口（MP4 视频 / PNG 序列帧）。"""

    def __init__(self, host, parent=None, *, initial_start_frame_id: str | None = None):
        super().__init__(parent or host)
        self.host = host
        self.setObjectName("timeline-export-dialog")
        self.setWindowTitle("导出演变动画（MP4 / PNG 序列帧）")
        self.setMinimumWidth(560)
        self.setStyleSheet(EXPORT_DIALOG_STYLE)

        p = host.editor.project
        self.frames = p.timeline.sorted_frames()
        self.encoder_label, _ = detect_video_encoder()

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        # ---- 1. 时间范围与取景来源 ----
        c1, l1 = self._make_card("一、时间范围与版式来源")
        f1 = QFormLayout()
        f1.setSpacing(8)
        range_row = QHBoxLayout()
        self.start_combo = QComboBox()
        self.end_combo = QComboBox()
        for idx, fr in enumerate(self.frames, 1):
            label = f"#{idx}  {fr.date_text}" + (f" · {fr.title}" if fr.title else "")
            self.start_combo.addItem(label, fr.frame_id)
            self.end_combo.addItem(label, fr.frame_id)
        start_idx = 0
        if initial_start_frame_id is not None:
            found = self.start_combo.findData(initial_start_frame_id)
            if 0 <= found < len(self.frames) - 1:
                start_idx = found
        self.start_combo.setCurrentIndex(start_idx)
        self.end_combo.setCurrentIndex(max(0, len(self.frames) - 1))
        range_row.addWidget(self.start_combo, 1)
        range_row.addWidget(QLabel("至"))
        range_row.addWidget(self.end_combo, 1)
        f1.addRow("起止时间节点", range_row)

        self.source_combo = QComboBox()
        self.source_combo.addItem("纯地图 · 当前视口", ("viewport", None))
        self.source_combo.addItem("纯地图 · 全世界", ("world", None))
        for wid, work in p.works.items():
            self.source_combo.addItem(f"地图作品版式 · {work['name']}", ("work", wid))
        f1.addRow("取景与版式", self.source_combo)

        self.view_mode_combo = QComboBox()
        cur_mode_label = "阵营地图" if getattr(host.map_view, "display_mode", "political") == "faction" else "政治地图"
        for label, key in VIEW_MODE_ITEMS:
            shown = f"{label}（{cur_mode_label}）" if key == "current" else label
            self.view_mode_combo.addItem(shown, key)
        self.view_mode_combo.setToolTip("选择导出时的地图渲染视图；使用地图作品版式时沿用作品自身保存的视图设置")
        f1.addRow("渲染视图", self.view_mode_combo)
        l1.addLayout(f1)
        root.addWidget(c1)

        # ---- 2. 输出格式与画幅参数 ----
        c2, l2 = self._make_card("二、格式、分辨率与节奏")
        f2 = QFormLayout()
        f2.setSpacing(8)
        fmt_row = QHBoxLayout()
        self.mp4_radio = QRadioButton("MP4 视频（带平滑淡入过渡）")
        self.png_radio = QRadioButton("无损 PNG 序列帧 + 清单文件夹")
        self.mp4_radio.setChecked(True)
        fmt_row.addWidget(self.mp4_radio)
        fmt_row.addWidget(self.png_radio)
        f2.addRow("输出格式", fmt_row)

        res_row = QHBoxLayout()
        self.preset_combo = QComboBox()
        for label, key, _ in RESOLUTION_PRESETS:
            self.preset_combo.addItem(label, key)
        self.preset_combo.setCurrentIndex(1)  # 默认 1080p
        self.edge_spin = QSpinBox()
        self.edge_spin.setRange(MIN_ANIMATION_EDGE, MAX_ANIMATION_EDGE)
        self.edge_spin.setSingleStep(160)
        self.edge_spin.setValue(1920)
        self.edge_spin.setSuffix(" px")
        res_row.addWidget(self.preset_combo, 1)
        res_row.addWidget(self.edge_spin)
        f2.addRow("分辨率", res_row)

        timing_row = QHBoxLayout()
        self.fps_combo = QComboBox()
        self.fps_combo.addItem("30 fps", 30)
        self.fps_combo.addItem("24 fps", 24)
        self.hold_spin = QDoubleSpinBox()
        self.hold_spin.setRange(0.5, 5.0)
        self.hold_spin.setSingleStep(0.25)
        self.hold_spin.setValue(1.5)
        self.hold_spin.setSuffix(" 秒/帧")
        self.fade_spin = QDoubleSpinBox()
        self.fade_spin.setRange(0.0, 1.5)
        self.fade_spin.setSingleStep(0.1)
        self.fade_spin.setValue(0.5)
        self.fade_spin.setSuffix(" 秒淡入")
        self.end_hold_spin = QDoubleSpinBox()
        self.end_hold_spin.setRange(0.0, 5.0)
        self.end_hold_spin.setSingleStep(0.5)
        self.end_hold_spin.setValue(1.0)
        self.end_hold_spin.setPrefix("末帧 +")
        self.end_hold_spin.setSuffix(" 秒")
        self.end_hold_spin.setToolTip("最后一个时间节点额外多停留的秒数，避免成片结局戛然而止（设 0 可均匀停留）")
        timing_row.addWidget(self.fps_combo)
        timing_row.addWidget(self.hold_spin)
        timing_row.addWidget(self.fade_spin)
        timing_row.addWidget(self.end_hold_spin)
        f2.addRow("视频节奏", timing_row)
        l2.addLayout(f2)
        root.addWidget(c2)

        # ---- 3. 动态叠加层（纯地图模式） ----
        c3, l3 = self._make_card("三、动态叠加层（纯地图模式生效）")
        ov_row = QHBoxLayout()
        self.show_date_chk = QCheckBox("年份角标")
        self.show_date_chk.setChecked(True)
        self.corner_combo = QComboBox()
        for label, key in CORNER_ITEMS:
            self.corner_combo.addItem(label, key)
        self.show_sub_chk = QCheckBox("底部标题 / 当期事件字幕")
        self.show_sub_chk.setChecked(True)
        self.show_progress_chk = QCheckBox("底部时间进度条")
        self.show_progress_chk.setChecked(True)
        self.show_progress_chk.setToolTip("在画面底缘绘制极细暗金进度条与关键帧刻度点，随演变平滑推进")
        ov_row.addWidget(self.show_date_chk)
        ov_row.addWidget(self.corner_combo)
        ov_row.addWidget(self.show_sub_chk)
        ov_row.addWidget(self.show_progress_chk)
        ov_row.addStretch()
        l3.addLayout(ov_row)
        self.overlay_hint = QLabel("使用地图作品版式时，自动以每帧日期更新作品日期栏并锁定画幅防抖动。")
        self.overlay_hint.setObjectName("te-muted")
        self.overlay_hint.setWordWrap(True)
        l3.addWidget(self.overlay_hint)
        root.addWidget(c3)

        # ---- 估算汇总 ----
        self.summary_lbl = QLabel()
        self.summary_lbl.setObjectName("te-muted")
        self.summary_lbl.setWordWrap(True)
        root.addWidget(self.summary_lbl)

        btns = QHBoxLayout()
        btns.addStretch()
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        self.export_btn = QPushButton("选择位置并导出…")
        self.export_btn.setObjectName("te-primary")
        self.export_btn.clicked.connect(self._accept_checked)
        btns.addWidget(cancel_btn)
        btns.addWidget(self.export_btn)
        root.addLayout(btns)

        for sig in (
            self.start_combo.currentIndexChanged,
            self.end_combo.currentIndexChanged,
            self.source_combo.currentIndexChanged,
            self.view_mode_combo.currentIndexChanged,
            self.preset_combo.currentIndexChanged,
            self.edge_spin.valueChanged,
            self.fps_combo.currentIndexChanged,
            self.hold_spin.valueChanged,
            self.fade_spin.valueChanged,
            self.end_hold_spin.valueChanged,
            self.mp4_radio.toggled,
            self.show_date_chk.toggled,
        ):
            sig.connect(self._update_summary)
        self._update_summary()

    def _make_card(self, title: str):
        frame = QFrame()
        frame.setObjectName("te-card")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)
        head = QLabel(title)
        head.setObjectName("te-head")
        lay.addWidget(head)
        return frame, lay

    def selected_frame_ids(self) -> list[str]:
        i0 = self.start_combo.currentIndex()
        i1 = self.end_combo.currentIndex()
        if i0 < 0 or i1 < 0 or i1 < i0:
            return []
        return [fr.frame_id for fr in self.frames[i0 : i1 + 1]]

    def _update_summary(self):
        is_mp4 = self.mp4_radio.isChecked()
        is_fit = self.preset_combo.currentData() == "fit"
        src_kind, _ = self.source_combo.currentData()
        is_work = src_kind == "work"

        self.edge_spin.setVisible(is_fit)
        self.view_mode_combo.setEnabled(not is_work)
        self.fps_combo.setEnabled(is_mp4)
        self.hold_spin.setEnabled(is_mp4)
        self.fade_spin.setEnabled(is_mp4)
        self.end_hold_spin.setEnabled(is_mp4)
        self.show_date_chk.setEnabled(not is_work)
        self.corner_combo.setEnabled(not is_work and self.show_date_chk.isChecked())
        self.show_sub_chk.setEnabled(not is_work)
        self.show_progress_chk.setEnabled(not is_work)
        self.overlay_hint.setVisible(is_work)

        fids = self.selected_frame_ids()
        if len(fids) < 2:
            self.summary_lbl.setText("请确保结束节点晚于起始节点（至少包含 2 个关键帧）。")
            self.export_btn.setEnabled(False)
            return
        self.export_btn.setEnabled(True)
        if is_mp4:
            fps = int(self.fps_combo.currentData())
            hold_f = max(1, round(self.hold_spin.value() * fps))
            fade_f = max(0, round(self.fade_spin.value() * fps))
            extra_end_f = max(0, round(self.end_hold_spin.value() * fps))
            total_f = expected_mp4_frame_count(len(fids), hold_f, fade_f, extra_end_f)
            dur = total_f / fps
            self.summary_lbl.setText(
                f"共 {len(fids)} 个关键帧 · 预计输出 {total_f} 视频帧（约 {dur:.1f} 秒，{fps} fps） · 编码器：{self.encoder_label}"
            )
        else:
            self.summary_lbl.setText(
                f"共 {len(fids)} 个关键帧 · 将在所选空文件夹内导出 {len(fids)} 张无损 PNG 图像与 manifest.json 时间清单"
            )

    def _accept_checked(self):
        if len(self.selected_frame_ids()) < 2:
            QMessageBox.warning(self, "参数无效", "至少需要选择 2 个连续的时间节点。")
            return
        self.accept()

    def build_config(self) -> dict:
        src_kind, work_id = self.source_combo.currentData()
        return {
            "frame_ids": self.selected_frame_ids(),
            "source_kind": src_kind,
            "work_id": work_id,
            "view_mode": str(self.view_mode_combo.currentData() or "current"),
            "format": "mp4" if self.mp4_radio.isChecked() else "png_sequence",
            "preset": self.preset_combo.currentData(),
            "edge": int(self.edge_spin.value()),
            "fps": int(self.fps_combo.currentData()),
            "hold_sec": float(self.hold_spin.value()),
            "fade_sec": float(self.fade_spin.value()),
            "end_hold_sec": float(self.end_hold_spin.value()),
            "show_date": bool(self.show_date_chk.isChecked()),
            "date_corner": str(self.corner_combo.currentData()),
            "show_subtitle": bool(self.show_sub_chk.isChecked()),
            "show_progress": bool(self.show_progress_chk.isChecked()),
        }


def build_animation_inputs(host, config: dict):
    """组装供独立子进程运行的动画导出 job 与项目快照。"""
    p = host.editor.project
    v = host.map_view
    src_kind = config["source_kind"]
    work_id = config.get("work_id")
    spec = None
    override_display = None

    if src_kind == "work":
        work = p.works.get(work_id)
        if work is None:
            raise ValueError("所选地图作品不存在，请重新选择")
        spec = thaw(work["layout"])
        override_display = deepcopy(work["display"])
        source = source_rect(v, spec.scope, spec.bounds)
        scope = "world" if spec.scope == "world" else "custom"
    elif src_kind == "world":
        source = QRectF(WORLD_RECT)
        scope = "world"
    else:
        source = source_rect(v, "viewport")
        scope = "viewport"

    if source.isEmpty():
        raise ValueError("地图取景范围无效")

    canvas = compute_canvas_size(
        source.width(),
        source.height(),
        config["preset"],
        int(config["edge"]),
        require_even=(config["format"] == "mp4"),
    )
    edge = max(canvas)
    job, sources = snapshot(host, source, edge, spec, canvas, scope)
    if override_display is not None:
        job["display"] = override_display
    elif config.get("view_mode") in ("political", "faction"):
        job["display"] = dict(job["display"], mode=config["view_mode"])
    job["mode"] = "timeline_animation"
    job["animation"] = {
        "frame_ids": list(config["frame_ids"]),
        "format": config["format"],
        "preset": config["preset"],
        "edge": int(config["edge"]),
        "fps": int(config["fps"]),
        "hold_sec": float(config["hold_sec"]),
        "fade_sec": float(config["fade_sec"]),
        "end_hold_sec": float(config.get("end_hold_sec", 0.0)),
        "show_date": bool(config["show_date"]),
        "date_corner": config["date_corner"],
        "show_subtitle": bool(config["show_subtitle"]),
        "show_progress": bool(config.get("show_progress", False)),
    }
    return job, sources, canvas


def export_timeline_animation(host, parent=None, *, initial_start_frame_id: str | None = None) -> bool:
    """交互式启动时间轴疆域演变动画导出（独立子进程，支持取消与原子发布）。"""
    parent = parent or host
    if getattr(host, "_exporting", False):
        return False
    if hasattr(host, "_stop_timeline_playback"):
        host._stop_timeline_playback()
    v = host.map_view
    ed = host.editor
    try:
        if not host._is_editor_ready() or v._painting:
            raise ValueError("请等待地图加载完成并结束当前笔划")
        if not ed.timeline_enabled or len(ed.project.timeline.frames) < 2:
            raise ValueError("请先启用时间轴并创建至少 2 个时间节点后再导出演变动画")
        if hasattr(host, "_has_lore_unsaved_draft") and host._has_lore_unsaved_draft():
            if not host._resolve_lore_drafts_before_save():
                return False

        dlg = TimelineExportDialog(host, parent, initial_start_frame_id=initial_start_frame_id)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            dlg.deleteLater()
            return False
        config = dlg.build_config()
        dlg.deleteLater()

        fmt = config["format"]
        target = None
        previous = None
        if fmt == "mp4":
            path, _ = QFileDialog.getSaveFileName(
                parent,
                "导出疆域演变视频 (MP4)",
                str(documents() / "worldforge-timeline.mp4"),
                "MP4 视频 (*.mp4)",
                options=QFileDialog.Option.DontConfirmOverwrite,
            )
            if not path:
                return False
            target = Path(path)
            if not target.suffix:
                target = target.with_suffix(".mp4")
            if (
                target.suffix.lower() != ".mp4"
                or target.is_symlink()
                or target.resolve() in host._protected_paths
            ):
                raise ValueError("请选择独立的 .mp4 路径，不能覆盖数据源")
            previous = version(target)
            if previous and (
                QMessageBox.question(
                    parent,
                    "确认覆盖",
                    f"{target.name} 已存在，是否覆盖？",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                != QMessageBox.StandardButton.Yes
            ):
                return False
            temp_parent = target.parent
        else:
            chosen = QFileDialog.getExistingDirectory(
                parent,
                "选择或新建空文件夹以存放 PNG 序列帧",
                str(documents()),
            )
            if not chosen:
                return False
            target = Path(chosen)
            if target.exists() and any(target.iterdir()):
                # 自动在其下创建时间戳子目录，避免覆盖用户目录中已有文件
                from datetime import datetime

                target = target / f"worldforge-sequence-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
            temp_parent = target.parent if target.parent.exists() else documents()

        job, sources, canvas = build_animation_inputs(host, config)
        host._exporting = True
        progress = host._active_export = Progress(parent, canvas)
        progress.setWindowTitle("导出演变动画" if fmt == "mp4" else "导出 PNG 序列帧")
        try:
            cache = CACHE
            cache.mkdir(parents=True, exist_ok=True)
            temp_parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".wf-export-", dir=temp_parent) as directory:
                with tempfile.TemporaryDirectory(prefix="print-", dir=cache) as private:
                    if not progress.run((job, sources), Path(private), Path(directory)):
                        return False
                dest_dir = Path(directory)
                meta = {}
                meta_file = dest_dir / "export_meta.json"
                if meta_file.is_file():
                    meta = json.loads(meta_file.read_text(encoding="utf-8"))
                if fmt == "mp4":
                    _publish_mp4(dest_dir / "result.mp4", target, previous)
                else:
                    _publish_png_sequence(dest_dir / "frames", target)
        finally:
            host._active_export = None
            host._exporting = False
            progress.deleteLater()

        enc = meta.get("encoder", "")
        box = QMessageBox(parent)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("导出完成")
        if fmt == "mp4":
            vf = meta.get("video_frames", 0)
            host.statusBar().showMessage(f"已导出演变视频 {target.name} · {canvas[0]}×{canvas[1]} · {vf} 帧 ({enc})", 6000)
            box.setText(
                f"疆域演变视频已导出至：\n{target}\n\n画幅：{canvas[0]} × {canvas[1]}\n总视频帧：{vf} 帧\n编码器：{enc}"
            )
        else:
            cnt = meta.get("frames", len(config["frame_ids"]))
            host.statusBar().showMessage(f"已导出 PNG 序列帧（{cnt} 张）至 {target.name}", 6000)
            box.setText(f"无损 PNG 序列帧（共 {cnt} 张 + manifest.json）已导出至：\n{target}")
        open_btn = box.addButton("打开所在文件夹", QMessageBox.ButtonRole.ActionRole)
        ok_btn = box.addButton("确定", QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(ok_btn)
        box.exec()
        if box.clickedButton() is open_btn:
            _open_output_location(target, is_file=(fmt == "mp4"))
        box.deleteLater()
        return True
    except (OSError, ValueError, RuntimeError, MemoryError) as exc:
        QMessageBox.warning(parent, "演变动画导出失败", str(exc) or "请降低分辨率或检查输出目录权限")
        return False
