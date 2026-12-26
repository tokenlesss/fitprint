"""Logs and other text of many lines: which lines show, and that the counts add up."""

import re
from ast import literal_eval

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from fitprint import estimate_tokens, show
from fitprint._lines import Lines

MARKER = re.compile(r"<(\d+) of (\d+) (lines?|chars) omitted, focus=('[^']*')([^>]*)>")


def log(size=2000, bad=()):
    return "".join(
        f"2026-12-25T10:{i // 60 % 60:02}:{i % 60:02} "
        + (f"ERROR cannot save order {i}\n" if i in bad else f"INFO worker-{i % 7} did {i}\n")
        for i in range(size)
    )


def test_errors_stay_visible_and_the_rest_is_counted():
    out = show(log(2000, {700, 1500}), 200)
    assert out.startswith("str, 2000 lines\n  '2026-12-25T10:00:00 INFO worker-0 did 0'\n")
    assert "ERROR cannot save order 700'" in out
    assert "ERROR cannot save order 1500'" in out
    assert out.endswith("INFO worker-4 did 1999'")
    assert "like lines shown except for numbers" in out
    assert estimate_tokens(out) <= 200


def test_errors_that_do_not_fit_are_counted():
    text = log(2000, set(range(500, 700)))
    out = show(text, 150)
    found = [int(n) for n in re.findall(r"(\d+) with an error or warning", out)]
    assert sum(found) + out.count("ERROR") == 200


def test_the_marker_leads_to_the_lines():
    text = log(500, {250})
    for _, _, unit, focus, _ in MARKER.findall(show(text, 150)):
        start, stop = map(int, literal_eval(focus)[1:-1].split(":"))
        assert unit == "lines"
        assert text[start - 1] == "\n"
        assert text[stop - 1] == "\n"
        out = show(text, 150, focus=literal_eval(focus))
        assert f"chars {start}:{stop} of {len(text)}, " in out


@pytest.mark.parametrize(
    "line",
    [
        "WARN disk is full",
        "panic: runtime error",
        "ValueError: no such thing",
        "app.db.Timeout.LockError: waited",
        "Traceback (most recent call last):",
        "src/a.py:3: error: wrong type",
        "error[E0382]: borrow of moved value",
        "FAILED tests/test_a.py::test_b",
    ],
)
def test_what_counts_as_trouble(line):
    different = [f"step {'abcdefghijklmnopqrstuvwxyz'[i % 26] * (i // 26 + 1)}" for i in range(400)]
    text = "\n".join([*different[:200], line, *different[200:]])
    assert repr(line) in show(text, 150)


def test_code_is_not_a_log():
    code = "\n".join(f"def f{chr(97 + i) * 3}():\n    print('x: error: {i}')" for i in range(26))
    assert show(code, 100)[1:12] == "def faaa():"


def test_indented_docs_are_not_trouble():
    names = [f"name_{'abcdefghijklmnopqrstuvwxyz'[i % 26] * (i // 26 + 1)}" for i in range(99)]
    docs = "\n".join([*names, "    ValueError: if it is wrong", *names])
    assert not show(docs[:-1], 100).startswith("str, ")


def test_a_gap_of_one_short_line_is_filled():
    out = show("\n\n".join(f"INFO step {i}" for i in range(400)), 200)
    assert "<1 of" not in out


def test_other_text_keeps_its_start_and_end():
    words = "abcdefghijklmnopqrstuvwxyz"
    prose = "\n".join(f"{a}{b} no errors were found here" for a in words for b in words)
    out = show(prose, 100)
    assert out.startswith("'aa no errors")
    assert MARKER.findall(out)[0][2] == "chars"


def test_inside_a_result():
    out = show({"code": 1, "stdout": log(900, {450}), "tries": [1, 2]}, 200)
    assert "  stdout: str, 900 lines\n    '2026" in out
    assert "ERROR cannot save order 450" in out
    assert "focus='stdout[" in out
    assert out.endswith("  tries: [1, 2]")


def test_long_lines_are_cut_with_a_path():
    text = "".join(f"INFO {i} {'x' * 3000}END{i}\n" for i in range(50))
    out = show(text, 300)
    cuts = [m for m in MARKER.findall(out) if m[2] == "chars"]
    assert cuts
    for omitted, _, _, focus, _ in cuts:
        start, stop = map(int, literal_eval(focus)[1:-1].split(":"))
        assert stop - start == int(omitted)
        assert re.fullmatch(r"x+END\d+", text[start:stop])


def test_the_end_of_the_text_is_exact():
    assert "no newline at the end" not in show(log(500), 150)
    assert show(log(500)[:-1], 150).startswith("str, 500 lines, no newline at the end\n")


def test_a_str_subclass_is_shown_the_same_way():
    class Mine(str):
        __slots__ = ()

    assert show(Mine(log(500)), 150) == show(log(500), 150)


pieces = st.sampled_from(
    ["", " ", "a", "b 1", "b 22", "id 0af3", "ERROR x", "ERROR 5", "\r", "é", "x" * 200, "'", "<"]
)


@settings(max_examples=300, deadline=None)
@given(st.lists(pieces, min_size=12, max_size=120), st.booleans(), st.integers(20, 400))
def test_lines_shown_and_omitted_add_up(parts, ended, budget):
    text = "\n".join(parts) + "\n" * ended
    out = show(text, budget)
    assert estimate_tokens(out) <= budget
    lines = Lines(text, 0, len(text))
    if not out.startswith("str, "):
        return
    rows = out.split("\n")
    total = len(lines.lines)
    assert rows[0].startswith(f"str, {total} lines")
    at = 0
    for row in rows[1:]:
        if found := re.match(r"  <(\d+) of (\d+) lines? omitted, focus='\[(\d+):(\d+)\]'", row):
            omitted, of, start, stop = map(int, found.groups())
            assert of == total
            assert start == lines.starts[at]
            at += omitted
            assert stop == lines.starts[at]
        else:
            whole = lines.lines[at]
            cut = MARKER.search(row)
            shown = literal_eval(row[: cut.start()].strip() if cut else row.strip())
            assert whole == shown if not cut else whole.startswith(shown)
            at += 1
    assert at == total


@settings(max_examples=100, deadline=None)
@given(st.lists(pieces, min_size=12, max_size=80), st.integers(60, 200))
def test_following_the_markers_ends_with_nothing_left_out(parts, budget):
    text = "\n".join(parts)
    todo = [(0, len(text))]
    while todo:
        start, stop = todo.pop()
        out = show(text, budget, focus=f"[{start}:{stop}]")
        for found in MARKER.findall(out):
            low, high = map(int, literal_eval(found[3])[1:-1].split(":"))
            assert start <= low < high <= stop
            assert high - low < stop - start
            todo.append((low, high))
