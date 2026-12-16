"""Bounded, gesture-only viewport reuse with exact exposed-strip painting.

This is not a QGraphicsItem device cache: the original pixels are only translated
at the same scale. Geometry, scene items, hit tests and export remain untouched.
Any scene mutation or camera scale change drops the snapshot. Release requests a
normal exact paint; no persistent low-quality or full-viewport update mode.
"""
from time import perf_counter
from math import ceil

from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QPainter, QRegion


class PanRenderCache:
    limit_bytes = 32 * 1024 * 1024

    def __init__(self, view):
        self.view = view
        self.enabled = True
        self.pixmap = None
        self.origin = None
        self.linear = None
        self.capturing = False
        # 滚轮连续缩放时的瞬时贴图预览状态（仅在 wheelEvent 交互期激活，停滚后自动释放并锐化）
        self.zoom_pixmap = None
        self.zoom_base_transform = None
        self.zoom_size = None
        # 手绘拉线等纯叠加手势的静态底图复用状态
        self.overlay_pixmap = None
        self.overlay_linear = None
        self.overlay_origin = None
        self.overlay_size = None
        self.overlay_item = None
        self.stats = {'captures': 0, 'hits': 0, 'invalidations': 0,
                      'capture_ms': 0.0, 'bytes': 0, 'peak_bytes': 0,
                      'exposed_fraction_sum': 0.0,
                      'zoom_captures': 0, 'zoom_hits': 0}
        view.scene().changed.connect(self.scene_changed)

    @property
    def active(self):
        return self.pixmap is not None

    @property
    def zoom_active(self):
        return self.zoom_pixmap is not None

    @property
    def overlay_active(self):
        return self.overlay_pixmap is not None

    def matrix(self):
        t = self.view.viewportTransform()
        return (t.m11(), t.m12(), t.m21(), t.m22())

    def _can_capture(self):
        viewport = self.view.viewport()
        ratio = viewport.devicePixelRatioF()
        size = ceil(viewport.width()*ratio) * ceil(viewport.height()*ratio) * 4
        return size <= self.limit_bytes and viewport.isVisible()

    def _grab_viewport(self):
        if not self._can_capture():
            return None
        self.capturing = True
        try:
            pixmap = self.view.viewport().grab()
        finally:
            self.capturing = False
        return None if pixmap.isNull() else pixmap

    def begin(self):
        if not self.enabled or self.active or self.capturing:
            return
        self.end_zoom(update=False)
        self.end_overlay(update=False)
        start = perf_counter()
        pixmap = self._grab_viewport()
        if pixmap is None:
            return
        viewport = self.view.viewport()
        self.pixmap = pixmap
        t = self.view.viewportTransform()
        self.origin = QPoint(round(t.dx()), round(t.dy()))
        self.linear = self.matrix()
        self.size = viewport.size()
        self.stats['captures'] += 1
        self.stats['capture_ms'] += (perf_counter()-start)*1000
        self.stats['bytes'] = pixmap.width()*pixmap.height()*4
        self.stats['peak_bytes'] = max(self.stats['bytes'], self.stats['peak_bytes'])
        self.view.political.label_timer.stop()

    def begin_zoom(self):
        """滚轮开始缩放时抓取一次视口快照，连滚期间直接实时仿射缩放贴图。"""
        if not self.enabled or self.zoom_active or self.capturing:
            return
        self.end_overlay(update=False)
        pixmap = self._grab_viewport()
        if pixmap is None:
            return
        self.zoom_pixmap = pixmap
        self.zoom_base_transform = self.view.viewportTransform()
        self.zoom_size = self.view.viewport().size()
        self.stats['zoom_captures'] += 1

    def end_zoom(self, *, update=True):
        if not self.zoom_active:
            return
        self.zoom_pixmap = None
        self.zoom_base_transform = None
        self.zoom_size = None
        if update:
            self.view.viewport().update()

    def begin_overlay(self, overlay_item):
        """手绘拉红线期间缓存底图，移动鼠标时直接贴底图 + 单独画红线，不反复重绘底图。"""
        if not self.enabled or self.capturing:
            return
        self.end()
        self.end_zoom(update=False)
        was_visible = overlay_item.isVisible() if overlay_item is not None else False
        if overlay_item is not None and was_visible:
            overlay_item.setVisible(False)
        try:
            pixmap = self._grab_viewport()
        finally:
            if overlay_item is not None and was_visible:
                overlay_item.setVisible(True)
        if pixmap is None:
            return
        t = self.view.viewportTransform()
        self.overlay_pixmap = pixmap
        self.overlay_origin = QPoint(round(t.dx()), round(t.dy()))
        self.overlay_linear = self.matrix()
        self.overlay_size = self.view.viewport().size()
        self.overlay_item = overlay_item

    def end_overlay(self, *, update=True):
        if not self.overlay_active:
            return
        self.overlay_pixmap = None
        self.overlay_linear = None
        self.overlay_origin = None
        self.overlay_size = None
        self.overlay_item = None
        if update:
            self.view.viewport().update()

    def scene_changed(self, regions):
        # Never reuse pixels after ownership, selection, layer, image or label
        # changes. Pure scrollbar translation does not mutate QGraphicsScene.
        if self.active and not self.capturing:
            self.stats['invalidations'] += 1
            self.end()
        # 滚轮缩放期间可能跨 LOD 阈值触发纯显示切换，此时保留 zoom_pixmap；
        # 业务编辑/模式切换等会由 MapView 显式调用 end_zoom()。

    def end(self):
        if not self.active:
            return
        self.pixmap = None
        self.origin = self.linear = None
        self.stats['bytes'] = 0
        self.view.viewport().update()

    def paint(self, event, exact_paint):
        if self.capturing:
            exact_paint(event)
            return
        viewport = self.view.viewport()
        # 1. 手绘红线等纯叠加交互：1ms 贴静态底图 + 直接画叠加路径
        if self.overlay_active:
            t = self.view.viewportTransform()
            cur_origin = QPoint(round(t.dx()), round(t.dy()))
            if (self.overlay_linear != self.matrix() or self.overlay_size != viewport.size()
                    or cur_origin != self.overlay_origin):
                self.end_overlay(update=False)
                exact_paint(event)
                return
            painter = QPainter(viewport)
            painter.setClipRegion(event.region())
            painter.drawPixmap(0, 0, self.overlay_pixmap)
            item = self.overlay_item
            if item is not None and item.isVisible() and not item.path().isEmpty():
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.setTransform(t)
                painter.setPen(item.pen())
                painter.setBrush(item.brush())
                painter.drawPath(item.path())
            painter.end()
            return
        # 2. 滚轮连续缩放：按相对矩阵实时缩放快照贴图（~2ms）
        if self.zoom_active:
            if self.zoom_size != viewport.size():
                self.end_zoom(update=False)
                exact_paint(event)
                return
            inv, ok = self.zoom_base_transform.inverted()
            if not ok:
                self.end_zoom(update=False)
                exact_paint(event)
                return
            cur = self.view.viewportTransform()
            rel = inv * cur
            ratio = abs(rel.m11())
            # 连续缩放超过 2.2x 或小于 0.48x 时自动重绘清晰帧并刷新快照基准，防止变糊或露底过多
            if ratio > 2.2 or ratio < 0.48:
                self.end_zoom(update=False)
                exact_paint(event)
                if getattr(self.view, '_render_interacting', False):
                    self.begin_zoom()
                return
            painter = QPainter(viewport)
            painter.setClipRegion(event.region())
            painter.fillRect(viewport.rect(), self.view.backgroundBrush())
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.setTransform(rel)
            painter.drawPixmap(0, 0, self.zoom_pixmap)
            painter.end()
            self.stats['zoom_hits'] += 1
            return
        # 3. 拖动平移缓存
        if not self.active:
            exact_paint(event)
            return
        if self.linear != self.matrix() or self.size != viewport.size():
            self.end()
            exact_paint(event)
            return
        t = self.view.viewportTransform()
        offset = QPoint(round(t.dx()), round(t.dy())) - self.origin
        covered = QRegion(QRect(QPoint(), self.size).translated(offset))
        exposed = QRegion(viewport.rect()).subtracted(covered).intersected(event.region())
        painter = QPainter(viewport)
        painter.setRenderHints(self.view.renderHints())
        painter.drawPixmap(offset, self.pixmap)
        for rect in exposed:
            painter.save()
            painter.setClipRect(rect, Qt.ClipOperation.IntersectClip)
            # A single L-shaped QPaintEvent has a viewport-sized bounding box;
            # QGraphicsView then traverses/draws the entire coast again. Render
            # each genuinely exposed strip with its own precise source rectangle.
            self.view.render(painter, QRectF(rect), rect, Qt.AspectRatioMode.IgnoreAspectRatio)
            painter.restore()
        painter.end()
        self.stats['hits'] += 1
        self.stats['exposed_fraction_sum'] += sum(r.width()*r.height() for r in exposed) / max(1, viewport.width()*viewport.height())
