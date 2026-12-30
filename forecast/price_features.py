"""Price features shared by the historical replay and daily CPU scoring."""

from datetime import timedelta

import numpy as np
import pandas as pd

from .features import AREAS, HOLIDAYS
from .weather_metadata import validate_locations

COPENHAGEN = "Europe/Copenhagen"
HOURS = 72
HISTORY = 168


def boundary(day):
    """First unknown delivery hour after the D+1 auction, on the Danish calendar."""
    return pd.Timestamp(day + timedelta(days=2), tz=COPENHAGEN).tz_convert("UTC")


def hourly(rows):
    """Do not interpret a partial or duplicated quarter-hour as an hourly price."""
    slots = {}
    for stamp, value in rows:
        if type(stamp) is not int or stamp % 900000:
            raise ValueError("Invalid quarter-hour timestamp")
        if type(value) not in (int, float) or not np.isfinite(value):
            continue
        if stamp in slots:
            raise ValueError("Duplicate quarter hour")
        slots[stamp] = value
    return {
        t: sum(slots[t + step] for step in range(0, 3600000, 900000)) / 4
        for t in slots
        if t % 3600000 == 0 and all(t + step in slots for step in range(0, 3600000, 900000))
    }


def window(prices, day, *, outcomes=False):
    first = int(boundary(day).timestamp()) * 1000
    offsets = range(HOURS) if outcomes else range(-HISTORY, 0)
    return np.array([[prices[zone][first + i * 3600000] for i in offsets] for zone in AREAS])


def features(day, points, history):
    validate_locations(points)
    if history.shape != (2, HISTORY) or not np.isfinite(history).all():
        raise ValueError("Missing or invalid auction history")
    first = boundary(day)
    hours = pd.date_range(first, periods=HOURS, freq="h")
    local = hours.tz_convert(COPENHAGEN)
    h = local.hour.to_numpy()
    dow = local.dayofweek.to_numpy()
    index = np.arange(HOURS)
    angle = 2 * np.pi * local.dayofyear.to_numpy() / 365.25
    cols = dict(
        hour=h,
        weekday=dow,
        weekend=dow >= 5,
        holiday=np.array([v in HOLIDAYS for v in local.date]),
        hour_sin=np.sin(h * np.pi / 12),
        hour_cos=np.cos(h * np.pi / 12),
        year_sin=np.sin(angle),
        year_cos=np.cos(angle),
        lead=index // 24,
    )
    for i in range(24):
        cols[f"clock_{i}"] = h == i
    # Shortwave radiation is the previous hour's mean at its end timestamp.
    offset = int((first - pd.Timestamp(day, tz="UTC")).total_seconds() / 3600)
    expected = (
        pd.date_range(pd.Timestamp(day, tz="UTC"), periods=120, freq="h")
        .strftime("%Y-%m-%dT%H:%M")
        .tolist()
    )
    if any(p["hourly"]["time"] != expected for p in points):
        raise ValueError("Wrong ECMWF forecast vintage or horizon")
    for area, zone in enumerate(AREAS):
        group = [p["hourly"] for p in points[3 * area : 3 * area + 3]]

        def readings(name, shift=0):
            start = offset + shift
            return np.array([p[name][start : start + HOURS] for p in group], dtype=float)

        wind = readings("wind_speed_100m")
        light = readings("shortwave_radiation", 1)
        temp = readings("temperature_2m").mean(axis=0)
        cols[f"{zone}_wind"] = wind.mean(axis=0)
        cols[f"{zone}_wind_power"] = np.clip((wind**3 - 27) / (12**3 - 27), 0, 1).mean(axis=0)
        cols[f"{zone}_wind_spread"] = wind.std(axis=0)
        cols[f"{zone}_solar"] = light.mean(axis=0)
        cols[f"{zone}_temperature"] = temp
        cols[f"{zone}_heating"] = np.maximum(18 - temp, 0)
    frames = []
    for area, zone in enumerate(AREAS):
        x = dict(cols)
        x["east"] = np.full(HOURS, area)
        x["wind"] = cols[f"{zone}_wind_power"]
        x["solar"] = cols[f"{zone}_solar"]
        x["supply"] = x["wind"] + 0.00075 * x["solar"]
        x["daily_supply"] = x["supply"].reshape(3, 24).mean(axis=1).repeat(24)
        past = history[area].reshape(7, 24)
        for lag in (1, 2, 3):
            x[f"day_{lag}"] = past[-lag, index % 24]
        x["week"] = history[area, index]
        x["median"] = np.median(past, axis=0)[index % 24]
        x["other"] = history[1 - area, -24 + index % 24]
        for n in (1, 3, 7):
            x[f"level_{n}"] = np.full(HOURS, past[-n:].mean())
        x["spread"] = np.full(HOURS, past[-1].std())
        x["last"] = np.full(HOURS, past[-1, -1])
        x["peak"] = np.full(HOURS, past[-1].max())
        x["floor"] = np.full(HOURS, past[-1].min())
        x["peak_hour"] = ((h >= 16) & (h < 21)) | ((h >= 7) & (h < 10))
        x["weekend_peak"] = x["peak_hour"] & (dow >= 5)
        frames.append(pd.DataFrame(x, dtype=float))
    result = pd.concat(frames, ignore_index=True)
    if not np.isfinite(result.to_numpy()).all():
        raise ValueError("Non-finite price inputs")
    return result


def normalized_history(history):
    """Express each zone's prices in units of its own recent market level."""
    scales = np.maximum(40.0, np.quantile(history, 0.75, axis=1))
    return history / scales[:, None], scales
