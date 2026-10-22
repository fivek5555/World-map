"""Prepare an explicitly PARTIAL 1914 case from an official fixed HistoGIS release.

No modern geometry, historical extrapolation, snapping or gap filling is used.
Only FeatureCollections are assembled; source feature objects remain unchanged.
Prepared files default to imports/ and are never automatically registered.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import urllib.request
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from worldforge.historical import load_historical, source_digest

COMMIT = '60c7453a5ebbf276fe7af3f975f6db2b519c1f08'
ARCHIVE_SHA256 = 'bb5e64b6c6c8cd66b00196ad39cf06c6c82792485bcfd19e84784eb8efb1468c'
URL = f'https://codeload.github.com/acdh-oeaw/histogis-data/zip/{COMMIT}'
ROOT = Path(__file__).resolve().parents[1]


def prepare(archive, output):
    archive, output = Path(archive), Path(output)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != ARCHIVE_SHA256:
        raise ValueError('固定版本 ZIP 的 SHA256 不匹配；拒绝未知发布物')
    if output.exists():
        raise ValueError('输出目录已存在；请选择新的目录，避免覆盖历史项目或源数据')
    collections = {'provinces': [], 'districts': [], 'empire-outline': []}
    inventory = []
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None:
            raise ValueError('ZIP 完整性校验失败')
        license_text = z.read(f'histogis-data-{COMMIT}/LICENSE').decode()
        if 'cc-by-4.0' not in license_text:
            raise ValueError('数据发布许可证与预期不同')
        for name in z.namelist():
            if '/single_files/' not in name or not name.endswith('.geojson'):
                continue
            raw = z.read(name)
            feature = json.loads(raw)
            props = feature.get('properties', {})
            if not props.get('start_date', '9999') <= '1914-07-01' <= props.get('end_date', '0000'):
                continue
            source = props.get('source_name')
            key = ('provinces' if source == 'Prussia Provinces 1914' else
                   'districts' if source == 'Prussia Governmental Districts 1914' else
                   'empire-outline' if props.get('name') == 'Deutsches Reich' else None)
            if key:
                collections[key].append(feature)
                inventory.append({'file': name, 'sha256': hashlib.sha256(raw).hexdigest(),
                                  'source_url': f'https://raw.githubusercontent.com/acdh-oeaw/histogis-data/{COMMIT}/'+name.split('/',1)[1],
                                  'id': props['id'], 'name': props['name'], 'source': source})
    if {k: len(v) for k,v in collections.items()} != {'provinces':14,'districts':37,'empire-outline':1}:
        raise ValueError('实际要素数量与已核验发布物不同')
    output.mkdir(parents=True)
    result = []
    for key, features in collections.items():
        features.sort(key=lambda f: f['properties']['id'])
        geojson = output/f'{key}.geojson'
        geojson.write_text(json.dumps({'type':'FeatureCollection','features':features},ensure_ascii=False),encoding='utf8')
        names = {'provinces':'普鲁士行省 1914（仅普鲁士）',
                 'districts':'普鲁士行政区 1914（仅普鲁士）',
                 'empire-outline':'德意志帝国外轮廓（无各邦边界）'}
        metadata = dict(dataset_id=f'experimental-histogis-1914-{key}', name=names[key], year=1914,
            source=f'https://github.com/acdh-oeaw/histogis-data/tree/{COMMIT}',
            license='HistoGIS release: CC BY 4.0; cite A. Dückelmann / P. P. Marckhgott-Sanabria et al.; source-level conditions in provenance.json',
            version=f'{COMMIT}; WorldForge geometry pipeline 1', sha256=source_digest(geojson),
            file=geojson.name, id_field='id', name_field='name', level=key,
            crs='OGC:CRS84', geometry_policy='make_valid')
        metadata.update(display_name=names[key], geographic_scope='prussia' if key!='empire-outline' else 'german-empire',
                        admin_level=key if key!='empire-outline' else 'outline', editable=False, status='experimental',
                        coverage_note='本地实验清单，未启用；普鲁士数据不包含帝国其他邦国。')
        manifest = output/f'{key}.json'
        manifest.write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding='utf8')
        dataset = load_historical(manifest)
        report_path = output/f'{key}-audit.json'
        report_path.write_text(json.dumps(dataset.report,ensure_ascii=False,indent=2),encoding='utf8')
        result.append(str(manifest.resolve()))
    provenance = {'archive_url': URL, 'commit': COMMIT, 'archive_sha256': ARCHIVE_SHA256,
        'release_license': license_text, 'license_url': f'https://github.com/acdh-oeaw/histogis-data/blob/{COMMIT}/LICENSE',
        'authors': 'Antonia Dückelmann / Peter Paul Marckhgott-Sanabria; district contributors Liam Downs-Tepper / Laura Elmer; published by HistoGIS, Austrian Academy of Sciences',
        'upstream': ['Census Mosaic', 'HGIS Germany attributes', 'Woldan maps', 'OpenStreetMap contributors'],
        'distribution': 'Local verification case in work/. No Harvard HGIS raw data bundled. Check upstream terms before redistributing.',
        'scope': 'PARTIAL: 14 Prussian provinces, 37 Prussian governmental districts, one empire outline. NO 1914 federated-state partition; NO claim of complete historical reconstruction.',
        'caution': 'Empire outline source dates 1871-1919; date validity is publisher metadata, not independent proof for all territorial changes. No extrapolation is performed.',
        'geometry': 'Source GeoJSON objects unchanged in assembled collections. Explicit in-memory make_valid repairs reported by feature ID; no modern geometry or gap filling.',
        'files': inventory, 'manifests': result}
    (output/'provenance.json').write_text(json.dumps(provenance,ensure_ascii=False,indent=2),encoding='utf8')
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, default=ROOT/'work'/'histogis-60c7453.zip')
    parser.add_argument('--output', type=Path, default=ROOT/'imports'/'histogis-1914')
    parser.add_argument('--download', action='store_true', help='Download official pinned CC BY 4.0 release if archive is absent')
    args = parser.parse_args(argv)
    try:
        if args.download and not args.archive.exists():
            args.archive.parent.mkdir(parents=True, exist_ok=True)
            with urllib.request.urlopen(URL, timeout=60) as response, args.archive.open('xb') as stream:
                while chunk := response.read(1024*1024): stream.write(chunk)
        for manifest in prepare(args.archive, args.output):
            print(manifest)
        print('PARTIAL case prepared. Federated-state partition is NOT available.')
        return 0
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        print(str(exc),file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
