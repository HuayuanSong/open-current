"""Direct SMARD prices are gap fillers and cannot advance map readings."""
from datetime import datetime, timezone
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import smard_prices as smard


class PriceFallbackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.now = datetime(2026, 12, 25, 21, 10, tzinfo=timezone.utc)
        self.t = int(self.now.timestamp() * 1000) // smard.STEP * smard.STEP

    def setup_country(self, code, zone, rows):
        path = self.directory / f"{code}.json"
        data = {"power": [{"t": 123}], "flows": [], "prices": {zone: {"rows": rows, "intervalMinutes": 15}}}
        path.write_text(json.dumps(data))
        return path

    def test_calendar_week_with_time_changes_and_unpublished_intervals(self):
        self.assertEqual(set(smard.FILTERS), set(smard.PRICE_ZONES))
        for month, day, length in [(3, 23, 668), (10, 19, 676), (12, 21, 672)]:
            monday = datetime(2026, month, day, tzinfo=smard.BERLIN)
            start = int(monday.timestamp() * 1000)
            rows = [[start + i * smard.STEP, -2.5] for i in range(length)]
            rows[-1][1] = None
            self.assertEqual(smard.week_start(rows[-1][0]), monday)
            payload = {"meta_data": {"version": 1}, "series": rows}
            with patch.object(smard, "urlopen", return_value=BytesIO(json.dumps(payload).encode())):
                result = smard.load_week("DK2", monday)
            self.assertEqual(len(result), length - 1)
            self.assertEqual(result[start], -2.5)
            self.assertNotIn(rows[-1][0], result)

    def test_rejects_bad_calendar_or_values(self):
        monday = smard.week_start(self.t)
        start = int(monday.timestamp() * 1000)
        rows = [[start + i * smard.STEP, 1.] for i in range(672)]
        for bad in ([start + 1, 1], [start, True], [start, float("nan")], [start, "0"]):
            payload = {"meta_data": {"version": 1}, "series": [bad, *rows[1:]]}
            with patch.object(smard, "urlopen", return_value=BytesIO(json.dumps(payload).encode())):
                with self.assertRaises(ValueError):
                    smard.load_week("DK1", monday)

    def test_prices_do_not_override_valid_values_or_touch_flows(self):
        t = self.t
        zones = {"DE-LU": ("de", "Germany / Luxembourg")}
        paths = [self.setup_country(code, "DE-LU", [{"t": t, "value": 0.}, {"t": t + smard.STEP, "value": None}])
                 for code in ["de", "lu"]]
        fresh = dict.fromkeys(smard.published_intervals(self.now), -5.)
        with patch.object(smard, "PRICE_ZONES", zones), patch.object(smard, "load_week", return_value=fresh) as fetch:
            smard.fill_prices(self.directory, self.now)
            smard.fill_prices(self.directory, self.now)
            fetch.assert_called_once()
        for path in paths:
            result = json.loads(path.read_text())
            self.assertEqual([r["value"] for r in result["prices"]["DE-LU"]["rows"]], [0.] + [-5.] * (len(fresh) - 1))
            self.assertEqual(result["power"], [{"t": 123}])
            self.assertEqual(result["flows"], [])

    def test_publication_window_uses_local_delivery_days(self):
        for month, day, count in [(3, 28, 92), (10, 24, 100), (12, 26, 96)]:
            local = datetime(2026, month, day, 12, 54, tzinfo=smard.BERLIN)
            before = smard.published_intervals(local.astimezone(timezone.utc))
            after = smard.published_intervals(local.replace(minute=55).astimezone(timezone.utc))
            self.assertEqual(len(after) - len(before), count)
            self.assertEqual(datetime.fromtimestamp(before.stop / 1000, smard.BERLIN).hour, 0)

    def test_complete_today_does_not_mask_missing_monday(self):
        now = datetime(2026, 12, 27, 14, tzinfo=smard.BERLIN)
        needed = smard.published_intervals(now)
        path = self.setup_country("dk", "DK2", [{"t": t, "value": 20} for t in needed[:-96]])
        monday = dict.fromkeys(needed[-96:], 12)
        with patch.object(smard, "PRICE_ZONES", {"DK2": ("dk", "East")}), patch.object(
            smard, "load_week", return_value={**monday, needed.stop: 99}
        ) as fetch:
            smard.fill_prices(self.directory, now)
            fetch.assert_called_once_with("DK2", smard.week_start(needed[-1]))
        rows = json.loads(path.read_text())["prices"]["DK2"]["rows"]
        self.assertEqual([r["t"] for r in rows], list(needed))

    def test_provider_outage_or_backoff_preserves_existing_prices(self):
        for status in (429, 503):
            path = self.setup_country("dk", "DK1", [{"t": self.t, "value": 145.}])
            original = path.read_bytes()
            error = HTTPError("https://example.test", status, "unavailable", {}, None)
            with patch.object(smard, "load_week", side_effect=error) as fetch:
                smard.fill_prices(self.directory, self.now)
                fetch.assert_called_once()
            self.assertEqual(path.read_bytes(), original)
