"""Properties that have to hold for any input."""

import re
from ast import literal_eval

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from fitprint import FocusError, estimate_tokens, show
from fitprint._render import _resolve, _Session

QUOTED = r"('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")"
MARKER = re.compile(
    rf"<(\d+) of (\d+) ([a-z ]+?) omitted, focus={QUOTED}(?:, or one (?:key|column): {QUOTED})?"
    # What the omitted part holds. A name in quotes can have any character in it.
    rf"(?:: (?:{QUOTED.replace('(', '(?:', 1)}|[^'\"<>])*)?>"
)
# No '<', so that data cannot look like a marker.
text = st.text(st.characters(codec="utf-8", exclude_characters="<"), max_size=300)
key = st.one_of(
    text, st.integers(), st.booleans(), st.none(), st.floats(), st.tuples(st.integers())
)
scalar = st.one_of(
    st.none(), st.booleans(), st.integers(), st.floats(), text, st.binary(max_size=300)
)
row = st.fixed_dictionaries(
    {"id": st.integers(), "name": text}, optional={"tags": st.lists(st.integers()), "note": text}
)


def containers(inner):
    return st.one_of(
        st.lists(inner, max_size=40),
        st.dictionaries(key, inner, max_size=40),
        st.lists(inner, max_size=8).map(tuple),
        st.sets(st.one_of(st.integers(), text), max_size=40),
        st.lists(row, min_size=3, max_size=40),
    )


data = st.recursive(scalar, containers, max_leaves=60)
budgets = st.integers(1, 400)
counters = st.sampled_from([None, len, lambda s: len(s.encode()), lambda s: len(s.split())])


@settings(max_examples=400, deadline=None)
@given(data, budgets, counters)
def test_never_over_budget_never_raises_and_deterministic(obj, budget, count):
    before = repr(obj)
    out = show(obj, budget, count=count)
    assert (count or estimate_tokens)(out) <= budget
    assert out == show(obj, budget, count=count)
    assert before == repr(obj)


def size_at(obj, focus):
    target, _, rows, cols = _resolve(_Session(len, 10), obj, focus)
    if cols:
        return cols[1] - cols[0]
    if rows:
        return rows[1] - rows[0]
    return len(target)


@settings(max_examples=500, deadline=None)
@given(data, st.integers(30, 400))
def test_markers_give_exact_counts_and_paths_that_lead_there(obj, budget):
    for omitted, total, _unit, focus, one in MARKER.findall(show(obj, budget)):
        assert 0 < int(omitted) <= int(total)
        path = literal_eval(focus)
        assert size_at(obj, path) == int(omitted), path
        show(obj, budget, focus=path)
        if one:
            assert size_at(obj, literal_eval(one)) == int(omitted), one
            show(obj, budget, focus=literal_eval(one))


@settings(max_examples=300, deadline=None)
@given(st.lists(st.dictionaries(text, data, min_size=1, max_size=6), min_size=3), budgets)
def test_the_example_path_for_cut_cells_leads_somewhere(rows, budget):
    out = show(rows, budget)
    found = re.search(r"to see one: focus=(.*)\)$", out)
    if found:
        show(rows, budget, focus=literal_eval(found[1]))


def distinct(obj, numbers):
    """The same nesting, with every number replaced by one that is used only once."""
    if isinstance(obj, list):
        return [distinct(x, numbers) for x in obj]
    if isinstance(obj, dict):
        return {k: distinct(v, numbers) for k, v in obj.items()}
    return next(numbers)


nested = st.recursive(
    st.just(0),
    lambda inner: st.one_of(
        st.lists(inner, max_size=30),
        st.dictionaries(st.sampled_from("abcdefgh") | st.just("a key"), inner, max_size=8),
    ),
    max_leaves=80,
)


@settings(max_examples=200, deadline=None)
@given(nested, st.integers(100, 250))
def test_following_every_marker_reaches_every_value(shape, budget):
    counter = iter(range(100_000, 999_999))
    # Wrapped so that no list holds dicts only: tables use the short form of markers.
    obj = distinct([0, shape], counter)
    wanted = set(range(100_000, next(counter)))
    if "table" in show(obj, 10**6):
        return
    found, todo, done = set(), [""], set()
    while todo:
        focus = todo.pop()
        if focus in done:
            continue
        done.add(focus)
        out = show(obj, budget, focus=focus)
        found |= {int(n) for n in re.findall(r"\b\d{6}\b", out)}
        todo += [literal_eval(match[3]) for match in MARKER.findall(out)]
    assert found == wanted


@settings(max_examples=200, deadline=None)
@given(st.integers(3, 300), st.integers(100, 400), st.integers(0, 80))
def test_table_rows_shown_plus_omitted_is_the_total(n, budget, width):
    rows = [{"id": 100_000 + i, "text": "x" * width} for i in range(n)]
    out = show(rows, budget)
    shown = len(re.findall(r"\b1\d{5}\b", out))
    left = sum(int(m[0]) for m in MARKER.findall(out) if m[2] == "rows")
    assert shown + left == n
    for cut in re.findall(r"'(x*)'\.\.\.\+(\d+)", out):
        assert len(cut[0]) + int(cut[1]) == width


@settings(max_examples=200, deadline=None)
@given(text.filter(bool) | st.binary(min_size=1, max_size=500), st.integers(30, 200))
def test_cut_strings_add_up(value, budget):
    out = show(value, budget)
    found = MARKER.findall(out)
    if not found:
        return
    ((omitted, total, _, focus, _),) = found
    start, stop = map(int, literal_eval(focus)[1:-1].split(":"))
    head, tail = out[: out.index("<")], out[out.index(">", out.index("focus=")) + 1 :]
    assert int(total) == len(value)
    assert literal_eval(head.strip()) == value[:start]
    assert literal_eval(tail.strip()) == value[stop:]
    assert int(omitted) == stop - start


@settings(max_examples=300, deadline=None)
@given(st.text(max_size=60))
def test_a_bad_focus_only_ever_raises_focus_error(focus):
    from fitprint import FocusError

    try:
        show({"a": [1, {"b": "text"}]}, 100, focus=focus)
    except FocusError:
        pass


# --- One key of many rows ---


@settings(max_examples=300, deadline=None)
@given(st.lists(row, min_size=3, max_size=60), st.data(), st.integers(30, 400))
def test_one_key_of_many_rows_has_the_values_of_those_rows(rows, draw, budget):
    a = draw.draw(st.integers(0, len(rows)))
    b = draw.draw(st.integers(a, len(rows)))
    name = draw.draw(st.sampled_from(["id", "note", "tags"]))
    before = repr(rows)
    path = f"x[{a}:{b}].{name}"
    if not any(name in one for one in rows):
        with pytest.raises(FocusError):
            show({"x": rows}, focus=path)
        return
    column, _, span, _ = _resolve(_Session(len, 10), {"x": rows}, path)
    assert span == (a, b)
    for i in range(a, b):
        value = column.seq.get(i)
        assert value is rows[i][name] if name in rows[i] else value.text == "-"
    out = show({"x": rows}, budget, focus=path)
    assert estimate_tokens(out) <= budget
    for omitted, total, _, focus, _ in MARKER.findall(out):
        assert int(total) >= int(omitted)
        assert size_at({"x": rows}, literal_eval(focus)) == int(omitted)
    assert repr(rows) == before


# --- Search ---

HEAD = re.compile(r"(?:at least )?(\d+) match(?:es)? for ")
KEYS = re.compile(r"\n  also (?:at least )?(\d+) match(?:es)? in keys")
MORE = re.compile(
    rf"\n  <(\d+) of (\d+) matches omitted, (?:repeat the find with focus={QUOTED}|narrow .*)>$"
)
# Letters whose case changes nothing about their number.
small = st.text("abAB1-.", max_size=12)
simple_key = st.one_of(small, st.integers(-20, 20), st.none(), st.booleans())
simple = st.recursive(
    st.one_of(st.none(), st.booleans(), st.integers(), small, st.text("ab ", max_size=600)),
    lambda inner: st.one_of(
        st.lists(inner, max_size=20),
        st.lists(inner, max_size=5).map(tuple),
        st.dictionaries(simple_key, inner, max_size=12),
        st.lists(st.fixed_dictionaries({"id": st.integers(), "ab": small}), max_size=20),
    ),
    max_leaves=40,
)
wanted = st.text("abAB1", min_size=1, max_size=2)


def occurrences(obj, what):
    """Matches in values and in keys, counted another way."""
    if isinstance(obj, dict):
        pairs = [occurrences(value, what) for value in obj.values()]
        keys = sum(str(k).lower().count(what.lower()) for k in obj)
        return sum(p[0] for p in pairs), keys + sum(p[1] for p in pairs)
    if isinstance(obj, (list, tuple)):
        pairs = [occurrences(value, what) for value in obj]
        return sum(p[0] for p in pairs), sum(p[1] for p in pairs)
    return str(obj).lower().count(what.lower()), 0


@settings(max_examples=300, deadline=None)
@given(data, st.text(min_size=1, max_size=3), budgets, counters)
def test_find_stays_in_budget_never_raises_and_changes_nothing(obj, what, budget, count):
    before = repr(obj)
    out = show(obj, budget, find=what, count=count)
    assert (count or estimate_tokens)(out) <= budget
    assert out == show(obj, budget, find=what, count=count)
    assert before == repr(obj)


@settings(max_examples=400, deadline=None)
@given(simple, wanted, st.integers(60, 400))
def test_find_counts_are_exact_and_paths_lead_to_the_matches(obj, what, budget):
    out = show(obj, budget, find=what)
    values, keys = occurrences(obj, what)
    assert "LIMITED" not in out
    if head := HEAD.match(out):
        assert int(head[1]) == values
        found = KEYS.search(out)
        assert (int(found[1]) if found else 0) == keys
    listed = 0
    for line in out.splitlines()[1:]:
        if not re.match(r"  (?!also |<)", line):
            continue
        path, _, shown = line[2:].partition(": ")
        times = re.search(r" \((\d+) matches\)$", shown)
        listed += int(times[1]) if times else 1
        part, _, rows, _ = _resolve(_Session(len, 10), obj, "" if path == "here" else path)
        part = part[slice(*rows)] if rows else part
        assert repr(part) == (shown[: times.start()] if times else shown)
        assert what.lower() in str(part).lower()
    if more := MORE.search(out):
        assert int(more[2]) == values
        assert listed + int(more[1]) == values


TIGHT = [{"ab": "", "n": None}, {"ab": "A", "n": None}, {"ab": "A", "n": None}]
TIGHT += [{"n": [{"1111A1": False}, [{"id": 0, "ab": ""}]], "ab": ""}]


@settings(max_examples=200, deadline=None)
@given(st.lists(st.fixed_dictionaries({"ab": small, "n": simple}), max_size=40), wanted)
@example(TIGHT, "A")  # Examples of keys left no room for the matches.
def test_repeating_a_find_reaches_the_last_match(rows, what):
    focus, left, turns = None, None, 0
    while True:
        out = show({"rows": rows}, 90, find=what, focus=focus)
        if left is not None:  # Never fewer than were left, so nothing is skipped.
            assert int(HEAD.match(out)[1]) >= left
        more = MORE.search(out)
        if not more or not more[3]:
            return
        assert literal_eval(more[3]) != focus
        focus, left, turns = literal_eval(more[3]), int(more[1]), turns + 1
        assert turns < 2000
