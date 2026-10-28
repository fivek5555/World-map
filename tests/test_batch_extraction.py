"""Synthetic masks only; no product GIS or historical accuracy claims."""
from dataclasses import replace
from threading import Event
import unittest
from unittest.mock import patch
import numpy as np
from shapely.affinity import affine_transform
from worldforge.batch_extraction import BatchOptions,BatchCancelled,extract_batch
from worldforge.models import MapFeature

TRANSFORM=(.03,.002,5,.001,.03,-60)


def raster():
    rgb=np.full((200,300,3),240,np.uint8)
    rgb[35:145,30:115]=(190,100,75)
    rgb[35:145,115:205]=(85,170,110)
    return rgb


def run(rgb,**kwargs):
    options=kwargs.pop('options',BatchOptions(min_area=200,edge_threshold=0,boundary_close=0))
    return extract_batch(rgb,(0,0,rgb.shape[1],rgb.shape[0]),TRANSFORM,options,**kwargs)


class BatchAlgorithmTests(unittest.TestCase):
    def test_adjacent_colors_and_unconnected_same_color_remain_separate(self):
        rgb=raster();rgb[55:105,230:275]=(85,170,110)
        result=run(rgb)
        self.assertEqual(len(result.candidates),3)
        self.assertTrue(all(c.extraction.components==1 for c in result.candidates))
        self.assertTrue(all(not c.blocked for c in result.candidates))
        self.assertTrue(all(c.extraction.geography.is_valid for c in result.candidates))
        self.assertTrue(result.issues)  # background discarded at ROI edge

    def test_same_color_adjacent_without_line_is_ambiguous_not_two_invented_states(self):
        rgb=raster();rgb[35:145,115:205]=(190,100,75)
        result=run(rgb)
        self.assertEqual(len(result.candidates),1)
        self.assertTrue(any('无法可靠分离' in w for w in result.candidates[0].warnings))

    def test_dark_boundary_can_separate_same_color(self):
        rgb=raster();rgb[35:145,115:205]=(190,100,75);rgb[35:145,114:117]=0
        result=run(rgb,options=BatchOptions(min_area=200,edge_threshold=50))
        self.assertEqual(len(result.candidates),2)

    def test_ocean_text_and_legend_require_review(self):
        rgb=raster();rgb[:]=(85,140,200)
        rgb[35:145,30:115]=(190,100,75)
        rgb[65:68,60:65]=0
        rgb[155:180,150:270]=(200,170,75)  # plausible legend, not auto-accepted
        result=run(rgb)
        self.assertEqual(len(result.candidates),2)
        self.assertTrue(any('图例' in w for c in result.candidates for w in c.warnings))
        self.assertTrue(any('ROI边缘' in w for w in result.issues))

    def test_partial_vector_failure_keeps_other_proposals_and_warning(self):
        from worldforge.batch_extraction import vectorize_mask
        called=[0]
        def partial(*args):
            called[0]+=1
            if called[0]==1: raise ValueError('synthetic invalid component')
            return vectorize_mask(*args)
        with patch('worldforge.batch_extraction.vectorize_mask',side_effect=partial):
            result=run(raster())
        self.assertEqual(len(result.candidates),1)
        self.assertTrue(any('矢量化失败' in w for w in result.issues))

    def test_existing_duplicate_is_blocked(self):
        first=run(raster()).candidates[0]
        p=first.extraction.geography
        feature=MapFeature('test','fixture',((tuple(p.exterior.coords),),),{},1)
        result=run(raster(),existing=(feature,))
        self.assertEqual(sum(c.blocked for c in result.candidates),1)
        self.assertTrue(any('已有地块' in w for c in result.candidates for w in c.warnings))

    def test_hole_filling_overlap_blocks_both_candidates(self):
        rgb=np.full((180,180,3),240,np.uint8)
        rgb[30:140,30:140]=(190,100,75)
        rgb[65:90,65:90]=(85,170,110)
        result=run(rgb,options=BatchOptions(min_area=100,edge_threshold=0,text_hole_area=1000))
        self.assertEqual(len(result.candidates),2)
        self.assertTrue(all(c.blocked for c in result.candidates))

    def test_cancel_checks_before_work_and_between_stages(self):
        with self.assertRaises(BatchCancelled): run(raster(),cancelled=lambda:True)
        cancel=Event()
        with self.assertRaises(BatchCancelled):
            run(raster(),cancelled=cancel.is_set,progress=lambda p,s:cancel.set() if p>=12 else None)

    def test_roi_offset_full_affine_and_no_source_mutation(self):
        rgb=raster();source=rgb.copy();roi=(40,70,300,200)
        result=extract_batch(rgb,roi,TRANSFORM,BatchOptions(min_area=200,edge_threshold=0))
        self.assertTrue(np.array_equal(rgb,source))
        for c in result.candidates:
            a,b,x,d,e,y=TRANSFORM
            expected=affine_transform(c.extraction.pixel_geometry,[a,b,-d,-e,x,-y])
            self.assertTrue(expected.equals_exact(c.extraction.geography,1e-10))
            self.assertGreaterEqual(c.seed[0],roi[0]);self.assertGreaterEqual(c.seed[1],roi[1])

    def test_invalid_limits_and_candidate_limit_are_explicit(self):
        with self.assertRaises(ValueError): run(raster(),options=BatchOptions(min_area=0))
        result=run(raster(),options=BatchOptions(min_area=200,edge_threshold=0,max_candidates=1))
        self.assertTrue(result.incomplete)
        self.assertEqual(len(result.candidates),1)
        self.assertTrue(any('上限' in w for w in result.issues))
