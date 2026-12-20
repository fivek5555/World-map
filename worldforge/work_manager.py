"""Lazy project gallery. A record contains IDs and parameters, never a rendered map."""
from copy import deepcopy
from uuid import uuid4
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QTreeWidget,QTreeWidgetItem,
    QLabel,QPushButton,QInputDialog,QMessageBox,QHeaderView)
from .atlas import source_rect
from .atlas_ui import open_layout
from .work_settings import dirty, restore
from .presentation import text


class Gallery(QDialog):
    def __init__(self,host):
        super().__init__(host)
        self.host = host
        self.records = host.editor.project.works
        self.setWindowTitle('地图作品')
        self.resize(925,475)
        layout = QVBoxLayout(self)
        intro = QLabel('同一项目 · 多套作品     作品共用当前领土、名称、城市和旗帜。保存配置后，请保存项目。')
        layout.addWidget(intro)
        self.listing = QTreeWidget()
        self.listing.setHeaderLabels(['作品名称','模式','主题','取景范围','长边'])
        self.listing.setRootIsDecorated(False)
        self.listing.setAlternatingRowColors(True)
        h = self.listing.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0,QHeaderView.Stretch)
        for i in range(1,5):
            h.setSectionResizeMode(i,QHeaderView.ResizeToContents)
        self.listing.itemDoubleClicked.connect(lambda *_:self.edit())
        layout.addWidget(self.listing)
        self.empty = QLabel('使用当前地图新建第一套作品。可在主地图选择政治或阵营模式并调整主题。')
        layout.addWidget(self.empty)
        self.controls = []
        def row(items):
            bar = QHBoxLayout()
            layout.addLayout(bar)
            for label,handler in items:
                btn = QPushButton(label)
                btn.setAutoDefault(False)
                btn.clicked.connect(lambda checked=False,fn=handler:fn())
                if label not in ('新建作品','关闭'):
                    self.controls.append(btn)
                bar.addWidget(btn)
            bar.addStretch()
        row([('新建作品',lambda:self.edit(new=True)),('重命名',self.rename),
             ('复制',self.duplicate),('删除',self.remove)])
        row([('预览 / 编辑',self.edit),('用当前地图样式编辑',lambda:self.edit(current=True)),
             ('应用配置到地图',self.apply),('导出作品 PNG…',lambda:self.edit(direct=True)),('关闭',self.accept)])
        self.reload()

    def key(self):
        item = self.listing.currentItem()
        return item.data(0,Qt.UserRole) if item else None

    def reload(self,selected=None):
        self.listing.clear()
        self.empty.setVisible(not self.records)
        for btn in self.controls:
            btn.setEnabled(bool(self.records))
        for k,r in self.records.items():
            d,l = r['display'],r['layout']
            w,e,s,n = l['bounds']
            extent = '全世界' if l['scope']=='world' else f'{w:g}° 至 {e:g}°  /  {s:g}° 至 {n:g}°'
            mode = {'political':'政治','faction':'阵营','automatic':'自动'}[d['mode']]
            item = QTreeWidgetItem([r['name'],mode,d['theme']['name'],extent,str(l['width'])+' px'])
            item.setData(0,Qt.UserRole,k)
            self.listing.addTopLevelItem(item)
            if k==selected or not self.listing.currentItem():
                self.listing.setCurrentItem(item)

    def edit(self,new=False,current=False,direct=False):
        key = None if new else self.key()
        saved = open_layout(self.host,key=key,parent=self,direct=direct,use_current=current)
        self.reload(saved or key)

    def rename(self):
        k = self.key()
        value,ok = QInputDialog.getText(self,'重命名','作品名称',text=self.records[k]['name'])
        if not ok:
            return
        if not text(value) or not value.strip():
            QMessageBox.warning(self,'作品名称','请填写 1 至 180 个可显示字符')
            return
        self.records[k]['name'] = value.strip()
        dirty(self.host)
        self.reload(k)

    def duplicate(self):
        if len(self.records)>=256:
            QMessageBox.warning(self,'复制','每个项目最多保存 256 套作品')
            return
        k = uuid4().hex
        record = deepcopy(self.records[self.key()])
        record['name'] = record['name'][:175]+' · 副本'
        self.records[k] = record
        dirty(self.host)
        self.reload(k)

    def remove(self):
        k = self.key()
        if QMessageBox.question(self,'删除作品','仅删除这套排版配置？地图和已导出的 PNG 将保留。',
                                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
            del self.records[k]
            dirty(self.host)
            self.reload()

    def apply(self):
        r = self.records[self.key()]
        restore(self.host,r['display'],commit=True)
        v = self.host.map_view
        spec = r['layout']
        rect = source_rect(v,spec['scope'],spec['bounds'])
        v.fitInView(rect,Qt.KeepAspectRatio)
        v._zoom = v.lod.effective_scale()
        v.lod.scale_changed()
        v.political.update_labels()
        self.accept()


def manage(host):
    if not host._is_map_ready() or host.map_view._painting:
        QMessageBox.information(host,'地图作品','请等待底图就绪并结束当前笔划')
        return
    gallery = Gallery(host)
    gallery.exec()
    gallery.deleteLater()
