"""Read-only builtins and per-user state, shared by editor and print worker."""
from pathlib import Path
import hashlib
import json
import logging
import os
import sys
from logging.handlers import RotatingFileHandler

FROZEN = getattr(sys,'frozen',False)
ROOT = Path(sys._MEIPASS) if FROZEN else Path(__file__).resolve().parents[1]
HOME = (Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local'))/'WorldForge'/'Trial-1.0.1'
        if FROZEN else ROOT/'work')
CACHE = HOME/'cache'
BUILTINS = ROOT/'maps' if FROZEN else CACHE
ASSETS = ROOT/'assets'
DOCS = ROOT/'docs'
FIX = '请退出试用版，重新解压完整试用包并保留 _internal 目录。' if FROZEN else '请运行 scripts/download_data.py 恢复数据。'
bad = set()


def index(name):
    return BUILTINS/name if name not in bad else BUILTINS/(name+'.unavailable')


def documents():
    from PySide6.QtCore import QStandardPaths
    return Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or Path.home())


def configure(worker=False):
    CACHE.mkdir(parents=True,exist_ok=True)
    if not FROZEN:
        return
    logs = HOME/'logs'
    logs.mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO,handlers=[RotatingFileHandler(
        logs/('print.log' if worker else 'WorldForge.log'),maxBytes=1000000,backupCount=2,encoding='utf8')],
        format='%(asctime)s %(levelname)s %(message)s')
    def failure(kind,exc,tb):
        logging.error('Unexpected error',exc_info=(kind,exc,tb))
    sys.excepthook = failure


def check_data(full=False):
    if not FROZEN:
        return []
    manifest = ROOT/'resources.json'
    ledger = CACHE/'verified-v1.json'
    try:
        expected = json.loads(manifest.read_bytes())
        if not all(k in expected for k in ('data/ne_110m_admin_0_countries.geojson',
                                           'data/ne_10m_admin_1_states_provinces.geojson')):
            raise ValueError
    except (OSError,ValueError,TypeError):
        raise ValueError('内置资源清单丢失或无法读取。'+FIX)
    try:
        previous = json.loads(ledger.read_bytes())
        if type(previous) is not dict:
            previous = {}
    except (OSError,ValueError):
        previous = {}
    good = {}
    bad.clear()
    for name,sha in expected.items():
        path = ROOT/name
        try:
            st = path.stat()
            stamp = [sha,st.st_size,st.st_mtime_ns,st.st_ino]
            if full or previous.get(name)!=stamp or name.startswith('data/'):
                with path.open('rb') as f:
                    if hashlib.file_digest(f,'sha256').hexdigest()!=sha:
                        raise ValueError
            good[name] = stamp
        except (ValueError,OSError):
            if name.startswith('data/'):
                raise ValueError(f'内置底图缺失或校验失败 · {path.name}\n'+FIX)
            bad.add(path.name)
    if previous!=good:
        try:
            temp = ledger.with_suffix(f'.{os.getpid()}.tmp')
            temp.write_text(json.dumps(good),encoding='utf8')
            temp.replace(ledger)
        except OSError:
            logging.warning('Could not cache resource check')
    return sorted(bad)


def brand(app):
    from PySide6.QtGui import QFontDatabase,QIcon
    from . import __version__
    app.setApplicationName('WorldForge')
    app.setApplicationVersion(__version__)
    app.setWindowIcon(QIcon(str(ASSETS/'WorldForge.ico')))
    for face in ('NotoSansSC','NotoSerifSC'):
        path = (ASSETS if FROZEN else ROOT/'work/tools')/(face+'.ttf')
        if path.is_file() and face+'.ttf' not in bad:
            QFontDatabase.addApplicationFont(str(path))
