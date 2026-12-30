"""Frozen portable LightGBM models. Load the shared model only once per job."""

import gzip
import json
from functools import lru_cache
from pathlib import Path

import numpy as np

DIRECTORY = Path(__file__).with_name("models")


def manifest():
    return json.loads((DIRECTORY / "manifest.json").read_text())


@lru_cache
def load(name):
    import lightgbm as lgb

    with gzip.open(DIRECTORY / f"{name}.txt.gz", "rt") as stream:
        return lgb.Booster(model_str=stream.read())


def estimate(info, zone, columns, x, scale):
    if columns != info["columns"] or x.shape != (72, len(columns)) or not np.isfinite(x).all():
        raise ValueError(f"Invalid inputs for {zone}")
    model = load(info["zones"][zone]["model"])
    prices = scale * model.predict(x, num_threads=2)
    if not np.isfinite(prices).all():
        raise ValueError(f"Invalid output for {zone}")
    return prices
