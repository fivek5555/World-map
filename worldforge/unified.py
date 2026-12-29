"""One modern editor, including schema 7 and migrated dual-state projects."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from PySide6.QtWidgets import QInputDialog, QMessageBox
from .geography_ui import GeographyWorkspace
from .project import Editor, Project, TerritoryStyle
from .regions import validate_regions
from .storage import ProjectError, load_project
from .workspace_container import decode


def check_source(window, project):
    features, ref = window.modern_source
    if project.cow:
        if project.cow.reference != ref or project.cow.by_id.keys() != {f.feature_id for f in features}:
            raise ProjectError("手绘底图指纹或稳定 ID 与当前地图不符，请重新定位基础数据。")
    else:
        ids = {f.feature_id for f in features}
        if project.dataset != ref or not project.ownership.keys() <= ids or project.geography_metadata:
            raise ProjectError("普通地图底图指纹、范围或地块 ID 不符。")
        if any(c.feature_id is not None and c.feature_id not in ids for c in project.cities.values()):
            raise ProjectError('城市引用了当前底图不存在的地块')
        validate_regions(project.regions.values(), ref, ids)


def differences(normal, cut):
    def regions(p):
        return {k:replace(v,dataset_id="") for k,v in p.regions.items()}
    def count(a,b):
        return sum(a.get(k)!=b.get(k) for k in a.keys() | b.keys())
    return {
        "阵营":count(normal.factions,cut.factions),
        "城市":count(normal.cities,cut.cities),
        "首都":count(normal.capitals,cut.capitals),
        "国家":count(normal.countries,cut.countries),
        "归属":count(normal.ownership,cut.ownership),
        "地区":count(regions(normal),regions(cut)),
        "地块增删":len(cut.cow.by_id.keys() ^ {f.feature_id for f in cut.custom_features}),
        "参考图与配准":int(normal.reference_layers!=cut.reference_layers),
        "地图显示与作品":int(normal.display!=cut.display or normal.works!=cut.works),
        "世界观档案":int(normal.lore!=cut.lore),
        "时间轴":int(normal.timeline!=cut.timeline),
        "当前国家":int(normal.current_country_id!=cut.current_country_id),
        "图层可见性":int(normal.context_visibility!=cut.context_visibility),
    }


def choose(window, states):
    normal = states.get("modern")
    cuts = [p for p in states.values() if p.cow]
    if normal is None or len(states)!=2 or len(cuts)!=1:
        raise ProjectError("容器含其他独立数据集，不能自动收敛。请在原版本分别另存。")
    cut = cuts[0]
    if states.get(cut.dataset.dataset_id) is not cut:
        raise ProjectError("手绘工作区标识不一致")
    check_source(window,normal)
    check_source(window,cut)
    diff = differences(normal,cut)
    if not any(diff.values()):
        return cut
    items = [f"{name}（{len(p.countries)} 国、{len(p.ownership)} 项归属、{len(p.regions)} 个地区）"
             for name,p in (("普通地图",normal),("含手绘切割的地图",cut))]
    label = "差异项数："+"，".join(f"{k} {v}" for k,v in diff.items() if v)
    value, ok = QInputDialog.getItem(window,"选择继续编辑的状态",
        label+"\n仅打开所选状态。原容器保持不变，结果必须另存。",items,0,False)
    return (normal if value==items[0] else cut) if ok else None


class UnifiedMixin:
    def install_unified(self, editor, path=None, token=None):
        self._close_freehand()
        if editor.project.cow:
            self._protected_paths.add(Path(editor.project.cow.path).resolve())
        v = self.map_view
        v.cancel_selection()
        project = editor.project
        features = project.custom_features if project.cow else self.modern_source[0]
        self.editor = editor
        self.project_path, self._file_token = path, token
        self.container_path = self.container_token = None
        self.geographies["modern"] = GeographyWorkspace(features, editor, path, token, enabled=True)
        self.active_geography = "modern"
        self.history_context = False
        self.geography_selector.blockSignals(True)
        self.geography_selector.setCurrentIndex(self.geography_selector.findData("modern"))
        self.geography_selector.blockSignals(False)
        v.add_layer("ADM1",features,TerritoryStyle(editor))
        v.set_political_project(project)
        self.country_panel.mode.setCurrentIndex(0)
        self._refresh_editor_ui()
        self._sync_timeline_dock_visibility()
        self._update_geography_info()
        self._selection_changed(None)

    def new_project(self):
        if getattr(self,"active_geography",None)!="modern" or not self.editor.project.cow:
            return super().new_project()
        self.map_view.finish_stroke()
        if not self._confirm_unsaved():
            return False
        features,ref = self.modern_source
        self.install_unified(Editor(Project(ref),(f.feature_id for f in features)))
        return True

    def open_unified(self,path,container,*,source=None):
        path = Path(path).resolve()
        self.map_view.finish_stroke()
        try:
            if container:
                raw = path.read_bytes()
                states = decode(raw,source=source)[0]
                if not any(p.cow for p in states.values()):
                    if source:
                        raise ProjectError('容器中没有 schema 7 项目')
                    from .container_ui import open_container
                    return open_container(self,path)
                project = choose(self,states)
                if project is None:
                    return False
                project.reference_layers = [replace(l,image_path=str((path.parent/l.image_path).resolve()))
                                            for l in project.reference_layers]
                token = sha256(raw).hexdigest()
            else:
                project,token = load_project(path,None,None)
                if not project.cow and (project.custom_features is not None or hasattr(project.dataset,"dataset_id")):
                    return super().open_project(path)
                check_source(self,project)
            if self.active_geography!='modern':
                previous=self.geographies.get('modern')
                if previous and previous.editor.dirty:
                    raise ProjectError('现代地图有未保存修改，请先切回现代地图处理。')
                self._remember_geography()
            if not self._confirm_unsaved():
                return False
            current_token=sha256(path.read_bytes()).hexdigest()
            if current_token!=token:
                if path == self.project_path and current_token == self._file_token:
                    return self.open_project(path)
                raise ProjectError("读取期间文件发生变化，请重新打开。")
            features = project.custom_features if project.cow else self.modern_source[0]
            editor = Editor(project,(f.feature_id for f in features))
            migrate = container or path.suffix.lower()!=".json"
            if container:
                self._protected_paths.update((path,path.with_name(path.name+".bak")))
            if migrate:
                editor.mark_unsaved()
            self.install_unified(editor,None if migrate else path,None if migrate else token)
            if migrate:
                self.statusBar().showMessage("已恢复单份地图，请另存为新项目。原文件受保护。")
            return True
        except (ValueError,OSError) as exc:
            QMessageBox.critical(self,"项目读取失败",str(exc)+"\n基础文件缺失时请使用高级工具中的重新定位。")
            return False
