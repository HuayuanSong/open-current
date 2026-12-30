"""Reuse archived 00 UTC ECMWF vintages. Fetch only missing five-day runs."""

import gzip
import json
import time
from datetime import date, timedelta

from ..fetch_data import CACHE, CONFIG, fetch

DIRECTORY = CACHE.parent / "price-study/weather"


def days():
    day = date(2025, 1, 1)
    while day <= date(2026, 12, 26):
        yield day
        day += timedelta(days=1)


def source(day):
    refit = CACHE.parent / f"weather-retrain/weather/{day:%Y%m%d}T00.json.gz"
    return refit if refit.exists() else DIRECTORY / f"{day}.json.gz"


def collect():
    state = DIRECTORY.parent / "live-state.gz"
    if state.exists():
        with gzip.open(state) as f:
            saved = json.load(f)["weather"]
        DIRECTORY.mkdir(parents=True, exist_ok=True)
        for key, entry in saved.items():
            path = DIRECTORY / f"{key}.json.gz"
            if entry.get("data") and not path.exists():
                with gzip.open(path, "wt") as dest:
                    json.dump(entry, dest)
    locations = CONFIG["locations"]
    for day in days():
        if source(day).exists():
            continue
        if fetch(
            "https://single-runs-api.open-meteo.com/v1/forecast",
            {
                "latitude": ",".join(str(p["latitude"]) for p in locations),
                "longitude": ",".join(str(p["longitude"]) for p in locations),
                "hourly": ",".join(CONFIG["variables"]),
                "models": CONFIG["weather_model"],
                "run": f"{day}T00:00",
                "forecast_days": 5,
                "timezone": "UTC",
                "wind_speed_unit": "ms",
                "cell_selection": "nearest",
            },
            source(day),
        ):
            print(day, flush=True)
            time.sleep(1.5)


if __name__ == "__main__":
    collect()
