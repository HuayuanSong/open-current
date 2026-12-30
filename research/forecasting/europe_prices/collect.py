"""Resumable research backfill for the European price panel."""

import gzip
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

from forecast.europe_prices.weather import SITES, ZONES, download

ROOT = Path(__file__).resolve().parents[3]
CACHE = ROOT / ".cache/eu-prices"


def collect_prices():
    target = CACHE / "auction.csv"
    if target.exists():
        return
    sys.path.insert(0, str(ROOT / "scripts"))
    from smard_prices import BERLIN, FILTERS

    assert set(FILTERS) == set(ZONES)
    q = dict(
        format="CSV",
        moduleIds=[8000000 + k for k in FILTERS.values()],
        region="DE",
        timestamp_from=int(datetime(2024, 12, 20, tzinfo=BERLIN).timestamp() * 1000),
        timestamp_to=int(datetime(2026, 12, 31, tzinfo=BERLIN).timestamp() * 1000),
        type="quarterhour",
        language="en",
    )
    r = requests.post(
        "https://www.smard.de/nip-download-manager/nip/download/market-data",
        json=dict(request_form=[q]),
        timeout=90,
    )
    r.raise_for_status()
    if not r.text.lstrip("\ufeff").startswith("Start date;"):
        raise ValueError("Unexpected SMARD response")
    target.write_bytes(r.content)


def site_path(site):
    return CACHE / f"gfs-{site[0]}-{site[1]}.json.gz"


def collect():
    CACHE.mkdir(exist_ok=True, parents=True)
    collect_prices()
    for i, site in enumerate(SITES):
        path = site_path(site)
        if path.exists():
            continue
        (point,) = download([site], "2025-01-02", "2026-12-30")
        temporary = path.with_suffix(".tmp")
        with gzip.open(temporary, "wt", compresslevel=3) as f:
            json.dump(point, f)
        temporary.replace(path)
        print(i + 1, len(SITES), site, flush=True)
        time.sleep(8.5)


if __name__ == "__main__":
    collect()
