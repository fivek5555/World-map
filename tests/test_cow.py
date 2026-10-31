import unittest
from dataclasses import replace
from uuid import uuid4
from worldforge.cow import BaseMap
from worldforge.project import DatasetRef
from test_freehand import fixtures

class CowCapacityTests(unittest.TestCase):
    def test_readonly_base_not_subject_to_delta_limit(self):
        f=fixtures()[0];features=tuple(replace(f,feature_id=str(i)) for i in range(2001))
        base=BaseMap('test-only',DatasetRef(),features)
        self.assertEqual(len(base.validate(features,'user-cow-test')),2001)
    def test_delta_capacity_rejected_separately(self):
        f=fixtures()[0];base=BaseMap('test-only',DatasetRef(),(f,));key='user-cow-test'
        edits=tuple(replace(f,feature_id=f'hist:{key}:{uuid4()}',properties={'independent_custom':True}) for _ in range(2001))
        with self.assertRaisesRegex(ValueError,'2000'):base.validate((f,*edits),key)
    def test_base_cannot_be_overwritten_or_removed_without_children(self):
        f=fixtures()[0];base=BaseMap('test-only',DatasetRef(),(f,))
        with self.assertRaises(ValueError):base.validate((replace(f,name='changed'),),'user-cow-test')
        with self.assertRaises(ValueError):base.validate((),'user-cow-test')
