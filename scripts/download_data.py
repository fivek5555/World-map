"""Prepare the map data, optionally including global relief and ocean depth."""
import argparse
import hashlib
import sys
from pathlib import Path
from urllib.request import urlopen

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
sys.path.insert(0, str(DATA_DIR.parent))
from worldforge.hydro_data import SOURCES, prepare_hydrography

BASE_URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/"
DATASETS = {
    **SOURCES,
    "ne_10m_populated_places.geojson": "9b8e3de09048ef00dfc70357dbb9fa324493f214b5e0ae4daf1aa79a8d10116b",
    "ne_110m_admin_0_countries.geojson": "6866c877d39cba9c357620878839b336d569f8c662d3cfab4cb1dbe2d39c977f",
    "ne_10m_admin_1_states_provinces.geojson": "22d0e3ad85eb3e27f17cabf8ba2d50e554fbc27a87796ff891d958185da62fb5",
}


def ensure_archive(source):
    ARCHIVE, SHA256, URL = source.ARCHIVE, source.SHA256, source.URL
    ARCHIVE.parent.mkdir(parents=True, exist_ok=True)
    if not ARCHIVE.exists():
        from tempfile import NamedTemporaryFile
        temp = None
        try:
            with NamedTemporaryFile(dir=ARCHIVE.parent, suffix='.download', delete=False) as out:
                temp = Path(out.name)
                digest = hashlib.sha256()
                with urlopen(URL, timeout=150) as response:
                    while chunk := response.read(1024 * 1024):
                        out.write(chunk)
                        digest.update(chunk)
            if digest.hexdigest() != SHA256:
                raise SystemExit(f"{ARCHIVE.name} SHA256 mismatch. Existing data unchanged.")
            temp.rename(ARCHIVE)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--terrain', action='store_true',
                        help='Also fetch SR_LR and prepare the global terrain pyramid.')
    parser.add_argument('--ocean', action='store_true',
                        help='Also prepare the Natural Earth bathymetry pyramid.')
    parser.add_argument('--ocean-only', action='store_true',
                        help='Prepare just ocean tiles and their required inputs.')
    args = parser.parse_args()
    from worldforge.hydro_data import LAND, LAKES
    if args.ocean_only and args.terrain:
        parser.error('--ocean-only cannot be combined with --terrain')
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    for filename, expected in DATASETS.items():
        if args.ocean_only and filename not in (LAND, LAKES):
            continue
        target = DATA_DIR / filename
        if target.exists():
            with target.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() == expected:
                    print(f"Already verified: {filename}")
                    continue
            if args.ocean_only:
                raise SystemExit(f"SHA256 mismatch for {filename}. Existing data unchanged.")
        with urlopen(BASE_URL + filename, timeout=90) as response:
            payload = response.read()
        if hashlib.sha256(payload).hexdigest() != expected:
            raise SystemExit(f"SHA256 mismatch for {filename}; existing data was not changed.")
        temporary = target.with_suffix(".download")
        temporary.write_bytes(payload)
        temporary.replace(target)
        print(f"Downloaded verified Natural Earth data: {target}")

    if args.ocean or args.ocean_only:
        from worldforge import ocean_data
        ensure_archive(ocean_data)
        ocean_data.prepare_ocean()
        if args.ocean_only:
            return
    from worldforge.places import prepare_places
    prepare_places()
    print("Built verified city catalogue")
    prepare_hydrography()
    if args.terrain:
        from worldforge import terrain_data
        ensure_archive(terrain_data)
        terrain_data.prepare_terrain()


if __name__ == "__main__":
    main()
