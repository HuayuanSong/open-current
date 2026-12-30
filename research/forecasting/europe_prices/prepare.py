"""Chronological replay of all 15 markets in one pass."""

import gzip
import json
from datetime import date, timedelta

import numpy as np
import pandas as pd

from forecast.europe_prices.features import inputs
from forecast.europe_prices.weather import SITES, ZONES, arrays, forecast_hours
from forecast.price_features import boundary

from .collect import CACHE, site_path

CUTS = [
    ("train", date(2026, 1, 1)),
    ("select", date(2026, 4, 1)),
    ("calibrate", date(2026, 7, 1)),
    ("test", date(2026, 12, 31)),
]


def auctions():
    raw = pd.read_csv(CACHE / "auction.csv", sep=";", dtype=str)
    ticks = pd.date_range(
        "2024-12-20", "2026-12-31", freq="15min", inclusive="left", tz="Europe/Berlin"
    )
    # SMARD labels ends in local wall time even when the clock jumps.
    wall = ticks.tz_localize(None)
    for col, clock in [("Start date", wall), ("End date", wall + pd.Timedelta(minutes=15))]:
        found = pd.to_datetime(raw[col], format="%b %d, %Y %I:%M %p")
        if not np.array_equal(found.to_numpy(), clock.to_numpy()):
            raise ValueError(f"Unexpected delivery times: {col}")
    series = {}
    for key, zone in ZONES.items():
        name = zone["source"] + " [€/MWh] Original resolutions"
        series[key] = pd.to_numeric(raw[name].str.replace(",", "").replace("-", None)).to_numpy()
    df = pd.DataFrame(series, index=ticks.tz_convert("UTC"))
    grouped = df.resample("h")
    return grouped.mean().where(grouped.count() == 4)


def prepare():
    auction = auctions()
    start = date(2025, 1, 2)
    weather = arrays(
        [json.loads(gzip.decompress(site_path(p).read_bytes())) for p in SITES],
        start,
        date(2026, 12, 31),
    )
    records = []
    skipped = []
    for stamp in pd.date_range("2025-01-01", "2026-12-26"):
        day = stamp.date()
        split, stop = next(c for c in CUTS if day < c[1])
        if day + timedelta(days=4) >= stop:
            continue
        idx = auction.index.get_loc(boundary(day))
        history = auction.iloc[idx - 168 : idx].to_numpy().T
        actual = auction.iloc[idx : idx + 72].to_numpy().T
        met = forecast_hours(weather, day, start)
        if not all(np.isfinite(v).all() for v in (history, actual, met)):
            skipped.append(str(day))
            continue
        x, scales, columns = inputs(day, history, met)
        records.append((str(day), split, x, actual, scales))
    dates, splits, x, y, scales = zip(*records)
    print(len(dates), "origins", len(skipped), "excluded", skipped[:5], flush=True)
    np.savez(
        CACHE / "study.npz",
        dates=dates,
        split=splits,
        x=x,
        y=y,
        scales=scales,
        columns=columns,
        skipped=skipped,
    )


if __name__ == "__main__":
    prepare()
