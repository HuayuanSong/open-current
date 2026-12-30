"""Price replay, issue timing, first-seen auction results and release safeguards."""

import unittest
from datetime import date

import numpy as np
import pandas as pd

from forecast.features import CONFIG
from forecast.price_features import AREAS, boundary, hourly
from forecast.prices import (
    HOUR_MS,
    VERSION,
    advance,
    issue,
    opportunity,
    public_prices,
    resolve,
    review,
)
from forecast.weather_metadata import UNITS


class PriceTrialTests(unittest.TestCase):
    def setUp(self):
        self.at = pd.Timestamp("2026-12-30T12:15Z")
        self.day = self.at.date()
        self.first = int(boundary(self.day).timestamp()) * 1000
        self.prices = {
            area: {self.first + i * HOUR_MS: 100 + i % 24 for i in range(-168, 0)} for area in AREAS
        }
        clock = (
            pd.date_range("2026-12-30", periods=120, freq="h").strftime("%Y-%m-%dT%H:%M").tolist()
        )
        fields = {key: [8.0] * 120 for key in UNITS}
        points = [
            dict(loc, hourly_units=UNITS, utc_offset_seconds=0, hourly=dict(fields, time=clock))
            for loc in CONFIG["locations"]
        ]
        self.weather = {str(self.day): dict(data=points, retrievedAt=self.at.isoformat())}
        self.trial = dict(version=VERSION, start=str(self.day), issues=[], settled=0)

    def test_partial_hour_is_absent_and_negative_prices_are_valid(self):
        rows = [(0, -8), (900000, 0), (1800000, -4), (2700000, 4)]
        self.assertEqual(hourly(rows), {0: -2})
        self.assertEqual(hourly(rows[:-1] + [(2700000, None)]), {})
        with self.assertRaises(ValueError):
            hourly(rows + [rows[-1]])

    def test_danish_midnights_span_23_and_25_hours(self):
        for month, start, hours in [(3, 27, 23), (10, 23, 25)]:
            first = boundary(date(2026, month, start))
            self.assertEqual(
                boundary(date(2026, month, start + 1)) - first, pd.Timedelta(hours=hours)
            )

    def test_no_late_issue_or_weather_leakage(self):
        self.assertIsNone(opportunity(pd.Timestamp("2026-12-30T12:14Z")))
        self.assertEqual(opportunity(self.at), self.day)
        self.assertIsNone(opportunity(pd.Timestamp("2026-12-31T11:00Z")))
        self.assertIsNone(opportunity(pd.Timestamp("2026-07-01T10:00Z")))
        self.assertEqual(opportunity(pd.Timestamp("2026-07-01T09:59Z")), date(2026, 6, 30))
        self.weather[str(self.day)]["retrievedAt"] = "2026-12-30T12:16Z"
        self.assertIsNone(issue(self.day, self.at, self.weather, self.prices))

    def test_history_gaps_or_already_known_outcomes_block_both_zones(self):
        self.prices["DK1"][self.first] = 3
        self.assertIsNone(issue(self.day, self.at, self.weather, self.prices))
        del self.prices["DK1"][self.first]
        del self.prices["DK2"][self.first - 2 * HOUR_MS]
        self.assertIsNone(issue(self.day, self.at, self.weather, self.prices))

    def test_real_model_issues_only_once_and_only_settled_hours_compare(self):
        advance(self.trial, self.at, self.weather, self.prices)
        (record,) = self.trial["issues"]
        for area in AREAS:
            self.assertEqual(len(record[area]["relative"]), 72)
            self.assertTrue(np.isfinite(record[area]["relative"]).all())
            self.assertEqual(record[area]["day_1"][:24], list(range(100, 124)))
            self.assertEqual(len(record[area]["widths"]), 3)
        visible = public_prices(self.prices, self.at, self.trial)
        self.assertNotIn("comparison", visible["DK2"])
        self.assertNotIn("outlook", visible["DK2"])
        self.assertEqual(set(visible["DK2"]), {"published"})
        self.prices["DK2"][self.first] = -12
        self.prices["DK2"][self.first + 24 * HOUR_MS] = 0
        advance(self.trial, self.at + pd.Timedelta(hours=1), self.weather, self.prices)
        self.assertEqual(len(self.trial["issues"]), 1)
        self.assertIsNone(record["DK2"]["actual"][0])
        later = self.at + pd.Timedelta(days=1)
        resolve(record, self.prices, later)
        self.prices["DK2"][self.first] = 51
        resolve(record, self.prices, later)
        visible = public_prices(self.prices, later, self.trial)
        self.assertEqual(
            visible["DK2"]["comparison"]["pairs"], [[self.first, -12, record["DK2"]["relative"][0]]]
        )
        self.assertNotIn("comparison", visible["DK1"])

    def test_decision_requires_enough_dates_and_checks_ranges_separately(self):
        zone = dict(
            relative=[1] * 72,
            actual=[0] * 72,
            day_1=[2] * 72,
            week=[2] * 72,
            median=[2] * 72,
            widths=[0.5] * 3,
        )
        record = {area: zone for area in AREAS}
        self.assertFalse(review([record] * 59)["DK1"]["passes"])
        result = review([record] * 60)["DK1"]
        self.assertTrue(result["passes"])
        self.assertFalse(result["rangesPass"])
        zone["week"] = [0] * 24 + [5] * 48
        self.assertFalse(review([record] * 60)["DK1"]["passes"])
