"""UI adapter for the Qt-independent editor and project storage."""
from pathlib import Path
from .runtime import documents

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QFileDialog, QMessageBox

from . import __version__
from .country_panel import CountryPanel
from .project import Change, Editor, Project, TerritoryStyle
from .storage import ProjectError, load_project as read_project, save_project as write_project
from .visualization import VisualizationMixin


class EditingMixin(VisualizationMixin):
    def _setup_editor(self):
        self.editor=Editor(Project(),())
        self.project_path=None
        self._file_token=None
        self.lore_window=None
        self.country_card=None
        self.map_view.set_political_project(self.editor.project)
        self.country_panel=CountryPanel(self)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea,self.country_panel)
        self.country_panel.create_requested.connect(self._create_country_dialog)
        self.country_panel.edit_requested.connect(self._edit_country_dialog)
        self.country_panel.lore_requested.connect(self._open_current_country_lore)
        self.country_panel.context_lore_requested.connect(self._country_panel_right_clicked)
        self.country_panel.delete_requested.connect(self.delete_current_country)
        self.country_panel.assign_requested.connect(self.assign_selected)
        self.country_panel.clear_requested.connect(self.clear_selected)
        self.country_panel.current_changed.connect(self._current_country_changed)
        self.country_panel.mode.currentIndexChanged.connect(self._tool_changed)
        self.map_view.feature_right_clicked.connect(self._map_feature_right_clicked)
        self.map_view.city_right_clicked.connect(self._map_city_right_clicked)
        self.map_view.stroke_started.connect(self._start_stroke)
        self.map_view.stroke_feature.connect(self._paint_feature)
        self.map_view.stroke_ended.connect(self._end_stroke)
        self.map_view.stroke_cancelled.connect(self._cancel_stroke)
        project_menu=self.menuBar().addMenu("项目")
        self.project_actions={}
        for key,label,shortcut,callback in (
            ("new","新建项目","Ctrl+N",self.new_project),
            ("open","打开项目…","Ctrl+O",self.open_project),
            ("save","保存","Ctrl+S",self.save_project),
            ("save_as","另存为…","Ctrl+Shift+S",lambda:self.save_project(save_as=True))):
            action=QAction(label,self)
            action.setShortcut(QKeySequence(shortcut))
            action.triggered.connect(lambda checked=False,fn=callback:fn())
            project_menu.addAction(action)
            self.project_actions[key]=action
        project_menu.addSeparator()
        self.export_animation_action=QAction("导出演变动画…",self)
        self.export_animation_action.setToolTip("将多时间节点疆域演变导出为 MP4 视频或无损 PNG 序列帧")
        self.export_animation_action.triggered.connect(self.export_timeline_animation)
        project_menu.addAction(self.export_animation_action)
        self.undo_action=QAction("撤销",self)
        self.undo_action.setShortcut(QKeySequence("Ctrl+Z"))
        self.undo_action.triggered.connect(lambda:self._apply_edit(self.editor.undo()))
        self.redo_action=QAction("重做",self)
        self.redo_action.setShortcut(QKeySequence("Ctrl+Y"))
        self.redo_action.triggered.connect(lambda:self._apply_edit(self.editor.redo()))
        self._setup_visualization()
        self._refresh_editor_ui()

    def _is_map_ready(self):
        layer=self.map_view.layers.get("ADM1")
        return bool(layer and layer.ready)

    def _is_editor_ready(self):
        allowed = getattr(self, 'geography_editable', True)
        return self._is_map_ready() and allowed

    def _refresh_editor_ui(self):
        ready=self._is_editor_ready()
        if self._is_map_ready():
            from .work_settings import bind
            bind(self)
        self.country_panel.refresh(self.editor,ready,len(self.map_view.selected_ids))
        if hasattr(self,'city_dock'):
            self.city_dock.refresh(ready)
        if hasattr(self,'faction_dock'):
            self.faction_dock.refresh(ready)
        self.undo_action.setEnabled(ready and self.editor.can_undo)
        self.redo_action.setEnabled(ready and self.editor.can_redo)
        for action in self.project_actions.values():
            action.setEnabled(ready and not self.editor.stroke_active)
        self.export_action.setEnabled(self._is_map_ready() and not self.editor.stroke_active)
        self.works_action.setEnabled(ready and not self.editor.stroke_active)
        if hasattr(self,'lore_action'):
            self.lore_action.setEnabled(ready and not self.editor.stroke_active)
        if hasattr(self,'timeline_action'):
            self.timeline_action.setEnabled(ready and not self.editor.stroke_active)
        if hasattr(self,'export_animation_action'):
            can_anim = (
                ready
                and not self.editor.stroke_active
                and self.editor.timeline_enabled
                and len(self.editor.project.timeline.frames) >= 2
            )
            self.export_animation_action.setEnabled(can_anim)
        self.display_selector.setEnabled(self._is_map_ready() and not self.editor.stroke_active)
        self._refresh_title()
        self.refresh_references()
        self.refresh_regions()
        self._refresh_lore_window()
        self._refresh_timeline_dock()

    def _refresh_title(self):
        title=f"WorldForge v{__version__}"
        if hasattr(self.editor.project.dataset, 'name'):
            title += f" — {self.editor.project.dataset.name}"
        workspace = getattr(self, 'geographies', {}).get(getattr(self, 'active_geography', None))
        if workspace and workspace.dataset:
            meta = workspace.dataset.metadata
            title = f'WorldForge v{__version__} — {meta.display_name} · {meta.year} [{meta.geographic_scope}]'
        if self.project_path:
            title+=f" — {self.project_path.name}"
        elif getattr(self,'container_path',None):
            title+=f" — {self.container_path.name}"
        active_frame = self.editor.active_frame if getattr(self.editor, 'timeline_enabled', False) else None
        if active_frame is not None:
            title += f" [{active_frame.date_text}]"
        if self.editor.dirty or any(ws.editor.dirty for key,ws in getattr(self,'geographies',{}).items() if key!=getattr(self,'active_geography',None)):
            title+=" *"
        self.setWindowTitle(title)

    def _refresh_timeline_dock(self):
        dock = getattr(self, 'timeline_dock', None)
        if dock is not None:
            try:
                dock.refresh()
            except RuntimeError:
                self.timeline_dock = None

    def _sync_timeline_dock_visibility(self):
        dock = getattr(self, 'timeline_dock', None)
        if dock is None:
            return
        try:
            if dock.is_playing:
                dock.stop_playback()
            dock.refresh()
            if self.editor.timeline_enabled:
                dock.show()
            else:
                dock.hide()
        except RuntimeError:
            self.timeline_dock = None

    def _prepare_before_frame_switch(self) -> bool:
        self.map_view.finish_stroke()
        if not self._is_editor_ready():
            return False
        if self._has_lore_unsaved_draft():
            return self._resolve_lore_drafts_before_save()
        return True

    def _stop_timeline_playback(self):
        dock = getattr(self, 'timeline_dock', None)
        if dock is not None:
            try:
                if dock.is_playing:
                    dock.stop_playback()
            except RuntimeError:
                self.timeline_dock = None

    def _refresh_frame_switch_ui(self):
        """切帧轻量刷新：仅刷新随时间节点变化的面板与状态，跳过不变的参考图/地区/显示绑定。"""
        ready = self._is_editor_ready()
        self.country_panel.refresh(self.editor, ready, len(self.map_view.selected_ids))
        if hasattr(self, 'city_dock'):
            self.city_dock.refresh(ready)
        if hasattr(self, 'faction_dock'):
            self.faction_dock.refresh(ready)
        self._refresh_title()
        self._refresh_lore_window()
        self._refresh_timeline_dock()

    def switch_to_timeline_frame(self, frame_id: str, *, from_playback: bool = False) -> bool:
        if not self._is_editor_ready() or not self.editor.timeline_enabled:
            return False
        if not from_playback and not self._prepare_before_frame_switch():
            return False
        if frame_id == self.editor.active_frame_id:
            return True
        faction_mode = self.map_view.display_mode == 'faction'
        event = self.editor.switch_timeline_frame(frame_id, faction_mode=faction_mode)
        self.map_view._timeline_switching = True
        try:
            if event.city_ids:
                self.map_view.city_overlay.change(event.city_ids)
            if event.feature_ids:
                self.map_view.refresh_features("ADM1", event.feature_ids, keep_fallback=True)
            self.map_view.sync_politics()
        finally:
            self.map_view._timeline_switching = False
        self._refresh_frame_switch_ui()
        layer = self.map_view.layers.get("ADM1")
        feature = layer.features.get(self.map_view.selected_id) if layer else None
        self._selection_changed(feature)
        if not from_playback and self.editor.active_frame is not None:
            self.statusBar().showMessage(f"已切换时间节点 · {self.editor.active_frame.date_text}", 3000)
        return True

    def export_timeline_animation(self):
        from .timeline_export import export_timeline_animation
        return export_timeline_animation(self)

    def open_timeline_frame_editor(self, *, initial_tab=0, initial_country_id=None):
        dock = getattr(self, 'timeline_dock', None)
        if dock is not None and self.editor.timeline_enabled:
            dock.open_edit_frame_dialog(initial_tab=initial_tab, initial_country_id=initial_country_id)

    def _refresh_lore_window(self):
        win = getattr(self, 'lore_window', None)
        if win is not None:
            try:
                win.refresh_from_host()
            except RuntimeError:
                self.lore_window = None
        card = getattr(self, 'country_card', None)
        if card is not None:
            try:
                card.refresh_from_host()
            except RuntimeError:
                self.country_card = None

    def open_country_card(self, country_id, global_pos=None):
        from .lore_ui import open_country_card
        return open_country_card(self, country_id, global_pos)

    def open_faction_card(self, faction_id, global_pos=None):
        from .lore_ui import open_faction_card
        return open_faction_card(self, faction_id, global_pos)

    def open_city_card(self, city_id, global_pos=None):
        from .lore_ui import open_city_card
        return open_city_card(self, city_id, global_pos)

    def _is_freehand_active(self):
        dlg = getattr(self, 'freehand_dialog', None)
        if dlg is not None:
            try:
                if dlg.isVisible():
                    return True
            except RuntimeError:
                pass
        return getattr(self, 'workspace_progress', None) is not None

    def _map_city_right_clicked(self, city_id, global_pos):
        if not self._is_editor_ready() or self.editor.stroke_active or self._is_freehand_active():
            return
        if city_id in self.editor.project.cities:
            self.open_city_card(city_id, global_pos)

    def _map_feature_right_clicked(self, feature, global_pos):
        if not self._is_editor_ready() or self.editor.stroke_active or self._is_freehand_active():
            return
        owner_id = self.editor.project.ownership.get(feature.feature_id) if feature is not None else None
        if owner_id and owner_id in self.editor.project.countries:
            self.open_country_card(owner_id, global_pos)
            return
        card = getattr(self, 'country_card', None)
        if card is not None:
            try:
                if card.isVisible():
                    card.hide()
            except RuntimeError:
                self.country_card = None
        if feature is None:
            self.statusBar().showMessage('该区域为海洋或地图外无归属区域', 2500)
        else:
            self.statusBar().showMessage(f'{feature.name} 当前暂无架空国家归属', 2500)

    def _country_panel_right_clicked(self, country_id, global_pos):
        if not self._is_editor_ready() or self.editor.stroke_active:
            return
        if country_id in self.editor.project.countries:
            self.open_country_card(country_id, global_pos)

    def open_lore_window(self, section='overview', target_id=None):
        from .lore_ui import open_lore
        return open_lore(self, section=section, target_id=target_id)

    def _open_current_country_lore(self):
        cid = self.editor.project.current_country_id
        if cid is not None and cid in self.editor.project.countries:
            self.open_lore_window('country', cid)

    def focus_country_on_map(self, country_id):
        if not self._is_editor_ready() or country_id not in self.editor.project.countries:
            return False
        self.map_view.finish_stroke()
        self._current_country_changed(country_id)
        layer = self.map_view.layers.get('ADM1')
        rects = []
        if layer:
            for fid, owner in self.editor.project.ownership.items():
                if owner == country_id:
                    for item in layer.items.get(fid, ()):
                        r = item.path().boundingRect()
                        if not r.isEmpty():
                            rects.append(r)
        if rects:
            # 防止跨日期变更线的零散飞地把视角拉到全世界：若总宽超 180°，取面积最大地块所在半球簇
            union = QRectF(rects[0])
            for r in rects[1:]:
                union = union.united(r)
            if union.width() > 180.0:
                anchor = max(rects, key=lambda r: r.width() * r.height())
                cluster = [r for r in rects if abs(r.center().x() - anchor.center().x()) <= 120.0]
                union = QRectF(cluster[0])
                for r in cluster[1:]:
                    union = union.united(r)
            pad_x = max(1.0, union.width() * 0.12)
            pad_y = max(0.8, union.height() * 0.12)
            v = self.map_view
            v.fitInView(union.adjusted(-pad_x, -pad_y, pad_x, pad_y), Qt.AspectRatioMode.KeepAspectRatio)
            v._zoom = v.lod.effective_scale()
            v.lod.scale_changed()
            v.political.update_labels()
            v.viewport().update()
        name = self.editor.project.display_country(country_id).name
        self.statusBar().showMessage(f'已选中并定位国家 · {name}' if rects else f'已选中当前国家 · {name}（尚无领土）', 4000)
        return True

    def focus_city_on_map(self, city_id):
        if not self._is_editor_ready() or city_id not in self.editor.project.cities:
            return False
        self.map_view.finish_stroke()
        city = self.editor.project.cities[city_id]
        v = self.map_view
        v.city_overlay.change(select=True, key=city_id)
        target = max(v._zoom, min(40.0, v._zoom * 55.0 / max(0.01, v.transform().m11())))
        v.scale(target / v._zoom, target / v._zoom)
        v._zoom = target
        v.centerOn(city.lon, -city.lat)
        v.lod.scale_changed()
        v.political.update_labels()
        v.viewport().update()
        self.statusBar().showMessage(f'已定位城市 · {city.name} ({city.lon:.4f}°, {city.lat:.4f}°)', 4000)
        return True

    def _apply_edit(self,event):
        if event.timeline_meta_only:
            # 仅修改时间节点元信息/刻度或启停空改动，严禁触发地图几何、瓦片缓存或国名/城市重排
            ready = self._is_editor_ready()
            self.undo_action.setEnabled(ready and self.editor.can_undo)
            self.redo_action.setEnabled(ready and self.editor.can_redo)
            self._refresh_title()
            self._refresh_lore_window()
            self._refresh_timeline_dock()
            return
        if event.lore_only:
            # 世界观文本/档案变更严禁触发地图几何、瓦片缓存或国名/城市重排
            ready = self._is_editor_ready()
            self.undo_action.setEnabled(ready and self.editor.can_undo)
            self.redo_action.setEnabled(ready and self.editor.can_redo)
            self._refresh_title()
            self._refresh_lore_window()
            self._refresh_timeline_dock()
            return
        if event.art_only:
            ready = self._is_editor_ready()
            self.country_panel.refresh(self.editor,ready,len(self.map_view.selected_ids))
            if hasattr(self, 'faction_dock'):
                self.faction_dock.refresh(ready)
            self.undo_action.setEnabled(ready and self.editor.can_undo)
            self.redo_action.setEnabled(ready and self.editor.can_redo)
            self._refresh_title()
            self._refresh_lore_window()
            self._refresh_timeline_dock()
            return
        if event.city_ids:
            self.map_view.city_overlay.change(event.city_ids)
        if event.cities_only:
            # Do not call region/LOD sync for a marker or a city name.
            ready = self._is_editor_ready()
            self.undo_action.setEnabled(ready and self.editor.can_undo)
            self.redo_action.setEnabled(ready and self.editor.can_redo)
            self._refresh_title()
            self.city_dock.refresh(ready)
            self._refresh_lore_window()
            self._refresh_timeline_dock()
            return
        if (not event.feature_ids and not event.geometry_changed
                and not event.city_ids and event.switch_to_frame_id is None):
            # 仅修改了非当前活动帧的归属/阵营/覆写（如同步后续帧），当前画面像素零变更
            self._refresh_editor_ui()
            return
        if event.switch_to_frame_id is not None and not event.geometry_changed:
            if event.feature_ids:
                self.map_view.refresh_features("ADM1", event.feature_ids)
            self.map_view.sync_politics()
            self._refresh_editor_ui()
            layer = self.map_view.layers.get("ADM1")
            feature = layer.features.get(self.map_view.selected_id) if layer else None
            self._selection_changed(feature)
            if self.editor.active_frame is not None:
                self.statusBar().showMessage(f"已自动定位到时间节点 · {self.editor.active_frame.date_text}", 3500)
            return
        self.map_view.refresh_features("ADM1",event.feature_ids)
        self.map_view.set_political_project(self.editor.project)
        self._refresh_editor_ui()
        layer=self.map_view.layers.get("ADM1")
        feature=layer.features.get(self.map_view.selected_id) if layer else None
        self._selection_changed(feature)

    def _replace_editor(self,editor):
        dock = getattr(self, 'timeline_dock', None)
        if dock is not None and dock.is_playing:
            dock.stop_playback()
        self.map_view.cancel_stroke()
        affected=set(self.editor.project.ownership)|set(editor.project.ownership)
        self.editor=editor
        self.map_view.layers["ADM1"].style=TerritoryStyle(editor)
        self.map_view.layers["ADM1"].style.faction_mode = self.map_view.display_mode == 'faction'
        self._apply_edit(Change(frozenset(affected),True))
        self._sync_timeline_dock_visibility()

    def create_country(self,name,color):
        if not self._is_editor_ready():
            raise ValueError("请等待ADM1加载完成")
        country_id,event=self.editor.create_country(name,color)
        self._apply_edit(event)
        return country_id

    def _create_country_dialog(self):
        from .emblem_ui import edit_identity
        edit_identity(self)

    def _edit_country_dialog(self):
        from .emblem_ui import edit_identity
        key = self.editor.project.current_country_id
        if key is not None:
            edit_identity(self, key)

    def _current_country_changed(self,country_id):
        self.map_view.cancel_stroke()
        self.editor.set_current(country_id)
        self._refresh_editor_ui()

    def _tool_changed(self):
        self.map_view.set_tool(self.country_panel.mode.currentData())
        if hasattr(self,'city_dock'):
            self.city_dock.tool_changed()
        self._refresh_editor_ui()

    def _start_stroke(self,tool):
        owner=self.editor.project.current_country_id if tool=="brush" else None
        if not self._is_editor_ready() or tool=="brush" and owner is None:
            self.map_view.cancel_stroke()
            self.statusBar().showMessage("请等待地图加载完成，并在使用画笔前选择国家")
            return
        self.editor.begin_stroke(owner)
        self.map_view._stroke_active = True
        self._refresh_editor_ui()

    def _paint_feature(self,feature):
        if self.editor.stroke_active:
            affected = set()
            for fid in self.map_view.edit_members(feature.feature_id):
                affected.update(self.editor.paint(fid).feature_ids)
            if affected:
                self.map_view.preview_stroke_features(affected)

    def _end_stroke(self):
        self.map_view._stroke_active = False
        self.map_view.clear_stroke_preview()
        if self.editor.stroke_active:
            self._apply_edit(self.editor.commit_stroke())

    def _cancel_stroke(self):
        self.map_view._stroke_active = False
        self.map_view.clear_stroke_preview()
        if self.editor.stroke_active:
            self._apply_edit(self.editor.cancel_stroke())

    def assign_selected(self):
        self.map_view.finish_stroke()
        owner=self.editor.project.current_country_id
        if not self._is_editor_ready() or owner is None:
            self.statusBar().showMessage("请先选择当前编辑国家")
            return False
        self._apply_edit(self.editor.assign_many(set().union(*(self.map_view.edit_members(fid) for fid in self.map_view.selected_ids)),owner))
        return True

    def clear_selected(self):
        self.map_view.finish_stroke()
        if not self._is_editor_ready():
            return False
        self._apply_edit(self.editor.assign_many(set().union(*(self.map_view.edit_members(fid) for fid in self.map_view.selected_ids)),None))
        return True

    def delete_current_country(self):
        self.map_view.cancel_stroke()
        current=self.editor.project.countries.get(self.editor.project.current_country_id)
        if current is None or not self._is_editor_ready():
            return False
        count=self.editor.project.counts()[current.country_id]
        prompt = f"删除“{current.name}”？其 {count} 个行政区将恢复无归属。此操作可整项撤销。"
        if self.editor.timeline_enabled:
            frame_cnt = self.editor.country_frame_count(current.country_id)
            if frame_cnt > 1 or len(self.editor.project.timeline.frames) > 1:
                prompt = (
                    f"彻底删除国家“{current.name}”？\n"
                    f"该国在时间轴的 {frame_cnt} 个时间节点中拥有记录，删除将同步清理所有节点的领土、阵营、首都、年代覆写及世界观档案（可整项撤销）。\n\n"
                    f"提示：若仅表示该国在当前年份灭亡或尚未建国，请直接清空本年份领土，无需删除国家。"
                )
        answer=QMessageBox.question(self,"删除架空国家",prompt,
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if answer!=QMessageBox.StandardButton.Yes:
            return False
        self._apply_edit(self.editor.delete_country(current.country_id))
        return True

    def _has_lore_unsaved_draft(self):
        win = getattr(self, 'lore_window', None)
        if win is None:
            return False
        try:
            return bool(win.has_unsaved_draft())
        except RuntimeError:
            self.lore_window = None
            return False

    def _resolve_lore_drafts_before_save(self):
        win = getattr(self, 'lore_window', None)
        if win is None:
            return True
        try:
            return bool(win.resolve_unsaved_drafts_for_save(parent=self))
        except RuntimeError:
            self.lore_window = None
            return True

    def _confirm_unsaved(self):
        had_draft = self._has_lore_unsaved_draft()
        if had_draft and not self._resolve_lore_drafts_before_save():
            return False
        if not self.editor.dirty:
            return True
        answer=QMessageBox.question(self,"未保存的项目","当前项目有未保存的修改，是否保存？",
            QMessageBox.StandardButton.Save|QMessageBox.StandardButton.Discard|QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel)
        if answer==QMessageBox.StandardButton.Save:
            return self.save_project(_drafts_checked=had_draft)
        return answer==QMessageBox.StandardButton.Discard

    def new_project(self):
        self._stop_timeline_playback()
        self.map_view.finish_stroke()
        if not self._is_editor_ready() or not self._confirm_unsaved():
            return False
        editor=Editor(Project(self.editor.project.dataset, geography_metadata=self.editor.project.geography_metadata,
                              custom_features=self.editor.project.custom_features),self.editor.feature_ids)
        self.project_path=None
        self._file_token=None
        self._replace_editor(editor)
        self.country_panel.mode.setCurrentIndex(0)
        return True

    def _bind_project_geography(self, project):
        workspace = getattr(self, 'geographies', {}).get(getattr(self, 'active_geography', None))
        metadata = workspace.dataset.metadata if workspace and workspace.dataset else None
        if project.geography_metadata is not None and project.geography_metadata != metadata:
            raise ProjectError('存档的范围、层级、父子关系或编辑声明与当前数据集不同；不会混用')
        # Legacy schema 2 has already passed exact dependency and ID checks.
        project.geography_metadata = metadata
        return project

    def open_project(self,path=None):
        self._stop_timeline_playback()
        self.map_view.finish_stroke()
        if not self._is_editor_ready():
            return False
        if path is None:
            name,_=QFileDialog.getOpenFileName(self,"打开WorldForge项目","","WorldForge JSON (*.json);;备份 (*.bak)")
            if not name:
                return False
            path=Path(name)
        path=Path(path).resolve()
        try:
            preview,_=read_project(path,None,None)
            if preview.custom_features is not None:
                return self.open_custom_project(path)
            project,token=read_project(path,self.editor.project.dataset,self.editor.feature_ids)
            project=self._bind_project_geography(project)
        except ProjectError as exc:
            QMessageBox.critical(self,"项目读取失败",str(exc)+'\n历史项目须先加载对应数据集清单并切换到该工作区；缺失数据时不会丢弃原有归属。')
            return False
        if not self._confirm_unsaved():
            return False
        # Saving from the prompt may have changed this very file. Re-read it
        # before committing a replacement editor or retaining its file token.
        try:
            project,token=read_project(path,self.editor.project.dataset,self.editor.feature_ids)
            project=self._bind_project_geography(project)
        except ProjectError as exc:
            QMessageBox.critical(self,"项目读取失败",str(exc))
            return False
        self.project_path=path if path.suffix.lower()==".json" else None
        self._file_token=token if self.project_path else None
        editor=Editor(project,self.editor.feature_ids)
        if self.project_path is None:
            editor.mark_unsaved()
        self._replace_editor(editor)
        self.country_panel.mode.setCurrentIndex(0)
        if self.project_path is None:
            self.statusBar().showMessage("备份已恢复；请另存为新的JSON项目")
        return True

    def save_project(self,path=None,*,save_as=False,_drafts_checked=False):
        self._stop_timeline_playback()
        self.map_view.finish_stroke()
        if not self._is_editor_ready():
            return False
        if not _drafts_checked and not self._resolve_lore_drafts_before_save():
            return False
        if path is None and self.project_path and not save_as:
            path=self.project_path
        if path is None:
            name,_=QFileDialog.getSaveFileName(self,"保存WorldForge项目",
                str(self.project_path or documents()/"worldforge-project.json"),"WorldForge JSON (*.json)",
                options=QFileDialog.Option.DontConfirmOverwrite)
            if not name:
                return False
            path=Path(name)
        path=Path(path)
        if not path.suffix:
            path=path.with_suffix(".json")
        path=path.resolve()
        if {path,path.with_name(path.name+".bak")} & self._protected_paths:
            QMessageBox.critical(self,"无法保存","不能覆盖原始地图数据，请选择其他JSON路径")
            return False
        same=self.project_path is not None and path==self.project_path
        overwrite=False
        if path.exists() and not same:
            answer=QMessageBox.question(self,"确认覆盖",f"{path.name} 已存在。覆盖前将保留 .bak 备份。是否继续？",
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
            if answer!=QMessageBox.StandardButton.Yes:
                return False
            overwrite=True
        try:
            token=write_project(path,self.editor.project,expected_token=self._file_token if same else None,overwrite=overwrite)
        except ProjectError as exc:
            QMessageBox.critical(self,"项目保存失败",str(exc))
            return False
        self.project_path=path
        self._file_token=token
        self.editor.mark_saved()
        self._refresh_editor_ui()
        self.statusBar().showMessage(f"项目已保存：{path.name}")
        return True
