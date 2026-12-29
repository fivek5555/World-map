# Run from the repository root. Only app code and required runtime modules.
from pathlib import Path
root = Path(SPECPATH).parent
a = Analysis([str(root/'main.py')], pathex=[str(root)], binaries=[], datas=[],
             hiddenimports=['worldforge.export_worker','worldforge.lore','worldforge.lore_ui','worldforge.timeline','worldforge.timeline_ui','worldforge.timeline_export','pyproj','shapefile','cv2','numpy','shapely'],
             excludes=['PySide6.QtWebEngineCore','PySide6.QtWebEngineWidgets','tkinter','unittest.test'],
             noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz,a.scripts,[],exclude_binaries=True,name='WorldForge',
          console=False,debug=False,upx=False,strip=False,
          icon=str(root/'assets/WorldForge.ico'),version=str(root/'packaging/version.txt'))
coll = COLLECT(exe,a.binaries,a.datas,name='WorldForge',strip=False,upx=False)
