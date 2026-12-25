"""Select the most recently completed main-branch run, including reruns."""

import json
import subprocess
from datetime import datetime


def latest_success(repo, workflow, *, since=None):
    # GitHub orders by original creation time. A rerun keeps its original ID
    # and position even when it publishes after all the runs above it.
    result = subprocess.run(
        ["gh", "run", "list", "--repo", repo, "--workflow", workflow,
         "--branch", "main", "--status", "success", "--limit", "100",
         "--json", "databaseId,updatedAt"],
        check=True, capture_output=True, text=True, timeout=30,
    )
    runs = json.loads(result.stdout)
    if since is not None:
        runs = [r for r in runs if datetime.fromisoformat(r["updatedAt"]) >= since]
    if not runs:
        return None
    return str(max(runs, key=lambda run: run["updatedAt"])["databaseId"])
