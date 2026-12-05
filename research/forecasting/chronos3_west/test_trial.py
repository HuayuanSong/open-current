import unittest
from . import trial as t


class TrialEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.slot = t.SLOTS[0]
        self.times = [(self.slot + i*t.HOUR).isoformat() for i in range(1,49)]
        self.source = dict(id="s", modelVersion=t.VERSION, origin=self.slot.isoformat(), times=self.times,
                           inputHash="inputs", issuedAt=(self.slot+t.timedelta(minutes=20)).isoformat(),
                           areas={"DK1":{"wind":[100.]*48}})
        self.pair = dict(smoke=False, protocol=t.protocol_hash(), sourceId="s", origin=self.source["origin"],
                         sealedAt=(self.slot+t.timedelta(minutes=25,microseconds=10)).isoformat(),
                         times=self.times, public=[100.]*48, blend=[99.]*48, inputHash="inputs")
        self.stored=self.slot+t.timedelta(minutes=25)
        self.rows=[dict(time=s,area="DK1",wind=90.,retrievedAt=(t.stamp(s)+t.HOUR).isoformat()) for s in self.times]

    def test_deadline_and_smoke(self):
        self.assertTrue(t.eligible(self.pair,self.stored,self.source))
        self.assertFalse(t.eligible(self.pair,self.slot+t.HOUR,self.source))
        for change in (dict(smoke=True),dict(inputHash="different"),dict(blend=[float("nan")]*48)):
            self.assertFalse(t.eligible({**self.pair,**change},self.stored,self.source))

    def test_deduplication_coverage_and_partial_outcomes(self):
        state=dict(updatedAt=t.REVIEW.isoformat(),hourly=self.rows,windForecasts=[self.source])
        pairs=[(self.pair,self.stored),(dict(self.pair,blend=[0.]*48),self.stored+t.timedelta(minutes=5))]
        report=t.review(state,pairs)
        self.assertEqual((report["planned"],report["trialOnTime"],report["completePairs"]),(56,1,1))
        self.assertEqual(report["maeMW"]["all"],dict(public=10.,blend=9.))
        self.assertEqual(report["decision"],"insufficient coverage")
        self.rows.pop()
        self.assertEqual(t.review(state,pairs)["completePairs"],0)

    def test_final_gates_and_paired_hours(self):
        sources, pairs, rows = [], [], {}
        for j,s in enumerate(t.SLOTS):
            times=[(s+i*t.HOUR).isoformat() for i in range(1,49)]
            source=dict(self.source,origin=s.isoformat(),id=str(j),times=times,issuedAt=(s+t.timedelta(minutes=10)).isoformat())
            pair=dict(self.pair,origin=s.isoformat(),sourceId=str(j),times=times,sealedAt=(s+t.timedelta(minutes=15)).isoformat())
            sources.append(source)
            pairs.append((pair,s+t.timedelta(minutes=16)))
            for time in times:
                rows[time]=dict(area="DK1",time=time,wind=90.,retrievedAt=(t.stamp(time)+t.timedelta(minutes=15)).isoformat())
        state=dict(updatedAt=t.REVIEW.isoformat(),windForecasts=sources,hourly=list(rows.values()))
        self.assertEqual(t.review(state,pairs)["decision"],"eligible for manual review")
        for p,_ in pairs:
            p["blend"][:6]=[101.]*6
        self.assertEqual(t.review(state,pairs)["decision"],"retain public forecast")
        self.assertFalse(t.review(state,pairs[:-3])["passedCoverage"])


if __name__=="__main__":
    unittest.main()
