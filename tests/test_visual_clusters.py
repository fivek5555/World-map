import unittest
from dataclasses import replace
from shapely.geometry import Polygon,MultiPolygon
from shapely import union_all
from worldforge.models import MapFeature
from worldforge.visual_clusters import VisualClusterCache

def feature(fid,shape):
    parts=list(shape.geoms) if shape.geom_type=='MultiPolygon' else [shape]
    polygons=tuple((tuple(p.exterior.coords),*(tuple(r.coords) for r in p.interiors)) for p in parts)
    return MapFeature(fid,fid,polygons,{},1,'Test','TST',fid)

def grid(n=4):
    return tuple(feature(f'{x}:{y}',Polygon([(x,y),(x+1,y),(x+1,y+1),(x,y+1)])) for x in range(n) for y in range(n))

class VisualClusterTests(unittest.TestCase):
    def test_reduces_real_adjacencies_without_changing_geometry(self):
        features=grid();cache=VisualClusterCache();groups,stats=cache.build(features,{},set(),'test')
        self.assertLess(len(groups),len(features));self.assertGreater(stats['hidden_shared_edges'],0)
        self.assertEqual(stats['shared_edges'],24)
        self.assertTrue(all(len(c.members)<=8 for c in groups))
        self.assertTrue(union_all([c.shape for c in groups]).equals(Polygon([(0,0),(4,0),(4,4),(0,4)])))
        self.assertEqual(len(features),16)
    def test_political_owners_and_user_region_members_never_mix(self):
        features=grid();owners={f.feature_id:'A' if f.feature_id.startswith(('0:','1:')) else 'B' for f in features}
        groups,_=VisualClusterCache().build(features,owners,{'0:0'},'test')
        for group in groups:
            self.assertNotIn('0:0',group.members)
            self.assertEqual(len({owners[fid] for fid in group.members}),1)
    def test_islands_point_contacts_and_holes_preserved(self):
        ring=Polygon([(0,0),(3,0),(3,3),(0,3)],holes=[[(1,1),(2,1),(2,2),(1,2)]])
        a=feature('A',MultiPolygon([ring,Polygon([(10,0),(11,0),(11,1),(10,1)])]))
        b=feature('B',Polygon([(3,3),(4,3),(4,4),(3,4)]))
        groups,stats=VisualClusterCache().build((a,b),{},set(),'test')
        self.assertEqual(len(groups),3);self.assertEqual(stats['hidden_shared_edges'],0)
        self.assertEqual(sum(len(p.shape.interiors) for p in groups),1)
    def test_cache_reuse_and_only_changed_owner_bucket_rebuild(self):
        features=grid();cache=VisualClusterCache();owners={f.feature_id:'A' if f.feature_id.startswith(('0:','1:')) else 'B' for f in features}
        cache.build(features,owners,set(),'test');_,stats=cache.build(features,owners,set(),'test')
        self.assertEqual(stats['buckets_built'],0);self.assertEqual(stats['buckets_hit'],2)
        changed=(replace(features[0],polygons=features[0].polygons),*features[1:])
        _,stats=cache.build(changed,owners,set(),'test')
        self.assertEqual(stats['buckets_built'],1);self.assertEqual(stats['buckets_hit'],1)
    def test_cancellation_no_result(self):
        with self.assertRaises(InterruptedError):VisualClusterCache().build(grid(),{},set(),'test',lambda:True)
