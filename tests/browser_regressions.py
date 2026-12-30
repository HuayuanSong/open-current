"""Fixture-backed checks for country transitions, refresh recovery and chart state."""

import copy
import datetime as dt
import json
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import threading
import unittest
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
URL = os.environ.get("GRID_TEST_URL")


def fixture(name):
    data = json.loads((ROOT / "dist/data" / name).read_text())
    if name == "forecasts.json":
        # These fixtures exercise the original forecast and fallback behavior.
        # Updated wind has a separate fixture below and a real-data browser check.
        data.pop("windOutlook", None)
        data.pop("windComparison", None)
    return data


def transition_fixture():
    data = fixture("forecasts.json")
    record = data["latest"]
    origin = dt.datetime(2026, 11, 1, 23, tzinfo=dt.timezone.utc)
    record["origin"] = origin.isoformat()
    record["issuedAt"] = (origin + dt.timedelta(minutes=20)).isoformat()
    record["times"] = [
        (origin + dt.timedelta(hours=hour)).isoformat() for hour in range(1, 49)
    ]
    record["ranges"]["issuedAt"] = record["issuedAt"]
    data["comparison"] = None
    data["observations"] = {
        area: [
            {
                "time": (origin - dt.timedelta(hours=offset)).isoformat(),
                "area": area,
                "wind": 250,
                "solar": 0,
                "load": 2000,
            }
            for offset in [1, 0]
        ]
        for area in ["DK1", "DK2"]
    }
    return data


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, message, *args):
        pass


class BrowserRegressions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.url = URL
        cls.server = None
        if cls.url is None:
            cls.server = ThreadingHTTPServer(
                ("127.0.0.1", 0), partial(QuietHandler, directory=str(ROOT / "dist"))
            )
            cls.server_thread = threading.Thread(
                target=cls.server.serve_forever, daemon=True
            )
            cls.server_thread.start()
            cls.url = f"http://127.0.0.1:{cls.server.server_port}/"
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(
            executable_path=os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH")
        )

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()
        if cls.server:
            cls.server.shutdown()
            cls.server.server_close()
            cls.server_thread.join(timeout=5)

    def setUp(self):
        self.page = self.browser.new_page(viewport={"width": 1440, "height": 1050})
        self.errors = []
        self.pending_routes = {}
        self.external = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.on(
            "request",
            lambda request: (
                self.external.append(request.url)
                if request.url.startswith("http")
                and urlparse(request.url).netloc != urlparse(self.url).netloc
                else None
            ),
        )

    def tearDown(self):
        for route in self.pending_routes.values():
            route.abort()
        self.page.close()
        self.assertEqual(self.errors, [])
        self.assertEqual(self.external, [])

    def load(self):
        self.page.goto(self.url, wait_until="networkidle")
        expect(self.page.locator("#country-code")).to_have_text("DK")
        expect(self.page.locator("#download-data")).to_be_enabled()

    def test_map_and_country_survive_first_load_denmark_outage(self):
        self.page.route("**/data/denmark.json", lambda route: route.fulfill(status=503, body="unavailable"))
        self.load()
        expect(self.page.locator(".country-shape").first).to_be_visible()
        expect(self.page.locator("#danish-areas")).to_contain_text("unavailable")
        self.page.locator("#country-select").select_option("de")
        expect(self.page.locator("#country-code")).to_have_text("DE")

    def test_europe_price_map_switches_hour_and_zone_without_changing_danish_forecast(self):
        data = fixture("forecasts.json")
        h = 3600000
        start = int(dt.datetime.now(dt.timezone.utc).timestamp() // 3600) * h
        first = start + 24 * h
        issued = dt.datetime.fromtimestamp((start-h)/1000, dt.timezone.utc)
        common = dict(published=[[start+i*h, float(i)] for i in range(24)])
        germany = dict(common, label="Germany / Luxembourg", center=[10, 51], eligible=True,
                       issuedAt=issued.isoformat(), expiresAt=(issued+dt.timedelta(days=1)).isoformat(),
                       estimates=[[first+i*h, -1.-i] for i in range(48)])
        data["markets"] = {"zones": {"DE-LU": germany,
                            "DK2": dict(common, label="East Denmark", center=[12, 55], eligible=False)}}
        self.page.route("**/data/forecasts.json", lambda route: route.fulfill(json=data))
        self.page.set_viewport_size({"width": 375, "height": 900})
        self.load()
        expect(self.page.locator("#markets-zone")).to_have_value("DE-LU")
        expect(self.page.locator("#markets-source")).to_have_text("Published")
        self.page.locator("#markets-hour").press("End")
        expect(self.page.locator("#markets-price")).to_have_text("−€48.00/MWh")
        expect(self.page.locator("#markets-source")).to_have_text("Model estimate")
        self.page.locator('#markets-pins [data-zone="DK2"]').click()
        expect(self.page.locator("#markets-source")).to_have_text("Unavailable")
        self.page.locator("#markets-now").click()
        expect(self.page.locator("#markets-source")).to_have_text("Published")
        self.page.locator("#markets-zone").select_option("DE-LU")
        self.page.locator("#markets-low").click()
        expect(self.page.locator("#markets-hour")).to_have_value("71")
        expect(self.page.locator('[data-forecast-target="wind"]')).to_have_attribute("aria-pressed", "true")
        self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= innerWidth'))

    def test_price_panel_matches_auctions_and_restores_wind_controls(self):
        data = fixture("forecasts.json")
        h = 3600000
        now = int(dt.datetime.now(dt.timezone.utc).timestamp() // 3600) * h
        issued = dt.datetime.fromtimestamp((now-44*h)/1000, dt.timezone.utc).isoformat()
        data["prices"] = {"DK2": {"published": [[now, -12], [now+h, 0], [now+2*h, 150]],
                         "comparison": {"issuedAt": issued, "pairs": [[now, -12, -9], [now+h, 0, 1]]}},
                         "DK1": {"published": [[now, 20]]}}
        self.page.route("**/data/forecasts.json", lambda route: route.fulfill(json=data))
        self.page.set_viewport_size({"width": 375, "height": 900})
        self.load()
        self.page.locator('[data-forecast-target="price"]').click()
        expect(self.page.locator("#forecast-stats")).to_contain_text("€-12.00/MWh")
        expect(self.page.locator("#forecast-stats")).to_contain_text("€150.00/MWh")
        expect(self.page.locator(".forecast-options")).to_be_hidden()
        self.assertFalse(self.page.locator("#forecast-chart .forecast-predicted").get_attribute("d"))
        self.page.locator("#forecast-chart").press("ArrowRight")
        expect(self.page.locator("#forecast-tooltip")).to_contain_text("€0.00/MWh")
        self.page.locator('[data-forecast-view="comparison"]').click()
        expect(self.page.locator("#forecast-stats")).to_contain_text("€2.00/MWh")
        self.page.locator('[data-forecast-area="DK1"]').click()
        expect(self.page.locator("#forecast-empty")).to_be_visible()
        self.page.locator('[data-forecast-view="outlook"]').click()
        expect(self.page.locator("#forecast-stats")).to_contain_text("€20.00/MWh")
        self.assertTrue(self.page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
        self.page.locator('[data-forecast-target="wind"]').click()
        expect(self.page.locator(".forecast-options")).to_be_visible()
        expect(self.page.locator("#forecast-observed-label")).to_have_text("Observed")
        expect(self.page.locator("#forecast-download")).to_have_text("Download forecast ↓")

    def test_price_inspection_uses_market_interval_for_pointer_and_keyboard(self):
        country = fixture("countries/dk.json")
        start = 1794602700000
        q = 900000
        for price in country["prices"].values():
            price.update(intervalMinutes=15, rows=[{"t":start, "value":111.81},{"t":start+q, "value":209.35},
                                                 {"t":start+3*q, "value":-2}])
        self.page.route("**/data/countries/dk.json", lambda route: route.fulfill(json=country))
        self.load()
        rect = self.page.locator('#history-chart rect[fill="transparent"]')
        rect.scroll_into_view_if_needed()
        box = rect.bounding_box()
        self.page.mouse.move(box["x"]+box["width"]*.2, box["y"]+box["height"]/2)
        tip=self.page.locator("#chart-tooltip")
        expect(tip).to_contain_text("111.8")
        chart=self.page.locator("#history-chart")
        chart.focus()
        chart.press("Home")
        chart.press("ArrowRight")
        expect(tip).to_contain_text("209.35")
        chart.press("ArrowRight")
        expect(tip).to_contain_text("No reading")
        chart.press("End")
        expect(tip).to_contain_text("-2")

    def test_range_warning_tracks_selected_series_and_survives_range_toggle(self):
        data = fixture("forecasts.json")
        data.setdefault("performance", {}).setdefault("DK2", {})
        for target, coverage in [("wind", .52), ("solar", .85)]:
            data["performance"]["DK2"][target] = dict(
                forecastHours=4000, origins=100, maeMW=100,
                rangeHours=4000, rangeOrigins=100, rangeCoverage=coverage)
        self.page.route("**/data/forecasts.json", lambda route: route.fulfill(json=data))
        self.load()
        self.page.locator('[data-forecast-area="DK2"]').click()
        self.page.locator('[data-forecast-target="wind"]').click()
        note = self.page.locator("#forecast-range-note")
        expect(note).to_contain_text("more often than intended")
        expect(note).to_contain_text("52%")
        self.page.locator("#forecast-range-toggle").uncheck()
        expect(note).to_contain_text("more often than intended")
        self.page.locator('[data-forecast-target="solar"]').click()
        expect(note).not_to_contain_text("more often than intended")
        self.page.locator('[data-forecast-target="wind"]').click()
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.locator("#forecast-range-toggle").check()
        self.assertFalse(self.page.evaluate("document.documentElement.scrollWidth > innerWidth"))
        (ROOT / "test-results").mkdir(exist_ok=True)
        self.page.locator("#forecasts").screenshot(path=str(ROOT / "test-results/forecasts-warning-390.png"))

    def test_fresh_wind_uses_own_sources_downloads_and_metrics_without_old_ranges(self):
        data = fixture("forecasts.json")
        fresh = copy.deepcopy(data)
        record = fresh["latest"]
        record["modelVersion"] = "fresh-wind-fixture"
        record["weatherSources"] = {
            "ecmwf": {"run": "2026-11-16T06:00:00+00:00"},
            "dmi": {"run": "2026-11-16T09:00:00+00:00"},
        }
        record["dmiWeights"] = {"DK1": .25, "DK2": 0}
        record["recentWind"] = {a: {"observationEnd": "2026-11-16T12:15:00+00:00"} for a in ["DK1", "DK2"]}
        record["ranges"] = {"areas": {}, "issuedAt": record["issuedAt"]}
        record["rangeUnavailableReason"] = "Prediction ranges are unavailable for this wind update because calibration checks did not pass."
        fresh.update(comparison=None, performance={}, rangeValidation=None)
        data["comparison"] = copy.deepcopy(data["latest"])
        data["windOutlook"] = fresh
        self.page.route("**/data/forecasts.json", lambda route: route.fulfill(json=data))
        self.load()
        expect(self.page.locator("#forecast-range-toggle")).to_be_disabled()
        expect(self.page.locator(".forecast-range-band")).to_have_count(0)
        expect(self.page.locator("#forecast-range-note")).to_contain_text("calibration checks did not pass")
        expect(self.page.locator("#forecast-stats")).to_contain_text("Collecting outcomes")
        timing = self.page.locator("#forecast-timing")
        expect(timing).to_contain_text("ECMWF:")
        expect(timing).not_to_contain_text("DMI:")
        self.page.locator('[data-forecast-area="DK1"]').click()
        expect(timing).to_contain_text("DMI:")
        expect(timing).to_contain_text("Wind readings through")
        with self.page.expect_download() as download:
            self.page.locator("#forecast-download").click()
        saved = json.loads(Path(download.value.path()).read_text())
        self.assertEqual(saved["modelVersion"], "fresh-wind-fixture")
        self.assertEqual(saved["ranges"]["areas"], {})
        self.page.locator('[data-forecast-view="comparison"]').click()
        expect(self.page.locator("#forecast-previous-toggle")).not_to_be_checked()
        expect(self.page.locator("#forecast-status")).to_contain_text("Current wind model")
        expect(self.page.locator("#forecast-empty")).to_be_visible()
        self.page.locator('[data-forecast-target="solar"]').click()
        expect(self.page.locator("#forecast-empty")).to_be_hidden()
        expect(self.page.locator("#forecast-range-toggle")).to_be_enabled()
        expect(self.page.locator("#forecast-range-note")).to_contain_text("Daylight only")
        self.page.locator('[data-forecast-view="outlook"]').click()
        self.page.locator('[data-forecast-target="wind"]').click()
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.wait_for_function("Number(document.querySelector('#forecast-chart').getAttribute('viewBox').split(' ')[2]) === document.querySelector('#forecast-chart-wrap').clientWidth")
        self.assertFalse(self.page.evaluate("document.documentElement.scrollWidth > innerWidth"))
        (ROOT / "test-results").mkdir(exist_ok=True)
        self.page.locator("#forecasts").screenshot(path=str(ROOT / "test-results/forecasts-fresh-wind-390.png"))

    def test_wind_rollout_retains_old_comparisons_and_draws_a_single_actual_hour(self):
        data = fixture("forecasts.json")
        old = copy.deepcopy(data["latest"])
        origin = dt.datetime(2026, 11, 15, 13, tzinfo=dt.timezone.utc)
        old.update(modelVersion="previous-wind-fixture", origin=origin.isoformat(),
            issuedAt=(origin+dt.timedelta(minutes=25)).isoformat(),
            times=[(origin+dt.timedelta(hours=h)).isoformat() for h in range(1,49)])
        for area in ["DK1", "DK2"]: old["areas"][area]["wind"] = [200.] * 48
        old["ranges"]["issuedAt"] = old["issuedAt"]
        data.update(latest=old, comparison=old, checkedAt="2026-11-16T14:30:00+00:00")
        self.page.clock.install(time=dt.datetime.fromisoformat(data["checkedAt"]))
        data["observations"] = {area: [dict(time=t, area=area, wind=250., solar=0., load=2000.)
            for t in old["times"][:25]] for area in ["DK1","DK2"]}
        data["performance"]["DK2"]["wind"].update(maeMW=77, forecastHours=48, origins=2)
        fresh = copy.deepcopy(old)
        origin += dt.timedelta(days=1)
        fresh.update(modelVersion="current-wind-fixture", origin=origin.isoformat(),
            issuedAt=(origin+dt.timedelta(minutes=25)).isoformat(),
            times=[(origin+dt.timedelta(hours=h)).isoformat() for h in range(1,49)])
        fresh["ranges"] = dict(areas={}, issuedAt=fresh["issuedAt"])
        for area in ["DK1","DK2"]: fresh["areas"][area]["wind"] = [350.] * 48
        data["windOutlook"] = dict(status="ready", latest=fresh, comparison=fresh,
            observations=copy.deepcopy(data["observations"]), checkedAt=data["checkedAt"],
            performance={a: {"wind": dict(forecastHours=1, origins=1, maeMW=9)} for a in ["DK1","DK2"]})
        self.page.route("**/data/forecasts.json", lambda route: route.fulfill(json=data))
        self.load()
        self.page.locator('[data-forecast-view="comparison"]').click()
        toggle = self.page.get_by_role("checkbox", name="Show previous model")
        expect(toggle).not_to_be_checked()
        expect(self.page.locator('#forecast-status')).to_contain_text('Current wind model')
        toggle.check()
        expect(self.page.locator('#forecast-status')).to_contain_text('Previous wind model')
        expect(self.page.locator('.forecast-line')).to_have_count(2)
        expect(self.page.locator('#forecast-comparison-model')).to_be_hidden()
        expect(self.page.locator('#forecast-comparison-note')).to_contain_text('25 matched observed hours')
        expect(self.page.locator('#forecast-stats')).to_contain_text('77 MW')
        self.assertIn('L', self.page.locator('.forecast-observed').get_attribute('d'))
        with self.page.expect_download() as download: self.page.locator('#forecast-download').click()
        self.assertEqual(json.loads(Path(download.value.path()).read_text()), old)
        toggle.uncheck()
        expect(self.page.locator('#forecast-status')).to_contain_text('Current wind model')
        expect(self.page.locator('#forecast-comparison-note')).to_contain_text('1 matched observed hour.')
        expect(self.page.locator('.forecast-observed-point')).to_have_count(1)
        expect(self.page.locator('.forecast-observed-point')).to_be_visible()
        expect(self.page.locator('.forecast-observed-point title')).to_contain_text('Observed: 250 MW')
        expect(self.page.locator('#forecast-stats')).to_contain_text('Collecting outcomes')
        expect(self.page.locator('#forecast-range-toggle')).to_be_disabled()
        self.page.locator('#forecast-chart').focus(); self.page.keyboard.press('ArrowLeft')
        expect(self.page.locator('#forecast-tooltip')).to_contain_text('Observed: 250 MW')
        with self.page.expect_download() as download: self.page.locator('#forecast-download').click()
        self.assertEqual(json.loads(Path(download.value.path()).read_text()), fresh)
        self.page.set_viewport_size({'width':390,'height':844})
        self.page.wait_for_function("Number(document.querySelector('#forecast-chart').getAttribute('viewBox').split(' ')[2]) === document.querySelector('#forecast-chart-wrap').clientWidth")
        self.assertFalse(self.page.evaluate('document.documentElement.scrollWidth > innerWidth'))
        self.page.locator('#forecasts').screenshot(path=str(ROOT/'test-results/comparison-single-hour-390.png'))
        self.page.locator('[data-forecast-target="solar"]').click()
        expect(self.page.locator('#forecast-comparison-model')).to_be_hidden()
        self.page.locator('[data-forecast-target="wind"]').click()
        toggle.check()
        self.page.locator('[data-forecast-view="outlook"]').click()
        expect(self.page.locator('#forecast-previous-option')).to_be_hidden()
        expect(self.page.locator('#forecast-comparison-model')).to_be_hidden()
        expect(self.page.locator('#forecast-comparison-note')).to_be_hidden()
        expect(self.page.locator('#forecast-range-toggle')).to_be_disabled()
        with self.page.expect_download() as download: self.page.locator('#forecast-download').click()
        self.assertEqual(json.loads(Path(download.value.path()).read_text()), fresh)

    def test_expired_wind_falls_back_to_live_outlook_but_preserves_original_comparison(self):
        data = fixture("forecasts.json")
        fallback = data["latest"]
        end = dt.datetime.fromisoformat(fallback["times"][-1])
        self.page.clock.install(time=end - dt.timedelta(hours=1))
        stale = copy.deepcopy(fallback)
        stale.update(modelVersion="expired-current", ranges={"areas": {}})
        stale["times"] = [(dt.datetime.fromisoformat(t) - dt.timedelta(days=3)).isoformat() for t in stale["times"]]
        for key in ("origin", "issuedAt"):
            stale[key] = (dt.datetime.fromisoformat(stale[key]) - dt.timedelta(days=3)).isoformat()
        data["windOutlook"] = dict(latest=stale, comparison=stale, status="delayed", observations={})
        self.page.route("**/data/forecasts.json", lambda route: route.fulfill(json=data))
        self.load()
        expect(self.page.locator("#forecast-status")).to_contain_text("Previous wind model")
        expect(self.page.locator("#forecast-status")).to_contain_text("Current wind model expired")
        with self.page.expect_download() as download:
            self.page.locator("#forecast-download").click()
        self.assertEqual(json.loads(Path(download.value.path()).read_text()), fallback)
        self.page.locator('[data-forecast-view="comparison"]').click()
        expect(self.page.locator("#forecast-status")).to_contain_text("Current wind model")
        expect(self.page.locator("#forecast-range-toggle")).to_be_disabled()

    def test_paired_wind_models_share_axes_and_show_both_hourly_values(self):
        data = transition_fixture()
        previous = data["latest"]
        current = copy.deepcopy(previous)
        times = previous["times"]
        previous["areas"]["DK2"]["wind"] = [510, 520] + [510] * (len(times) - 2)
        previous["ranges"]["areas"]["DK2"]["wind"] = {"lower": [400] * len(times), "upper": [2200] * len(times)}
        current["areas"]["DK2"]["wind"] = [590, 610] + [590] * (len(times) - 2)
        current["ranges"] = {"areas": {}}
        data["observations"]["DK2"] = [{"time": times[0], "wind": 592}]
        data["checkedAt"] = times[2]
        data["windOutlook"] = {"latest": current, "checkedAt": times[2], "status": "ready",
                               "observations": data["observations"]}
        data["windComparison"] = {"DK2": {
            "comparison": {"current": current, "previous": previous, "issuedAfter": current["issuedAt"]},
            "currentMAE": 2, "previousMAE": 82, "hours": 1, "origins": 1, "distinctHours": 1,
            "currentOrigins": 1, "previousOrigins": 1, "byLead": [],
        }}
        self.page.route("**/data/forecasts.json", lambda route: route.fulfill(json=data))
        self.load()
        self.page.locator('[data-forecast-view="comparison"]').click()
        chart = self.page.locator("#forecast-chart")
        current_line, previous_line = [chart.locator(f".forecast-line.wind-{model}") for model in ("current", "previous")]
        toggle = self.page.get_by_role("checkbox", name="Show previous model")
        expect(toggle).not_to_be_checked()
        expect(current_line).to_be_visible()
        expect(previous_line).to_have_count(0)
        expect(self.page.locator("#forecast-comparison-model")).to_be_hidden()
        chart.press("ArrowLeft")
        expect(self.page.locator("#forecast-tooltip")).to_contain_text("Current wind model: 590 MW")
        expect(self.page.locator("#forecast-tooltip")).not_to_contain_text("Previous wind model")
        single_path = current_line.get_attribute("d")
        toggle.check()
        expect(self.page.locator("#forecast-previous-key")).to_be_visible()
        paths = [line.get_attribute("d") for line in (current_line, previous_line)]
        self.assertNotEqual(paths[0], paths[1])
        self.assertNotEqual(current_line.evaluate("el => getComputedStyle(el).strokeDasharray"),
                            previous_line.evaluate("el => getComputedStyle(el).strokeDasharray"))
        for model, score in [("current", "2 MW"), ("previous", "82 MW")]:
            self.page.locator(f'[data-forecast-comparison-model="{model}"]').click()
            expect(chart.locator(f".forecast-predicted.wind-{model}")).to_have_count(1)
            self.assertEqual([line.get_attribute("d") for line in (current_line, previous_line)], paths)
            expect(self.page.locator("#forecast-stats>div").last.locator("strong")).to_have_text(score)
            chart.press("ArrowLeft")
            tip = self.page.locator("#forecast-tooltip")
            for label in ("Observed: 592 MW", "Current wind model: 590 MW", "Previous wind model: 510 MW", "80 MW higher"):
                expect(tip).to_contain_text(label)
            expect(chart.locator(".forecast-range-band")).to_have_count(int(model == "previous"))
        expect(self.page.locator("#forecast-range-key")).to_have_text("Previous wind model range")
        with self.page.expect_download() as download:
            self.page.locator("#forecast-download").click()
        self.assertEqual(json.loads(Path(download.value.path()).read_text()), previous)
        toggle.uncheck()
        expect(previous_line).to_have_count(0)
        self.assertEqual(current_line.get_attribute("d"), single_path)
        expect(self.page.locator("#forecast-range-toggle")).to_be_disabled()
        expect(self.page.locator("#forecast-stats>div").last.locator("strong")).to_have_text("2 MW")
        with self.page.expect_download() as download:
            self.page.locator("#forecast-download").click()
        self.assertEqual(json.loads(Path(download.value.path()).read_text()), current)
        toggle.check()
        self.page.reload(wait_until="networkidle")
        self.page.locator('[data-forecast-view="comparison"]').click()
        expect(toggle).not_to_be_checked()
        self.page.locator('[data-forecast-target="solar"]').click()
        expect(self.page.locator("#forecast-previous-option")).to_be_hidden()
        expect(self.page.locator("#forecast-previous-key")).to_be_hidden()
        expect(chart.locator(".forecast-alternate")).to_have_count(0)

    def test_missing_generation_preserves_independent_feeds_and_forecasts(self):
        country = fixture("countries/dk.json")
        country["power"] = []
        index = fixture("index.json")
        index["countries"]["dk"]["power"] = None
        self.page.route(
            "**/data/countries/dk.json", lambda route: route.fulfill(json=country)
        )
        self.page.route("**/data/index.json", lambda route: route.fulfill(json=index))
        self.load()
        expect(self.page.locator("#detail-value")).to_have_text("—")
        expect(self.page.locator(".country-main")).to_be_hidden()
        expect(self.page.locator("#flows-panel")).to_be_visible()
        self.page.locator('[data-panel="mix"]').click()
        expect(self.page.locator("#mix-list")).to_contain_text("Select another country")
        expect(self.page.locator("#country-time")).to_have_text("No reading in this period")
        self.page.locator('[data-chart="power"]').click()
        expect(self.page.locator("#chart-empty")).to_be_visible()
        expect(self.page.locator(".chart-line")).to_have_count(0)
        expect(self.page.locator(".danish-card")).to_have_count(2)
        for card in self.page.locator(".danish-card").all():
            expect(card.locator(".co2-value")).not_to_contain_text("—")
            expect(card.locator("time")).to_contain_text("UTC")
        expect(self.page.locator(".forecast-predicted")).to_have_count(1)
        expect(self.page.locator("#forecast-download")).to_be_enabled()
        self.page.locator('[data-panel="flows"]').click()
        self.assertGreater(self.page.locator("#flows-list .flow-row").count(), 0)
        self.page.locator('[data-metric="net"]').click()
        expect(self.page.locator("#detail-value")).to_contain_text("GW")
        self.page.locator('[data-chart="price"]').click()
        expect(self.page.locator(".chart-line")).to_have_count(1)
        self.assert_download_country("dk")

    def assert_download_country(self, country):
        with self.page.expect_download() as captured:
            self.page.locator("#download-data").click()
        download = captured.value
        self.assertEqual(download.suggested_filename, f"open-current-{country}.json")
        self.assertEqual(json.loads(Path(download.path()).read_text())["code"], country)

    def test_country_loading_and_failure_hide_previous_country_data(self):
        self.page.route(
            "**/data/countries/fr.json",
            lambda route: self.pending_routes.setdefault("fr", route),
        )
        self.load()
        self.page.locator("#country-select").select_option("fr")
        expect(self.page.locator("#country-time")).to_have_text("Loading readings…")
        expect(self.page.locator("#download-data")).to_be_disabled()
        expect(self.page.locator(".chart-line")).to_have_count(0)
        expect(self.page.locator("#price-current")).to_have_text("—")
        expect(self.page.locator("#price-zone")).to_be_disabled()
        self.pending_routes.pop("fr").fulfill(
            status=503, body="temporary fixture failure"
        )
        expect(self.page.locator("#country-time")).to_have_text(
            "Could not load this country"
        )
        expect(self.page.locator(".chart-line")).to_have_count(0)
        expect(self.page.locator("#download-data")).to_be_disabled()
        expect(self.page.locator("#price-zone")).not_to_contain_text("Denmark")
        self.page.locator("#country-select").select_option("de")
        expect(self.page.locator("#download-data")).to_be_enabled()
        self.assert_download_country("de")

    def test_late_country_response_cannot_enable_a_different_country_download(self):
        self.page.route(
            "**/data/countries/fr.json",
            lambda route: self.pending_routes.setdefault("fr", route),
        )
        self.page.route(
            "**/data/countries/de.json",
            lambda route: self.pending_routes.setdefault("de", route),
        )
        self.load()
        self.page.locator("#country-select").select_option("fr")
        self.page.locator("#country-select").select_option("de")
        self.pending_routes.pop("fr").fulfill(json=fixture("countries/fr.json"))
        expect(self.page.locator("#country-code")).to_have_text("DE")
        expect(self.page.locator("#download-data")).to_be_disabled()
        expect(self.page.locator(".chart-line")).to_have_count(0)
        self.pending_routes.pop("de").fulfill(json=fixture("countries/de.json"))
        expect(self.page.locator("#download-data")).to_be_enabled()
        self.assert_download_country("de")

    def test_mismatched_country_response_is_rejected(self):
        self.page.route(
            "**/data/countries/fr.json",
            lambda route: route.fulfill(json=fixture("countries/dk.json")),
        )
        self.load()
        self.page.locator("#country-select").select_option("fr")
        expect(self.page.locator("#country-time")).to_have_text(
            "Could not load this country"
        )
        expect(self.page.locator("#download-data")).to_be_disabled()
        expect(self.page.locator(".chart-line")).to_have_count(0)
        expect(self.page.locator("#price-current")).to_have_text("—")

    def test_failed_country_load_recovers_without_a_new_index(self):
        self.page.clock.install(
            time=dt.datetime(2026, 11, 1, 12, tzinfo=dt.timezone.utc)
        )
        calls = 0

        def country_response(route):
            nonlocal calls
            calls += 1
            if calls == 1:
                route.fulfill(status=503, body="temporary fixture failure")
            else:
                route.fulfill(json=fixture("countries/dk.json"))

        self.page.route("**/data/countries/dk.json", country_response)
        self.page.goto(self.url, wait_until="networkidle")
        expect(self.page.locator("#download-data")).to_be_disabled()
        original_label = self.page.locator("#collection-time").inner_text()
        self.page.clock.fast_forward(300001)
        expect(self.page.locator("#download-data")).to_be_enabled()
        expect(self.page.locator("#collection-time")).to_have_text(original_label)
        self.assertEqual(calls, 2)
        self.assert_download_country("dk")

    def test_incomplete_snapshot_refresh_retries_the_same_timestamp(self):
        self.page.clock.install(
            time=dt.datetime(2026, 11, 1, 12, tzinfo=dt.timezone.utc)
        )
        original = fixture("index.json")
        updated = copy.deepcopy(original)
        updated["generatedAt"] = (
            dt.datetime.fromisoformat(original["generatedAt"].replace("Z", "+00:00"))
            + dt.timedelta(hours=1)
        ).isoformat()
        calls = {"index": 0, "denmark": 0, "country": 0}

        def index_response(route):
            calls["index"] += 1
            route.fulfill(json=original if calls["index"] == 1 else updated)

        def denmark_response(route):
            calls["denmark"] += 1
            if calls["denmark"] == 2:
                route.fulfill(status=503, body="temporary fixture failure")
            else:
                route.fulfill(json=fixture("denmark.json"))

        def country_response(route):
            calls["country"] += 1
            route.fulfill(json=fixture("countries/dk.json"))

        self.page.route("**/data/index.json", index_response)
        self.page.route("**/data/denmark.json", denmark_response)
        self.page.route("**/data/countries/dk.json", country_response)
        self.load()
        original_label = self.page.locator("#collection-time").inner_text()
        with self.page.expect_response(
            lambda response: response.url.endswith("/data/denmark.json")
            and response.status == 503
        ):
            self.page.clock.fast_forward(300001)
        expect(self.page.locator("#collection-time")).not_to_have_text(original_label)
        expect(self.page.locator("#download-data")).to_be_enabled()
        with self.page.expect_response(
            lambda response: response.url.endswith("/data/denmark.json") and response.ok
        ):
            self.page.clock.fast_forward(300001)
        expect(self.page.locator("#collection-time")).not_to_have_text(original_label)
        expect(self.page.locator("#download-data")).to_be_enabled()
        self.assertEqual(calls, {"index": 3, "denmark": 3, "country": 2})

    def test_price_expires_locally_while_historical_selection_is_preserved(self):
        now = dt.datetime(2026, 11, 1, 12, 14, tzinfo=dt.timezone.utc)
        self.page.clock.install(time=now)
        index = fixture("index.json")
        index["generatedAt"] = now.isoformat()
        country = fixture("countries/dk.json")
        stamp = int(now.replace(minute=0).timestamp() * 1000)
        country["prices"]["DK1"]["rows"] = [{"t": stamp, "value": 17.25}]
        country["prices"]["DK1"]["intervalMinutes"] = 15
        calls = {"index": 0, "country": 0}

        def index_response(route):
            calls["index"] += 1
            route.fulfill(json=index)

        def country_response(route):
            calls["country"] += 1
            route.fulfill(json=country)

        self.page.route("**/data/index.json", index_response)
        self.page.route("**/data/countries/dk.json", country_response)
        self.load()
        expect(self.page.locator("#price-current")).to_contain_text("17.25")
        self.page.clock.fast_forward(61000)
        expect(self.page.locator("#price-current")).to_have_text("—")
        self.assertEqual(calls, {"index": 1, "country": 1})
        self.page.locator("#time-slider").evaluate(
            "el => { el.value = 167; el.dispatchEvent(new Event('input', {bubbles:true})); }"
        )
        expect(self.page.locator("#price-current")).to_contain_text("17.25")
        self.page.clock.fast_forward(61000)
        expect(self.page.locator("#price-current")).to_contain_text("17.25")
        self.assertEqual(calls, {"index": 1, "country": 1})

    def test_price_timer_handles_zero_negative_values_and_a_gap(self):
        now = dt.datetime(2026, 11, 1, 12, 0, 50, tzinfo=dt.timezone.utc)
        self.page.clock.install(time=now)
        country = fixture("countries/dk.json")
        stamp = int(now.replace(second=0).timestamp() * 1000)
        country["prices"]["DK1"].update(
            intervalMinutes=1,
            rows=[
                {"t": stamp, "value": 0},
                {"t": stamp + 60000, "value": -12.5},
                {"t": stamp + 180000, "value": 25.75},
            ],
        )
        calls = 0

        def country_response(route):
            nonlocal calls
            calls += 1
            route.fulfill(json=country)

        self.page.route("**/data/countries/dk.json", country_response)
        self.load()
        trend = self.page.locator("#price-trend")
        expect(self.page.locator("#price-current")).to_contain_text("0.00")
        expect(trend).to_be_hidden()
        self.page.clock.fast_forward(11000)
        expect(self.page.locator("#price-current")).to_contain_text("-12.50")
        expect(trend).to_be_visible()
        expect(self.page.locator("#price-extremes")).to_have_text("Low -12.50 · High 0.00")
        self.page.clock.fast_forward(60000)
        expect(self.page.locator("#price-current")).to_have_text("—")
        expect(trend).to_be_hidden()
        self.page.clock.fast_forward(60000)
        expect(self.page.locator("#price-current")).to_contain_text("25.75")
        expect(trend).to_be_visible()
        expect(self.page.locator("#price-period")).to_contain_text("partial")
        line = self.page.locator('#price-spark path[fill="none"]').get_attribute("d")
        self.assertEqual(line.count("M"), 2, "Price trend must break at the gap")
        self.page.clock.fast_forward(60000)
        expect(self.page.locator("#price-current")).to_have_text("—")
        self.assertEqual(calls, 1)

    def test_empty_forecast_comparison_cannot_reveal_previous_outlook_tooltips(self):
        data = fixture("forecasts.json")
        data["comparison"] = None
        self.page.route(
            "**/data/forecasts.json", lambda route: route.fulfill(json=data)
        )
        self.load()
        expect(self.page.locator(".forecast-predicted")).to_have_count(1)
        self.page.locator('[data-forecast-view="comparison"]').click()
        expect(self.page.locator("#forecast-empty")).to_be_visible()
        expect(self.page.locator(".forecast-predicted")).to_have_count(0)
        chart = self.page.locator("#forecast-chart")
        chart.focus()
        self.page.keyboard.press("ArrowRight")
        expect(self.page.locator("#forecast-tooltip")).to_be_hidden()
        chart.dispatch_event("pointermove", {"clientX": 500, "clientY": 100})
        expect(self.page.locator("#forecast-tooltip")).to_be_hidden()
        self.page.locator('[data-forecast-view="outlook"]').click()
        chart.focus()
        self.page.keyboard.press("ArrowRight")
        expect(self.page.locator("#forecast-tooltip")).to_be_visible()

    def test_forecast_transition_labels_hour_intervals_and_preserves_download(self):
        data = transition_fixture()
        self.page.route(
            "**/data/forecasts.json", lambda route: route.fulfill(json=data)
        )
        self.load()
        expect(self.page.locator(".forecast-transition")).to_have_count(1)
        expect(self.page.locator("#forecast-transition-key")).to_be_visible()
        expect(self.page.locator(".forecast-transition title")).to_contain_text(
            "Visual transition"
        )
        chart = self.page.locator("#forecast-chart")
        tooltip = self.page.locator("#forecast-tooltip")
        chart.focus()
        self.page.keyboard.press("ArrowRight")
        expect(tooltip).to_contain_text("22:00")
        expect(tooltip).to_contain_text("23:00")
        expect(tooltip).to_contain_text("hourly average")
        expect(tooltip).to_contain_text("Observed: 250 MW")
        expect(tooltip).to_contain_text("Forecast: —")
        expect(tooltip).to_contain_text("visual transition only")
        self.page.keyboard.press("ArrowRight")
        expect(tooltip).to_contain_text("00:00")
        label = "".join(tooltip.locator("div").first.inner_text().split())
        self.assertIn("1Nov", label)
        self.assertIn("2Nov", label)
        with self.page.expect_download() as captured:
            self.page.locator("#forecast-download").click()
        self.assertEqual(
            json.loads(Path(captured.value.path()).read_text()), data["latest"]
        )
        for width in [320, 390, 1440]:
            self.page.set_viewport_size({"width": width, "height": 1050})
            self.page.wait_for_function(
                'Math.abs(document.querySelector("#forecast-chart").viewBox.baseVal.width - document.querySelector("#forecast-chart-wrap").clientWidth) < 1'
            )
            chart.focus()
            self.page.keyboard.press("ArrowLeft")
            self.page.keyboard.press("ArrowRight")
            expect(tooltip).to_be_visible()
            box = tooltip.bounding_box()
            self.assertGreaterEqual(box["x"], 0)
            self.assertLessEqual(box["x"] + box["width"], width)
            self.assertFalse(
                self.page.evaluate("document.documentElement.scrollWidth > innerWidth")
            )
        self.page.locator("#forecast-range-toggle").uncheck()
        expect(self.page.locator(".forecast-transition")).to_have_count(1)
        self.page.locator('[data-forecast-view="comparison"]').click()
        expect(self.page.locator(".forecast-transition")).to_have_count(0)
        expect(self.page.locator("#forecast-transition-key")).to_be_hidden()

    def test_forecast_transition_does_not_bridge_gaps_or_overlapping_readings(self):
        data = transition_fixture()
        self.page.route(
            "**/data/forecasts.json", lambda route: route.fulfill(json=data)
        )
        for case in ["missing", "unknown", "missing prediction", "overlap"]:
            with self.subTest(case=case):
                data = transition_fixture()
                rows = data["observations"]["DK1"]
                if case == "missing":
                    rows.pop()
                elif case == "unknown":
                    rows[-1]["wind"] = None
                elif case == "missing prediction":
                    data["latest"]["areas"]["DK1"]["wind"][0] = None
                else:
                    rows.append(
                        {**rows[-1], "time": data["latest"]["times"][0], "wind": 0}
                    )
                self.page.goto(self.url, wait_until="networkidle")
                self.page.locator('[data-forecast-area="DK1"]').click()
                expect(self.page.locator(".forecast-predicted")).to_have_count(1)
                expect(self.page.locator(".forecast-transition")).to_have_count(0)
                expect(self.page.locator("#forecast-transition-key")).to_be_hidden()

    def test_forecast_still_renders_with_cached_html_without_new_legend_elements(self):
        data = transition_fixture()
        self.page.route(
            "**/data/forecasts.json", lambda route: route.fulfill(json=data)
        )
        # An older cached page can load newer script contents during deployment.
        self.page.add_init_script(
            "document.addEventListener('readystatechange', () => {"
            "if (document.readyState === 'interactive') {"
            "document.querySelector('#forecast-transition-key')?.remove();"
            "document.querySelector('#forecast-previous-option')?.remove();"
            "for (const id of ['forecast-observed-label','forecast-previous-key','forecast-predicted-label','forecast-range-label','forecast-model-picker-label'])"
            " document.getElementById(id)?.remove();"
            "document.querySelector('#forecast-range-target')?.removeAttribute('id');}"
            "});"
        )
        self.load()
        expect(self.page.locator("#forecast-transition-key")).to_have_count(0)
        expect(self.page.locator("#forecast-range-target")).to_have_count(0)
        expect(self.page.locator(".forecast-predicted")).to_have_count(1)
        expect(self.page.locator(".forecast-range-band")).to_have_count(1)
        expect(self.page.locator("#forecast-download")).to_be_enabled()


if __name__ == "__main__":
    unittest.main(verbosity=2)
