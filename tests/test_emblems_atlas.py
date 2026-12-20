"""Focused data and scale checks. No GUI or personal files."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest

from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QColor
from worldforge.atlas import scale_bar
from worldforge.emblem_ui import import_image
from worldforge.freehand import editable_copy
from worldforge.historical import HistoricalRef
from worldforge.models import MapFeature
from worldforge.project import Editor, Project
from worldforge.storage import _canonical, decode_project, encode_project, ProjectError
from worldforge.workspace_container import encode, decode


class ArtTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'test.png'
        image = QImage(900,450,QImage.Format_ARGB32)
        image.fill(QColor('#804477bb'))
        self.assertTrue(image.save(str(self.path)))
        self.art = import_image(self.path)
        self.ed = Editor(Project(),['x'])
        self.cid,_ = self.ed.create_country('甲','#123456')
        self.fid,_ = self.ed.create_faction('乙','#abcdef')

    def test_independent_asset_and_history(self):
        ed,c,f = self.ed,self.cid,self.fid
        self.assertNotIn('emblem',encode_project(ed.project).decode())
        self.assertEqual((self.art.width,self.art.height),(512,256))
        self.assertEqual(QImage.fromData(self.art.png()).pixelColor(1,1).alpha(),128)
        self.assertTrue(ed.set_emblem(c,self.art).art_only)
        self.assertTrue(ed.set_emblem(f,self.art,faction=True).art_only)
        ed.transfer_members([c],f)
        ed.update_country(c,name='丙',color='#666666')
        ed.assign('x',c)
        ed.delete_faction(f)
        ed.undo()
        ed.delete_country(c)
        ed.undo()
        self.path.write_bytes(b'invalid')
        with self.assertRaises(ValueError):
            import_image(self.path)
        ed.set_emblem(c,None)
        self.assertTrue(ed.undo().art_only)
        self.assertTrue(ed.redo().art_only)
        ed.undo()
        p = decode_project(encode_project(ed.project))
        self.assertEqual(p.countries[c].emblem,self.art)
        self.assertEqual(p.factions[f].emblem,self.art)
        self.assertEqual(p.countries[c].faction_id,f)

    def test_identity_dialog_is_one_transaction(self):
        e,c,f = self.ed,self.cid,self.fid
        e.transfer_members([c], f)
        e.assign('x', c)
        for key, group in [(c,False),(f,True)]:
            table = e.project.factions if group else e.project.countries
            before = table[key]
            pos = e.history_position
            e.update_identity(key, faction=group, name='新名称', color='#334455', emblem=self.art)
            after = table[key]
            self.assertEqual((after.name,after.color,after.emblem),('新名称','#334455',self.art))
            self.assertEqual(e.history_position,pos+1)
            e.undo()
            self.assertEqual(table[key],before)
            e.redo()
            self.assertEqual(table[key],after)
            with self.assertRaises(ValueError):
                e.update_identity(key, faction=group, name='', color='#123456', emblem=None)
            self.assertEqual(table[key],after)
            self.assertTrue(e.update_identity(key, faction=group, emblem=None).art_only)
            self.assertTrue(e.undo().art_only)
        self.assertEqual(e.project.countries[c].faction_id,f)
        self.assertEqual(e.project.ownership,{'x':c})
        for create,table in [(e.create_country,e.project.countries),(e.create_faction,e.project.factions)]:
            key,_ = create('新建', '#123456', emblem=self.art)
            e.undo()
            self.assertNotIn(key,table)
            e.redo()
            self.assertEqual(table[key].emblem,self.art)

    def test_tampering_inside_valid_envelope(self):
        self.ed.set_emblem(self.cid,self.art)
        d = json.loads(encode_project(self.ed.project))
        d['payload']['countries'][0]['emblem']['height'] = 10
        d['sha256'] = sha256(_canonical(d['payload'])).hexdigest()
        with self.assertRaises(ProjectError):
            decode_project(_canonical(d))

    def test_historical_and_freehand(self):
        self.ed.set_emblem(self.cid,self.art)
        p = self.ed.project
        feature = MapFeature('x','test',((((0,0),(2,0),(2,2),(0,2),(0,0)),),),{},1)
        cut = editable_copy(p,[feature])
        ref = HistoricalRef('test','1','a'*64,'ADM1','fixture','test',1949,
                            'test',(-1,-1,2,2),'OGC:CRS84',mapping_sha256='b'*64)
        states = dict(modern=p,cut=cut,history=replace(p,dataset=ref))
        for state in decode(encode(states,'modern'))[0].values():
            self.assertEqual(state.countries[self.cid].emblem,self.art)

    def test_scale(self):
        self.assertIsNone(scale_bar(QRectF(-180,-90,360,180),1500))
        length,km,lat = scale_bar(QRectF(-5,-55,10,10),1000)
        self.assertAlmostEqual(km/length*100,71.696,places=2)
        self.assertEqual(lat,50)
