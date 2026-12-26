"""Checks of the harness itself, with fake models only."""

import json
import re

import pytest

from evals import harness
from evals.datasets import load
from evals.fake import Scripted, Searcher
from evals.harness import MAX_TOOL_CALLS, Reply, ToolCall, ask, extract, questions, score
from evals.make_questions import build

QUESTIONS = {q["id"]: q for q in questions()}


def test_frozen_answers_match_the_data():
    assert build() == questions()


def test_the_test_has_not_changed_since_freezing():
    # The library has changed since the first run, on purpose. A new run needs new
    # questions and a new freeze; harness.py refuses to start until then.
    now, then = harness.fingerprint(), json.loads((harness.HERE / "FROZEN.json").read_text())
    assert now["test"] == then["test"]


def test_previews_are_within_the_same_budget():
    for name, (_, text) in load().items():
        for condition in ("cut", "show"):
            assert harness.estimate_tokens(harness.first_view(name, condition)) <= harness.BUDGET
        assert harness.first_view(name, "raw") == text
        pieces, start = [], 0
        while start < len(text):  # Reading on from the cut reaches the whole text.
            out, failed = harness.read(text, {"start": start, "stop": len(text)})
            assert not failed and harness.estimate_tokens(out) <= harness.BUDGET
            pieces.append(out.partition("\n")[2])
            start += len(pieces[-1])
        assert "".join(pieces) == text


def test_answers_to_omitted_questions_are_not_in_either_preview():
    found = {q: re.findall(r"\b(?:S-|J-)?\d{4}\b", QUESTIONS[q]["question"]) for q in (
        "tickets-03", "tickets-04", "tickets-05", "sales-12", "sales-13", "log-19")}  # fmt: skip
    keys = {"log-18": "E4417", **{q: key for q, (key,) in found.items()}}
    for question, key in keys.items():
        assert QUESTIONS[question]["kind"] == "omitted"
        name = QUESTIONS[question]["data"]
        assert key in load()[name][1]
        assert key not in harness.first_view(name, "cut")
        # The library has changed since the test ran: from 0.4.0 on, a log keeps its errors, so
        # log-18 is no longer a question about something omitted. See results/README.md.
        assert (key in harness.first_view(name, "show")) is (question == "log-18")


def test_both_tools_can_reach_the_omitted_parts():
    tickets, text = load()["tickets"]
    ticket = tickets["tickets"][45]
    out, failed = harness.focus(tickets, {"path": "tickets[45].status"})
    assert not failed and out == repr(ticket["status"])
    start = text.index(f'"id": {ticket["id"]}')
    result = harness.read(text, {"start": start, "stop": start + 400})[0]
    assert f'"status": "{ticket["status"]}"' in result


def test_search():
    for name, (_, text) in load().items():
        for wanted in ("a", '"', "e", "1", "nowhere to be found"):
            seen, start = [], 0
            while True:  # Going on from each note about the rest finds every match once.
                out, failed = harness.search(text, {"text": wanted, "start": start})
                assert not failed and harness.estimate_tokens(out) <= harness.BUDGET, name
                total = int(out[1:].split()[0])
                seen += [int(n) for n in re.findall(r"^(\d+): ", out, re.M)]
                more = re.search(r"\n\[\d+ more, from start=(\d+)\]$", out)
                if not more or len(seen) > 60:
                    break
                assert int(more[1]) > start or not start
                start = int(more[1])
            assert seen == sorted(set(seen))
            assert all(text[n : n + len(wanted)].casefold() == wanted for n in seen)
            assert more or len(seen) == total == text.casefold().count(wanted)
    log = load()["log"][1]
    assert "code E4417" in harness.search(log, {"text": "error"})[0]
    for bad in ({}, {"text": ""}, {"text": "a", "start": -1}, {"text": 3}):
        assert harness.search(log, bad)[1]


def test_a_condition_only_has_its_own_tools():
    assert harness.use_tool("log", "show+focus", "search", {"text": "a"})[1]
    assert harness.use_tool("log", "cut+read", "focus", {"path": "[0:9]"})[1]


def test_ids_do_not_give_away_positions():
    tickets = [t["id"] for t in load()["tickets"][0]["tickets"]]
    codes = [int(c[2:]) for c in load()["sales"][0]["code"]]
    jobs = [int(n) for n in re.findall(r"job J-(\d+) ", load()["log"][1])]
    for ids in (tickets, codes, jobs):
        assert len(set(ids)) == len(ids)
        n, mean = len(ids), sum(ids) / len(ids)
        both = sum((i - (n - 1) / 2) * (x - mean) for i, x in enumerate(ids))
        spread = (sum((x - mean) ** 2 for x in ids) * (n**3 - n) / 12) ** 0.5
        assert abs(both / spread) < 0.2  # Correlation between id and position.


@pytest.mark.parametrize(
    ("form", "wanted", "said", "outcome"),
    [
        ("number", 1300, "ANSWER: 1,300", "right"), ("number", 4, "ANSWER: 4.0", "right"),
        ("number", 4, "ANSWER: about 4", "wrong"), ("number", 4, "It is 4", "none"),
        ("text", "decode", "**ANSWER:** `decode`", "right"),
        ("text", "decode", "ANSWER: decode()", "wrong"),
        ("text", "West", "ANSWER: East\nANSWER: west.", "right"),
        ("text", "West", "ANSWER: Unknown.", "unknown"), ("text", "West", "ANSWER:", "wrong"),
        ("list", ["a", "b"], "ANSWER: b, 'a'", "right"), ("list", ["a", "b"], "ANSWER: a", "wrong"),
        ("list", ["a", "b"], "ANSWER: ['a', 'b']", "right"),
    ],
)  # fmt: skip
def test_scoring(form, wanted, said, outcome):
    assert score({"type": form, "answer": wanted}, said)[0] == outcome


def test_extract_takes_the_last_answer():
    assert extract("ANSWER: 1\nno, wait\nANSWER: 2") == "2"


def test_tool_calls_are_limited_and_everything_is_counted():
    again = Reply("", 100, 10, [ToolCall("x", "focus", {"path": "nope"})])
    model = Scripted(*[again] * MAX_TOOL_CALLS, Reply("ANSWER: 90", 100, 10))
    result = ask(model, QUESTIONS["tickets-01"], "show+focus")
    assert (result.outcome, result.tool_calls, result.tool_errors) == ("right", 16, 16)
    assert (result.model_calls, result.input_tokens, result.output_tokens) == (17, 1700, 170)
    assert model.tools[-1] == [] and len(model.tools[-2]) == 1


def test_a_model_that_never_stops_is_stopped():
    calls = [ToolCall(str(i), "read", {"start": 0, "stop": 9}) for i in range(5)]
    result = ask(Scripted(Reply("", 1, 1, calls)), QUESTIONS["log-18"], "cut+read")
    assert result.model_calls == 5 and result.outcome == "none" and result.tool_errors == 4


@pytest.mark.parametrize("condition", ["raw", "cut", "show"])
def test_conditions_without_a_tool_get_one_call(condition):
    model = Scripted(Reply("ANSWER: UNKNOWN", 1, 1))
    assert ask(model, QUESTIONS["log-18"], condition).model_calls == 1
    assert model.tools == [[]]


@pytest.mark.parametrize(
    "arguments", [{}, {"start": "0", "stop": 5}, {"start": 5, "stop": 5}, {"start": 10**9, "stop": 10**9 + 1}]
)  # fmt: skip
def test_bad_read_arguments_are_errors(arguments):
    assert harness.read("some text", arguments)[1]


def test_whole_run_with_a_fake_model(tmp_path):
    results = harness.run(Searcher())
    assert len(results) == len(QUESTIONS) * 5
    raw = {r.question: r.outcome for r in results if r.condition == "raw"}
    # Answers that are counts are not written in the raw text; the rest are.
    missing = {q for q, outcome in raw.items() if outcome != "right"}
    assert all(QUESTIONS[q]["type"] == "number" for q in missing)
    out = harness.report(results)
    assert "show+focus minus cut+read" in out
    file = tmp_path / "r.jsonl"
    harness.save(file, Searcher(), results, {})
    assert len(file.read_text().splitlines()) == len(results) + 1


def test_the_difference_is_paired():
    make = lambda q, c, o: harness.Result(q, c, 0, o, "", 0, 0, 1, 0, 0)  # noqa: E731
    results = [make(str(i), c, o) for i in range(20) for c, o in (("a", "right"), ("b", "wrong"))]
    assert harness.difference(results, "a", "b") == (1.0, 1.0, 1.0)


def test_prompts_hold_no_personal_folders():
    for name in load():
        for condition in ("raw", "cut", "show"):
            assert not re.search(r"/Users/|/home/|/Volumes/", harness.first_view(name, condition))
