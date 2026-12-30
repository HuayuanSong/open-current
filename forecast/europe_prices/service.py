"""One real issue per market/day. The Danish study keeps its separate decision."""

import json
from datetime import timedelta

import numpy as np
import pandas as pd
import requests

from .. import data
from ..price_features import COPENHAGEN, HISTORY, HOURS, boundary, hourly
from ..prices import HOUR_MS, opportunity
from .features import inputs
from .models import estimate, manifest
from .weather import SITES, ZONES, arrays, download, forecast_hours


def auctions(directory):
    prices = {}
    for key, zone in ZONES.items():
        path = directory / "countries" / f"{zone['area']}.json"
        try:
            feed = json.loads(path.read_text())["prices"][key]
            if feed["intervalMinutes"] != 15:
                raise ValueError("Expected quarter hours")
            prices[key] = hourly((row["t"], row["value"]) for row in feed["rows"])
        except (KeyError, ValueError, TypeError, OSError) as exc:
            print(f"{key} auction feed unavailable: {exc}")
            prices[key] = {}
    return prices


def freeze_outcomes(records, prices, at):
    local = at.tz_convert(COPENHAGEN)
    last = local.date() if local.hour >= 12 else local.date() - timedelta(days=1)
    stop = int(boundary(last).timestamp() * 1000)
    for record in records:
        if record["first"] >= stop or pd.Timestamp(record["issuedAt"]) >= at:
            continue
        for key, item in record["zones"].items():
            for i, actual in enumerate(item["actual"]):
                if actual is not None:
                    continue
                t = record["first"] + i * HOUR_MS
                if t < stop and t in prices[key]:
                    item["actual"][i] = round(prices[key][t], 4)


def score(records, prices, info, day, clock=data.now, fetch=download):
    first = int(boundary(day).timestamp() * 1000)
    latest = records[-1] if records else None
    if latest and latest["day"] > str(day):
        return
    existing = latest if latest and latest["day"] == str(day) else None
    pending = set(ZONES) - set(existing["zones"] if existing else {})
    if not pending or any(max(p, default=0) >= first for p in prices.values()):
        return
    ticks = range(first - HISTORY * HOUR_MS, first, HOUR_MS)
    history = np.array([[prices[key].get(t, np.nan) for t in ticks] for key in ZONES])
    usable = {k for k, h in zip(ZONES, history, strict=True) if np.isfinite(h).all()}
    pending = {k for k in pending if {k, "DE-LU", *ZONES[k]["near"]} <= usable}
    if not pending:
        return
    start = day + timedelta(days=1)
    end = day + timedelta(days=5)
    points = fetch(SITES, start, end - timedelta(days=1))
    retrieved = clock()
    weather = forecast_hours(arrays(points, start, end), day, start)
    x, scales, columns = inputs(day, history, weather)
    zones = {}
    for j, key in enumerate(ZONES):
        if key not in pending or not np.isfinite(x[j]).all():
            continue
        pred = estimate(info, key, columns, x[j], scales[j])
        baseline = info["zones"][key]["baseline"]
        zones[key] = dict(
            predicted=pred.round(4).tolist(),
            actual=[None] * HOURS,
            baseline=(x[j, :, columns.index(baseline)] * scales[j]).round(4).tolist(),
        )
    issued = clock()
    if not zones or opportunity(issued) != day:
        return
    for item in zones.values():
        item.update(issuedAt=issued.isoformat(), weatherRetrievedAt=retrieved.isoformat())
    if existing:
        existing["zones"].update(zones)
    else:
        records.append(dict(day=str(day), first=first, issuedAt=issued.isoformat(), zones=zones))


def measured(records, key):
    matched = [
        (abs(actual - estimate), abs(actual - reference))
        for record in records
        if key in record["zones"]
        for values in [record["zones"][key]]
        for actual, estimate, reference in zip(
            values["actual"], values["predicted"], values["baseline"], strict=True
        )
        if actual is not None
    ]
    if not matched:
        return None
    model, simple = np.mean(matched, axis=0)
    return dict(hours=len(matched), mae=round(float(model), 2), baselineMAE=round(float(simple), 2))


def public(prices, records, info, at):
    start = int(at.floor("h").timestamp() * 1000)
    stop = start + HOURS * HOUR_MS
    zones = {}
    day = opportunity(at)
    latest = records[-1] if records and day and records[-1]["day"] == str(day) else None
    for key, meta in ZONES.items():
        actual = [[t, round(v, 4)] for t, v in sorted(prices[key].items()) if start <= t < stop]
        approved = info["zones"][key]["release"] and key not in ("DK1", "DK2")
        result = zones[key] = dict(
            label=meta["label"],
            center=meta["center"],
            published=actual,
            eligible=approved,
            performance=measured(records, key) if approved else None,
        )
        # Never backfill missing auction hours using earlier estimates.
        if not (
            approved
            and latest
            and actual
            and key in latest["zones"]
            and actual[-1][0] + HOUR_MS == latest["first"]
        ):
            continue
        values = latest["zones"][key]
        expires = pd.Timestamp(day + timedelta(days=1), tz=COPENHAGEN).replace(hour=12)
        result.update(
            issuedAt=values["issuedAt"],
            expiresAt=expires.isoformat(),
            estimates=[
                [latest["first"] + i * HOUR_MS, v]
                for i, v in enumerate(values["predicted"])
                if latest["first"] + i * HOUR_MS >= start
            ],
        )
    return dict(version=info["version"], checkedAt=at.isoformat(), zones=zones)


def run(directory=data.PUBLIC_PATH.parent, clock=data.now, fetch=download):
    state_path = directory / "forecast-state.json.gz"
    path = directory / "forecasts.json"
    if not state_path.exists():
        raise ValueError("Missing forecast checkpoint")
    state = data.read_state(state_path)
    info = manifest()
    archive = state.setdefault("europePriceTrial", dict(version=info["version"], issues=[]))
    if archive["version"] != info["version"]:
        raise ValueError("Price versions do not match")
    prices = auctions(directory)
    records = archive["issues"]
    before = json.dumps(records)
    at = clock()
    records[:] = [r for r in records if pd.Timestamp(r["issuedAt"]) >= at - pd.Timedelta(days=90)]
    freeze_outcomes(records, prices, at)
    day = opportunity(at)
    if day:
        try:
            score(records, prices, info, day, clock, fetch)
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            print(f"::warning::European estimate deferred: {exc}")
    if before != json.dumps(records):
        data.write_state(state, state_path)
    payload = json.loads(path.read_text())
    payload["markets"] = public(prices, records, info, clock())
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, separators=(",", ":"), allow_nan=False) + "\n")
    tmp.replace(path)
    print(
        "European issues:",
        len(records),
        "Latest:",
        records[-1]["day"] if records else None,
        "Markets:",
        list(records[-1]["zones"]) if records else [],
        "Estimates on map:",
        [k for k, v in payload["markets"]["zones"].items() if v.get("estimates")],
    )


if __name__ == "__main__":
    run()
