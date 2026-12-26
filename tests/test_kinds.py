"""When items do not fit, say what they are: the kind, and the names to ask for."""

import re
from collections import namedtuple
from dataclasses import dataclass, field

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from fitprint import _render, estimate_tokens, register, show


@dataclass
class Order:
    id: int
    customer: str
    total: float
    secret: str = field(default="hunter2", repr=False)


class Loose:
    def __init__(self, i):
        self.id = i
        if i % 2:
            self.odd = True


ROWS = [{"id": i, "p": "x" * 30} for i in range(5000)]
NESTED = {
    "status": "ok",
    "data": {
        "items": [{"id": i, "user": {"name": f"n{i}", "mail": f"m{i}@x"}} for i in range(300)]
    },
    "next": "abc",
}
WIDE = [{f"col{j}": j * i for j in range(40)} for i in range(500)]
ORDERS = [Order(i, f"c{i}", i * 1.5) for i in range(1000)]


def fits(obj, budget, **kwargs):
    out = show(obj, budget, **kwargs)
    assert estimate_tokens(out) <= budget
    return out


@pytest.mark.parametrize("budget", [30, 60])
def test_rows_that_do_not_fit(budget):
    out = fits(ROWS, budget)
    assert out == "<list, 5000 items omitted, focus='[0]' for one: dicts with id int, p str>"
    assert fits(ROWS, budget, focus="[0]").startswith("{id: 0, ")


def test_one_row_when_it_fits():
    assert fits(ROWS, 80).splitlines()[1:3] == ["  keys: id int, p str", f"  0, '{'x' * 30}'"]


def test_a_list_deeper_down():
    for budget in (60, 80):
        out = fits(NESTED, budget)
        assert "focus='data.items': dicts with id int, user dict>" in out
        assert "status: 'ok'" in out and "next: 'abc'" in out
    out = fits(NESTED, 120)  # There is room for a row now.
    assert "0, {name: 'n0', mail: 'm0@x'}" in out and "[1:300]" in out


@pytest.mark.parametrize("budget", [200, 400, 1000])
def test_every_column_is_named_before_there_are_more_rows(budget):
    out = fits(WIDE, budget)
    assert [name for name in WIDE[0] if not re.search(rf"\b{name}\b", out)] == []
    assert "\n  0, 0, 0, 0" in out  # And a row.


def test_far_too_many_columns_leave_room_for_a_row():
    out = fits([{f"column_{j}": j for j in range(3000)}] * 5, 300)
    assert "\n  0, 1, 2, 3\n" in out
    named = len(set(re.findall(r"column_\d+", out)))
    assert named > 50 and f" and {3000 - named} more>" in out


def test_objects():
    out = fits(ORDERS, 30)
    assert out == (
        "<list, 1000 items omitted, focus='[0]' for one: Order with id, customer, total>"
    )
    assert fits(ORDERS, 30, focus="[0]").startswith("Order(id=0")
    assert "hunter2" not in out and "secret" not in out
    Point = namedtuple("Point", "x y")
    assert "Point with x, y>" in fits([Point(i, "y" * 99) for i in range(99)], 30)


def test_fields_that_only_some_objects_have():
    out = fits([Loose(i) for i in range(12)], 40)
    assert out.endswith("Loose with id; in some odd>")
    out = fits([Loose(0) for i in range(50)], 40)  # Not all were read, and it says so.
    assert out.endswith("Loose with id (first 20 read)>")


def test_dicts_with_different_keys():
    rows = [{"id": i, f"k{i % 7}": "y" * 40} for i in range(300)]
    names = ", ".join(f"k{i}" for i in range(7))
    assert f"focus='[1:300]': dicts with id; in some {names}>" in fits(rows, 100)
    apart = [{f"a{i}": "x" * 99} for i in range(50)]
    assert fits(apart, 40).endswith("dicts with different keys, in some a0, a1 and 48 more>")
    assert fits(apart, 25).endswith("focus='[0]' for one: dicts>")


def test_different_kinds_and_simple_ones():
    assert fits([{"id": 1}, ["x" * 99], "x" * 99] * 50, 30).endswith("for one: dict, list, str>")
    assert fits(["x" * 500] * 50, 22).endswith("for one: str>")
    late = [["x" * 99]] * 1500 + [{"id": 1}]  # The dict at the end is not read.
    assert fits(late, 40).endswith("for one: list (first 1000 read)>")


def test_a_type_with_its_own_text_is_only_named(monkeypatch):
    monkeypatch.setattr(_render, "_registry", {})
    register(Order)(lambda value, budget: "an order " * 50)
    out = fits(ORDERS, 28)
    assert out.endswith("for one: Order>") and "customer" not in out


def test_names_of_a_dict_that_does_not_fit():
    wide = {f"key{i}": "x" * 200 for i in range(6)}
    assert fits(wide, 20) == "<dict, 6 keys omitted: key0, key1 and 4 more>"
    data = {i: "x" * 200 for i in range(6)}
    assert "omitted: " not in fits(data, 12)  # Numbers are data, not names.
    many = {f"user{i}": "x" * 200 for i in range(5000)}
    assert "user99" not in fits(many, 300)


def test_the_same_thing_is_said_once():
    inner = [{"id": i, "text": "x" * 50} for i in range(50)]
    out = fits({f"part{i}": list(inner) for i in range(6)}, 150)
    assert out.count("dicts with id int, text str") <= 1


def test_with_a_range_and_a_path():
    data = {"a": {"rows": ROWS}}
    out = fits(data, 40, focus="a.rows[100:200]")
    assert "focus='a.rows[100]' for one: dicts with id int, p str>" in out
    assert fits(data, 60, focus="a.rows[100]").startswith("{id: 100")


def test_odd_names_stay_on_one_line():
    rows = [{"a b\n": "x" * 90, "k" * 90: "x" * 90, "ok": "x" * 90}] * 30
    out = fits(rows, 100)
    assert repr("a b\n") in out and "ok" in out
    assert "\n" not in fits(rows, 60)


names = st.sampled_from([f"n{i}" for i in range(12)])
rows = st.lists(st.dictionaries(names, st.just("x" * 60), min_size=1), min_size=3, max_size=30)


@settings(max_examples=300, deadline=None)
@given(rows, st.integers(20, 90))
def test_the_names_are_true(rows, budget):
    out = fits({"rows": rows}, budget, focus="rows")
    if not out.startswith("<"):
        return
    found = re.search(r": dicts with (.*)>$", out)
    if not found:
        return
    always, _, some = found[1].partition("; in some ")
    for name in re.findall(r"\bn\d+\b", always):
        have = sum(name in row for row in rows)
        about = re.search(rf"\b{name} str(?: \(in (\d+) rows\))?", always)
        if about:  # Named with its type and in how many rows it is.
            assert have == int(about[1] or len(rows))
        elif not re.search(r"\bstr\b", always) and some:
            assert have == len(rows)
        else:
            assert have
    for name in re.findall(r"\bn\d+\b", some):
        assert 0 < sum(name in row for row in rows) < len(rows)
    more = re.findall(r"(\d+) more", found[1])
    if not some:
        named = len(set(re.findall(r"\bn\d+\b", always))) + sum(map(int, more))
        assert named == len({name for row in rows for name in row})
