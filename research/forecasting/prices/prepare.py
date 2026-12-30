"""Build the locked chronological experiment from archived forecast runs and prices."""

import gzip
import json
from datetime import date, timedelta

import numpy as np

from forecast.price_features import AREAS, features, hourly, normalized_history, window

from .collect import CACHE
from .weather import days, source

SPLITS = [
    ("train", date(2026, 4, 1)),
    ("select", date(2026, 6, 1)),
    ("calibrate", date(2026, 9, 1)),
    ("test", date(2026, 12, 31)),
]


def prepare():
    prices = {}
    for area in AREAS:
        weeks = sorted((CACHE / area).glob("*.json"))
        prices[area] = hourly(pair for path in weeks for pair in json.loads(path.read_text()))
    records, excluded = [], {}
    for day in days():
        split, stop = next(pair for pair in SPLITS if day < pair[1])
        if day + timedelta(days=4) >= stop:
            continue
        try:
            with gzip.open(source(day)) as stream:
                raw = json.load(stream)
            history = window(prices, day)
            target = window(prices, day, outcomes=True)
            frame = features(day, raw["data"], history)
            relative, scale = normalized_history(history)
            scaled = features(day, raw["data"], relative)
        except (KeyError, ValueError, FileNotFoundError) as error:
            excluded[str(day)] = str(error)
            continue
        records.append((str(day), split, history, target, frame.values, scaled.values, scale))
    names = frame.columns.tolist()
    dates, splits, past, targets, inputs, scaled_x, scales = zip(*records)
    np.savez_compressed(
        CACHE / "study.npz",
        dates=dates,
        split=splits,
        past=past,
        y=targets,
        x=inputs,
        names=names,
        scaled_x=scaled_x,
        scales=scales,
    )
    print(len(dates), dates[0], dates[-1], len(excluded), list(excluded.items())[:5])
    (CACHE / "excluded.json").write_text(json.dumps(excluded))


if __name__ == "__main__":
    prepare()
