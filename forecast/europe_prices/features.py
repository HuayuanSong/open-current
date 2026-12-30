"""One causal feature pipeline for shared and local market models."""

from functools import lru_cache

import holidays
import numpy as np
import pandas as pd

from ..price_features import COPENHAGEN, HISTORY, HOURS, boundary, normalized_history
from .weather import SITES, ZONES


@lru_cache
def calendar(area):
    return holidays.country_holidays(area.upper(), years=range(2024, 2033))


def inputs(day, history, weather):
    """Rows are ordered by zone, then elapsed delivery hour."""
    n = len(ZONES)
    if history.shape != (n, HISTORY) or weather.shape != (len(SITES), 3, HOURS):
        raise ValueError("Mismatched market history or weather shape")
    prices, scales = normalized_history(history)
    local = pd.date_range(boundary(day), periods=HOURS, freq="h").tz_convert(COPENHAGEN)
    h = local.hour.to_numpy()
    dow = local.day_of_week.to_numpy()
    i = np.arange(HOURS)
    day_angle = 2 * np.pi * local.day_of_year.to_numpy() / 365.25
    common = dict(
        hour=h,
        weekday=dow,
        weekend=dow >= 5,
        lead=i // 24,
        clock_sin=np.sin(h * np.pi / 12),
        clock_cos=np.cos(h * np.pi / 12),
        season_sin=np.sin(day_angle),
        season_cos=np.cos(day_angle),
        evening=(h >= 16) & (h < 21),
        morning=(h >= 7) & (h < 10),
    )
    # Keep the distribution across sites as well as mean wind/solar proxies.
    groups = np.split(weather, np.cumsum([len(z["sites"]) for z in ZONES.values()])[:-1])
    wind, temp, sun = np.array([group.mean(axis=0) for group in groups]).transpose(1, 0, 2)
    power = np.array(
        [np.clip((group[:, 0] ** 3 - 27) / (12**3 - 27), 0, 1).mean(axis=0) for group in groups]
    )
    supply = power + sun * 0.00075
    germany = list(ZONES).index("DE-LU")
    german = groups[germany]
    common.update(
        de_wind=power[germany],
        de_sun=sun[germany],
        de_temp=temp[germany],
        de_north=german[:2, 0].mean(axis=0),
        de_south=german[-2:, 2].mean(axis=0),
        de_daily=supply[germany].reshape(3, 24).mean(axis=1).repeat(24),
        de_price=prices[germany, -24 + i % 24],
    )
    rows = []
    for j, zone in enumerate(ZONES.values()):
        group = groups[j]
        peers = [list(ZONES).index(p) for p in zone["near"]]
        region = prices[j].reshape(7, 24)
        selected = prices[peers][:, -24:][:, i % 24]
        public_days = calendar(zone["area"])
        x = dict(
            common,
            zone=np.full(HOURS, j),
            holiday=np.array([d in public_days for d in local.date]),
            temp=temp[j],
            heating=np.maximum(18 - temp[j], 0),
            wind=wind[j],
            power=power[j],
            wind_sd=group[:, 0].std(axis=0),
            sun=sun[j],
            sun_sd=group[:, 2].std(axis=0),
            temp_sd=group[:, 1].std(axis=0),
            supply=supply[j],
            daily_supply=supply[j].reshape(3, 24).mean(axis=1).repeat(24),
            peer_wind=power[peers].mean(axis=0),
            peer_sun=sun[peers].mean(axis=0),
            peer_temp=temp[peers].mean(axis=0),
            peer_price=selected.mean(axis=0),
            peer_spread=selected.std(axis=0),
            peer_ratio=np.full(HOURS, scales[peers].mean() / scales[j]),
            day_1=region[-1, i % 24],
            day_2=region[-2, i % 24],
            day_3=region[-3, i % 24],
            week=prices[j, i],
            median=np.median(region, axis=0)[i % 24],
            typical=region.mean(axis=0)[i % 24],
            volatility=region.std(axis=0)[i % 24],
        )
        for lag in (1, 3, 7):
            x[f"level_{lag}"] = np.full(HOURS, region[-lag:].mean())
        for label, stat in [
            ("last", region[-1, -1]),
            ("spread", region[-1].std()),
            ("peak", region[-1].max()),
            ("floor", region[-1].min()),
        ]:
            x[label] = np.full(HOURS, stat)
        rows.append(np.column_stack(list(x.values())))
    return np.asarray(rows, dtype="float32"), scales, list(x)
