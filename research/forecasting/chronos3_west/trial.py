"""Frozen West Denmark trial. Files in GitHub Actions artifacts are the only outputs."""
import argparse
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
from io import BytesIO
import json
import math
import os
from pathlib import Path
import subprocess
import time
from urllib.request import urlopen
from zipfile import ZipFile

UTC = timezone.utc
HOUR = timedelta(hours=1)
START = datetime(2026, 12, 5, 23, tzinfo=UTC)
STOP = START + timedelta(days=28)
SLOTS = [START + i * HOUR for i in range(28 * 24) if (START + i * HOUR).hour in (12, 23)]
REVIEW = SLOTS[-1] + 48 * HOUR + timedelta(minutes=15)
VERSION = "fresh-wind-2026-11-18"
MODEL = "2e83f1493447bff4ff28c9e810298afca3d52273"
CHECKSUMS = {"config.json": "987951c221b210544209b1a5bf35dd7406f5eb5923d92a796c1667fcd9e383d5",
             "model.safetensors": "cb2bcc4c3fdd82bf1a76c19f1265c2eea42eb0639f010239e5f35bd9417ed582"}
ROOT = Path(__file__).resolve().parents[3]
REPO = "HuayuanSong/open-current"
API = f"repos/{REPO}/actions"
TEMP = Path(os.environ.get("RUNNER_TEMP", ".")) / "chronos3-west"
SMOKE_SOURCE = 46144105751


def stamp(value):
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.utcoffset() is None:
        raise ValueError("Timezone missing")
    return t.astimezone(UTC)


def now():
    return datetime.now(UTC)


def gh(path):
    return subprocess.check_output(["gh", "api", path], timeout=60)


def artifact_zip(item):
    if item["expired"]:
        raise ValueError("Evidence artifact expired")
    return ZipFile(BytesIO(gh(f"{API}/artifacts/{item['id']}/zip")))


def slot_name(slot):
    return f"chronos3-west-{slot:%Y%m%dT%H}"


def protocol_hash():
    sources = [Path(__file__), Path(__file__).with_name("requirements.txt"),
               ROOT / "forecast/wind_nowcast.py", ROOT / "research/forecasting/v2/chronos_selection.json",
               ROOT / "research/forecasting/weather_retrain/model-manifest.json",
               ROOT / "research/forecasting/fresh_wind/selection.json"]
    return hashlib.sha256(b"".join(hashlib.sha256(p.read_bytes()).digest() for p in sources)).hexdigest()


def prepare(source, smoke=False):
    run = json.loads(gh(f"{API}/runs/{source}"))
    if (run["path"] != ".github/workflows/pages.yml" or run["head_branch"] != "main"
            or run["head_repository"]["full_name"].lower() != REPO.lower() or run["conclusion"] != "success"):
        raise ValueError("Expected a completed main-branch publication")
    items = json.loads(gh(f"{API}/runs/{source}/artifacts?per_page=100"))["artifacts"]
    name = f"fresh-wind-{source}-{run['run_attempt']}"
    item = next((a for a in items if a["name"] == name), None)
    if item is None:
        if smoke:
            raise ValueError("Smoke fixture missing")
        return
    with artifact_zip(item) as archive:
        record = json.loads(archive.read("record.json"))
        tensors = archive.read("inputs.npz")
    if hashlib.sha256(tensors).hexdigest() != record["inputHash"] or str(source) != str(record["githubRunId"]):
        raise ValueError("Input provenance mismatch")
    origin = stamp(record["origin"])
    grid = [origin + i * HOUR for i in range(1, 49)]
    if not smoke and (origin not in SLOTS or now() >= grid[0] or "DK1" not in record["areas"]):
        return
    if (record.get("diagnosticOnly") or record["modelVersion"] != VERSION or record["dmiWeights"]["DK1"] != .25
            or not origin <= stamp(record["issuedAt"]) < grid[0] or [stamp(t) for t in record["times"]] != grid):
        raise ValueError("Public issue incompatible with frozen trial")
    TEMP.mkdir(parents=True, exist_ok=True)
    (TEMP / "record.json").write_text(json.dumps(record))
    (TEMP / "inputs.npz").write_bytes(tensors)
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print("ready=true", file=out)
        print(f"name={'chronos3-west-smoke' if smoke else slot_name(origin)}", file=out)


def predict(record, tensors, model_dir):
    import numpy as np
    import torch
    from chronos import Chronos3Pipeline
    from forecast.wind_nowcast import adjust

    names = json.loads((ROOT / "research/forecasting/weather_retrain/model-manifest.json").read_text())["featureNames"]["future"]
    keys = json.loads((ROOT / "research/forecasting/v2/chronos_selection.json").read_text())["covariates"]
    indices = [names.index(k) for k in keys]
    np.testing.assert_array_equal(tensors["area_ids"], [0, 1])
    examples = []
    for provider in ("ecmwf", "dmi"):
        examples.append(dict(target=tensors["history"][0].T,
                             past_covariates={k:tensors["past_full512"][0,-168:,i] for k,i in zip(keys,indices)},
                             future_covariates={k:tensors[provider + "_future"][0,:,i] for k,i in zip(keys,indices)}))
    torch.set_num_threads(4)
    torch.manual_seed(42)
    model = Chronos3Pipeline.from_pretrained(str(model_dir), device_map="cpu", dtype=torch.float32, local_files_only=True)
    model.model.eval()
    begin = time.monotonic()
    q, _ = model.predict_quantiles(examples, prediction_length=48, context_length=168, quantile_levels=[0.5],
                                   cross_learning=False, batch_size=176)
    west = .75 * q[0][0,:,0].clamp_min(0).numpy() + .25 * q[1][0,:,0].clamp_min(0).numpy()
    panel = np.zeros((2, 48, 3))
    panel[0,:,0] = west
    rules = json.loads((ROOT / "research/forecasting/fresh_wind/selection.json").read_text())["correctionRules"]
    tiny = adjust(panel, record["times"], record["recentWind"], rules)[0,:,0]
    return tiny, time.monotonic() - begin


def issue(smoke):
    import numpy as np
    started = time.monotonic()
    record = json.loads((TEMP / "record.json").read_text())
    folder = TEMP / "model"
    folder.mkdir(exist_ok=True)
    for name, digest in CHECKSUMS.items():
        with urlopen(f"https://huggingface.co/amazon/chronos-3-tiny/resolve/{MODEL}/{name}", timeout=60) as response:
            blob = response.read()
        if hashlib.sha256(blob).hexdigest() != digest:
            raise ValueError("Model checksum mismatch")
        (folder / name).write_bytes(blob)
    with np.load(TEMP / "inputs.npz", allow_pickle=False) as tensors:
        tiny, seconds = predict(record, tensors, folder)
    public = np.asarray(record["areas"]["DK1"]["wind"])
    blend = .75 * public + .25 * tiny
    if blend.shape != (48,) or not np.isfinite(blend).all() or (blend < 0).any():
        raise ValueError("Invalid trial prediction")
    sealed = now()
    if smoke:
        fixture = json.loads(Path(__file__).with_name("smoke.json").read_text())
        if int(record["githubRunId"]) != fixture["sourceRun"]:
            raise ValueError("Wrong Linux parity fixture")
        np.testing.assert_allclose(tiny, fixture["westTinyMW"], atol=1, rtol=0)
    elif sealed >= stamp(record["times"][0]):
        raise ValueError("First target hour already closed, trial deadline missed")
    result = dict(protocol=protocol_hash(), smoke=smoke, origin=record["origin"], sourceRun=record["githubRunId"],
                  sourceId=record["id"], sourceIssuedAt=record["issuedAt"], inputHash=record["inputHash"],
                  sealedAt=sealed.isoformat(), times=record["times"], public=public.tolist(), blend=blend.tolist(),
                  inferenceSeconds=seconds, workerSeconds=time.monotonic()-started)
    (TEMP / "pair.json").write_text(json.dumps(result, allow_nan=False))
    print(f"West pair computed on CPU in {seconds:.3f}s, including download/load {result['workerSeconds']:.1f}s")


def eligible(pair, stored, public):
    slot = stamp(pair["origin"])
    return (not pair["smoke"] and pair["protocol"] == protocol_hash() and slot in SLOTS
            and stamp(public["issuedAt"]) <= stamp(pair["sealedAt"]) < slot + HOUR
            and stamp(pair["sealedAt"]).replace(microsecond=0) <= stored < slot + HOUR
            and pair["inputHash"] == public["inputHash"] and pair["public"] == public["areas"]["DK1"]["wind"]
            and pair["times"] == public["times"] and len(pair["blend"]) == len(public["times"]) == 48
            and all(math.isfinite(x) and x >= 0 for x in pair["blend"]))


def review(state, pairs):
    actual = {}
    cutoff = stamp(state["updatedAt"])
    for row in state["hourly"]:
        if row["area"] == "DK1" and isinstance(row.get("wind"), (int, float)) and math.isfinite(row["wind"]) and row["wind"] >= 0 and row.get("retrievedAt"):
            if stamp(row["time"]) + timedelta(minutes=15) <= stamp(row["retrievedAt"]) <= cutoff:
                actual[row["time"]] = row["wind"]
    public = {r["id"]:r for r in state["windForecasts"] if r["modelVersion"] == VERSION
              and not r.get("diagnosticOnly") and "DK1" in r["areas"] and stamp(r["origin"]) in SLOTS
              and stamp(r["origin"]) <= stamp(r["issuedAt"]) < stamp(r["origin"]) + HOUR}
    by_slot = {}
    for pair, stored in sorted(pairs, key=lambda x:x[1]):
        rec = public.get(pair["sourceId"])
        if rec and eligible(pair, stored, rec):
            by_slot.setdefault(stamp(pair["origin"]), pair)
    complete = [p for p in by_slot.values() if all(t in actual for t in p["times"])]
    scores = {}
    for label, lo, hi in (("all",0,48), ("1-6",0,6), ("7-24",6,24), ("25-48",24,48)):
        errors = {k:sum(abs(p[k][i]-actual[p["times"][i]]) for p in complete for i in range(lo,hi))
                  for k in ("public","blend")}
        n = len(complete)*(hi-lo)
        scores[label] = {k:v/n if n else None for k,v in errors.items()}
    available = len({r["origin"] for r in public.values()})
    enough = len(complete)>=math.ceil(.8*len(SLOTS)) and (available-len(by_slot))/len(SLOTS)<=.05
    accuracy = bool(complete) and scores["all"]["blend"] <= .95*scores["all"]["public"] and all(
        v["blend"] <= 1.05*v["public"] for k,v in scores.items() if k != "all")
    return dict(planned=len(SLOTS), publicOnTime=available, trialOnTime=len(by_slot), completePairs=len(complete),
                asOf=state["updatedAt"], maeMW=scores, passedCoverage=enough, passedAccuracy=accuracy,
                decision=("collecting" if cutoff < REVIEW else "insufficient coverage" if not enough else
                          "eligible for manual review" if accuracy else "retain public forecast"),
                pending=sum(s + HOUR > cutoff for s in SLOTS if s not in by_slot),
                missing=[s.isoformat() for s in SLOTS if s not in by_slot and s + HOUR <= cutoff])


def collect_review(automatic):
    if automatic:
        if now() < REVIEW:
            return
        existing = json.loads(gh(f"{API}/artifacts?name=chronos3-west-final"))
        if any(not a["expired"] for a in existing["artifacts"]):
            return
    with urlopen("https://huayuansong.github.io/open-current/data/forecast-state.json.gz", timeout=60) as f:
        state = json.loads(gzip.decompress(f.read()))
    if now() >= REVIEW and stamp(state["updatedAt"]) < REVIEW:
        raise ValueError("Waiting for a mature public observation snapshot")
    if now() >= REVIEW and not any(r["area"] == "DK1" and r.get("wind") is not None and r.get("retrievedAt")
                                   and stamp(r["time"]) >= SLOTS[-1] + 48 * HOUR
                                   and stamp(r["time"]) + timedelta(minutes=15) <= stamp(r["retrievedAt"]) <= stamp(state["updatedAt"])
                                   for r in state["hourly"]):
        raise ValueError("Waiting for observations covering the final horizon")
    pairs = []
    for slot in SLOTS:
        if slot > now():
            continue
        items = json.loads(gh(f"{API}/artifacts?name={slot_name(slot)}&per_page=100"))
        if items["total_count"] > len(items["artifacts"]):
            raise ValueError("Incomplete artifact listing")
        for a in items["artifacts"]:
            run = json.loads(gh(f"{API}/runs/{a['workflow_run']['id']}"))
            if run["path"] != ".github/workflows/chronos3-west.yml" or run["head_branch"] != "main":
                continue
            with artifact_zip(a) as archive:
                pair = json.loads(archive.read("pair.json"))
            if stamp(pair["origin"]) == slot:
                pairs.append((pair,stamp(a["created_at"])))
    result = review(state,pairs)
    TEMP.mkdir(parents=True,exist_ok=True)
    (TEMP / "review.json").write_text(json.dumps(result,indent=2,allow_nan=False))
    with gzip.open(TEMP / "review-evidence.json.gz", "wt") as f:
        json.dump(dict(updatedAt=state["updatedAt"],
                       hourly=[r for r in state["hourly"] if r["area"] == "DK1" and START <= stamp(r["time"]) <= REVIEW],
                       windForecasts=[r for r in state["windForecasts"] if stamp(r["origin"]) in SLOTS],
                       pairs=[dict(pair=p, storedAt=t.isoformat()) for p,t in pairs]), f, allow_nan=False)
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print("ready=true",file=out)
    print(json.dumps(result,indent=2))


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("command",choices=["prepare","issue","review"])
    cli.add_argument("--source",type=int)
    cli.add_argument("--smoke",action="store_true")
    cli.add_argument("--automatic",action="store_true")
    args = cli.parse_args()
    if args.command=="prepare":
        prepare(SMOKE_SOURCE if args.smoke else args.source,args.smoke)
    elif args.command=="issue":
        issue(args.smoke)
    else:
        collect_review(args.automatic)
