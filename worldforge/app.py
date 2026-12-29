"""WorldForge window with background data loading and independent layer controls."""
import argparse
import hashlib
import sys
from pathlib import Path
from time import perf_counter

from PySide6.QtCore import QThread, QTimer, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox

from . import __version__,runtime
from .loader import ADM1_PATH, ADM1_SHA256, DATA_PATH, GeoJSONSource, MapDataError
from .map_view import MapView
from .models import FeatureSource
from .editing import EditingMixin
from .project import DatasetRef, Editor, Project, TerritoryStyle
from .registered_geography_ui import RegisteredGeographyMixin
from .reference_ui import ReferenceMixin
from .region_ui import RegionMixin
from .embedded_ui import EmbeddedGeographyMixin
from .freehand_ui import FreehandMixin


class LoadWorker(QThread):
    loaded = Signal(object)
    failed = Signal(str)

    def __init__(self, source: FeatureSource, parent=None):
        super().__init__(parent)
        self.source = source

    def run(self):
        try:
            features = self.source.load()
            path = getattr(self.source, "path", None)
            if path is not None:
                with Path(path).open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                self.dataset = (DatasetRef() if digest == ADM1_SHA256 else
                                DatasetRef("Custom GeoJSON", Path(path).name, digest))
            else:
                digest = hashlib.sha256(repr(tuple((f.feature_id, f.polygons) for f in features)).encode()).hexdigest()
                self.dataset = DatasetRef("FeatureSource", "unversioned", digest)
            if not self.isInterruptionRequested():
                self.loaded.emit(features)
        except Exception as exc:
            self.failed.emit(str(exc))


class MainWindow(FreehandMixin, EmbeddedGeographyMixin, RegionMixin, ReferenceMixin, RegisteredGeographyMixin, EditingMixin, QMainWindow):
    def __init__(self, source: FeatureSource, adm1_source: FeatureSource | None = None, *, historical_registry=None):
        super().__init__()
        features = source.load()
        self.setWindowTitle(f"WorldForge v{__version__}")
        self.resize(1280, 760)
        self.map_view = MapView(features, parent=self)
        self.setCentralWidget(self.map_view)
        self.map_view.political.set_label_mode("fixed")
        self.worker = None
        self._closing = False
        self.adm1_error = None
        self._started = perf_counter()
        self._adm1_message = "正在准备地图"
        self.adm1_count = 0
        self._initial_adm1_loading = adm1_source is not None
        self._protected_paths = {DATA_PATH.resolve(), ADM1_PATH.resolve()}
        for data_source in (source, adm1_source):
            if getattr(data_source, "path", None) is not None:
                self._protected_paths.add(Path(data_source.path).resolve())
        reset = QAction("显示全图", self)
        reset.setShortcut(QKeySequence("Home"))
        reset.triggered.connect(self.map_view.fit_world)
        self.addAction(reset)
        self.fit_action = reset
        self.layer_actions = {}
        for layer_id in ("ADM0", "ADM1"):
            action = QAction('世界底图' if layer_id == 'ADM0' else '当前编辑地块', self)
            action.setCheckable(True)
            action.setChecked(layer_id == "ADM1" or adm1_source is None)
            action.toggled.connect(lambda visible, key=layer_id: self.map_view.set_layer_visible(key, visible))
            self.layer_actions[layer_id] = action
        clear = QAction("取消选择", self)
        clear.setShortcut(QKeySequence("Esc"))
        clear.triggered.connect(self.map_view.cancel_selection)
        self.addAction(clear)
        self.clear_selection_action = clear
        self.map_view.selection_changed.connect(self._selection_changed)
        self.map_view.layer_progress.connect(self._progress)
        self.map_view.layer_loaded.connect(self._layer_ready)
        self._setup_editor()
        self._setup_geography(historical_registry)
        self._setup_references()
        self._setup_regions()
        self._setup_embedded_geography()
        self._setup_freehand()
        from .compact_ui import setup_compact_ui
        setup_compact_ui(self)
        self._selection_changed(None)
        if adm1_source is not None:
            self._adm1_message = "正在加载行政区…"
            self._selection_changed(None)
            self.worker = LoadWorker(adm1_source, self)
            self.worker.loaded.connect(self._data_ready)
            self.worker.failed.connect(self._load_failed)
            self.worker.finished.connect(self._worker_finished)
            self.worker.start()

    def createPopupMenu(self):
        # Panel visibility already has a dedicated entry for each dock.
        return None

    def _data_ready(self, features):
        if self._closing:
            return
        self.adm1_count = len(features)
        self.editor = Editor(Project(self.worker.dataset), (f.feature_id for f in features))
        self.map_view.add_layer("ADM1", features, TerritoryStyle(self.editor), incremental=True,
                                visible=self.layer_actions["ADM1"].isChecked())
        self.map_view.set_political_project(self.editor.project)
        self._register_modern_geography(features)

    def _progress(self, layer_id, done, total):
        self._adm1_message = f"{layer_id} 构建图层 {done}/{total}"
        self._selection_changed(None)

    def _layer_ready(self, layer_id):
        if layer_id == "ADM1" and self._initial_adm1_loading:
            self._initial_adm1_loading = False
            # Keep the coarse preview during startup, then use the detailed
            # editing layer for coastlines unless the user enabled ADM0.
            self.map_view.set_layer_visible("ADM0", self.layer_actions["ADM0"].isChecked())
        self._adm1_message = f"已加载 {self.adm1_count:,} 个地块"
        self._selection_changed(None)
        self._refresh_editor_ui()
        self.map_view.sync_politics()

    def _load_failed(self, message):
        self._initial_adm1_loading = False
        self.adm1_error = message
        self._adm1_message = "ADM1 加载失败。"+runtime.FIX
        self.layer_actions["ADM1"].setChecked(False)
        self.layer_actions["ADM0"].setChecked(True)
        self._selection_changed(None)
        print(f"ADM1 load failed: {message}", file=sys.stderr)
        if not self._closing and not getattr(self, "smoke_test", False):
            QMessageBox.warning(self, "ADM1 数据加载失败", f"{message}\n{runtime.FIX}")

    def _selection_changed(self, feature):
        # The canvas previews every hit. Avoid relayout of the status bar and
        # country panel twice per feature. _apply_edit refreshes both on release.
        if self.editor.stroke_active:
            return
        self.country_panel.update_selection(len(self.map_view.selected_ids),
            self._is_editor_ready() and not self.editor.stroke_active, self.editor.project.current_country_id is not None)
        dock = getattr(self, 'timeline_dock', None)
        if dock is not None and dock.isVisible() and self.editor.timeline_enabled:
            dock.refresh()
        if feature:
            message = f"{feature.name} | {feature.country_name} ({feature.country_code}) | ID: {feature.feature_id}"
            owner_id = self.editor.project.ownership.get(feature.feature_id)
            owner = self.editor.project.display_country(owner_id) if owner_id in self.editor.project.countries else None
            message += f" | 架空归属：{owner.name if owner else '未分配'}"
        else:
            message = f"{self._adm1_message} | 中键平移 · 滚轮缩放 · Home 全图 · Esc 取消"
        self.statusBar().showMessage(message)

    def _worker_finished(self):
        if self._closing:
            QTimer.singleShot(0, self.close)

    def closeEvent(self, event):
        progress = getattr(self,"_active_export",None)
        if progress is not None:
            progress.reject()
            event.ignore()
            return
        self.map_view.cancel_stroke()
        self.map_view.pan_cache.end()
        self.map_view._end_render_interaction()
        if not self._closing and not self._confirm_geography_workspaces():
            event.ignore()
            return
        overlays=(self.map_view.lod.aggregation, self.map_view.lod.coast_render)
        busy=[overlay for overlay in overlays if overlay.worker is not None and overlay.worker.isRunning()]
        if busy:
            for overlay in busy:
                overlay.disposed=True
                overlay.request=None
                overlay.worker.cancelled.set()
            self._closing=True
            self.setEnabled(False)
            self.statusBar().showMessage('正在安全停止显示缓存任务，结束后自动关闭…')
            QTimer.singleShot(50,self.close)
            event.ignore();return
        # Avoid destroying a running QThread if closed while JSON is being read.
        if self.worker and self.worker.isRunning():
            self._closing = True
            self.worker.requestInterruption()
            event.ignore()
            self.hide()
        else:
            if self.worker is not None and not self.worker.isRunning() and not getattr(self, '_worker_disconnected', False):
                self._worker_disconnected = True
                for sig, slot in ((self.worker.loaded, self._data_ready),
                                  (self.worker.failed, self._load_failed),
                                  (self.worker.finished, self._worker_finished)):
                    try: sig.disconnect(slot)
                    except (RuntimeError, TypeError): pass
            super().closeEvent(event)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=f"WorldForge v{__version__}")
    parser.add_argument("--data", type=Path, default=DATA_PATH, help="ADM0 GeoJSON")
    parser.add_argument("--adm1-data", type=Path, default=ADM1_PATH)
    parser.add_argument("--smoke-test", action="store_true")
    parser.add_argument("--border-demo", action="store_true", help="打开欧洲国界阴影试验副本")
    parser.add_argument("--screenshot", type=Path)
    parser.add_argument("--historical-manifest", type=Path, help="本地历史数据集清单")
    parser.add_argument('--historical-dataset', help='明确加载正式目录中的数据集 ID')
    parser.add_argument('--history-catalog', action='store_true', help='查看1914历史目录；不自动激活普鲁士')
    parser.add_argument("--verify-project",type=Path,help=argparse.SUPPRESS)
    parser.add_argument("--verify-output",type=Path,help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    runtime.brand(app)
    try:
        adm1_source = GeoJSONSource(args.adm1_data, 1,
                                   ADM1_SHA256 if args.adm1_data.resolve() == ADM1_PATH.resolve() else None)
        window = MainWindow(GeoJSONSource(args.data), adm1_source)
    except MapDataError as exc:
        message = f"{exc}\n{runtime.FIX}"
        if args.smoke_test:
            print(message, file=sys.stderr)
        else:
            QMessageBox.critical(None, "WorldForge — 数据加载失败", message)
        return 1
    window.smoke_test = args.smoke_test
    from .release_ui import install
    install(window,args.smoke_test)
    fixed_index = window.label_selector.findData('fixed')
    if fixed_index >= 0:
        window.label_selector.setCurrentIndex(fixed_index)
    window.show()
    window.raise_()
    window.activateWindow()
    requested = bool(args.historical_manifest or args.historical_dataset or args.history_catalog)
    window._historical_requested = requested
    window._historical_finished = not requested
    window._demo_pending = args.border_demo and not requested
    if window._demo_pending:
        from .border_shade import open_demo
        def ready_for_demo():
            if window._closing or window.adm1_error:
                return
            if not window._is_map_ready():
                QTimer.singleShot(100, ready_for_demo)
                return
            open_demo(window)
            window._demo_pending = False
        QTimer.singleShot(0, ready_for_demo)
    if requested:
        history_started = perf_counter()
        def finish_historical_layout():
            if not args.history_catalog and not window.adm1_error:
                window.zoom_to_geography()
            window._historical_finished = True
        def load_history_when_ready():
            if not window.adm1_error and not window._is_map_ready() and perf_counter()-history_started < 90:
                QTimer.singleShot(100, load_history_when_ready)
                return
            try:
                if args.history_catalog:
                    window._load_1914_case()
                elif args.historical_dataset:
                    window.activate_registered_dataset(args.historical_dataset)
                else:
                    window.load_historical_dataset(args.historical_manifest, activate=True)
            except ValueError as exc:
                window.adm1_error = str(exc)
                if window.active_geography == 'modern':
                    window.history_context = True
                    window.map_view.set_tool('browse')
                    window._update_geography_info()
                    window._refresh_editor_ui()
                if args.smoke_test:
                    print(str(exc), file=sys.stderr)
                else:
                    QMessageBox.critical(window, '历史数据未加载', str(exc))
            finally:
                # Let pending layout events settle before smoke screenshots or input.
                QTimer.singleShot(0, finish_historical_layout)
        QTimer.singleShot(0, load_history_when_ready)
    if args.smoke_test:
        started = perf_counter()
        def finish_when_ready():
            layer = window.map_view.layers.get("ADM1")
            if not window.adm1_error and (not (layer and layer.ready) or not window._historical_finished or window._demo_pending) and perf_counter() - started < 90:
                QTimer.singleShot(100, finish_when_ready)
                return
            result = int(bool(window.adm1_error) or not (layer and layer.ready))
            if args.border_demo and not requested:
                result |= int(window._demo_pending or not window.map_view.tile_engine.shade.active)
            if result==0 and args.verify_project and args.verify_output:
                try:
                    from .release_check import check
                    check(window,args.verify_project,args.verify_output)
                except Exception:
                    import logging
                    logging.exception("release check")
                    result = 1
            if args.screenshot:
                args.screenshot.parent.mkdir(parents=True, exist_ok=True)
                if not window.grab().save(str(args.screenshot)):
                    result = 1
            print(f"WorldForge v{__version__} smoke test: ADM1={window.adm1_count}; active={window.active_geography}; elapsed={perf_counter()-started:.2f}s; exit={result}")
            window.close()
            if window.worker and window.worker.isRunning():
                window.worker.finished.connect(lambda: app.exit(result))
            else:
                app.exit(result)
        QTimer.singleShot(100, finish_when_ready)
    return app.exec()
