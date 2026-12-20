"""Modal map overlay. Never changes the scene, tools, selection or camera."""
from PySide6.QtCore import Qt, QPointF, QRectF, QSignalBlocker
from PySide6.QtGui import QPainter, QPen, QColor, QPainterPath
from PySide6.QtWidgets import (QDialog,QWidget,QVBoxLayout,QHBoxLayout,QDoubleSpinBox,
    QComboBox,QSpinBox,QLabel,QPushButton,QDialogButtonBox)
from .atlas import source_rect,WORLD_RECT
from .presentation import bounds_ok


def resolution(form,edge,changed):
    presets = QComboBox()
    for name,n in [('普通',2400),('高清',4096),('超高清',8192),('极高清',16384)]:
        presets.addItem(f'{name} · {n} px',n)
    presets.addItem('自定义长边',0)
    custom = QSpinBox()
    custom.setRange(640,16384)
    custom.setSuffix(' px')
    custom.setValue(edge)
    index = presets.findData(edge)
    presets.setCurrentIndex(index if index>=0 else 4)
    custom.setEnabled(not presets.currentData())
    def choose():
        n = presets.currentData()
        custom.setEnabled(not n)
        if n:
            custom.setValue(n)
    presets.currentIndexChanged.connect(choose)
    custom.valueChanged.connect(changed)
    form.addRow('分辨率',presets)
    form.addRow('输出长边',custom)
    return custom


def scope_controls(form,parent,view,spec,changed):
    scope = QComboBox()
    for label,key in [('当前视口','viewport'),('全世界','world'),('自定义区域','custom')]:
        scope.addItem(label,key)
    scope.setCurrentIndex(scope.findData(spec.scope))
    pick = QPushButton('地图取景 / 输入经纬度…')
    desc = QLabel()
    desc.setWordWrap(True)
    def refresh():
        box = source_rect(view,spec.scope,spec.bounds)
        desc.setText(f'经度 {box.left():.4f}° 至 {box.right():.4f}°\n纬度 {-box.bottom():.4f}° 至 {-box.top():.4f}°')
    def select():
        dlg = FrameDialog(parent,view,spec.bounds)
        # Keep the modal chain alive while exposing the editor underneath.
        dialogs = []
        owner = parent
        while isinstance(owner,QDialog) and dlg.live:
            dialogs.append((owner,owner.windowOpacity()))
            owner.setWindowOpacity(0)
            owner = owner.parentWidget()
        try:
            accepted = dlg.exec()
        finally:
            for dialog,opacity in dialogs:
                dialog.setWindowOpacity(opacity)
        if accepted:
            spec.bounds = dlg.bounds()
            spec.scope = 'custom'
            with QSignalBlocker(scope):
                scope.setCurrentIndex(2)
            refresh()
            changed()
        else:
            with QSignalBlocker(scope):
                scope.setCurrentIndex(scope.findData(spec.scope))
        dlg.deleteLater()
    def switch():
        if scope.currentData()=='custom':
            select()
        else:
            spec.scope = scope.currentData()
            refresh()
            changed()
    scope.currentIndexChanged.connect(switch)
    pick.clicked.connect(select)
    form.addRow('导出范围',scope)
    form.addRow(pick)
    form.addRow(desc)
    refresh()


class Finder(QWidget):
    def __init__(self,dlg,view):
        super().__init__(dlg)
        self.dlg = dlg
        self.map = None if dlg.live else view.viewport().grab()
        self.extent = view.mapToScene(view.viewport().rect()).boundingRect()
        self.setMouseTracking(True)
        self.action = None
        self.redraw = False
        self.setMinimumSize(400,200)

    def mapping(self):
        from PySide6.QtGui import QTransform
        s = min(self.width()/self.extent.width(), self.height()/self.extent.height())
        return QTransform(s,0,0,s,self.width()/2-s*self.extent.center().x(),
                          self.height()/2-s*self.extent.center().y())

    def paintEvent(self,ev):
        with QPainter(self) as p:
            trans = self.mapping()
            if self.map is None:
                # A non-zero alpha inside the rectangle keeps Windows hit testing local.
                p.fillRect(self.rect(),QColor(0,0,0,1))
            else:
                p.fillRect(self.rect(),QColor('#101823'))
                p.drawPixmap(trans.mapRect(self.extent),self.map,QRectF(self.map.rect()))
            r = trans.mapRect(self.dlg.box)
            mask = QPainterPath()
            mask.addRect(QRectF(self.rect()))
            mask.addRect(r)
            p.fillPath(mask,QColor(11,19,27,145))
            p.setPen(QPen(QColor('#e6bc68'),2))
            p.drawRect(r)
            for x in (r.left(),r.center().x(),r.right()):
                for y in (r.top(),r.center().y(),r.bottom()):
                    if QPointF(x,y)!=r.center():
                        p.fillRect(QRectF(x-4,y-4,8,8),QColor('#fff0bd'))

    def hit(self,pos):
        r = self.mapping().mapRect(self.dlg.box)
        if not self.redraw and r.adjusted(-8,-8,8,8).contains(pos):
            h = 'l' if abs(r.left()-pos.x())<=8 else 'r' if abs(r.right()-pos.x())<=8 else ''
            v = 't' if abs(r.top()-pos.y())<=8 else 'b' if abs(r.bottom()-pos.y())<=8 else ''
            return h+v or 'move'
        return 'new'

    def point(self,pos):
        pt = self.mapping().inverted()[0].map(pos)
        return QPointF(max(-180,min(180,pt.x())),max(-90,min(90,pt.y())))

    def mousePressEvent(self,e):
        if e.button()==Qt.LeftButton:
            self.action = self.hit(e.position())
            self.redraw = False
            self.anchor = self.point(e.position())
            self.original = QRectF(self.dlg.box)

    def mouseMoveEvent(self,e):
        a = self.action
        if not a:
            hit = self.hit(e.position())
            self.setCursor(Qt.SizeAllCursor if hit=='move' else Qt.CrossCursor if hit=='new'
                           else Qt.SizeHorCursor if hit in ('l','r') else Qt.SizeVerCursor if hit in ('t','b')
                           else Qt.SizeFDiagCursor if hit in ('lt','rb') else Qt.SizeBDiagCursor)
            return
        pt = self.point(e.position())
        r = QRectF(self.original)
        if a=='move':
            r.translate(pt-self.anchor)
        elif a=='new':
            r = QRectF(self.anchor,pt).normalized()
        else:
            if 'l' in a: r.setLeft(pt.x())
            if 'r' in a: r.setRight(pt.x())
            if 't' in a: r.setTop(pt.y())
            if 'b' in a: r.setBottom(pt.y())
            r = r.normalized()
        self.dlg.adjust_box(r,a)

    def mouseReleaseEvent(self,e):
        self.action = None


class FrameDialog(QDialog):
    def __init__(self,parent,view,bounds):
        super().__init__(parent)
        self.setWindowTitle('地图取景 · 拖动内部移动，拖动边缘缩放，在外部重新框选')
        self.box = source_rect(view,'custom' if bounds else 'viewport',bounds)
        if self.box.isEmpty():
            self.box = QRectF(WORLD_RECT)
        vp = view.viewport()
        self.live = vp.width()>=880 and vp.height()>=370 and vp.isVisible()
        if self.live:
            self.setWindowFlag(Qt.FramelessWindowHint)
            self.setAttribute(Qt.WA_TranslucentBackground)
        layout = QVBoxLayout(self)
        self.finder = Finder(self,view)
        layout.addWidget(self.finder,1)
        panel = QWidget(self)
        panel.setObjectName('cropPanel')
        panel.setStyleSheet('#cropPanel {background:#202831;border:1px solid #526270;}')
        controls = QVBoxLayout(panel)
        controls.addWidget(QLabel('拖动内部移动，拖动边缘缩放，框外重新取景。西经和南纬使用负数。'))
        if not self.live:
            layout.addWidget(panel)
        row = QHBoxLayout()
        controls.addLayout(row)
        self.inputs = []
        for i,key in enumerate(('西界','东界','南界','北界')):
            field = QDoubleSpinBox()
            lim = 180 if i<2 else 90
            field.setDecimals(6)
            field.setRange(-lim,lim)
            field.setKeyboardTracking(False)
            field.valueChanged.connect(lambda _,index=i:self.typed(index))
            row.addWidget(QLabel(key))
            row.addWidget(field)
            self.inputs.append(field)
        row = QHBoxLayout()
        controls.addLayout(row)
        self.ratio = QComboBox()
        for name,k in [('自由比例',0),('16∶9',16/9),('4∶3',4/3),('3∶2',1.5),('1∶1',1.),('2∶3',2/3),('9∶16',9/16)]:
            self.ratio.addItem(name,k)
        row.addWidget(self.ratio)
        self.ratio.currentIndexChanged.connect(lambda:self.adjust_box(QRectF(self.box),'r'))
        reset = QPushButton('重新框选')
        reset.clicked.connect(lambda:setattr(self.finder,'redraw',True))
        row.addWidget(reset)
        self.note = QLabel()
        row.addWidget(self.note,1)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        self.ok = buttons.button(QDialogButtonBox.Ok)
        self.ok.setText('确认取景')
        buttons.button(QDialogButtonBox.Cancel).setText('取消')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        row.addWidget(buttons)
        self.adjust_box(self.box,'move')
        if self.live:
            layout.setContentsMargins(0,0,0,0)
            self.setFixedSize(vp.size())
            self.move(vp.mapToGlobal(vp.rect().topLeft()))
            flip = QPushButton('移动面板')
            row.insertWidget(1,flip)
            def switch_side():
                panel.move(8,8 if panel.y()>10 else self.height()-panel.height()-8)
            flip.clicked.connect(switch_side)
            panel.resize(vp.width()-16,panel.sizeHint().height())
            switch_side()
            panel.raise_()
            return
        screen = view.screen().availableGeometry()
        self.resize(min(screen.width()-40,max(880,view.viewport().width())),
                    min(screen.height()-80,max(480,view.viewport().height()+108)))

    def bounds(self):
        return [f.value() for f in self.inputs]

    def typed(self,i):
        w,e,s,n = self.bounds()
        if e>w and n>s:
            self.adjust_box(QRectF(w,-n,e-w,n-s),'lrbt'[i])
        else:
            self.note.setText('西侧须小于东侧，南侧须小于北侧')
            self.ok.setEnabled(False)

    def adjust_box(self,r,action):
        k = self.ratio.currentData()
        if k and action!='move':
            if action in ('t','b'):
                r.setWidth(r.height()*k)
            else:
                h = r.width()/k
                r.setHeight(h)
            if r.height()>180 or r.width()>360:
                w = min(360,180*k)
                r.setSize(QRectF(0,0,w,w/k).size())
            if action=='new':
                anchor = self.finder.anchor
                if r.left()<anchor.x(): r.moveRight(anchor.x())
                if r.top()<anchor.y(): r.moveBottom(anchor.y())
        r.moveLeft(max(-180,min(r.left(),180-r.width())))
        r.moveTop(max(-90,min(r.top(),90-r.height())))
        self.box = r
        for field,value in zip(self.inputs,(r.left(),r.right(),-r.bottom(),-r.top())):
            with QSignalBlocker(field):
                field.setValue(value)
        valid = bounds_ok(self.bounds())
        self.ok.setEnabled(valid)
        self.note.setText(f'{r.width():.5f}° × {r.height():.5f}°' if valid else '取景过小或过窄')
        self.finder.update()
