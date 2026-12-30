"""Publish hourly auction prices and track a separate prospective price study."""

import json
from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import data
from .price_evaluation import NAIVE, assess
from .price_features import (
    AREAS,
    COPENHAGEN,
    HOURS,
    boundary,
    features,
    hourly,
    normalized_history,
    window,
)
from .price_model import load_manifest, predict

HOUR_MS = 3600000
REQUIRED = 60
OPPORTUNITIES = 70
VERSION = "dk-relative-1"


def auction_prices(country):
    result = {}
    for area in AREAS:
        feed = country["prices"][area]
        if feed["intervalMinutes"] != 15:
            raise ValueError(f"Unsupported price interval for {area}")
        result[area] = hourly((r["t"], r["value"]) for r in feed["rows"])
    return result


def opportunity(at):
    """After the 00 UTC weather release, before the next auction closes."""
    day = (at.tz_convert("UTC") - pd.Timedelta(hours=12, minutes=15)).date()
    local = at.tz_convert(COPENHAGEN)
    if local.date() > day and local.hour >= 12:
        return None
    return day


def issue(day, at, weather, prices):
    if opportunity(at) != day:
        return None
    first = int(boundary(day).timestamp()) * 1000
    run = weather.get(str(day))
    if not run or not run.get("data") or not run.get("retrievedAt"):
        return None
    retrieved = pd.Timestamp(run["retrievedAt"])
    if retrieved.tzinfo is None or not pd.Timestamp(day, tz="UTC") <= retrieved <= at:
        return None
    if any(max(prices[area], default=first) >= first for area in AREAS):
        return None
    try:
        history = window(prices, day)
    except KeyError:
        return None
    relative, scales = normalized_history(history)
    frame = features(day, run["data"], relative)
    manifest = load_manifest()
    if manifest["version"] != VERSION:
        raise ValueError("Price model does not match the trial")
    estimates = predict(frame, manifest) * scales[:, None]
    record = dict(
        day=str(day), issuedAt=at.isoformat(), first=first, weatherRetrievedAt=run["retrievedAt"]
    )
    for i, area in enumerate(AREAS):
        series = frame.iloc[i * HOURS : (i + 1) * HOURS]
        record[area] = {
            "relative": estimates[i].round(4).tolist(),
            "widths": (np.array(manifest["widths"][area]) * scales[i]).round(4).tolist(),
            "actual": [None] * HOURS,
            **{name: (series[name].to_numpy() * scales[i]).round(4).tolist() for name in NAIVE},
        }
    return record


def resolve(record, prices, at):
    """Freeze first-seen auction results. Never fill gaps from another model."""
    if pd.Timestamp(record["issuedAt"]) >= at:
        return
    local = at.tz_convert(COPENHAGEN)
    # Allow tomorrow's results only after today's auction closes.
    stop = boundary(local.date() if local.hour >= 12 else local.date() - timedelta(days=1))
    end = int(stop.timestamp()) * 1000
    for area in AREAS:
        actual = record[area]["actual"]
        for i, value in enumerate(actual):
            stamp = record["first"] + i * HOUR_MS
            if value is None and stamp < end and stamp in prices[area]:
                actual[i] = round(prices[area][stamp], 4)


def complete(record):
    return all(None not in record[area]["actual"] for area in AREAS)


def review(issues):
    scores = {}
    for area in AREAS:
        arrays = {
            key: np.array([record[area][key] for record in issues])
            for key in [*NAIVE, "relative", "actual", "widths"]
        }
        actual, widths = arrays.pop("actual"), arrays.pop("widths")
        scores[area] = assess(arrays, actual, "relative", widths)
    return scores


def advance(trial, at, weather, prices):
    if trial["version"] != VERSION:
        raise ValueError("Refusing to mix price model versions")
    if trial.get("final"):
        return
    issues = trial["issues"]
    for record in issues:
        if not complete(record):
            resolve(record, prices, at)
    settled = [r for r in issues if complete(r)]
    trial["settled"] = len(settled)
    start = date.fromisoformat(trial["start"])
    if len(settled) >= REQUIRED:
        trial["final"] = dict(
            status="review",
            scores=review(settled[:REQUIRED]),
            dates=[r["day"] for r in settled[:REQUIRED]],
        )
        return
    if at.date() >= start + timedelta(days=OPPORTUNITIES + 7):
        trial["final"] = dict(status="insufficient coverage")
        return
    day = opportunity(at)
    if day is None or not start <= day < start + timedelta(days=OPPORTUNITIES):
        return
    if issues and str(day) <= issues[-1]["day"]:
        return
    record = issue(day, at, weather, prices)
    if record:
        issues.append(record)


def public_prices(prices, at, trial):
    """Only matched hours may expose trial estimates in the web application."""
    start = int(at.floor("h").timestamp()) * 1000
    result = dict(
        checkedAt=at.isoformat(),
        version=trial["version"],
        settled=trial["settled"],
        required=REQUIRED,
    )
    for area in AREAS:
        output = result[area] = dict(
            published=[
                [t, round(value, 4)]
                for t, value in sorted(prices[area].items())
                if start <= t < start + HOURS * HOUR_MS
            ]
        )
        for record in reversed(trial["issues"]):
            values = record[area]
            pairs = [
                [record["first"] + i * HOUR_MS, actual, values["relative"][i]]
                for i, actual in enumerate(values["actual"])
                if actual is not None
            ]
            if pairs:
                output["comparison"] = dict(issuedAt=record["issuedAt"], pairs=pairs)
                break
    return result


def run(directory=data.PUBLIC_PATH.parent):
    state_path = directory / "forecast-state.json.gz"
    public_path = directory / "forecasts.json"
    public = json.loads(public_path.read_text())
    prices = auction_prices(json.loads((directory / "countries/dk.json").read_text()))
    state = data.read_state(state_path)
    at = data.now()
    day = opportunity(at) or at.date()
    before = json.dumps(state.get("priceTrial"))
    trial = state.setdefault(
        "priceTrial", dict(version=VERSION, start=str(day), issues=[], settled=0)
    )
    try:
        if not state_path.exists():
            raise ValueError("Missing forecast checkpoint")
        advance(trial, at, state["weather"], prices)
        if json.dumps(trial) != before:
            data.write_state(state, state_path)
    finally:
        # Keep actual auction results available even if model scoring failed.
        public["prices"] = public_prices(prices, at, trial)
        temporary = public_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(public, separators=(",", ":"), allow_nan=False) + "\n")
        temporary.replace(public_path)
    print(f"Price study: {len(trial['issues'])} issued, {trial['settled']} complete.")
    if trial.get("final"):
        print(json.dumps(trial["final"]))


if __name__ == "__main__":
    run()
