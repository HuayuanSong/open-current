"""Integrity checks for the European price models and the independent archive."""

import json
import unittest
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from forecast.europe_prices import service
from forecast.europe_prices.weather import FIELDS, SITES, ZONES, arrays, forecast_hours
from forecast.price_features import boundary

H = service.HOUR_MS


class EuropeanPriceTests(unittest.TestCase):
    def setUp(self):
        self.day = date(2026, 12, 30)
        self.at = pd.Timestamp("2026-12-30T16:00Z")
        self.first = int(boundary(self.day).timestamp()) * 1000
        self.prices = {
            k: {self.first - i * H: float(i % 24 - 2) for i in range(1, 169)} for k in ZONES
        }
        self.info = service.manifest()
        self.records = []

    def fake_weather(self, sites, start, end):
        times = pd.date_range(start, end + timedelta(days=1), tz="UTC", freq="h", inclusive="left")
        fields = {k: [6.0] * len(times) for k in FIELDS}
        point = {"hourly": dict(fields, time=times.as_unit("s").asi8.tolist())}
        return [point] * len(sites)

    def score(self):
        service.score(
            self.records, self.prices, self.info, self.day, lambda: self.at, self.fake_weather
        )

    def test_correct_vintage_for_both_timezone_offsets_and_solar_end(self):
        for day in [date(2026, 1, 1), date(2026, 7, 1), date(2026, 10, 23)]:
            met = np.tile(np.arange(2, 6)[None, None, :, None], (len(SITES), 3, 1, 96))
            values = forecast_hours(met, day, day + timedelta(days=1))
            self.assertEqual(values.shape, (len(SITES), 3, 72))
            first = (boundary(day) - pd.Timestamp(day, tz="UTC")).total_seconds() / 3600
            for i in range(72):
                self.assertEqual(values[0, 0, i], np.ceil((first + i) / 24))
                self.assertEqual(values[0, 2, i], np.ceil((first + i + 1) / 24))

    def test_invalid_archive_clock_is_rejected(self):
        start = self.day + timedelta(days=1)
        end = start + timedelta(days=4)
        raw = self.fake_weather(SITES, start, end - timedelta(days=1))
        raw[0]["hourly"]["time"][2] += 3600
        with self.assertRaises(ValueError):
            arrays(raw, start, end)

    def test_models_cannot_publish_without_individual_validation(self):
        root = Path(__file__).resolve().parents[1]
        evidence = json.loads(
            (root / "research/forecasting/europe_prices/results.json").read_text()
        )
        self.assertEqual(set(ZONES), set(self.info["zones"]))
        for key, z in self.info["zones"].items():
            result = evidence["zones"][key]
            self.assertEqual(z["model"], "shared" if result["winner"] == "shared" else key)
            self.assertEqual(z["release"], result["released"])
            if z["release"]:
                self.assertTrue(result["passes"])
                self.assertGreater(result["correctedLower"], 0)
                self.assertGreaterEqual(evidence["counts"]["test"], 120)
                self.assertNotIn(key, ["DK1", "DK2"])

    def test_frozen_real_models_and_danish_separation(self):
        self.score()
        (record,) = self.records
        self.assertEqual(set(record["zones"]), set(ZONES))
        for zone in record["zones"].values():
            self.assertEqual(len(zone["predicted"]), 72)
            self.assertTrue(np.isfinite(zone["predicted"]).all())
        before = json.dumps(record)
        service.score(
            self.records,
            self.prices,
            self.info,
            self.day,
            lambda: self.at,
            lambda *_: self.fail("Duplicate weather request"),
        )
        self.assertEqual(json.dumps(record), before)
        output = service.public(self.prices, self.records, self.info, self.at)["zones"]
        self.assertNotIn("estimates", output["DK1"])
        self.assertNotIn("estimates", output["DK2"])
        self.assertEqual(output["FR"]["estimates"][0][0], self.first)
        first_known = output["FR"]["published"][-1][0]
        self.assertEqual(first_known + H, self.first)
        stale = service.public(self.prices, self.records, self.info, self.at + pd.Timedelta(days=1))
        self.assertNotIn("estimates", stale["zones"]["FR"])

    def test_incomplete_market_skips_only_affected_models_and_retries(self):
        missing = self.prices["HU"].pop(self.first - H)
        self.score()
        zones = self.records[0]["zones"]
        self.assertNotIn("HU", zones)
        self.assertNotIn("AT", zones)
        self.assertIn("FR", zones)
        original = zones["FR"]["issuedAt"]
        self.prices["HU"][self.first - H] = missing
        self.at += pd.Timedelta(minutes=30)
        self.score()
        self.assertEqual(len(self.records), 1)
        self.assertEqual(zones["FR"]["issuedAt"], original)
        self.assertEqual(zones["HU"]["issuedAt"], self.at.isoformat())

    def test_no_late_issue_or_revised_outcome(self):
        self.score()
        self.prices["NL"][self.first] = -3.5
        self.prices["NL"][self.first + 24 * H] = 0.0
        service.freeze_outcomes(self.records, self.prices, self.at + pd.Timedelta(hours=1))
        self.assertIsNone(service.measured(self.records, "NL"))
        later = self.at + pd.Timedelta(days=1)
        service.freeze_outcomes(self.records, self.prices, later)
        self.prices["NL"][self.first] = 81
        service.freeze_outcomes(self.records, self.prices, later)
        self.assertEqual(self.records[0]["zones"]["NL"]["actual"][0], -3.5)
        self.assertEqual(service.measured(self.records, "NL")["hours"], 1)
        self.records.clear()
        self.score()
        self.assertFalse(self.records)
