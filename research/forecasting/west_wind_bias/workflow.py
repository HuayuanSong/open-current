"""Read successful Pages runs and save independent, timestamped Actions artifacts."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import json
import os
from pathlib import Path
from urllib.request import urlopen

from ..chronos3_west import trial as chronos
from ..chronos3_west.trial import API, HOUR, REPO, artifact_zip, gh, now, stamp
from . import trial

WORKFLOW = ".github/workflows/west-wind-bias.yml"
PREFIX = "west-wind-bias-v1"
OUT = Path(os.environ.get("RUNNER_TEMP", ".")) / PREFIX
STATE_URL = "https://huayuansong.github.io/open-current/data/forecast-state.json.gz"


def output(name):
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print("ready=true", file=out)
        print(f"name={name}", file=out)


def slot_name(slot):
    return f"{PREFIX}-{slot:%Y%m%dT%H}"


def artifacts(name):
    page = json.loads(gh(f"{API}/artifacts?name={name}&per_page=100"))
    if page["total_count"] != len(page["artifacts"]):
        raise ValueError(f"Incomplete artifact listing for {name}")
    return page["artifacts"]


def verify_run(run_id, workflow):
    run = json.loads(gh(f"{API}/runs/{run_id}"))
    if (run["path"] != workflow or run["head_branch"] != "main" or run["conclusion"] != "success"
            or run["head_repository"]["full_name"].lower() != REPO.lower()):
        raise ValueError(f"Unexpected workflow provenance for {run_id}")
    return run


def prepare(source, smoke=False):
    if smoke:
        source = chronos.SMOKE_SOURCE
    run = verify_run(source, ".github/workflows/pages.yml")
    name = f"fresh-wind-{source}-{run['run_attempt']}"
    page = json.loads(gh(f"{API}/runs/{source}/artifacts?per_page=100"))
    item = next((a for a in page["artifacts"] if a["name"] == name), None)
    if not item:
        if smoke:
            raise ValueError("Missing historical fixture")
        print("No new wind forecast issued")
        return
    with artifact_zip(item) as archive:
        record = json.loads(archive.read("record.json"))
        tensors = archive.read("inputs.npz")
    if hashlib.sha256(tensors).hexdigest() != record["inputHash"] or str(source) != str(record["githubRunId"]):
        raise ValueError("Publication input provenance mismatch")
    slot = stamp(record["origin"])
    if not smoke and (slot not in trial.SLOTS or now() >= slot + HOUR or "DK1" not in record["areas"]):
        print("No eligible DK1 issue for this slot")
        return
    if not trial.compatible(record):
        raise ValueError("Public wind forecast incompatible with frozen study")
    if not smoke and load_slot(slot):
        print("Already recorded this slot")
        return
    # The frozen model helper only reads and writes this job's private runner temp directory.
    chronos.TEMP.mkdir(parents=True, exist_ok=True)
    (chronos.TEMP / "record.json").write_text(json.dumps(record))
    (chronos.TEMP / "inputs.npz").write_bytes(tensors)
    output(f"{PREFIX}-smoke" if smoke else slot_name(slot))


def issue(smoke=False):
    chronos.issue(smoke)
    pair = json.loads((chronos.TEMP / "pair.json").read_text())
    entry = trial.seal(pair, now())
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "forecast.json").write_text(json.dumps(entry, allow_nan=False))
    print(f"Sealed {len(trial.ARMS)} DK1 outlooks for {entry['origin']} at {entry['completedAt']}")


def load_slot(slot):
    entries = []
    for item in artifacts(slot_name(slot)):
        stored = stamp(item["created_at"])
        if not slot <= stored < slot + HOUR:
            continue
        run = verify_run(item["workflow_run"]["id"], WORKFLOW)
        if run["event"] != "workflow_run":
            raise ValueError("Only automatic records can enter the trial")
        with artifact_zip(item) as archive:
            entry = json.loads(archive.read("forecast.json"))
        if stamp(entry["origin"]) != slot or entry["study"] != trial.protocol() or entry["smoke"]:
            raise ValueError("Mismatched trial record")
        entries.append((entry, stored))
    return entries


def summary(report):
    with open(os.environ.get("GITHUB_STEP_SUMMARY", os.devnull), "a") as out:
        print("## West Denmark wind trial", file=out)
        print(f"{report['decision']} · {report['asOf']}  ", file=out)
        print(f"{report['complete']} complete of {report['planned']} planned, "
              f"{report['minimumComplete']} required. {report['trialOnTime']} issued, "
              f"{len(report['missed'])} missed, {report['pending']} upcoming.", file=out)
        if report["scores"]:
            print("\n| Model | MAE (MW) | Mean bias (MW) | 95th percentile error (MW) |", file=out)
            print("|---|---:|---:|---:|", file=out)
            for name, result in report["scores"].items():
                print(f"| {name} | {result['maeMW']:.1f} | {result['biasMW']:.1f} | "
                      f"{result['p95AbsoluteMW']:.1f} |", file=out)
        print("\nFor manual review only. The published forecast is unchanged.", file=out)


def collect(automatic=False):
    final_name = f"{PREFIX}-final"
    if automatic and (now() < trial.REVIEW or artifacts(final_name)):
        return
    with urlopen(STATE_URL, timeout=60) as response:
        state = json.loads(gzip.decompress(response.read()))
    cutoff = stamp(state["updatedAt"])
    if cutoff > now() or cutoff >= trial.START + 35 * 24 * HOUR:
        raise ValueError("Snapshot outside public wind archive retention window")
    if automatic and not trial.ready(cutoff, trial.observations(state)):
        print("Waiting for a mature public snapshot")
        return
    slots = [slot for slot in trial.SLOTS if slot <= cutoff]
    with ThreadPoolExecutor(max_workers=3) as pool:
        entries = [item for group in pool.map(load_slot, slots) for item in group]
    report = trial.review(state, entries)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "review.json").write_text(json.dumps(report, indent=2, allow_nan=False))
    snapshot = dict(updatedAt=state["updatedAt"],
                    windForecasts=[r for r in state["windForecasts"] if stamp(r["origin"]) in slots],
                    hourly=[r for r in state["hourly"] if r["area"] == "DK1" and trial.START < stamp(r["time"])],
                    records=[dict(entry=e, storedAt=t.isoformat()) for e, t in entries])
    with gzip.open(OUT / "review-evidence.json.gz", "wt") as f:
        json.dump(snapshot, f, allow_nan=False)
    print(json.dumps(report, indent=2))
    summary(report)
    output(final_name if automatic else f"{PREFIX}-review-{os.environ['GITHUB_RUN_ID']}-{os.environ['GITHUB_RUN_ATTEMPT']}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("command", choices=("prepare", "issue", "review"))
    cli.add_argument("--source", type=int)
    cli.add_argument("--smoke", action="store_true")
    cli.add_argument("--automatic", action="store_true")
    args = cli.parse_args()
    if args.command == "prepare":
        prepare(args.source, args.smoke)
    elif args.command == "issue":
        issue(args.smoke)
    else:
        collect(args.automatic)
