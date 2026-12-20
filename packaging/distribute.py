"""Build a user-mode NSIS package, portable zip and SHA-256 sums from a new tree."""
from pathlib import Path
import subprocess
import sys
import zipfile
from stage import digest, root, tools

def build(out):
    bundle=out/'WorldForge'
    prefix='WorldForge-v1.0.1-Windows-x64-'
    unlist=out/'uninstall-files.nsh'
    setup=out/(prefix+'Setup.exe')
    portable=out/(prefix+'Portable.zip')
    if setup.exists() or portable.exists():
        raise FileExistsError('Choose a new release directory')
    files=sorted(p for p in bundle.rglob('*') if p.is_file())
    dirs=sorted((p for p in bundle.rglob('*') if p.is_dir()),key=lambda p:-len(p.parts))
    if not files or any('$' in str(p) or '"' in str(p) for p in files):
        raise ValueError('Invalid bundle path')
    size=sum(p.stat().st_size for p in files)//1024
    with unlist.open('x',encoding='utf-8-sig') as f:
        for path in files:
            if path!=bundle/'WorldForge.exe':
                print(f'Delete "$INSTDIR\\{path.relative_to(bundle)}"',file=f)
        for path in dirs:
            print(f'RMDir "$INSTDIR\\{path.relative_to(bundle)}"',file=f)
    subprocess.run([str(tools/'nsis/makensis.exe'),'/V2',f'/DOUT={out}',f'/DBUNDLE={bundle}',
                    f'/DDELETE_LIST={unlist}',f'/DSIZEKB={size}',str(root/'packaging/setup.nsi')],check=True)
    unlist.unlink()  # Generated NSIS include, already compiled into the uninstaller.
    artifacts=[setup,bundle/'WorldForge.exe']
    def hashes():
        sums=''.join(digest(p)+'  '+p.relative_to(out).as_posix()+'\n' for p in artifacts)
        (out/'SHA256SUMS.txt').write_text(sums,'ascii')
        print(sums,flush=True)
    hashes()
    with zipfile.ZipFile(portable,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=2) as z:
        for path in files:
            z.write(path,path.relative_to(out))
    with zipfile.ZipFile(portable) as z:
        if z.testzip() is not None:
            raise IOError('Portable archive failed verification')
    artifacts.append(portable)
    hashes()

if __name__=='__main__':
    build(Path(sys.argv[1]).resolve())
