"""Non-commercial, resumable backfill of DK1/DK2 auction results for research."""

import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[3]

CACHE = ROOT / ".cache/price-study"


def collect():
    sys.path.insert(0, str(ROOT / "scripts"))
    from smard_prices import BERLIN, load_week, write_json

    day = datetime(2024, 12, 16, tzinfo=BERLIN)
    while day <= datetime(2026, 12, 28, tzinfo=BERLIN):
        for zone in ("DK1", "DK2"):
            path = CACHE / zone / f"{day.date()}.json"
            if path.exists():
                continue
            try:
                rows = load_week(zone, day)
            except HTTPError as exc:
                if exc.code != 404:
                    raise
                print(day, zone, "missing")
            else:
                write_json(path, sorted(rows.items()))
                print(day, zone, len(rows), flush=True)
            time.sleep(1.05)
        day += timedelta(days=7)


if __name__ == "__main__":
    collect()
