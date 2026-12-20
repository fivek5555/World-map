"""Assemble a fresh release tree. No recursive copy of a developer workspace."""
import hashlib
import importlib.metadata as md
import json
from pathlib import Path
import shutil
import sys

root=Path(__file__).resolve().parents[1]
tools=root/'work/tools'


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def verified(name,path,expected):
    if digest(path)!=expected:
        raise ValueError(f'Fingerprint mismatch: {name}')


def stage(bundle,destination,*,probe=False):
    if destination.exists():
        raise ValueError(f'Use a fresh output directory: {destination}')
    for name,item in json.loads((root/'packaging/tools.json').read_text()).items():
        verified(name,tools/name,item['sha256'])
    maps=json.loads((root/'packaging/maps.json').read_text())
    for name,h in maps.items():
        verified(name,root/name,h)
    # Exclude unused virtual keyboard, QML and PDF plug-ins from the widgets build.
    def ignore(folder,files):
        if 'cv2' in Path(folder).parts:
            return [f for f in files if f.startswith('opencv_videoio_ffmpeg')]
        if 'PySide6' not in Path(folder).parts:
            return []
        return [f for f in files if f.lower().startswith(('qt6qml','qt6quick','qt6virtualkeyboard',
                     'qtvirtualkeyboard','qt6pdf','qpdf.','qtvirtualkeyboardplugin'))]
    shutil.copytree(bundle,destination,ignore=ignore)
    internal=destination/'_internal'
    def copy(source,target):
        path=internal/target
        path.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(source,path)
        return path

    manifest={}
    for name,h in maps.items():
        target=name.replace('work/cache/','maps/')
        copy(root/name,target)
        manifest[target]=h
    for name in ['NotoSansSC','NotoSerifSC']:
        key='assets/'+name+'.ttf'
        manifest[key]=digest(copy(tools/(name+'.ttf'),key))
        copy(tools/(name+'-OFL.txt'),'licenses/'+name+'/OFL.txt')
    (internal/'resources.json').write_text(json.dumps(manifest,indent=2),'utf8')
    copy(root/'assets/WorldForge.ico','assets/WorldForge.ico')
    # The installation never owns an editable user project.
    import zipfile
    demo = root/'assets/Westland.worldforge.json'
    verified('Westland',demo,(root/'packaging/demo.sha256').read_text().strip())
    with zipfile.ZipFile(internal/'Westland.zip','w',zipfile.ZIP_DEFLATED) as z:
        z.write(demo,demo.name)
    for name in ('manual.html','quick.html','notices.html','guide-map.png','guide-layout.png','guide.css'):
        if not probe:
            copy(root/'docs'/name,'docs/'+name)
    copy(root/'data/SOURCE.md','docs/SOURCE.txt')
    copy(Path(sys.base_prefix)/'LICENSE.txt','licenses/Python/LICENSE.txt')
    copy(tools/'nsis/COPYING','licenses/NSIS/COPYING.txt')
    for name in ('LGPL-3.0-only.txt','GPL-3.0-only.txt'):
        copy(tools/name,'licenses/Qt/'+name)
    lines=['Python '+sys.version]
    for dist in ('PySide6_Essentials','shiboken6','numpy','shapely','pyproj','opencv-python-headless',
                 'pyshp','certifi','pyinstaller','packaging'):
        d=md.distribution(dist)
        lines.append(dist+' '+d.version)
        for f in d.files:
            if '.dist-info/' in str(f) and any(x in f.name.lower() for x in ('license','copying','notice')):
                if 'Qt-Commercial' in f.name:
                    continue
                copy(d.locate_file(f),f'licenses/{dist}/'+str(f).split('/',1)[1])
    (internal/'licenses/versions.txt').write_text('\n'.join(lines),'utf8')
    for path in destination.rglob('*'):
        if path.is_symlink() or path.suffix in {'.bak','.tmp','.pyc'} or (path.name.endswith('.worldforge.json') and
                path!=internal/'examples/Westland.worldforge.json'):
            raise ValueError(path)
    for required in ['qwindows.dll','proj.db','qjpeg.dll','cv2.pyd','geos_c*.dll']:
        if not any(internal.rglob(required)):
            raise ValueError('Missing '+required)
    print('Verified release',destination)


if __name__=='__main__':
    stage(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
