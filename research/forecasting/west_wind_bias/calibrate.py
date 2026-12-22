"""Reproduce the fixed DK1 offsets from the original December review artifact."""

from collections import defaultdict
from hashlib import sha256
import gzip
import json
import math
from pathlib import Path
from statistics import median
import sys

import pandas as pd

from forecast import wind_model_review as review

SNAPSHOT = "f98eafbcc11e050d4d014f705a98a6030e8caae6da36690f3698298d0a2bdc7b"


def fit(path):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != SNAPSHOT:
        raise ValueError("Expected the frozen 13 December forecast-state.json.gz")
    state = json.loads(gzip.decompress(raw))
    report = state[review.ARCHIVE_KEY]
    actual = {r["time"]: r["wind"] for r in review.eligible_observations(
        state["hourly"], pd.Timestamp(report["reviewedAt"])) if r["area"] == "DK1"}
    first = {}
    for r in review.on_time_issues(state["windForecasts"], review.CURRENT):
        if "DK1" in r["areas"] and (r["origin"] not in first or r["issuedAt"] < first[r["origin"]]["issuedAt"]):
            first[r["origin"]] = r
    # Match the original comparison's ordering and complete 48-hour horizons.
    eligible = {r["origin"] for r in review.on_time_issues(state["forecasts"], review.PREVIOUS)
                if "DK1" in r["areas"] and r["origin"] in first and r["issuedAt"] <= first[r["origin"]]["issuedAt"]}
    residuals = defaultdict(list)
    for origin in sorted(eligible):
        r = first[origin]
        if all(t in actual for t in r["times"]):
            for lead, (t, value) in enumerate(zip(r["times"], r["areas"]["DK1"]["wind"]), 1):
                residuals[lead].append(actual[t] - value)
    west = report["areas"]["DK1"]
    mae = sum(abs(x) for errors in residuals.values() for x in errors) / (48 * west["origins"])
    if (len(residuals) != 48 or any(len(v) != 250 for v in residuals.values())
            or not math.isclose(mae, west["currentMAE"])):
        raise ValueError("Could not reproduce the frozen DK1 score")
    bands = []
    for band in west["byLead"]:
        lo, hi = band["start"], band["end"]
        offset = median(x for lead in range(lo, hi + 1) for x in residuals[lead])
        bands.append(dict(start=lo, end=hi, offsetMW=round(offset, 6)))
    return dict(snapshotSHA256=SNAPSHOT, runId=report["runId"], reviewedAt=report["reviewedAt"],
                pairs=west["origins"], bands=bands)


if __name__ == "__main__":
    print(json.dumps(fit(Path(sys.argv[1])), indent=2))
