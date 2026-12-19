"""Bathymetry under all scene items, including historical reference images."""
from . import ocean_data
from .raster_layer import RasterLayer


class Ocean(RasterLayer):
    data = ocean_data
    layer_id = 'ocean'
    title = '海洋深浅'
    tip = 'Natural Earth 全球等深面 · 近岸、大陆架与深海'
    rebuild = '--ocean-only'
    scene_z = -30
    initial_strength = 70
    max_strength = 100
    limit_mib = 24
    fraction = 8

    def export(self, painter, source, width):
        # This is the very first pass. Restore even a partially drawn ocean
        # to the selected solid sea colour if a disk tile is unavailable.
        try:
            super().export(painter, source, width)
        except ValueError as exc:
            painter.fillRect(source, self.view.backgroundBrush())
            self.disable(exc)
