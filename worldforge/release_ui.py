"""Local first-run guide and offline resources."""
from PySide6.QtCore import Qt, QSettings, QUrl, QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog,QLabel,QPushButton,QHBoxLayout,QVBoxLayout,
                               QMessageBox,QCheckBox)
from . import __version__, runtime

REPO = 'https://github.com/fivek5555/World-map'


def browse(host,path):
    if not path.exists() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
        QMessageBox.warning(host,'打开资料',f'无法打开 {path.name}。{runtime.FIX}')


def card(host,first=False):
    settings = QSettings(str(runtime.HOME/'settings.ini'),QSettings.IniFormat)
    dlg = QDialog(host)
    dlg.setWindowTitle('欢迎使用 WorldForge' if first else '关于 WorldForge')
    dlg.setMinimumWidth(505)
    dlg.setStyleSheet('QDialog{background:#202831} QLabel,QCheckBox{color:#e4e9ef} QPushButton{padding:9px 13px}')
    layout = QVBoxLayout(dlg)
    layout.setContentsMargins(26,24,26,24)
    layout.setSpacing(15)
    title = QHBoxLayout()
    icon = QLabel()
    icon.setPixmap(host.windowIcon().pixmap(64,64))
    title.addWidget(icon)
    title.addWidget(QLabel(f'<span style="color:#e6bc68;font: bold 25px Georgia">WorldForge</span>'
                           f'　v{__version__}<br>架空历史地图编辑与作品制作　·　Anno'),1)
    layout.addLayout(title)
    if first:
        body = ('<b>01　创建国家</b><br>地图加载完成后，在国家面板新建国家，选好颜色和国旗。'
                '<br><br><b>02　绘制疆域</b><br>用左侧领土画笔拖过地块，松开提交。按 Ctrl+Z 可撤销。'
                '<br><br><b>03　制作作品</b><br>选择政治地图，通过「图层」调整主题。打开「地图作品」'
                '<br>设置取景、标题和图例。最后保存项目，再导出 PNG。')
    else:
        body = (f'开发者　Anno<br>项目主页　<a style="color:#e6bc68" href="{REPO}">{REPO}</a>'
                '<br><br>内置地理数据　Natural Earth · 公共领域<br>WGS84 经纬度 · Plate Carrée 等距圆柱投影'
                '<br><br>Python · Qt for Python / PySide6 · Shapely / GEOS<br>'
                'pyproj / PROJ · NumPy · OpenCV · PyShp · Noto SC'
                '<br>完整第三方组件信息及许可文本随程序提供。')
    label = QLabel(body)
    label.setOpenExternalLinks(True)
    layout.addWidget(label)
    if first:
        skip = QCheckBox('启动时不再显示，可从帮助菜单再次查看')
        skip.setChecked(True)
        layout.addWidget(skip)
    actions = QHBoxLayout()
    for title,path in [('快速开始',runtime.DOCS/'quick.html'),
                       ('使用手册',runtime.DOCS/'manual.html'),
                       ('第三方声明',runtime.DOCS/'notices.html')]:
        b = QPushButton(title)
        b.clicked.connect(lambda checked=False,p=path:browse(host,p))
        actions.addWidget(b)
    done = QPushButton('开始创作' if first else '关闭')
    done.setStyleSheet('background:#e6bc68;color:#182330;font-weight:bold')
    done.clicked.connect(dlg.accept)
    actions.addWidget(done)
    layout.addLayout(actions)
    dlg.exec()
    if first:
        settings.setValue('welcome',not skip.isChecked())
        settings.sync()
    dlg.deleteLater()


def install(host,quiet):
    menu = host.menuBar().addMenu('帮助')
    menu.addAction('新手指引',lambda:card(host,True))
    for title,file in [('快速开始','quick.html'),('中文使用手册','manual.html'),('数据与第三方许可','notices.html')]:
        menu.addAction(title,lambda checked=False,f=file:browse(host,runtime.DOCS/f))
    menu.addAction('打开用户数据目录',lambda:browse(host,runtime.HOME))
    menu.addSeparator()
    menu.addAction('关于 WorldForge',lambda:card(host))
    def welcome():
        if host._closing:
            return
        if runtime.bad:
            QMessageBox.warning(host,'部分可选资源不可用','已停用缺失或损坏的资源。\n'+
                                '\n'.join(sorted(runtime.bad))+'\n'+runtime.FIX)
        settings = QSettings(str(runtime.HOME/'settings.ini'),QSettings.IniFormat)
        if settings.value('welcome',True,type=bool):
            card(host,True)
    if not quiet:
        QTimer.singleShot(150,welcome)
