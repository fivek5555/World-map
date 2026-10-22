"""Fetch fixed, hash-verified Natural Earth ADM0 and ADM1 releases."""
import hashlib
from pathlib import Path
from urllib.request import urlopen

BASE_URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/"
DATASETS = {
    "ne_110m_admin_0_countries.geojson": "6866c877d39cba9c357620878839b336d569f8c662d3cfab4cb1dbe2d39c977f",
    "ne_10m_admin_1_states_provinces.geojson": "22d0e3ad85eb3e27f17cabf8ba2d50e554fbc27a87796ff891d958185da62fb5",
}
DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    for filename, expected in DATASETS.items():
        target = DATA_DIR / filename
        if target.exists():
            with target.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() == expected:
                    print(f"Already verified: {filename}")
                    continue
        with urlopen(BASE_URL + filename, timeout=90) as response:
            payload = response.read()
        if hashlib.sha256(payload).hexdigest() != expected:
            raise SystemExit(f"SHA256 mismatch for {filename}; existing data was not changed.")
        temporary = target.with_suffix(".download")
        temporary.write_bytes(payload)
        temporary.replace(target)
        print(f"Downloaded verified Natural Earth data: {target}")


if __name__ == "__main__":
    main()
