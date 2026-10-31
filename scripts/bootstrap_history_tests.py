"""Install only exact, pinned real-data test copies; never overwrite differing files."""
import argparse,json,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def install(prepared):
    report=[]
    for layer in ('provinces','districts','empire-outline'):
        manifest=ROOT/'data/historical/prussia-1914'/layer/'manifest.json'
        # The outline manifest lives in a different configured folder on older trees.
        if not manifest.exists():
            matches=[p for p in (ROOT/'data/historical').rglob('manifest.json') if json.loads(p.read_text(encoding='utf-8')).get('level')==layer]
            if len(matches)!=1:raise ValueError('无法唯一确定清单：'+layer)
            manifest=matches[0]
        config=json.loads(manifest.read_text(encoding='utf-8'))
        src=prepared/f'{layer}.geojson';raw=src.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=config['sha256']:raise ValueError('来源副本与已有清单指纹不符：'+layer)
        target=(manifest.parent/config['file']).resolve()
        if not target.is_relative_to((ROOT/'data/historical').resolve()):raise ValueError('清单路径越界')
        if target.exists():
            if target.read_bytes()!=raw:raise ValueError('目标已有不同内容，拒绝覆盖：'+str(target))
        else:
            with target.open('xb') as f:f.write(raw)
        report.append({'manifest':str(manifest),'test_copy':str(target),'sha256':config['sha256'],'features':len(json.loads(raw)['features'])})
    return report
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--prepared',type=Path,required=True);a=p.parse_args()
    print(json.dumps(install(a.prepared),ensure_ascii=False,indent=2))
