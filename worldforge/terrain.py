"""Global relief above political fills and below water and outlines."""
from . import terrain_data
from .raster_layer import RasterLayer


class Terrain(RasterLayer):
    data = terrain_data
    layer_id = 'terrain'
    title = '地形阴影'
    tip = '全球陆地阴影 · Natural Earth 晕渲地形'
    rebuild = '--terrain'
    scene_z = 11.25
    initial_strength = 20
    max_strength = 40
    limit_mib = 28
    fraction = 6
