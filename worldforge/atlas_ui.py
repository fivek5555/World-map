"""A modal print workspace, independent of the live editor scene."""
from copy import deepcopy
from uuid import uuid4

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog,
    QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QScrollArea,
    QSizePolicy, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from .atlas import compose, defaults, entries, source_rect, page_plan
from .emblem_ui import ICON_SIZE, symbol_icon
from .map_export import render_map
from .framing import scope_controls, resolution
from .export_task import export_png
from .print_engine import estimate
from .work_settings import capture, restore, freeze, thaw, dirty, print_camera
from .presentation import validate

POSITIONS = ('居左','居中','居右')


def open_layout(host, direct=False, *, key=None, parent=None, use_current=False):
    view = host.map_view
    parent = parent or host
    if not host._is_map_ready() or view._painting:
        QMessageBox.information(parent,'地图作品排版','请等待地图加载完成并结束当前笔划。')
        return
    p = host.editor.project
    if direct and not key and p.works:
        from .work_manager import manage
        manage(host)
        return
    if (not key or use_current) and view.display_mode=='administrative':
        QMessageBox.information(parent,'地图作品排版','请先选择政治地图或阵营地图。')
        return
    original = capture(host)
    record = p.works.get(key)
    dlg = None
    try:
        if record:
            spec = thaw(record['layout'])
            if not use_current:
                restore(host,record['display'])
            elif (original['mode']=='faction')!=(record['display']['mode']=='faction'):
                spec.excluded.clear()
                spec.heading = '阵营图例' if original['mode']=='faction' else '国家图例'
            ids = p.factions if view.display_mode=='faction' else p.countries
            spec.excluded.intersection_update(ids)
            if direct:
                rect = source_rect(view,spec.scope,spec.bounds)
                size = page_plan(view,spec,rect,entries(view,rect)).size
                if QMessageBox.question(parent,'导出 '+record['name'],estimate(size)+'\n继续导出？')==QMessageBox.Yes:
                    export_png(host,rect,spec.width,spec,parent)
                return
        else:
            spec = defaults(view)
        name = record['name'] if record else f'{spec.title.text} {len(p.works)+1}'
        dlg = LayoutDialog(host,spec,parent,name)
        dlg.existing = bool(record)
        dlg.changed_display = use_current
        if dlg.exec()==QDialog.Accepted:
            key = key or uuid4().hex
            if p.works.get(key)!=dlg.record:
                p.works[key] = dlg.record
                dirty(host)
            return key
    except (ValueError,RuntimeError,MemoryError,OSError) as exc:
        QMessageBox.warning(parent,'地图作品',str(exc))
    finally:
        if dlg:
            dlg.timer.stop()
            dlg.preview.clear()
            dlg.base = dlg.sheet = None
            dlg.deleteLater()
        restore(host,original)


class LayoutDialog(QDialog):
    def __init__(self, host, spec, parent=None, name="新作品"):
        super().__init__(parent or host)
        self.initial = deepcopy(spec),name
        self.host = host
        self.view = host.map_view
        self.spec = spec
        self.setWindowTitle('地图作品排版')
        self.resize(1380,850)
        self.setMinimumSize(880,550)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        self.base = self.sheet = self.rect = None
        self.catalog = {}
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.update_page)
        outer = QHBoxLayout(self)
        left = QVBoxLayout()
        outer.addLayout(left)
        self.tabs = QTabWidget()
        self.tabs.setFixedWidth(358)
        self.tabs.setStyleSheet("""
            QTabWidget::pane {border:1px solid #435365}
            QTabBar::tab {background:#202831;color:#dce3eb;padding:9px 22px}
            QTabBar::tab:selected {background:#e6bc68;color:#1a2430}
            QSpinBox,QDoubleSpinBox {border:1px solid #516375;padding:5px}
            QCheckBox {padding:5px 0}
            QScrollArea {border:0}
        """)
        left.addWidget(self.tabs)
        form = self.tab('画幅')
        self.name = QLineEdit(name)
        self.name.setMaxLength(180)
        form.addRow('作品名称',self.name)
        form.addRow('地图主题',QLabel(self.view.theme.name))
        scope_controls(form,self,self.view,spec,lambda:self.set_field(spec,'scope',spec.scope))
        self.choice(form,'版式',spec,'orientation',('自动适应','横向','纵向'))
        resolution(form,spec.width,lambda n:self.set_field(spec,'width',n))
        self.number(form,'外部留白',spec,'margin',0,200,2)
        self.check(form,'作品背景',spec,'paper')
        self.color(form,'背景颜色',spec,'background')
        self.check(form,'地图边框',spec,'frame')
        self.color(form,'边框颜色',spec,'frame_color')
        self.number(form,'边框粗细',spec,'frame_width',1,10)
        self.check(form,'显示比例尺',spec,'scale')
        self.choice(form,'位置',spec,'scale_align',POSITIONS)
        self.number(form,'字号',spec,'scale_size',12,32)
        self.color(form,'线段与文字',spec,'scale_color')
        auto_lat = QCheckBox('使用地图中心纬度')
        auto_lat.setChecked(spec.latitude is None)
        lat = QDoubleSpinBox()
        lat.setRange(-89.99,89.99)
        lat.setSuffix('°')
        lat.setValue(-source_rect(self.view,spec.scope,spec.bounds).center().y() if spec.latitude is None else spec.latitude)
        lat.setEnabled(not auto_lat.isChecked())
        def set_lat():
            lat.setEnabled(not auto_lat.isChecked())
            spec.latitude = None if auto_lat.isChecked() else lat.value()
            self.queue()
        lat.valueChanged.connect(set_lat)
        auto_lat.toggled.connect(set_lat)
        form.addRow(auto_lat)
        form.addRow('参考纬度',lat)
        self.note(form,'水平跨度超过 120° 时隐藏比例尺。负值表示南纬。关闭作品背景可保留透明留白。')
        form = self.tab('文字')
        for label,title in ((spec.title,'标题'),(spec.subtitle,'副标题'),(spec.date,'年份或日期'),(spec.author,'作者署名')):
            self.check(form,'显示'+title,label,'show')
            self.line(form,title,label,'text')
            self.number(form,'字号',label,'size',12,96 if title=='标题' else 40)
            self.choice(form,'对齐',label,'align',POSITIONS)
            self.color(form,'文字颜色',label,'color')
        form = self.tab('图例')
        self.check(form,'显示图例',spec,'legend')
        self.line(form,'标题',spec,'heading')
        self.choice(form,'样式',spec,'symbols',('色块和名称','旗帜或徽章和名称','旗帜或徽章、色块和名称'))
        self.choice(form,'位置',spec,'legend_side',('底部','左侧','右侧'))
        self.number(form,'列数',spec,'columns',0,12).setSpecialValueText('自动')
        self.number(form,'字号',spec,'legend_size',12,32)
        self.color(form,'文字颜色',spec,'legend_color')
        self.color(form,'背景颜色',spec,'legend_bg')
        self.number(form,'背景不透明度',spec,'opacity',0,100,5).setSuffix('%')
        self.check(form,'包含未归属陆地',spec,'unowned')
        if self.view.display_mode=='faction':
            self.check(form,'包含无阵营国家',spec,'independent')
        self.note(form,'仅列出地图范围内有领土的条目。取消勾选可单独隐藏。')
        row = QHBoxLayout()
        for text,on in [('全选',True),('清空',False)]:
            btn = QPushButton(text)
            row.addWidget(btn)
            btn.clicked.connect(lambda checked=False,value=on:self.select_all(value))
        form.addRow(row)
        self.listing = QListWidget()
        self.listing.setIconSize(ICON_SIZE)
        self.listing.setMinimumHeight(210)
        self.listing.itemChanged.connect(self.item_changed)
        form.addRow(self.listing)
        self.status = QLabel('正在准备预览…')
        self.status.setWordWrap(True)
        self.status.setMaximumWidth(350)
        left.addWidget(self.status)
        self.export = QPushButton('导出地图作品 PNG…')
        self.export.setAutoDefault(False)
        self.export.setStyleSheet('background:#e6bc68;color:#192432;font-weight:bold;padding:9px;')
        self.export.clicked.connect(self.write)
        left.addWidget(self.export)
        done = QPushButton('保存作品配置到项目')
        done.setAutoDefault(False)
        done.clicked.connect(self.save_record)
        left.addWidget(done)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Ignored)
        self.preview.setStyleSheet('background:#141b23;padding:12px')
        outer.addWidget(self.preview,1)
        self.queue()

    def save_record(self):
        if not self.update_page():
            return
        project = self.host.editor.project
        self.record = dict(name=self.name.text().strip(),display=capture(self.host),layout=freeze(self.spec,self.rect))
        try:
            validate({'works':{'0'*32:self.record}},project.countries,project.factions)
            if len(project.works)>=256 and not getattr(self,'existing',False):
                raise ValueError('每个项目最多保存 256 套作品')
        except ValueError as exc:
            QMessageBox.warning(self,'无法保存',str(exc))
            return
        self.accept()

    def reject(self):
        if (self.spec,self.name.text())!=self.initial or getattr(self,'changed_display',False):
            choice = QMessageBox.question(self,'尚未保存作品','将修改保留到项目中？',
                    QMessageBox.Save|QMessageBox.Discard|QMessageBox.Cancel,QMessageBox.Cancel)
            if choice==QMessageBox.Save:
                self.save_record()
                return
            if choice!=QMessageBox.Discard:
                return
        super().reject()

    def tab(self,name):
        area = QScrollArea()
        area.setWidgetResizable(True)
        widget = QWidget()
        form = QFormLayout(widget)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setVerticalSpacing(10)
        area.setWidget(widget)
        self.tabs.addTab(area,name)
        return form

    def note(self,form,text):
        hint = QLabel(text)
        hint.setWordWrap(True)
        hint.setStyleSheet('color:#aec1cf')
        form.addRow(hint)

    def set_field(self,obj,key,value):
        setattr(obj,key,value)
        if key=='scope':
            self.base = None
        self.queue()

    def choice(self,form,title,obj,key,labels,values=None):
        field = QComboBox()
        for i,label in enumerate(labels):
            field.addItem(label,values[i] if values else i)
        field.setCurrentIndex(field.findData(getattr(obj,key)))
        field.currentIndexChanged.connect(lambda:self.set_field(obj,key,field.currentData()))
        form.addRow(title,field)

    def number(self,form,title,obj,key,low,high,step=1):
        field = QSpinBox()
        field.setRange(low,high)
        field.setSingleStep(step)
        field.setValue(getattr(obj,key))
        field.valueChanged.connect(lambda x:self.set_field(obj,key,x))
        form.addRow(title,field)
        return field

    def check(self,form,title,obj,key):
        field = QCheckBox(title)
        field.setChecked(getattr(obj,key))
        field.toggled.connect(lambda on:self.set_field(obj,key,on))
        form.addRow(field)

    def line(self,form,title,obj,key):
        field = QLineEdit(getattr(obj,key))
        field.setMaxLength(180)
        field.textChanged.connect(lambda s:self.set_field(obj,key,s))
        form.addRow(title,field)

    def color(self,form,title,obj,key):
        field = QPushButton()
        def display():
            col = QColor(getattr(obj,key))
            field.setText(col.name().upper())
            ink = '#182433' if col.lightness()>145 else 'white'
            field.setStyleSheet(f'background:{col.name()};color:{ink};padding:5px;border:1px solid #677784')
        def select():
            color = QColorDialog.getColor(QColor(getattr(obj,key)),self,title)
            if color.isValid():
                self.set_field(obj,key,color.name())
                display()
        display()
        field.clicked.connect(select)
        form.addRow(title,field)

    def refresh_items(self):
        self.listing.blockSignals(True)
        self.listing.clear()
        for key,(name,color,art) in self.catalog.items():
            if key == '@neutral':
                continue
            item = QListWidgetItem(symbol_icon(color,art,self.devicePixelRatioF()),name)
            item.setData(Qt.UserRole,key)
            item.setCheckState(Qt.Unchecked if key in self.spec.excluded else Qt.Checked)
            self.listing.addItem(item)
        self.listing.blockSignals(False)

    def item_changed(self,item):
        if item.checkState()==Qt.Checked:
            self.spec.excluded.discard(item.data(Qt.UserRole))
        else:
            self.spec.excluded.add(item.data(Qt.UserRole))
        self.queue()

    def select_all(self,value):
        for i in range(self.listing.count()):
            self.listing.item(i).setCheckState(Qt.Checked if value else Qt.Unchecked)

    def queue(self):
        self.timer.start(135)

    def update_page(self):
        self.timer.stop()
        try:
            if self.base is None:
                self.rect = source_rect(self.view,self.spec.scope,self.spec.bounds)
                self.catalog = entries(self.view,self.rect)
                self.refresh_items()
                if self.rect.isEmpty():
                    raise ValueError('视口超出地图边界')
                preview_width = max(1,min(1360,int(1800*self.rect.width()/self.rect.height())))
                _,zoom = print_camera(self.view,self.rect,'custom')
                self.base = render_map(self.view,self.rect,preview_width,plan={'zoom':zoom})
            self.sheet = compose(self.view,self.spec,self.rect,self.catalog,self.base)
            self.rescale()
            size = page_plan(self.view,self.spec,self.rect,self.catalog).size
            self.status.setText(estimate(size))
            self.export.setEnabled(True)
            return True
        except (OSError,ValueError,RuntimeError,MemoryError) as exc:
            self.status.setText(str(exc) or '内存不足，请降低输出宽度')
            self.export.setEnabled(False)
            return False

    def rescale(self):
        if self.sheet is not None:
            d = self.devicePixelRatioF()
            pm = QPixmap.fromImage(self.sheet.scaled(round(max(1,self.preview.width()-24)*d),
                    round(max(1,self.preview.height()-24)*d),Qt.KeepAspectRatio,Qt.SmoothTransformation))
            pm.setDevicePixelRatio(d)
            self.preview.setPixmap(pm)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'preview'):
            self.rescale()

    def write(self):
        if self.update_page() and export_png(self.host,self.rect,self.spec.width,self.spec,self):
            self.status.setText('作品 PNG 已保存')
