"""Small format and scanline checks, no application window or external map files."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QColor
from worldforge.atlas import Layout, source_rect
from worldforge.export_task import version, publish
from worldforge.print_engine import dimensions, encode
from worldforge.presentation import validate
from worldforge.project import Editor, Project
from worldforge.storage import decode_project, encode_project, ProjectError
from worldforge.themes import CLASSIC
from worldforge.work_settings import freeze, theme_dict, thaw


class PrintWorkflow(unittest.TestCase):
    def setUp(self):
        self.style = dict(theme=theme_dict(CLASSIC),mode='political',names='fixed',
                          markers=True,cities=False,rivers=True,lakes=False,night=False)
        self.rect = QRectF(-10,-62,48,26)
        self.key = '1'*32
        self.work = dict(display=self.style,name='欧洲',layout=freeze(Layout(),self.rect))

    def test_project_and_deleted_legend_member(self):
        self.assertIsNone(decode_project(encode_project(Project())).display)
        editor = Editor(Project(),[])
        cid,_ = editor.create_country('甲','#122334')
        p = editor.project
        p.display = self.style
        p.works[self.key] = self.work
        self.work['layout']['excluded'] = [cid]
        editor.update_country(cid,name='改名')
        restored = decode_project(encode_project(p))
        self.assertEqual(restored.works,p.works)
        self.assertEqual(restored.display,self.style)
        spec = thaw(restored.works[self.key]['layout'])
        self.assertEqual(source_rect(None,spec.scope,spec.bounds),self.rect)
        editor.delete_country(cid)
        self.assertEqual(decode_project(encode_project(p)).works[self.key]['layout']['excluded'],[])
        editor.undo()
        self.assertEqual(decode_project(encode_project(p)).works[self.key]['layout']['excluded'],[cid])

    def test_reject_invalid_record(self):
        for key,bad in [('width',16385),('width',True),('latitude',float('nan')),
                        ('bounds',[10,9,1,3]),('excluded',['missing']),('legend_bg','red')]:
            record = deepcopy(self.work)
            record['layout'][key] = bad
            with self.subTest(key=key),self.assertRaises(ProjectError):
                validate({'works':{self.key:record}}, {}, {})

    def test_long_edge(self):
        self.assertEqual(dimensions(QRectF(-180,-90,360,180),16384),(16384,8192))
        self.assertEqual(dimensions(QRectF(0,0,1,3),16384),(5461,16384))

    def test_scanlines_and_checked_publish(self):
        def band(top,rows,*_):
            image = QImage(7,rows,QImage.Format_ARGB32)
            for y in range(rows):
                for x in range(7):
                    image.setPixelColor(x,y,QColor(x,top+y,127,200))
            return image
        with TemporaryDirectory() as folder:
            target = Path(folder)/'original.png'
            target.write_bytes(b'old')
            original = version(target)
            staging = Path(folder)/'staging.png'
            with staging.open('xb') as f:
                encode(f,(7,139),band,lambda *_:None,strip=50)
            target.write_bytes(b'modified')
            with self.assertRaises(ValueError):
                publish(staging,target,original)
            self.assertEqual(target.read_bytes(),b'modified')
            publish(staging,target,version(target))
            image = QImage(str(target))
            self.assertEqual(image.height(),139)
            for y in range(139):
                self.assertEqual(image.pixelColor(6,y),QColor(6,y,127,200))
