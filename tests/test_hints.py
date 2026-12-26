"""show(hints=...): no advice for readers who can't call show() themselves."""

import dataclasses
import re
import sqlite3
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from test_properties import budgets, counters, data, occurrences, row, simple, wanted

import fitprint
from fitprint import FocusError, estimate_tokens, show

HINT = "Use LIMIT and OFFSET to see more rows."
ROWS = [{"id": i, "name": f"name {i}", "note": "x" * 300} for i in range(200)]
ADVICE = ("focus", "find", "raise the budget", "to see one", "or one key", "or one column")
MARKER = re.compile(r"<(\d+) of (\d+) ([a-z ]+?) omitted[:>]")


def failed(depth):
    try:
        if depth:
            failed(depth - 1)
        raise ValueError("bad value: " + "v" * 5000)
    except ValueError as error:
        if depth % 5 == 0:
            raise KeyError("k" * 500) from error
        raise


def error():
    try:
        failed(12)
    except Exception as problem:
        problem.add_note("n" * 900) if hasattr(problem, "add_note") else None
        return problem


@dataclasses.dataclass
class Node:
    name: str
    inside: list


def cyclic():
    node = Node("a", [])
    node.inside.append({"up": node})
    return {"x": node}


OBJECTS = {
    "rows": ROWS,
    "nested": {"a": {"b": [{"c": list(range(500))} for _ in range(50)]}},
    "wide rows": [{f"key {i}": i for i in range(80)} for _ in range(40)],
    "keys": {f"key {i} {'k' * 90}": i for i in range(300)},
    "text": "word " * 5000,
    "bytes": b"\x00" * 5000,
    "log": "".join(f"10:{i} INFO saved {i}\n" for i in range(3000)),
    "long lines": "".join(f"10:{i} INFO {'y' * 700}\n" for i in range(300)),
    "error": error(),
    "errors": [error(), error()],
    "cycle": cyclic(),
    "big number": 10**900,
}


@pytest.mark.parametrize("name", OBJECTS)
@pytest.mark.parametrize("budget", [12, 25, 40, 80, 150, 400, 1000, 4000])
def test_no_advice_and_never_over_budget(name, budget):
    obj = OBJECTS[name]
    plain = show(obj, budget, hints=False)
    assert estimate_tokens(plain) <= budget
    assert not [word for word in ADVICE if word in plain], plain
    own = show(obj, budget, hints=HINT)
    assert estimate_tokens(own) <= budget
    assert not [word for word in ADVICE if word in own], own
    assert own.count(HINT) <= 1
    if "omitted" in own or "...+" in own:
        assert own.endswith("\n" + HINT) or budget < 100
    else:
        assert HINT not in own


def test_the_counts_stay():
    out = show(ROWS, 150, hints=False)
    assert re.search(r"<\d+ of 200 rows omitted>", out)
    assert re.search(r"'x+'\.\.\.\+\d+", out)
    assert out.endswith("more cut there)")
    assert not re.search(r"^  \[\d+\]", out, re.M)  # Row numbers are there for focus.
    assert show([[1, 2]] * 900, 12, hints=False).startswith("<list, 900 items omitted")


def test_a_hint_of_your_own_comes_last_and_only_when_something_is_missing():
    assert show(ROWS, 150, hints=HINT).endswith(f"\n{HINT}")
    assert show(ROWS[:2], 1000, hints=HINT) == show(ROWS[:2], 1000)
    # Only cells are cut here, and that counts too.
    assert show(ROWS[:3], 100, hints=HINT).endswith(f"\n{HINT}")
    assert show(ROWS, 150, hints="") == show(ROWS, 150, hints=False)
    assert show(ROWS, 150, hints=True) == show(ROWS, 150)


def test_the_object_comes_before_a_hint_that_does_not_fit():
    assert show(ROWS, 150, hints="long " * 1000) == show(ROWS, 150, hints=False)
    assert show(["a"], 100, find="a", hints="long " * 1000) == show(["a"], 100, find="a")
    many = ["a"] * 500
    assert show(many, 60, find="a", hints="long " * 99) == show(many, 60, find="a", hints=False)


def test_find_and_focus_still_work():
    out = show(ROWS, 100, find="name", hints=False)
    assert "focus" not in out and "narrow" not in out
    assert re.search(r"<\d+ of 200 matches omitted>$", out)
    assert show(ROWS, 100, find="name", hints=HINT).endswith(f"\n{HINT}")
    assert HINT not in show(ROWS, 100, find="name 199", hints=HINT)
    assert "rows 10:12 of 200" in show(ROWS, 400, focus="[10:12]", hints=False)
    with pytest.raises(FocusError):
        show(ROWS, focus="nowhere", hints=False)


@pytest.mark.parametrize("wrong", [None, 0, 1, ["x"], b"x"])
def test_other_types_are_refused(wrong):
    with pytest.raises(TypeError, match="hints"):
        show([1], hints=wrong)


own = st.one_of(st.just(False), st.just(HINT), st.text("abc \n", max_size=80))


@settings(max_examples=400, deadline=None)
@given(data, budgets, counters, own)
def test_any_input_stays_in_budget_without_advice(obj, budget, count, hints):
    before = repr(obj)
    out = show(obj, budget, count=count, hints=hints)
    assert (count or estimate_tokens)(out) <= budget
    assert out == show(obj, budget, count=count, hints=hints)
    assert before == repr(obj)
    assert "focus=" not in out and "raise the budget" not in out
    if hints == HINT and HINT in out:
        assert out.endswith(HINT) and out.count(HINT) == 1
        assert re.search(r"omitted|\.\.\.", out)
    for omitted, total, _ in MARKER.findall(out):
        assert 0 < int(omitted) <= int(total)


@settings(max_examples=200, deadline=None)
@given(st.integers(3, 300), st.integers(60, 400), st.integers(0, 80), own)
def test_rows_shown_plus_omitted_is_the_total(n, budget, width, hints):
    rows = [{"id": 100_000 + i, "text": "x" * width} for i in range(n)]
    out = show(rows, budget, hints=hints)
    left = sum(int(m[0]) for m in MARKER.findall(out) if m[2] == "rows")
    if "as a table" in out:
        assert len(re.findall(r"\b1\d{5}\b", out)) + left == n
    for cut in re.findall(r"'(x*)'\.\.\.\+(\d+)", out):
        assert len(cut[0]) + int(cut[1]) == width


@settings(max_examples=300, deadline=None)
@given(st.one_of(simple, st.lists(row, max_size=30)), wanted, budgets, own)
def test_find_counts_are_exact_without_advice(obj, what, budget, hints):
    out = show(obj, budget, find=what, hints=hints)
    assert estimate_tokens(out) <= budget
    assert "focus" not in out and "narrow" not in out
    if head := re.match(r"(\d+) match(?:es)? for ", out):
        assert int(head[1]) == occurrences(obj, what)[0] or not isinstance(obj, (list, dict))


def test_a_cursor_is_not_read_past_the_limit():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("create table orders (id integer, city text)")
    db.executemany("insert into orders values (?, ?)", [(i, "Rome") for i in range(500)])
    cursor = db.execute("select * from orders")
    rows = [dict(one) for one in cursor.fetchmany(200)]
    out = show(rows, 100, hints=HINT)
    assert re.search(r"<\d+ of 200 rows omitted>", out) and out.endswith(HINT)
    assert cursor.fetchone()["id"] == 200


def test_the_version_is_the_one_in_pyproject():
    text = (Path(__file__).parent.parent / "pyproject.toml").read_text(encoding="utf-8")
    assert f'\nversion = "{fitprint.__version__}"\n' in text
