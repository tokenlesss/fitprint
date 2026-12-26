"""Nothing is published unless every CI job of that commit passed."""

import copy
import itertools
import re
import runpy
from pathlib import Path

import pytest

GITHUB = Path(__file__).parent.parent / ".github"
if not GITHUB.exists():
    pytest.skip("the workflows are not in the sdist", allow_module_level=True)
SCRIPT = runpy.run_path(str(GITHUB / "ci_passed.py"))
COMMIT = "a" * 40
DONE = {"status": "completed", "conclusion": "success"}


def answers():
    jobs = [{"name": name, **DONE} for name in sorted(SCRIPT["JOBS"])]
    return [{"id": 1, "head_sha": COMMIT, **DONE}], jobs


def check(runs, jobs, total=None):
    def api(path):
        if "/jobs?" in path:
            return {"jobs": jobs, "total_count": len(jobs) if total is None else total}
        assert f"head_sha={COMMIT}&event=push&branch=main" in path
        return {"workflow_runs": runs}

    return SCRIPT["problems"](COMMIT, api)


def test_all_passed():
    assert check(*answers()) == []


@pytest.mark.parametrize(
    ("status", "conclusion"),
    [
        *(
            ("completed", c)
            for c in ("cancelled", "skipped", "failure", "timed_out", "neutral", "stale", None)
        ),
        *((s, None) for s in ("queued", "in_progress", "waiting", "pending")),
    ],
)
def test_one_job_not_passed(status, conclusion):
    runs, jobs = answers()
    jobs[4].update(status=status, conclusion=conclusion)
    # Even if the run as a whole says success.
    assert check(runs, jobs) == [f"{jobs[4]['name']}: {conclusion or status}"]
    runs[0].update(status=status, conclusion=conclusion)
    assert len(check(*[runs, answers()[1]])) == 1


def test_missing():
    runs, jobs = answers()
    assert check(runs, jobs[1:]) == [f"{jobs[0]['name']}: missing"]
    assert check(runs, jobs, total=99) == ["not all jobs were listed"]
    assert check([], jobs) == ["CI never ran on main for this commit"]
    assert check([{**runs[0], "head_sha": "b" * 40}], jobs) != []
    assert SCRIPT["problems"]("v0.3.0") != []


def test_one_of_two_runs_failed():
    runs, jobs = answers()
    assert check([*runs, {**copy.copy(runs[0]), "conclusion": "failure"}], jobs) != []


def test_job_names_match_ci():
    text = (GITHUB / "workflows" / "ci.yml").read_text(encoding="utf-8").split("\njobs:\n")[1]
    names = set(re.findall(r"^  ([\w-]+):$", text, re.M)) - {"test"}
    systems = re.search(r"os: \[(.*)\]", text)[1].split(", ")
    versions = re.findall(r'"([\d.]+)"', re.search(r"python: \[(.*)\]", text)[1])
    pairs = [*itertools.product(systems, versions)]
    pairs += re.findall(r'\{ os: ([\w-]+), python: "([\d.]+)" \}', text)
    assert names | {f"test ({system}, {version})" for system, version in pairs} == SCRIPT["JOBS"]


def test_release_needs_the_check():
    text = (GITHUB / "workflows" / "release.yml").read_text(encoding="utf-8")
    jobs = dict(re.findall(r"^  ([\w-]+):\n((?:    .*\n|\n)+)", text.split("\njobs:\n")[1], re.M))
    assert set(jobs) == {"ci-passed", "build", "publish"}
    assert 'run: python3 .github/ci_passed.py "$GITHUB_SHA"' in jobs["ci-passed"]
    assert "needs: ci-passed\n" in jobs["build"]
    assert "needs: [ci-passed, build]\n" in jobs["publish"]
    # These would let a job run after a failed one.
    assert not re.search(r"\bif:|always\(|continue-on-error", text)
