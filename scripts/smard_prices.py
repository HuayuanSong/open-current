"""Fill missing wholesale intervals directly from Bundesnetzagentur | SMARD.de.

SMARD's market data are CC BY 4.0 (https://www.smard.de/home/datennutzung).
This runs after normalization and never advances the European map timestamp.
"""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from config import PRICE_ZONES
from fetch import write_json
from normalize import number

COUNTRIES_DIR = Path(__file__).resolve().parents[1] / "dist/data/countries"
# SMARD wholesale market price series, restricted to Open Current's existing zones.
FILTERS = {
    "DK1": 252, "DK2": 253, "DE-LU": 4169, "FR": 254, "AT": 4170,
    "BE": 4996, "CH": 259, "CZ": 261, "HU": 262, "IT-North": 255,
    "NL": 256, "NO2": 4997, "PL": 257, "SE4": 258, "SI": 260,
}
BERLIN = ZoneInfo("Europe/Berlin")
STEP = 15 * 60 * 1000


def week_start(ms):
    local = datetime.fromtimestamp(ms / 1000, BERLIN)
    return (local - timedelta(days=local.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)


def load_week(zone, monday):
    key = FILTERS[zone]
    start = int(monday.timestamp() * 1000)
    url = f"https://www.smard.de/app/chart_data/{key}/DE/{key}_DE_quarterhour_{start}.json"
    request = Request(url, headers={"User-Agent": "OpenCurrent/1.0 (public educational electricity explorer)"})
    with urlopen(request, timeout=7) as response:
        payload = json.load(response)
    end = int((monday + timedelta(days=7)).timestamp() * 1000)
    if payload["meta_data"]["version"] != 1 or not isinstance(payload["series"], list):
        raise ValueError("Unexpected SMARD price schema")
    rows = {}
    for expected, (stamp, value) in zip(range(start, end, STEP), payload["series"], strict=True):
        if type(stamp) is not int or stamp != expected or (value is not None and not number(value)):
            raise ValueError("Invalid SMARD quarter hour or price")
        if value is not None:
            rows[stamp] = value
    return rows


def published_intervals(now):
    """Expect the rest of today, plus tomorrow after the SDAC publication slot."""
    current = int(now.timestamp() * 1000) // STEP * STEP
    local = now.astimezone(BERLIN)
    days = 2 if (local.hour, local.minute) >= (12, 55) else 1
    end = (local + timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
    # Step in UTC so both 23- and 25-hour delivery days work.
    return range(current, int(end.timestamp() * 1000), STEP)


def fill_prices(directory, now):
    cutoff = int((now - timedelta(days=7)).timestamp() * 1000)
    needed = published_intervals(now)
    deadline = time.monotonic() + 60
    next_request = 0
    for zone, (country, _) in PRICE_ZONES.items():
        paths = [directory / f"{country}.json"]
        if zone == "DE-LU":
            paths.append(directory / "lu.json")
        targets = []
        missing = set()
        for path in paths:
            data = json.loads(path.read_text())
            series = data["prices"][zone]
            if series["intervalMinutes"] != 15:
                continue
            existing = {r["t"] for r in series["rows"] if number(r.get("value"))}
            missing.update(t for t in needed if t not in existing)
            targets.append((path, data, series, existing))
        if not missing:
            continue
        prices = {}
        for monday in sorted({week_start(t) for t in missing}):
            if max(next_request, time.monotonic()) >= deadline:
                print("SMARD time budget exhausted, retaining existing prices")
                return
            time.sleep(max(0, next_request - time.monotonic()))
            next_request = time.monotonic() + 1
            try:
                prices.update(load_week(zone, monday))
            except HTTPError as exc:
                print(f"SMARD {zone}: {exc}")
                if exc.code == 429 or exc.code >= 500 or (exc.headers or {}).get("Retry-After"):
                    return
            except (OSError, KeyError, TypeError, ValueError) as exc:
                print(f"SMARD {zone}: {exc}")
        for path, data, series, existing in targets:
            additions = {t: v for t, v in prices.items() if cutoff <= t < needed.stop and t not in existing}
            if additions:
                rows = {r["t"]: r for r in series["rows"]}
                rows.update({t: {"t": t, "value": v} for t, v in additions.items()})
                series["rows"] = [rows[t] for t in sorted(rows)]
                write_json(path, data)
                print(f"SMARD {path.stem}/{zone}: restored {len(additions)} intervals")


if __name__ == "__main__":
    fill_prices(COUNTRIES_DIR, datetime.now(timezone.utc))
