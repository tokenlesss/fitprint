"""Checks of the second test, with fake models only."""

import json
import re
import sys
from pathlib import Path

import pytest

from evals import claude_code
from evals import harness as first
from evals.fake import Searcher
from evals.second import harness
from evals.second.datasets import load
from evals.second.make_questions import build

QUESTIONS = {q["id"]: q for q in harness.questions()}


@pytest.fixture
def second():
    claude_code.choose("second")
    yield
    claude_code.choose("first")


def test_answers_match_the_data_and_nothing_changed():
    assert build() == harness.questions()
    now, then = harness.fingerprint(), json.loads((harness.HERE / "FROZEN.json").read_text())
    assert now["test"] == then["test"]


def test_the_first_test_is_left_alone():
    assert first.questions() != harness.questions()
    assert "tickets" in first.load() and first.HERE != harness.HERE
    assert [t["name"] for t in first.tools_for("show+focus")] == ["focus"]
    assert harness.base.READ_TOOL == first.READ_TOOL and first.SYSTEM == harness.SYSTEM


def test_views_and_the_way_to_read_everything():
    for name, (_, text) in load().items():
        for condition in ("cut", "show"):
            view = harness.first_view(name, condition)
            assert first.estimate_tokens(view) <= harness.BUDGET
            assert not re.search(r"/Users/|/home/|/Volumes/", view)
        start = calls = 0
        while start < len(text):
            start += len(first.cut_to_budget(text, start))
            calls += 1
        assert 5 <= calls - 1 <= 11


def test_find():
    out, failed = harness.use_tool("shipments", "show+focus", "find", {"text": "held"})
    assert not failed and first.estimate_tokens(out) <= harness.BUDGET
    count = sum(s.status == "held" for s in load()["shipments"][0])
    assert out.startswith(f"{count} matches")
    part = {"text": "held", "path": "[0:5]"}
    assert not harness.use_tool("shipments", "show+focus", "find", part)[1]
    for bad in ({}, {"text": ""}, {"text": "a", "path": 3}, {"text": "a", "path": "nope"}):
        assert harness.use_tool("shipments", "show+focus", "find", bad)[1]
    assert harness.use_tool("shipments", "cut+read", "find", {"text": "a"})[1]


def test_the_order_is_fixed_and_balanced():
    order = harness.ordered()
    assert order == harness.ordered() and len({q["id"] for q in order}) == 24
    for i in range(0, 24, 4):
        assert {q["kind"] for q in order[i : i + 4]} == set(harness.GROUPS)


def test_whole_run_with_a_fake_model():
    model = Searcher()
    model.answers = {q["question"]: q["answer"] for q in harness.questions()}
    results = harness.run(model, harness.CONDITIONS)
    assert len(results) == 24 * 4
    out = harness.report(results)
    assert "show+focus minus cut+read" in out and "input tokens per question" in out
    assert "| right, by kind | pair | join | compare | anomaly |" in out


def test_through_the_adapter(tmp_path, monkeypatch, second):
    monkeypatch.setattr(harness.base, "check_frozen", lambda: {"test": "t"})
    monkeypatch.setattr(harness, "check_frozen", lambda: {"test": "t"})
    stand_in = (sys.executable, str(Path(first.__file__).parent / "stand_in.py"), "normal")
    file = tmp_path / "r.jsonl"
    results = claude_code.run(file, stand_in, limit=4)
    assert [r.condition for r in results] == list(claude_code.RUN)
    assert [r.tool_calls for r in results] == [0, 2, 0, 2]
    assert {r.question for r in results} == {harness.ordered()[0]["id"]}
    rows = [json.loads(line) for line in file.read_text().splitlines()]
    assert "with 1 of 24 questions" in claude_code.summary(rows)
    assert "focus: 2 calls, in 1 questions" in harness.tool_use(rows)


def test_counting_paths():
    paths = ["a[0:9].b", "[:5]['b c']", "a[3].b", "a{0:2}", "a[0:9]"]
    uses = [{"tool": "focus", "path": p} for p in paths]
    row = {"question": "q", "condition": "show+focus", "result": {"x": 1}, "tool_uses": uses}
    out = harness.tool_use([row])
    assert "one key of many rows: 2 calls" in out and "{a:b}: 1 calls" in out
