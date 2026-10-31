import unittest,tempfile
from pathlib import Path
from worldforge.freehand import editable_copy,plan_cut,commit_cut
from worldforge.project import Editor,Project
from worldforge.models import MapFeature
from worldforge.custom_geography import geometry
from worldforge.storage import save_project,load_project

def fixtures():
    return tuple(MapFeature(str(i),'单元',((((x,0),(x+4,0),(x+4,4),(x,4),(x,0)),),),{},1) for i,x in enumerate((0,4,12)))

class FreehandTests(unittest.TestCase):
    def setUp(self):
        self.source=fixtures();modern=Editor(Project(),[f.feature_id for f in self.source]);self.cid,_=modern.create_country('国家','#123456')
        modern.assign_many([f.feature_id for f in self.source],self.cid)
        self.project=editable_copy(modern.project,self.source);self.editor=Editor(self.project,[f.feature_id for f in self.project.custom_features]);self.before=self.project.custom_features
    def test_single(self):
        p=plan_cut(self.before,((-1,2),(4,2)),self.project.dataset)
        self.assertEqual(len(p.children),1);self.assertEqual(len(p.after),4);self.assertEqual(sum(geometry(f).area for f in p.after),48)
    def test_multi_ownership_regions_undo_save(self):
        rid,_=self.editor.create_region('地区',[f.feature_id for f in self.before[:2]])
        p=plan_cut(self.before,((-1,2),(9,2)),self.project.dataset);self.assertEqual(len(p.children),2)
        h=self.editor.history_position;commit_cut(self.editor,p)
        self.assertEqual(self.editor.history_position,h+1);self.assertEqual(len(self.project.custom_features),5)
        self.assertEqual(len(self.project.regions[rid].member_feature_ids),4);self.assertEqual(set(self.project.ownership),{f.feature_id for f in p.after})
        self.assertEqual(set(self.project.ownership.values()),{self.cid})
        self.editor.undo();self.assertEqual(self.project.custom_features,self.before);self.editor.redo();self.assertEqual(self.project.custom_features,p.after)
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.json';save_project(path,self.project);loaded,_=load_project(path,None,None);self.assertEqual(loaded,self.project)
    def test_invalid_no_write(self):
        for path in (((-1,6),(9,6)),((1,1),(2,2)),((0,0),(4,0)),((0,0),(4,4),(0,4),(4,0))):
            with self.assertRaises(ValueError):plan_cut(self.before,path,self.project.dataset)
        self.assertIs(self.project.custom_features,self.before);self.assertFalse(self.editor.can_undo)
    def test_ids_parent_and_untouched(self):
        p=plan_cut(self.before,((-1,2),(9,2)),self.project.dataset)
        self.assertEqual(len(set(f.feature_id for f in p.after)),5);self.assertIs(p.after[-1],self.before[-1])
        self.assertTrue(all(f.properties.get('parent_feature_id') in p.children for f in p.after[:-1]))
    def test_stale_rejected(self):
        p=plan_cut(self.before,((-1,2),(9,2)),self.project.dataset);commit_cut(self.editor,p)
        with self.assertRaises(ValueError):commit_cut(self.editor,p)
    def test_multipart_hole_and_geometry_conservation(self):
        from dataclasses import replace
        f=self.source[0];outer=((-2,-2),(6,-2),(6,6),(-2,6),(-2,-2));hole=((1,1),(3,1),(3,3),(1,3),(1,1))
        island=((10,0),(12,0),(12,2),(10,2),(10,0))
        f=replace(f,polygons=((outer,hole),(island,)))
        p=editable_copy(Project(),(f,));before=p.custom_features
        cut=plan_cut(before,((-3,0),(7,0)),p.dataset)
        self.assertEqual(len(cut.after),3)
        self.assertAlmostEqual(sum(geometry(f).area for f in cut.after),geometry(before[0]).area)
        self.assertTrue(any(len(poly)>1 for f in cut.after for poly in f.polygons))
