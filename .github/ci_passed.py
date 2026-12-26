"""Exit 0 only if every CI job of one commit finished with success.

    python .github/ci_passed.py COMMIT

Cancelled, skipped, missing and pending jobs count as not passed, and so does any error.
Needs the gh command and its login. Release.yml runs this before it builds or publishes.
"""

import json
import re
import subprocess
import sys

REPO = "tokenlesss/fitprint"
JOBS = {  # As in ci.yml. A test compares the two.
    "lint-and-evals",
    "agent-sdks",
    "test (macos-latest, 3.13)",
    "test (windows-latest, 3.13)",
    *(f"test (ubuntu-latest, 3.{minor})" for minor in range(10, 16)),
}


def api(path):
    done = subprocess.run(["gh", "api", path], capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise RuntimeError(f"gh api failed: {done.stderr.strip()[:300]}")
    return json.loads(done.stdout)


def problems(commit, api=api, expected=frozenset(JOBS)):
    """What is missing for a release of ``commit``. Empty if nothing is."""
    if not re.fullmatch("[0-9a-f]{40}", commit):
        return ["give the full commit id, of 40 characters"]
    query = f"head_sha={commit}&event=push&branch=main&per_page=100"
    runs = api(f"repos/{REPO}/actions/workflows/ci.yml/runs?{query}")["workflow_runs"]
    runs = [run for run in runs if run["head_sha"] == commit]
    if not runs:
        return ["CI never ran on main for this commit"]
    found = []
    for run in runs:
        if (run["status"], run["conclusion"]) != ("completed", "success"):
            found.append(f"CI run {run['id']}: {run['conclusion'] or run['status']}")
        page = api(f"repos/{REPO}/actions/runs/{run['id']}/jobs?filter=latest&per_page=100")
        jobs = page["jobs"]
        if len(jobs) != page["total_count"]:
            found.append("not all jobs were listed")
        for job in jobs:
            if (job["status"], job["conclusion"]) != ("completed", "success"):
                found.append(f"{job['name']}: {job['conclusion'] or job['status']}")
        found += [f"{name}: missing" for name in sorted(expected - {job["name"] for job in jobs})]
    return found


def main(arguments):
    if len(arguments) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    found = problems(arguments[0])
    for problem in found:
        print(f"Not passed: {problem}", file=sys.stderr)
    if found:
        return 1
    print(f"Every CI job passed for {arguments[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
