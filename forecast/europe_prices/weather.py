"""Fixed-lead GFS inputs from Open-Meteo, shared between replay and daily scoring."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import requests

ZONES = json.loads(Path(__file__).with_name("zones.json").read_text())
SITES = [tuple(site) for zone in ZONES.values() for site in zone["sites"]]
UNITS = {"wind_speed_100m": "m/s", "temperature_2m": "°C", "shortwave_radiation": "W/m²"}
LEADS = range(2, 6)
FIELDS = {f"{name}_previous_day{d}": unit for name, unit in UNITS.items() for d in LEADS}


def download(sites, start, end):
    lat, lon = zip(*sites)
    r = requests.get(
        "https://previous-runs-api.open-meteo.com/v1/forecast",
        params={
            "latitude": ",".join(map(str, lat)),
            "longitude": ",".join(map(str, lon)),
            "hourly": ",".join(FIELDS),
            "wind_speed_unit": "ms",
            "models": "gfs_global",
            "start_date": str(start),
            "end_date": str(end),
            "timeformat": "unixtime",
            "cell_selection": "nearest",
            "timezone": "UTC",
        },
        timeout=40,
    )
    r.raise_for_status()
    payload = r.json()
    if not isinstance(payload, list):
        payload = [payload]
    for (a, b), raw in zip(sites, payload, strict=True):
        if not (
            abs(raw["latitude"] - a) < 0.3
            and abs(raw["longitude"] - b) < 0.3
            and raw["utc_offset_seconds"] == 0
        ):
            raise ValueError("Unexpected weather grid point")
        if any(raw["hourly_units"][k] != v for k, v in FIELDS.items()):
            raise ValueError("Unexpected weather units")
    return payload


def arrays(points, start, end):
    """[location, variable, lead, time]. Verify the entire UTC clock before indexing."""
    times = pd.date_range(start, end, freq="h", tz="UTC", inclusive="left")
    expected = (times.as_unit("s").asi8).tolist()
    if len(points) != len(SITES) or any(p["hourly"]["time"] != expected for p in points):
        raise ValueError("Missing hours or weather locations")
    values = np.asarray([[p["hourly"][key] for key in FIELDS] for p in points], dtype=np.float32)
    return values.reshape(len(points), len(UNITS), len(LEADS), len(times))


def forecast_hours(values, day, start):
    """Use only model vintages available by D 00 UTC. No historical observations."""
    from ..price_features import HOURS, boundary

    first = boundary(day)
    hours = np.arange(HOURS)
    origin = pd.Timestamp(day, tz="UTC")
    lead = int((first - origin).total_seconds() // 3600) + hours
    offset = int((origin - pd.Timestamp(start, tz="UTC")).total_seconds() // 3600)
    # Open-Meteo radiation is the previous hour's mean.
    valid = lead[None, :] + np.array([0, 0, 1])[:, None]
    lag = (valid + 23) // 24
    ticks = offset + valid
    if (
        lag.min() < min(LEADS)
        or lag.max() > max(LEADS)
        or ticks.min() < 0
        or ticks.max() >= values.shape[-1]
    ):
        raise ValueError("Forecast outside archived lead or time bounds")
    return values[:, np.arange(3)[:, None], lag - min(LEADS), ticks]
