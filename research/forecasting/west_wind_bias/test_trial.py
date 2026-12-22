import unittest
from datetime import timedelta
from unittest.mock import patch

from ..chronos3_west import trial as chronos
from . import trial as t, workflow as w


def example(slot):
    times = [(slot + i * t.HOUR).isoformat() for i in range(1, 49)]
    issued = (slot + timedelta(minutes=20)).isoformat()
    created = slot + timedelta(minutes=26)
    source = dict(id=issued, modelVersion=chronos.VERSION, origin=slot.isoformat(), times=times,
                  issuedAt=issued, inputHash="inputs", githubRunId="111", inferenceHash=t.INFERENCE,
                  areas={"DK1": {"wind": [100.] * 48}}, dmiWeights={"DK1": .25})
    pair = dict(protocol=chronos.protocol_hash(), smoke=False, sourceRun="111", sourceId=issued,
                sourceIssuedAt=issued, inputHash="inputs", origin=slot.isoformat(), times=times,
                public=[100.] * 48, blend=[120.] * 48, sealedAt=(created - timedelta(seconds=1)).isoformat())
    return source, pair, created


def dataset(n):
    rows, public, records = {}, [], []
    for slot in t.SLOTS[:n]:
        source, pair, created = example(slot)
        public.append(source)
        records.append((t.seal(pair, created), created))
        for end in source["times"]:
            rows[end] = dict(time=end, area="DK1", wind=300., retrievedAt=(t.stamp(end) + t.BUFFER).isoformat())
    return dict(hourly=list(rows.values()), windForecasts=public, updatedAt=t.REVIEW.isoformat()), records


class WestTrialTests(unittest.TestCase):
    def test_calendar_and_corrections(self):
        self.assertEqual(len(t.SLOTS), 112)
        self.assertEqual(t.MIN_COMPLETE, 90)
        self.assertEqual(t.REVIEW.isoformat(), "2027-01-21T03:15:00+00:00")
        self.assertFalse(set(t.SLOTS) & set(chronos.SLOTS))
        _, pair, created = example(t.START)
        entry = t.seal(pair, created)
        for k, base in (("corrected", 100), ("correctedBlend", 120)):
            self.assertEqual(len(entry[k]), 48)
            for i, offset in enumerate([83.67059] * 6 + [232.800241] * 18 + [181.973827] * 24):
                self.assertAlmostEqual(entry[k][i], base + offset)

    def test_no_diagnostics_late_or_incompatible_issues(self):
        source, pair, created = example(t.START)
        self.assertTrue(t.compatible(source))
        for change in (dict(diagnosticOnly=True), dict(inferenceHash="changed"), dict(modelVersion="future"),
                       dict(times=source["times"][1:]), dict(areas={"DK2": source["areas"]["DK1"]})):
            self.assertFalse(t.compatible({**source, **change}))
        with self.assertRaises(ValueError):
            t.seal(pair, t.START + t.HOUR)
        with self.assertRaises(ValueError):
            t.seal({**pair, "blend": [float("nan")] * 48}, created)
        entry = t.seal(pair, created)
        self.assertTrue(t.matches(source, entry, created))
        self.assertFalse(t.matches(source, entry, t.START + t.HOUR))
        self.assertFalse(t.matches(source, entry, created - timedelta(seconds=2)))
        for change in (dict(smoke=True), dict(study="other"), dict(sourceRun="different"),
                       dict(inputHash="mismatch"), dict(public=[0.] * 48), dict(correctedBlend=[0.] * 48)):
            self.assertFalse(t.matches(source, {**entry, **change}, created))

    def test_first_eligible_issue_and_distinct_hours(self):
        state, records = dataset(2)
        entry, stored = records[0]
        duplicate = {**entry, "blend": [50.] * 48, "correctedBlend": t.corrected([50.] * 48)}
        records.insert(0, (duplicate, stored + timedelta(minutes=1)))
        report = t.review(state, records)
        self.assertEqual(report["complete"], 2)
        self.assertEqual(report["distinctTargetHours"], 54)
        self.assertEqual(report["scores"]["blend"]["maeMW"], 180.)
        self.assertEqual(report["scores"]["public"]["biasMW"], -200.)
        self.assertEqual(report["decision"], "collecting")
        self.assertFalse(report["eligible"])

    def test_all_arms_require_same_mature_observations(self):
        state, records = dataset(1)
        row = state["hourly"][0]
        for change in (dict(wind=None), dict(wind=-1), dict(area="DK2"), dict(retrievedAt=row["time"]),
                       dict(retrievedAt=(t.REVIEW + t.HOUR).isoformat())):
            state["hourly"][0] = {**row, **change}
            report = t.review(state, records)
            self.assertEqual(report["complete"], 0)
            self.assertFalse(report["scores"])

    def test_final_review_requires_coverage_and_never_promotes(self):
        state, records = dataset(112)
        report = t.review(state, records)
        self.assertEqual(report["decision"], "manual review")
        self.assertIn("corrected", report["eligible"])
        self.assertFalse(report["automaticPromotion"])
        self.assertTrue(t.review(state, records[:-5])["passedCoverage"])
        self.assertEqual(t.review(state, records[:-6])["decision"], "insufficient coverage")
        state["windForecasts"] = state["windForecasts"][:90]
        self.assertTrue(t.review(state, records[:90])["passedCoverage"])
        self.assertFalse(t.review(state, records[:89])["passedCoverage"])
        state["updatedAt"] = (t.REVIEW - timedelta(seconds=1)).isoformat()
        self.assertEqual(t.review(state, records)["decision"], "collecting")

    def test_lead_band_regression_blocks_an_overall_gain(self):
        state, records = dataset(1)
        for row in state["hourly"][:6]:
            row["wind"] = 100.
        scores = t.review(state, records)["scores"]
        self.assertGreater(scores["corrected"]["improvementPct"], 5)
        self.assertFalse(scores["corrected"]["passesAccuracy"])

    def test_gap_at_last_hour_does_not_invalidate_other_complete_cases(self):
        state, records = dataset(112)
        state["hourly"].pop()
        self.assertEqual(t.review(state, records)["decision"], "collecting")
        later = t.REVIEW + t.HOUR
        state["updatedAt"] = later.isoformat()
        state["hourly"].append(dict(area="DK1", time=(later - t.BUFFER).isoformat(),
                                    retrievedAt=later.isoformat(), wind=300.))
        report = t.review(state, records)
        self.assertEqual(report["complete"], 111)
        self.assertEqual(report["decision"], "manual review")

    def test_final_run_and_smoke_artifacts_are_isolated(self):
        self.assertNotEqual(w.slot_name(t.START), chronos.slot_name(t.START))
        with patch.object(w, "now", return_value=t.REVIEW), patch.object(w, "artifacts", return_value=[{}]), \
             patch.object(w, "urlopen") as download:
            w.collect(automatic=True)
            download.assert_not_called()


if __name__ == "__main__":
    unittest.main()
