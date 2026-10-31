"""Optional exact-land WKB cache. No executable serialization or source writes."""
import hashlib,json,os,tempfile,zipfile
from pathlib import Path
import shapely

ROOT=Path(__file__).resolve().parents[1]/'work/cache/exact-land-v1'
VERSION='exact-land-v1'
STATS={'hits':0,'misses':0,'writes':0,'rejected':0}
def metadata(source):
    return {'version':VERSION,'source_sha256':source.reference.sha256,'source_layer':source.reference.layer,
            'shapely':shapely.__version__,'geos':shapely.geos_version_string}
def location(source,root):
    m=metadata(source);key=hashlib.sha256(json.dumps(m,sort_keys=True).encode()).hexdigest()
    return Path(root)/f'{key}.wfcache',m
def valid(land):
    return (not land.is_empty and land.geom_type in ('Polygon','MultiPolygon') and land.is_valid
            and all(-180<=v<=180 for v in (land.bounds[0],land.bounds[2]))
            and all(-90<=v<=90 for v in (land.bounds[1],land.bounds[3])))
def load(source,root=None):
    """Caller must already have verified source bytes against the source SHA."""
    path,expected=location(source,root or ROOT)
    try:
        if path.stat().st_size>64*1024*1024:raise ValueError('cache too large')
        with zipfile.ZipFile(path) as z:
            if sorted(z.namelist())!=['land.wkb','manifest.json']:raise ValueError('cache entries')
            if z.getinfo('land.wkb').file_size>64*1024*1024 or z.getinfo('manifest.json').file_size>8192:raise ValueError('cache payload too large')
            m=json.loads(z.read('manifest.json'));raw=z.read('land.wkb')
        if {k:m.get(k) for k in expected}!=expected or m.get('land_sha256')!=hashlib.sha256(raw).hexdigest():raise ValueError('cache fingerprint')
        land=shapely.from_wkb(raw)
        if not valid(land):raise ValueError('cache geometry')
        STATS['hits']+=1;return land
    except FileNotFoundError:STATS['misses']+=1;return None
    except Exception:STATS['rejected']+=1;return None
def store(source,land,root=None):
    path,m=location(source,root or ROOT);temporary=None
    try:
        if not valid(land):return
        if root is None and not path.resolve().is_relative_to(Path(__file__).resolve().parents[1]):return
        raw=shapely.to_wkb(land)
        if len(raw)>60*1024*1024:return
        path.parent.mkdir(parents=True,exist_ok=True)
        entries=list(path.parent.glob('*.wfcache'))
        if not path.exists() and (len(entries)>=8 or sum(p.stat().st_size for p in entries)+len(raw)>128*1024*1024):return
        m['land_sha256']=hashlib.sha256(raw).hexdigest()
        fd,name=tempfile.mkstemp(prefix='.land-',suffix='.tmp',dir=path.parent);os.close(fd);temporary=Path(name)
        with zipfile.ZipFile(temporary,'w',compression=zipfile.ZIP_STORED) as z:
            z.writestr('manifest.json',json.dumps(m,sort_keys=True));z.writestr('land.wkb',raw)
        os.replace(temporary,path);STATS['writes']+=1
    except OSError:pass  # Caches are optional; full computation remains authoritative.
    finally:
        if temporary is not None:temporary.unlink(missing_ok=True)
