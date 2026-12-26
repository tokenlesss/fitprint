"""show(find=...) and one key of many rows (rows[a:b].name)."""

import enum
import json

import pytest

from fitprint import FocusError, _search, show
from fitprint.__main__ import main

TICKETS = [
    {"id": i, "priority": "high" if i % 3 == 0 else "low", "by": {"country": "NO"}}
    for i in range(300)
]
DATA = {"tickets": TICKETS, "log": "start " + "x" * 5000 + " Disk FULL " + "y" * 5000}


def test_find_counts_and_gives_paths():
    out = show(DATA, 120, find="HIGH")
    assert out.startswith("100 matches for 'HIGH' in ")
    assert "\n  tickets[0].priority: 'high'\n  tickets[3].priority: 'high'" in out
    assert "of 100 matches omitted, repeat the find with focus='tickets[" in out
    assert "LIMITED" not in out


def test_find_in_a_long_text_shows_the_text_around_it():
    out = show(DATA, 200, find="disk full")
    path = out.splitlines()[1].split(":")[0] + ":" + out.splitlines()[1].split(":")[1]
    assert out.startswith("1 match for") and "Disk FULL" in out
    assert "Disk FULL" in show(DATA, 200, focus=path.strip())


def test_find_within_a_focus():
    assert show(DATA, find="high", focus="tickets[0:30]").startswith("10 matches")
    assert show(DATA, find="high", focus="tickets[0:30].priority").startswith("10 matches")
    assert "\n  tickets[27].priority: 'high'" in show(DATA, find="high", focus="tickets[25:30]")
    assert show(DATA, find="high", focus="{1:2}").startswith("0 matches")
    with pytest.raises(FocusError, match="find cannot search a range of columns"):
        show(DATA, find="high", focus="tickets{0:1}")


def test_find_no_match_keys_and_literal_text():
    assert show(DATA, find="nothing here").startswith("0 matches for 'nothing here' in ")
    out = show({"a.b": 1, "x": "a.b", "y": "axb"}, find="a.b")
    assert out.startswith("1 match for") and "also 1 match in keys, such as \"['a.b']\"" in out


@pytest.mark.parametrize("bad, error", [("", ValueError), (3, TypeError), (b"a", TypeError)])
def test_find_needs_a_text(bad, error):
    with pytest.raises(error):
        show(DATA, find=bad)


class Colour(enum.Enum):
    RED = "needle"


class Hidden:
    def __init__(self):
        self.shown, self._secret = "needle", "needle"


class Custom:
    def __agent_repr__(self, budget):
        return "needle"


class Broken:
    def __repr__(self):
        raise RuntimeError


def test_find_in_odd_objects():
    loop = [{"k": b"a needle"}]
    loop.append(loop)
    out = show([Colour.RED, loop, {"needle"}, ("needle",)], find="needle")
    assert out.startswith("4 matches") and "LIMITED" not in out
    assert "[1][0].k" in out


@pytest.mark.parametrize("value", [Hidden(), Custom(), iter(["needle"]), 10**5000], ids=type)
def test_find_says_when_something_was_not_searched(value):
    out = show([value, "needle"], find="needle")
    assert out.startswith("at least ") and "SEARCH LIMITED: 1 value hidden or unreadable" in out


def test_find_does_not_consume_or_raise():
    numbers = iter([1, 2, 3])
    show([numbers, Broken()], find="2")
    assert list(numbers) == [1, 2, 3]


def test_find_stops_at_the_limit_and_says_so(monkeypatch):
    monkeypatch.setattr(_search, "MAX_VALUES", 100)
    out = show(["a"] * 500, find="a")
    assert out.startswith("at least 99 matches") and "SEARCH LIMITED: stopped after 100" in out


def test_find_in_very_deep_data():
    deep = "needle"
    for _ in range(5000):
        deep = [deep]
    out = show(deep, find="needle")
    assert "at least 0 matches" in out and "did not go deeper than 200 levels" in out


def test_find_in_exceptions():
    try:
        try:
            int("needle")
        except ValueError as problem:
            raise KeyError("other") from problem
    except KeyError as problem:
        out = show(problem, find="'needle'")
        assert "chain[0].message: " in out
        assert "needle" in show(problem, focus="chain[0].message")


def test_find_in_a_frame():
    pd = pytest.importorskip("pandas")
    frame = pd.DataFrame({"a": range(50), "b c": ["no", "yes"] * 25}, index=list(range(100, 150)))
    out = show(frame, find="yes")
    assert out.startswith("25 matches") and "\n  [1]['b c']: 'yes'" in out
    assert "yes" in show(frame, focus="[1]['b c']")


def test_one_key_of_many_rows():
    out = show(DATA, focus="tickets[0:4].priority")
    assert out == ".priority, items 0:4 of 300: ['high', 'low', 'low', 'high']"
    assert "['NO', 'NO']" in show(DATA, focus="tickets[7:9].by.country")
    assert "omitted, focus='tickets[" in (cut := show(DATA, 60, focus="tickets[0:90].priority"))
    assert "].priority'>" in cut
    rows = [{"a b": 1}, {}, {"a b": 2}]
    assert show(rows, focus="[0:3]['a b']") == "['a b'], items 0:3 of 3: [1, -, 2]"


def test_one_column_of_a_frame_keeps_its_type():
    pd = pytest.importorskip("pandas")
    frame = pd.DataFrame({"n": [1, 2, 3], "x": [0.5, 1.5, 2.5]})
    assert show(frame, focus="[1:3].n") == ".n, rows 1:3 of 3: [2, 3]"
    with pytest.raises(FocusError, match=r"no single column 'zz'.*Columns: 'n', 'x'"):
        show(frame, focus="[0:2].zz")


def test_the_short_form_can_be_discovered():
    assert ", or one key: 'tickets[" in show(DATA, 200)
    with pytest.raises(FocusError, match=r"'tickets\[0:100\]\.priority' for many"):
        show(DATA, focus="tickets.priority")
    with pytest.raises(FocusError, match=r"for that key of many, use '\[0:2\]\.shown'"):
        show([Hidden(), Hidden()], focus="shown")


@pytest.mark.parametrize("path", ["tickets[0:9][3]", "tickets[0:9].id[3]", "tickets[0:9].id[0:2]"])
def test_a_range_is_followed_by_names_only(path):
    with pytest.raises(FocusError, match="a range has to come last"):
        show(DATA, focus=path)


def test_a_key_that_no_row_has():
    with pytest.raises(FocusError, match=r"no row has 'nope'\. Keys: 'id', 'priority', 'by'"):
        show(DATA, focus="tickets[0:9].nope")


def test_cli_find(tmp_path, capfd):
    file = tmp_path / "data.json"
    file.write_text(json.dumps(DATA))
    assert main([str(file), "--find", "disk full"]) == 0
    assert "1 match for 'disk full'" in capfd.readouterr().out
    assert main([str(file), "--find", "high", "--focus", "tickets[0:9]"]) == 0
    assert capfd.readouterr().out.startswith("3 matches")
    with pytest.raises(SystemExit):
        main([str(file), "--find", ""])
