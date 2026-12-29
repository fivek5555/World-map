"""Cities and gazetteer tools hosted by the existing unified editor."""
from PySide6.QtCore import Qt, QPointF
from PySide6.QtWidgets import (QDockWidget, QWidget, QVBoxLayout, QGridLayout,
    QPushButton, QComboBox, QListWidget, QListWidgetItem, QLineEdit, QLabel,
    QInputDialog, QMessageBox)

from .places import catalogue

ROLE = Qt.ItemDataRole.UserRole


class CityDock(QDockWidget):
    def __init__(self, host):
        super().__init__('城市',host)
        self.host = host
        self.view = host.map_view
        self.overlay = self.view.city_overlay
        self.setObjectName('cities')
        self.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.setMinimumWidth(250)
        self.setMaximumWidth(330)
        self.pending = None
        self.editor = None
        self.book = None
        self.snapshot = None
        body = QWidget()
        self.setWidget(body)
        col = QVBoxLayout(body)
        self.scope = QComboBox()
        for title,key in [('项目 · 全部城市','all'),('项目 · 首都','capital'),
                          ('项目 · 重要城市','important'),('项目 · 普通城市','city'),
                          ('现实城市底库 · Natural Earth','places')]:
            self.scope.addItem(title,key)
        self.search = QLineEdit()
        self.search.setPlaceholderText('搜索城市名、原名或所属国家')
        self.search.setClearButtonEnabled(True)
        self.summary = QLabel()
        self.rows = QListWidget()
        self.rows.setUniformItemSizes(True)
        self.rows.setToolTip('双击定位到地图，右键项目城市查看城市情报卡片。现实城市需加入项目后才会保存。')
        self.rows.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.rows.customContextMenuRequested.connect(self._on_city_context_menu)
        self.info = QLabel()
        self.hint = QLabel()
        for label in (self.summary,self.info,self.hint):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
        for child in (self.scope,self.search,self.summary,self.rows,self.info):
            col.addWidget(child)
        self.more = QPushButton('显示更多')
        self.more.clicked.connect(self.load_more)
        col.addWidget(self.more)
        grid = QGridLayout()
        col.addLayout(grid)
        self.buttons = {}
        for i,(key,text) in enumerate([('new','新建城市'),('add','加入项目'),('move','移动位置'),
                ('rename','重命名'),('rank','设为重要'),('capital','设为首都'),
                ('locate','地图定位'),('delete','删除城市')]):
            button = QPushButton(text)
            self.buttons[key] = button
            grid.addWidget(button,i//2,i%2)
            button.clicked.connect(lambda checked=False,k=key:self.run(k))
        lore_btn = QPushButton('城市档案')
        lore_btn.setToolTip('打开当前项目城市的世界观档案（仅支持已加入项目的城市）')
        self.buttons['lore'] = lore_btn
        grid.addWidget(lore_btn,4,0,1,2)
        lore_btn.clicked.connect(lambda checked=False:self.run('lore'))
        col.addWidget(self.hint)
        self.scope.currentIndexChanged.connect(self.rebuild)
        self.search.textChanged.connect(self.rebuild)
        self.rows.currentRowChanged.connect(self.details)
        self.rows.itemDoubleClicked.connect(lambda item:self.run('locate'))
        self.visibilityChanged.connect(self.visibility)
        self.view.city_clicked.connect(self.click)
        self.view.city_cancelled.connect(self.cancel)
        body.setEnabled(False)
        self.cancel()

    def load_catalogue(self):
        if self.book is None:
            try:
                self.overlay.catalogue = self.book = catalogue()
            except (ValueError,OSError) as exc:
                self.hint.setText('底库不可用，请修复安装。仍可自建城市。')
                self.hint.setToolTip(str(exc))
                return
            self.overlay.invalidate()

    def visibility(self,visible):
        if visible:
            self.refresh(self.host._is_editor_ready(),force=True)

    def refresh(self, ready, force=False):
        ed = self.host.editor
        self.widget().setEnabled(ready and not ed.stroke_active)
        if ed is not self.editor:
            self.editor = ed
            self.snapshot = None
            self.cancel()
            self.scope.blockSignals(True)
            self.scope.setCurrentIndex(0)
            self.scope.blockSignals(False)
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
        if not ready or ed.stroke_active or not self.isVisible():
            return
        p = ed.project
        signature = (p.timeline.active_frame_id,
                     tuple((c,ed.city_owner(c.city_id)) for c in p.cities.values()),
                     tuple(p.capitals.items()),
                     tuple((k,p.display_country(k).name) for k in p.countries))
        if force or self.snapshot!=signature:
            self.snapshot = signature
            self.rebuild()
        else:
            self.details()

    def cancel(self):
        self.pending = None
        self.hint.setText('城市工具下点选蓝点查看底库城市，点空白处新建。中键平移，Esc 取消。')

    def tool_changed(self):
        self.cancel()
        if self.view.tool == 'city':
            self.show()
            self.raise_()
            self.load_catalogue()
            if not self.overlay.markers:
                self.hint.setText('城市标记已隐藏。请在「图层」中开启，或使用搜索定位。')

    def activate_tool(self):
        self.host._close_freehand()
        mode = self.host.country_panel.mode
        if mode.currentData()=='city' and self.view.tool!='city':
            self.view.set_tool('city')
        if mode.currentData()!='city':
            mode.setCurrentIndex(mode.findData('city'))
        else:
            self.tool_changed()

    def current_key(self):
        item = self.rows.currentItem()
        return item.data(ROLE) if item else None

    def _on_city_context_menu(self, pos):
        item = self.rows.itemAt(pos)
        if item is None or not self.host._is_editor_ready() or self.host.editor.stroke_active:
            return
        cid = item.data(ROLE)
        if cid in self.host.editor.project.cities:
            self.host.open_city_card(cid, self.rows.viewport().mapToGlobal(pos))
        elif cid:
            self.host.statusBar().showMessage('该现实底库城市尚未加入项目，加入项目后可查看城市情报卡片', 2800)

    def current(self):
        key = self.current_key()
        return self.host.editor.project.cities.get(key) or (self.book.by_id.get(key) if self.book else None)

    def feature(self,lon,lat):
        f = self.view.feature_at(QPointF(lon,-lat),include_hidden=True)
        return f.feature_id if f else None

    def load_more(self):
        self.rebuild(limit=self.rows.count()+150)

    def rebuild(self,*_,prefer=None,limit=150):
        ed = self.host.editor
        p = ed.project
        key = prefer or self.current_key()
        scope = self.scope.currentData()
        q = ' '.join(self.search.text().casefold().split())
        caps = set(p.capitals.values())
        entries = []
        if scope=='places':
            self.load_catalogue()
            for cid,place in (self.book.by_id.items() if self.book else ()):
                if q and q not in self.book.search[cid]:
                    continue
                prefix = '✓ ' if cid in p.cities else ''
                entries.append((cid,prefix+place.name+' · 底库 '+place.region))
        else:
            if any(k.startswith('ne:') for k in p.cities):
                self.load_catalogue()
            for cid,c in p.cities.items():
                owner_id = ed.city_owner(cid)
                owner = p.display_country(owner_id) if owner_id in p.countries else None
                country = owner.name if owner else '未归属'
                kind = 'capital' if cid in caps else 'important' if c.importance else 'city'
                if scope not in ('all',kind):
                    continue
                names = self.book.search.get(cid,'') if self.book else ''
                if q and q not in (c.name+' '+country+' '+names).casefold():
                    continue
                entries.append((cid,{'capital':'★ ','important':'● ','city':'○ '}[kind]+c.name+' · '+country))
        self.rows.blockSignals(True)
        self.rows.clear()
        selected = -1
        for i,(cid,text) in enumerate(entries):
            if i>=limit and cid!=key:
                continue
            item = QListWidgetItem(text)
            item.setData(ROLE,cid)
            item.setToolTip(text)
            self.rows.addItem(item)
            if cid==key:
                selected=self.rows.count()-1
        self.rows.setCurrentRow(selected)
        self.rows.blockSignals(False)
        self.summary.setText(f'共 {len(entries)} 座 · 双击定位' if entries else
                             ('无匹配城市' if q or scope!='all' else '切换至现实城市底库，或直接新建城市'))
        self.more.setVisible(len(entries)>self.rows.count())
        self.details()

    def details(self,*_):
        ed = self.host.editor
        p = ed.project
        key = self.current_key()
        c = self.current()
        saved = key in p.cities
        for k in ('move','rename','delete','lore'):
            self.buttons[k].setEnabled(saved)
        self.buttons['add'].setEnabled(bool(c and not saved))
        self.buttons['locate'].setEnabled(bool(c))
        self.buttons['rank'].setEnabled(bool(c))
        self.buttons['rank'].setText('改为普通' if saved and c.importance else '设为重要')
        self.buttons['capital'].setEnabled(False)
        self.buttons['capital'].setText('设为首都')
        if self.view.tool=='city' and self.overlay.selected!=key:
            self.overlay.change(select=True,key=key)
        if not c:
            self.info.setText('选择城市查看归属和坐标')
            return
        fid = c.feature_id if saved else self.feature(c.lon,c.lat)
        owner = p.ownership.get(fid)
        self.buttons['capital'].setEnabled(bool(owner))
        is_cap = bool(owner and p.capitals.get(owner)==key)
        if is_cap:
            self.buttons['capital'].setText('取消首都')
        country = p.display_country(owner).name if owner in p.countries else ('未归属' if fid else '未落在地块内')
        status = ('重要' if c.importance else '普通') if saved else '未加入'
        lines = [f'{c.name} · {country}', ('首都 · ' if is_cap else '')+status+
                 f'   {c.lon:.4f}°, {c.lat:.4f}°']
        place = self.book.by_id.get(key) if self.book else None
        if place:
            lines.append(f'原名 {place.original} · 规模级 {place.rank}'+(' · 现实首都' if place.capital else ''))
        self.info.setText('\n'.join(lines))

    def select_key(self,key):
        self.scope.blockSignals(True)
        self.scope.setCurrentIndex(0 if key in self.host.editor.project.cities else self.scope.findData('places'))
        self.scope.blockSignals(False)
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.rebuild(prefer=key)
        if self.rows.currentItem():
            self.rows.scrollToItem(self.rows.currentItem())

    def run(self,action):
        if not self.host._is_editor_ready():
            return
        self.view.finish_stroke()
        ed = self.host.editor
        p = ed.project
        key,c = self.current_key(),self.current()
        self.cancel()
        if action in ('new','move'):
            self.activate_tool()
            self.pending = (action,key)
            self.hint.setText(('移动“'+c.name+'”' if action=='move' else '新建城市')+'，请点击地图指定位置，Esc 取消。')
            return
        if not c:
            return
        if action=='lore':
            if key in p.cities:
                self.host.open_lore_window('city', key)
            return
        if action=='locate':
            self.activate_tool()
            self.overlay.change(select=True,key=key)
            v = self.view
            target = max(v._zoom,min(40.,v._zoom*55/max(.01,v.transform().m11())))
            v.scale(target/v._zoom,target/v._zoom)
            v._zoom = target
            v.centerOn(c.lon,-c.lat)
            v.political.update_labels()
            v.viewport().update()
            return
        try:
            saved = key in p.cities
            fid = c.feature_id if saved else self.feature(c.lon,c.lat)
            owner = p.ownership.get(fid)
            if action=='capital' and owner:
                old = p.capitals.get(owner)
                if old and old!=key and not self.confirm(f'将{p.display_country(owner).name}的首都从{p.cities[old].name}迁到{c.name}？'):
                    return
            if not saved:
                key,event = ed.create_city(c.name,c.lon,c.lat,fid,city_id=key,
                                            importance=int(action=='rank'),capital=action=='capital')
            elif action=='rename':
                name,ok = QInputDialog.getText(self,'重命名城市','项目中的名称',text=c.name)
                if not ok:
                    return
                event = ed.update_city(key,name=name)
            elif action=='rank':
                event = ed.update_city(key,importance=1-c.importance)
            elif action=='capital':
                event = ed.set_capital(owner,None if p.capitals.get(owner)==key else key)
            elif action=='delete':
                if not self.confirm(f'从项目删除“{c.name}”及其首都关联？'):
                    return
                event = ed.delete_city(key)
                key = None
            else:
                return
            self.host._apply_edit(event)
            if key:
                self.select_key(key)
        except (KeyError,ValueError) as exc:
            QMessageBox.warning(self,'城市操作失败',str(exc))

    def confirm(self,text):
        return QMessageBox.question(self,'城市',text,QMessageBox.StandardButton.Yes |
            QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes

    def click(self,point):
        if not self.host._is_editor_ready():
            return
        self.show()
        self.raise_()
        if not self.pending:
            hit = self.overlay.hit(point)
            if hit:
                self.select_key(hit)
                return
        pos = self.view.viewportTransform().inverted()[0].map(point)
        lon,lat = pos.x(),-pos.y()
        if abs(lon)>180 or abs(lat)>90:
            self.hint.setText('请在世界地图范围内点击。')
            return
        ed = self.host.editor
        action,key = self.pending or ('new',None)
        self.cancel()
        fid = self.feature(lon,lat)
        try:
            if action=='move':
                if key not in ed.project.cities:
                    return
                event = ed.update_city(key,position=(lon,lat,fid))
            else:
                name,ok = QInputDialog.getText(self,'新建城市','城市名称')
                if not ok:
                    return
                key,event = ed.create_city(name,lon,lat,fid)
            self.host._apply_edit(event)
            self.select_key(key)
        except ValueError as exc:
            QMessageBox.warning(self,'城市操作失败',str(exc))
