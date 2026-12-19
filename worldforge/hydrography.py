"""Natural Earth cartography shared by transparent tiles and vector PNG output."""
import sqlite3

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPen

from .hydro_data import INDEX, VERSION, level_for, query
from .static_tiles import StaticTiles

PALETTE = ('#466E89', '#6B8FA5', '#52718A', '#33485D')


class Hydrography:
    data_errors = (sqlite3.Error, OSError, ValueError)
    level = staticmethod(level_for)

    def __init__(self, view):
        self.view = view
        self.rivers = self.lakes = INDEX.is_file()
        self.actions = {}
        self.db = None
        self.tiles = StaticTiles(view, self)
        self.tiles.item.setVisible(bool(self.style()))

    def style(self):
        if self.rivers or self.lakes:
            return VERSION, self.rivers, self.lakes, self.view.theme.water
        return None

    def add_actions(self, menu):
        menu.addSection('自然地理')
        for key, title in (('rivers','显示河流'), ('lakes','显示湖泊')):
            action = menu.addAction(title)
            action.setCheckable(True)
            action.setChecked(getattr(self, key))
            action.toggled.connect(lambda on, k=key: self.toggle(k, on))
            self.actions[key] = action

    def toggle(self, key, on):
        if on and not INDEX.is_file():
            self.disable('缺少本地水系索引')
            return
        setattr(self, key, on)
        self.tiles.cancel()
        self.tiles.item.setVisible(bool(self.style()))
        if not self.style():
            self.close()
        # The gesture-only fallback can contain an old scene snapshot.
        self.view.pan_cache.end()
        self.view.pan_cache.end_overlay(update=False)
        self.view.pan_cache.end_zoom(update=False)
        self.view.viewport().update()

    def close(self):
        self.tiles.clear()
        if self.db is not None:
            self.db.close()
            self.db = None

    def disable(self, error):
        self.rivers = self.lakes = False
        self.close()
        self.tiles.item.setVisible(False)
        for action in self.actions.values():
            action.blockSignals(True)
            action.setChecked(False)
            action.blockSignals(False)
        host = self.view.window()
        if hasattr(host, 'statusBar'):
            host.statusBar().showMessage(f'水系已关闭（{error}）。请运行 scripts/download_data.py 并重启。')
        self.view.viewport().update()

    def draw(self, painter, rect, style, level, *, exact=False, factor=1.):
        if not style:
            return False
        if self.db is None:
            self.db = sqlite3.connect(INDEX.as_uri()+'?mode=ro&immutable=1', uri=True)
            self.db.execute('PRAGMA cache_size=-2048')
        _, rivers, lakes, (major, minor, surface, shore) = style
        painted = False
        painter.save()
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            if rivers:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                last = None
                for rank, path in query(self.db, rect, 'rivers', level, exact=exact):
                    if last != rank:
                        width = (1.22 if rank <= 2 else 1.02 if rank <= 4 else
                                 .78 if rank <= 7 else .58)
                        width *= (.76, .92, 1.05, 1.22, 1.44)[level]
                        pen = QPen(QColor(major if rank <= 4 else minor), width*factor)
                        pen.setCosmetic(True)
                        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                        painter.setPen(pen)
                        last = rank
                    painter.drawPath(path)
                    painted = True
            if lakes:
                pen = QPen(QColor(shore), (.56+.10*level)*factor)
                pen.setCosmetic(True)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.setBrush(QColor(surface))
                for _, path in query(self.db, rect, 'lakes', level, exact=exact):
                    painter.drawPath(path)
                    painted = True
        finally:
            painter.restore()
        return painted

    def export(self, painter, source, width):
        style = self.style()
        if not style:
            return
        factor = min(3., max(1., width/1800.))
        margin = 3*factor*source.width()/width
        try:
            self.draw(painter, source.adjusted(-margin,-margin,margin,margin),
                      style, self.level(source.width()), exact=True, factor=factor)
        except self.data_errors as exc:
            raise ValueError('水系导出失败，请重新准备水系数据或关闭水系图层') from exc
