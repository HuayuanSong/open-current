"""Paired, prospective DK1 comparison. This module has no publication path."""

from datetime import datetime, timedelta, timezone
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
from statistics import fmean

from ..chronos3_west import trial as chronos
from ..chronos3_west.trial import HOUR, stamp

START = datetime(2026, 12, 22, 9, tzinfo=timezone.utc)
SLOTS = tuple(START + i * 6 * HOUR for i in range(28 * 4))
BUFFER = timedelta(minutes=15)
REVIEW = SLOTS[-1] + 48 * HOUR + BUFFER
MIN_COMPLETE = math.ceil(.8 * len(SLOTS))
INFERENCE = "3f3fe7b9467bf98e4b97ce8ec1b2645928e5889c5e847bcc0a9099d2a0bf68af"
CALIBRATION = json.loads(Path(__file__).with_name("calibration.json").read_text())
BANDS = CALIBRATION["bands"]
OFFSETS = tuple(b["offsetMW"] for b in BANDS for _ in range(b["start"], b["end"] + 1))
ARMS = ("public", "corrected", "blend", "correctedBlend")


@lru_cache(maxsize=1)
def protocol():
    digest = hashlib.sha256(chronos.protocol_hash().encode())
    for name in ("trial.py", "workflow.py", "calibration.json"):
        digest.update(Path(__file__).with_name(name).read_bytes())
    return digest.hexdigest()


def valid(x):
    return type(x) in (float, int) and math.isfinite(x) and x >= 0


def trajectory(values):
    return len(values) == 48 and all(map(valid, values))


def compatible(record):
    origin = stamp(record["origin"])
    return (not record.get("diagnosticOnly") and record["modelVersion"] == chronos.VERSION
            and record.get("inferenceHash") == INFERENCE and record["dmiWeights"].get("DK1") == .25
            and origin <= stamp(record["issuedAt"]) < origin + HOUR
            and [stamp(t) for t in record["times"]] == [origin + i * HOUR for i in range(1, 49)]
            and trajectory(record["areas"].get("DK1", {}).get("wind", [])))


def corrected(values):
    return [max(0., v + offset) for v, offset in zip(values, OFFSETS, strict=True)]


def seal(pair, at):
    if (pair["protocol"] != chronos.protocol_hash() or not trajectory(pair["public"])
            or not trajectory(pair["blend"]) or stamp(pair["sealedAt"]) > at):
        raise ValueError("Invalid Chronos pair")
    slot = stamp(pair["origin"])
    if not pair["smoke"] and (slot not in SLOTS or not slot <= at < slot + HOUR):
        raise ValueError("Outside this trial's issue window")
    return dict(**pair, study=protocol(), completedAt=at.isoformat(),
                corrected=corrected(pair["public"]), correctedBlend=corrected(pair["blend"]))


def matches(record, entry, stored):
    slot = stamp(record["origin"])
    at = stamp(entry["completedAt"])
    return (not entry["smoke"] and slot == stamp(entry["origin"]) and slot in SLOTS
            and entry["sourceRun"] == record["githubRunId"] and entry["sourceId"] == record["id"]
            and entry["sourceIssuedAt"] == record["issuedAt"] and entry["inputHash"] == record["inputHash"]
            and entry["times"] == record["times"] and entry["public"] == record["areas"]["DK1"]["wind"]
            and stamp(record["issuedAt"]) <= stamp(entry["sealedAt"]) <= at < slot + HOUR
            and at.replace(microsecond=0) <= stored < slot + HOUR
            and entry["study"] == protocol() and entry["protocol"] == chronos.protocol_hash()
            and trajectory(entry["blend"]) and entry["corrected"] == corrected(entry["public"])
            and entry["correctedBlend"] == corrected(entry["blend"]))


def metrics(errors):
    absolute = sorted(map(abs, errors))
    return dict(maeMW=fmean(absolute), biasMW=fmean(errors),
                p95AbsoluteMW=absolute[math.ceil(.95 * len(absolute)) - 1])


def score(entries, actual):
    scores = {}
    for arm in ARMS:
        rows = [[x - actual[stamp(t)] for x, t in zip(r[arm], r["times"], strict=True)] for r in entries]
        overall = metrics([x for row in rows for x in row])
        bands = [metrics([x for row in rows for x in row[b["start"] - 1:b["end"]]]) for b in BANDS]
        scores[arm] = dict(**overall, byLead=bands)
    base = scores["public"]
    for arm in ARMS[1:]:
        candidate = scores[arm]
        gain = 1 - candidate["maeMW"] / base["maeMW"] if base["maeMW"] else None
        candidate["improvementPct"] = 100 * gain if gain is not None else None
        candidate["passesAccuracy"] = (base["maeMW"] > 0 and candidate["maeMW"] <= .95 * base["maeMW"]
            and all(a["maeMW"] <= 1.05 * b["maeMW"] for a, b in zip(candidate["byLead"], base["byLead"])))
    return scores


def observations(state):
    cutoff = stamp(state["updatedAt"])
    return {stamp(r["time"]): r["wind"] for r in state["hourly"]
            if r["area"] == "DK1" and valid(r.get("wind")) and r.get("retrievedAt")
            and stamp(r["time"]) + BUFFER <= stamp(r["retrievedAt"]) <= cutoff}


def ready(cutoff, actual):
    # A missing last reading excludes its own trajectory, without blocking the other 111.
    return cutoff >= REVIEW and any(t >= SLOTS[-1] + 48 * HOUR for t in actual)


def review(state, records):
    cutoff = stamp(state["updatedAt"])
    actual = observations(state)
    public = {r["id"]: r for r in state["windForecasts"]
              if stamp(r["origin"]) in SLOTS and stamp(r["issuedAt"]) <= cutoff and compatible(r)}
    issued = {}
    for entry, stored in sorted(records, key=lambda x: x[1]):
        source = public.get(entry["sourceId"])
        if source and stored <= cutoff and matches(source, entry, stored):
            issued.setdefault(stamp(entry["origin"]), entry)
    complete = [entry for entry in issued.values() if all(stamp(t) in actual for t in entry["times"])]
    scores = score(complete, actual) if complete else {}
    available = len({stamp(r["origin"]) for r in public.values()})
    enough = len(complete) >= MIN_COMPLETE and available - len(issued) <= .05 * len(SLOTS)
    missing = [s.isoformat() for s in SLOTS if s + HOUR <= cutoff and s not in issued]
    decision, eligible = "collecting", []
    if ready(cutoff, actual):
        decision = "insufficient coverage"
        if enough:
            eligible = sorted((k for k in ARMS[1:] if scores[k]["passesAccuracy"]), key=lambda k: scores[k]["maeMW"])
            decision = "manual review" if eligible else "retain public forecast"
    return dict(study=protocol(), asOf=state["updatedAt"], reviewAfter=REVIEW.isoformat(),
                planned=len(SLOTS), minimumComplete=MIN_COMPLETE, publicOnTime=available,
                trialOnTime=len(issued), complete=len(complete), missed=missing,
                pending=len(SLOTS) - len(missing) - len(issued), passedCoverage=enough,
                distinctTargetHours=len({t for entry in complete for t in entry["times"]}),
                scores=scores, decision=decision, eligible=eligible, automaticPromotion=False)
