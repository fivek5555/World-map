"""Small, window-free raster checks for the global political overlay."""
import unittest
from types import SimpleNamespace as State
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QRectF
from shapely.geometry import box

from worldforge import border_shade as shade
from worldforge.political_geometry import CountryShape
from worldforge.political_view import geometry_path


def view_for(*polygons):
    shapes = {i: CountryShape(str(i), frozenset(), geom, (geom,), {})
              for i, geom in enumerate(polygons)}
    paths = {i: (None, geometry_path(g), {}) for i, g in enumerate(polygons)}
    project = State(countries={i: State(faction_id=None, color='#112233') for i in shapes})
    return State(display_mode='political', tile_engine=State(shade=State(index=None)),
                 political=State(project=project, engine=State(revision=1, countries=shapes)),
                 lod=State(active=lambda: True, country_cache=paths))


def raster(view, rect, lakes=()):
    with (patch.object(shade.hydro_data, 'INDEX', State(is_file=lambda: True, as_uri=lambda: 'file:test')),
          patch.object(shade.sqlite3, 'connect'),
          patch.object(shade.hydro_data, 'query', return_value=lakes)):
        result = shade.mask(view, rect, 4.8, 2)
    pixels = np.zeros((512, 512), dtype=np.uint8)
    if result:
        area, image = result
        x,y,w,h = area.toRect().getRect()
        pixels[y:y+h,x:x+w] = np.frombuffer(image.constBits(), np.uint32).reshape(h,w) >> 24
    return pixels


class BorderShadeTests(unittest.TestCase):
    def test_groups_use_ids_not_colors(self):
        view = view_for(box(-4, -4, 0, 4), box(0, -4, 4, 4))
        rect = QRectF(-2,-2,4,4)
        original = raster(view, rect)
        self.assertTrue(original[256,255] and original[256,256])
        self.assertFalse(original[256,230])
        view.display_mode = 'faction'
        a,b = view.political.project.countries.values()
        for group_a, group_b, expected in [(None,None,True), ('a',None,True),
                                           ('a','a',False), ('a','b',True)]:
            a.faction_id,b.faction_id = group_a,group_b
            self.assertEqual(bool(raster(view, rect).any()), expected)

    def test_subpixel_strait(self):
        view = view_for(box(-4,-4,-.0001,4), box(.0001,-4,4,4))
        self.assertFalse(raster(view,QRectF(-2,-2,4,4)).any())

    def test_antimeridian_and_tile_seam(self):
        east = raster(view_for(box(178,-4,180,4),box(-180,-4,-178,4)),QRectF(176,-2,4,4))
        west = raster(view_for(box(178,-4,180,4),box(-180,-4,-178,4)),QRectF(-180,-2,4,4))
        self.assertTrue(east[256,-1])
        np.testing.assert_array_equal(east, west[:,::-1])
        view = view_for(box(-3,-4,0,4),box(0,-4,3,4))
        center = raster(view,QRectF(-2,-2,4,4))
        np.testing.assert_array_equal(east[:,-64:], center[:,192:256])

    def test_lake_covers_part_of_contact(self):
        view = view_for(box(-4,-4,0,4),box(0,-4,4,4))
        lake = geometry_path(box(-.25,-.25,.25,.25))
        pixels = raster(view,QRectF(-2,-2,4,4),[(1,lake)])
        self.assertFalse(pixels[230:280,230:280].any())
        self.assertTrue(pixels[190,255])

    def test_enclave(self):
        inner = box(-.2,-.2,.2,.2)
        view = view_for(box(-3,-3,3,3).difference(inner),inner)
        pixels = raster(view,QRectF(-2,-2,4,4))
        self.assertFalse(pixels[256,256])
        self.assertTrue(pixels[256,281] and pixels[256,282])
