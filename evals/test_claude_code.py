"""The Claude Code adapter, with a stand-in program. Never starts the real one."""

import json
import sys
from pathlib import Path

import pytest

from evals import claude_code
from evals.claude_code import (
    CEILING,
    OUTPUT_CEILING,
    RUN,
    TOKEN_CEILING,
    Stop,
    ordered,
    reserve,
    run,
    spent,
    summary,
)
from evals.harness import questions


def stand_in(mode):
    return (sys.executable, str(Path(__file__).parent / "stand_in.py"), mode)


@pytest.fixture(autouse=True)
def never_the_real_one(monkeypatch):
    real = claude_code.command

    def checked(program, *rest):
        assert "stand_in.py" in program[1]
        return real(program, *rest)

    monkeypatch.setattr(claude_code, "command", checked)
    monkeypatch.setattr(claude_code.harness, "check_frozen", lambda: {"test": "t"})


def rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_one_question_in_every_condition(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "made-up")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "made-up")
    file = tmp_path / "r.jsonl"
    results = run(file, stand_in("normal"), limit=4)
    assert [r.condition for r in results] == list(RUN)
    assert [r.model_calls for r in results] == [1, 3, 1, 3]
    assert [r.tool_calls for r in results] == [0, 2, 0, 2]
    assert [r.tool_errors for r in results] == [0, 0, 0, 2]
    assert len({r.question for r in results}) == 1
    assert all((r.input_tokens, r.output_tokens) == (60, 5) for r in results)

    seen = [json.loads(r["text"].splitlines()[0]) for r in rows(file) if r["kind"] == "end"]
    for condition, got in zip(RUN, seen, strict=True):
        assert got["cwd"] == []
        assert not {"ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"} & set(got["env"])
        args = got["args"]
        assert args[args.index("--tools") + 1] == ""
        assert args[args.index("--setting-sources") + 1] == ""
        assert {"--restricted", "--strict-mcp-config", "--no-session-persistence"} <= set(args)
        assert ("--allowedTools" in args) == (condition in ("cut+read", "show+focus"))

    more = run(file, stand_in("normal"), limit=2)  # Carries on, and repeats nothing.
    assert len(more) == 6 and len({(r.question, r.condition) for r in more}) == 6
    assert spent(rows(file)) == (12, 360, 30)


@pytest.mark.parametrize(
    ("mode", "message"),
    [
        ("extra-tool", "wrong tools: extra \\['Bash'\\]"), ("other-model", "another model"),
        ("crash", "no result"), ("refused", "no result"), ("greedy", "more model calls"),
    ],
)  # fmt: skip
def test_problems_stop_the_run_and_are_not_scored(tmp_path, mode, message):
    file = tmp_path / "r.jsonl"
    with pytest.raises(Stop, match=message):
        run(file, stand_in(mode))
    found = rows(file)
    assert [r["kind"] for r in found] == ["head", "start", "end"]
    assert "result" not in found[-1]
    calls, tokens, out = spent(found)
    assert 1 <= calls <= reserve("cut") + 1 and tokens > 0 and out > 0


def test_too_many_tool_calls_are_refused_and_stopped(tmp_path):
    question = questions()[0]
    result, record = claude_code.one(stand_in("greedy"), question, "cut+read")
    assert result is None and record["model_calls"] == 18 == reserve("cut+read")


def test_a_question_is_stopped_before_it_passes_the_tokens_left():
    result, record = claude_code.one(
        stand_in("hungry"), questions()[0], "show+focus", room_in=350_000
    )
    assert result is None and "input tokens" in record["problem"]
    assert 100_000 <= record["input_tokens"] <= 350_000


def test_output_is_watched_too():
    result, record = claude_code.one(stand_in("talkative"), questions()[0], "show", room_out=1500)
    assert result is None and "output tokens" in record["problem"]


@pytest.mark.parametrize(
    ("name", "value", "message", "place", "used"),
    [
        ("CEILING", 60, "60 model calls", 0, {}),
        ("TOKEN_CEILING", 100_000, "100000 input tokens", 1, {"input_tokens": 5000}),
        ("OUTPUT_CEILING", 10_000, "10000 output tokens", 2, {"output_tokens": 500}),
    ],
)
def test_ceilings_hold_over_restarts_and_leave_whole_questions(
    tmp_path, monkeypatch, name, value, message, place, used
):
    monkeypatch.setattr(claude_code, name, value)
    real = claude_code.one

    def costly(*args):
        result, record = real(*args)
        return result, {**record, **used, "result": {**record["result"], **used}}

    monkeypatch.setattr(claude_code, "one", costly)
    file = tmp_path / "r.jsonl"
    for _ in range(3):
        with pytest.raises(Stop, match=message):
            run(file, stand_in("normal"))
        assert spent(rows(file))[place] <= value
    found = [r["result"] for r in rows(file) if r.get("result")]
    assert len(found) >= 2 * len(RUN) and len(found) % len(RUN) == 0
    first = [q["id"] for q in ordered()][: len(found) // len(RUN)]
    assert [r["question"] for r in found[:: len(RUN)]] == first
    out = summary(rows(file))
    assert f"with {len(first)} of 36 questions" in out and "| show+focus |" in out


def test_carrying_on_after_a_change_needs_a_reason_and_the_same_prompts(tmp_path, monkeypatch):
    file = tmp_path / "r.jsonl"
    run(file, stand_in("normal"), limit=1)
    now = {"test": "new"}
    monkeypatch.setattr(claude_code.harness, "check_frozen", lambda: now)
    with pytest.raises(Stop, match="different test"):
        run(file, stand_in("normal"), limit=1)
    run(file, stand_in("normal"), limit=1, amend="a reason")
    assert len(run(file, stand_in("normal"), limit=1)) == 3
    assert [r["reason"] for r in rows(file) if r["kind"] == "amend"] == ["a reason"]
    now["library"] = "changed"
    with pytest.raises(Stop, match="different test"):
        run(file, stand_in("normal"), limit=1, amend="another")


def test_an_unfinished_question_is_left_out_of_the_report(tmp_path):
    file = tmp_path / "r.jsonl"
    run(file, stand_in("normal"), limit=6)
    out = summary(rows(file))
    assert "with 1 of 36" in out and "/1 |" in out and "/2 |" not in out


def test_the_order_is_fixed_and_mixed():
    ids = [q["id"] for q in ordered()]
    assert ids == [q["id"] for q in ordered()]
    assert sorted(ids) == sorted(q["id"] for q in questions()) and ids != sorted(ids)


def test_a_question_cut_short_counts_in_full():
    key = {"question": "q", "condition": "c"}
    start = {"kind": "start", **key, "reserved": 10, "reserved_tokens": 1000, "reserved_output": 90}
    end = {
        "kind": "end",
        **key,
        "model_calls": 3,
        "input_tokens": 200,
        "output_tokens": 5,
        "problem": "",
    }
    assert spent([start]) == (10, 1000, 90)
    assert spent([start, start]) == (20, 2000, 180)
    assert spent([start, start, end]) == (13, 1200, 95)
    assert spent([start, {**end, "problem": "x"}]) == (4, 200, 5)


def test_the_limits_agreed_with_the_owner():
    assert (CEILING, TOKEN_CEILING, OUTPUT_CEILING) == (1332, 400_000, 60_000)
    assert "raw" not in RUN and len(RUN) == 4


def test_results_of_another_test_are_not_mixed_in(tmp_path):
    file = tmp_path / "r.jsonl"
    file.write_text('{"kind": "head", "test": "old"}\n')
    with pytest.raises(Stop, match="different test"):
        run(file, stand_in("normal"))


def test_nothing_runs_without_spend(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["x", str(tmp_path / "r.jsonl")])
    monkeypatch.setattr(claude_code.subprocess, "Popen", None)
    claude_code.main()
    assert "Nothing was run" in capsys.readouterr().out
    assert not (tmp_path / "r.jsonl").exists()
