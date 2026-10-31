import unittest,tempfile,json,zipfile
from pathlib import Path
from types import SimpleNamespace
from dataclasses import replace
from shapely.geometry import Polygon
from worldforge.project import DatasetRef
from worldforge import land_cache

class LandCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.source=SimpleNamespace(reference=DatasetRef(),path='synthetic-only')
        self.land=Polygon([(0,0),(4,0),(4,4),(0,4)])
    def tearDown(self):self.temp.cleanup()
    def test_exact_roundtrip_and_source_fingerprint(self):
        self.assertIsNone(land_cache.load(self.source,self.root))
        land_cache.store(self.source,self.land,self.root)
        self.assertEqual(land_cache.load(self.source,self.root).wkb,self.land.wkb)
        other=SimpleNamespace(reference=replace(self.source.reference,sha256='0'*64))
        self.assertIsNone(land_cache.load(other,self.root))
    def test_corruption_rejected_without_source_modification(self):
        land_cache.store(self.source,self.land,self.root);p,_=land_cache.location(self.source,self.root)
        with zipfile.ZipFile(p) as z:
            info=z.getinfo('land.wkb');offset=info.header_offset+30+len(info.filename.encode())
        data=bytearray(p.read_bytes());data[offset]^=1;p.write_bytes(data)
        self.assertIsNone(land_cache.load(self.source,self.root))
    def test_wrong_algorithm_version_rejected(self):
        land_cache.store(self.source,self.land,self.root);p,_=land_cache.location(self.source,self.root)
        with zipfile.ZipFile(p) as z:meta=json.loads(z.read('manifest.json'));raw=z.read('land.wkb')
        meta['version']='obsolete'
        with zipfile.ZipFile(p,'w') as z:z.writestr('manifest.json',json.dumps(meta));z.writestr('land.wkb',raw)
        self.assertIsNone(land_cache.load(self.source,self.root))
    def test_invalid_land_not_written(self):
        bad=Polygon([(0,0),(4,4),(0,4),(4,0)])
        land_cache.store(self.source,bad,self.root);self.assertFalse(list(self.root.glob('*.wfcache')))
