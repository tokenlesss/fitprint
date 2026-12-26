from __future__ import annotations

import asyncio
import functools
import gc
import inspect
import json
import re
import subprocess
import sys
import threading
import time
import typing
import weakref
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from fitprint import Results, _size, _tools, estimate_tokens, show

ROWS = [{"id": i, "city": ["Rome", "Oslo", "Lima"][i % 3]} for i in range(3000)]


def with_look(**options) -> Results:
    results = Results(**options)
    assert results.look  # Taking it is what registering it does.
    return results


def handle_in(text: str) -> str:
    return re.search(r"look\(handle='([\w-]{16})'", text)[1]


def test_cut_result_can_be_reopened():
    results = with_look(budget=150)
    text = results.tool(lambda: ROWS)()
    assert estimate_tokens(text) <= 150
    assert text.startswith("list, 3000 dicts as a table\n")
    handle = handle_in(text)
    assert results.look(handle, focus="[7:9]") == show(ROWS, 150, focus="[7:9]")
    assert results.look(handle, find="lima") == show(ROWS, 150, find="lima")
    assert results.look(handle) == show(ROWS, 150)
    # Models often send empty strings for arguments they do not use.
    assert results.look(handle, focus="", find="") == show(ROWS, 150)


def test_whole_results_are_not_kept():
    results = Results()
    assert results.tool(lambda: {"a": 1})() == "{a: 1}"
    assert results.tool(lambda: "line 1\nline 2")() == "line 1\nline 2"
    assert results.tool(lambda: None)() == "None"
    assert len(results) == 0


def test_mistakes_come_back_as_text():
    results = with_look(budget=150)
    text = results.tool(lambda: ROWS)()
    assert results.look("nope").startswith("Error: unknown or expired handle")
    assert results.look(None).startswith("Error: unknown or expired handle")
    wrong = results.look(handle_in(text), focus="nope" * 500)
    assert wrong.startswith("Error: focus")
    assert estimate_tokens(wrong) <= 150


def test_signature_keeps_parameters_and_returns_str():
    results = Results()

    def find_orders(city: str, limit: typing.Annotated[int, "at most"] = 5) -> list[dict]:
        """Find orders."""
        return []

    tool = results.tool(find_orders)
    assert (tool.__name__, tool.__doc__) == ("find_orders", "Find orders.")
    signature = inspect.signature(tool)
    assert list(signature.parameters) == ["city", "limit"]
    assert signature.parameters["city"].annotation is str
    assert signature.parameters["limit"].annotation == typing.Annotated[int, "at most"]
    assert signature.parameters["limit"].default == 5
    assert signature.return_annotation is str
    assert typing.get_type_hints(tool) == {"city": str, "limit": int, "return": str}
    assert find_orders.__annotations__["return"] == "list[dict]"  # The original is unchanged.


def test_names_that_do_not_resolve_are_left_as_they_are():
    def tool(x: OnlyForTypeCheckers) -> int:  # noqa: F821
        return x

    signature = inspect.signature(Results().tool(tool))
    assert signature.parameters["x"].annotation == "OnlyForTypeCheckers"
    assert signature.return_annotation is str


def test_async_functions_stay_async():
    results = with_look(budget=150)

    @results.tool(budget=100)
    async def rows(n: int) -> list:
        await asyncio.sleep(0)
        return ROWS[:n]

    class Caller:
        async def __call__(self, n: int) -> list:
            return ROWS[:n]

    assert inspect.iscoroutinefunction(rows)

    async def main():
        return await asyncio.gather(rows(3000), rows(1), results.tool(Caller())(3000))

    long, short, called = asyncio.run(main())
    assert estimate_tokens(long) <= 100
    assert results.look(handle_in(long), focus="[5]") == "{id: 5, city: 'Lima'}"
    assert short == "[{id: 0, city: 'Rome'}]"
    assert handle_in(called) != handle_in(long)


def test_methods_partials_and_exceptions():
    results = Results()

    class Shop:
        name = "shop"

        @results.tool
        def about(self, more: bool) -> dict:
            return {"name": self.name, "more": more}

    assert Shop().about(True) == "{name: 'shop', more: True}"
    assert results.tool(functools.partial(divmod, 7))(2) == "(3, 1)"
    with pytest.raises(ZeroDivisionError):
        results.tool(lambda: 1 // 0)()


def test_what_it_refuses():
    results = Results()

    def numbers():
        yield 1

    async def later():
        return 1

    with pytest.raises(TypeError, match="generator"):
        results.tool(numbers)
    with pytest.raises(TypeError, match="async def"):
        results.tool(lambda: later())()
    with pytest.raises(TypeError):
        results.tool(5)
    for wrong in ({"budget": 99}, {"max_results": 0}, {"max_age": 0}, {"max_bytes": 0}):
        with pytest.raises(ValueError):
            Results(**wrong)
    with pytest.raises(ValueError):
        results.tool(budget=5)


def test_limits_on_number_and_age(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(_tools.time, "monotonic", lambda: now[0])
    results = with_look(budget=150, max_results=3, max_age=60)
    tool = results.tool(lambda: ROWS)
    handles = [handle_in(tool()) for _ in range(5)]
    assert len(set(handles)) == 5
    assert ["Error" in results.look(h) for h in handles] == [True, True, False, False, False]
    now[0] += 59
    newest = handle_in(tool())
    assert "Error" not in results.look(handles[4])  # Looking does not make it last longer.
    now[0] += 1
    assert "Error" in results.look(handles[4])
    assert len(results) == 1
    assert "Error" not in results.look(newest)
    results.clear()
    assert "Error" in results.look(newest)


def test_stores_are_separate():
    one, two = with_look(budget=150), with_look(budget=150)
    handle = handle_in(one.tool(lambda: ROWS)())
    assert "Error" in two.look(handle)
    assert "Error" not in one.look(handle)


def test_dropped_results_are_freed_and_may_use_the_store():
    results = with_look(budget=100, max_results=1)

    class Big(list):
        def __del__(self):
            seen.append(len(results))  # Would hang if it ran inside the lock.

    seen = []
    tool = results.tool(lambda: Big(range(9999)))
    tool()
    gone = weakref.ref(next(iter(results._kept.values()))[3])
    tool()
    gc.collect()
    assert gone() is None
    assert seen


def test_threads():
    results = with_look(budget=150, max_results=20)
    start = threading.Barrier(8)

    def work(n):
        start.wait()
        for i in range(15):
            handle = handle_in(results.tool(lambda i=i: [n * 100 + i] * 5000)())
            seen = results.look(handle, focus="[0]")
            assert seen == str(n * 100 + i) or seen.startswith("Error: unknown")
        return True

    with ThreadPoolExecutor(8) as pool:
        assert all(pool.map(work, range(8)))
    assert len(results) == 20


def test_import_stays_light():
    code = (
        "import sys, fitprint; print('fitprint._tools' in sys.modules, 'inspect' in sys.modules)"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.split() == ["False", "False"]


anything = st.recursive(
    st.none() | st.integers() | st.text(max_size=300) | st.floats() | st.binary(max_size=50),
    lambda inner: (
        st.lists(inner, max_size=30) | st.dictionaries(st.text(max_size=20), inner, max_size=12)
    ),
    max_leaves=60,
)
counters = st.sampled_from([None, len, lambda text: len(text.encode()), lambda t: len(t.split())])


@settings(max_examples=300, deadline=None)
@given(anything, st.integers(100, 600), counters)
def test_text_fits_and_a_handle_means_something_was_cut(value, budget, count):
    results = with_look(budget=budget, count=count)
    text = results.tool(lambda: value)()
    assert (count or estimate_tokens)(text) <= budget
    whole = value if type(value) is str else show(value, 10**7, count=count)
    if len(results):
        assert text != whole
        handle = handle_in(text)
        assert results.look(handle) == show(value, budget, count=count)
    elif "look(handle=" not in text and (count or estimate_tokens)(whole) <= budget:
        assert text == whole


def test_time_is_the_monotonic_clock():
    assert _tools.time is time  # So a change of the system clock does not expire anything.


def test_limit_on_memory():
    results = with_look(budget=150, max_bytes=1_000_000)
    tool = results.tool(lambda size: ["x" * 1000 + str(i) for i in range(size)])
    handles = [handle_in(tool(400)) for _ in range(4)]  # About 0.4 MB each.
    assert ["Error" in results.look(h) for h in handles] == [True, True, False, False]
    text = tool(2000)
    assert "too large to keep" in text and "look(" not in text
    assert estimate_tokens(text) <= 150
    assert len(results) == 2  # The others stay.


def deep_size(obj, seen=None):
    seen = set() if seen is None else seen
    if id(obj) in seen:
        return 0
    seen.add(id(obj))
    inside = [*obj, *obj.values()] if isinstance(obj, dict) else obj
    inside = inside if isinstance(inside, (list, tuple)) else ()
    return sys.getsizeof(obj) + sum(deep_size(item, seen) for item in inside)


class Plain:
    def __init__(self):
        self.data = "x" * 100_000


class Broken:
    def __sizeof__(self):
        raise RuntimeError

    @property
    def data(self):
        raise RuntimeError


def test_size_estimate():
    rows = [{"id": i, "name": f"name {i}", "tags": [f"tag {i}"] * 3} for i in range(20_000)]
    for value in ("x" * 9999, list(range(1000, 5000)), rows, {"a": {"b": rows}}, tuple(rows[:50])):
        assert 0.7 < _size.estimate_bytes(value) / deep_size(value) < 1.4
    assert _size.estimate_bytes(Plain()) > 100_000
    assert _size.estimate_bytes([Broken()] * 3) > 0
    cycle = []
    cycle.append(cycle)
    assert 0 < _size.estimate_bytes(cycle) < 1000


def test_size_of_tables_and_arrays():
    text = [f"some text {i}" for i in range(50_000)]
    data = {"n": range(50_000), "s": text}
    for value, low, high in (
        (np.zeros((1000, 1000)), 8e6, 8e6),
        (np.zeros(10**6)[::2], 4e6, 4e6),
        (pl.DataFrame(data), 0.8e6, 4e6),
        (pd.DataFrame(data), 0.8e6, 6e6),
        (pd.DataFrame(data).astype(object)["s"], 3e6, 5e6),
        ([pd.DataFrame(data)], 0.8e6, 6e6),
    ):
        assert low <= _size.estimate_bytes(value) <= high


@settings(max_examples=150, deadline=None)
@given(anything)
def test_size_never_raises(value):
    assert _size.estimate_bytes(value) > 0


# --- Without look ---


def test_look_is_only_mentioned_once_it_was_taken():
    results = Results(budget=150)
    tool = results.tool(lambda: ROWS)
    text = tool()
    assert text == show(ROWS, 150, hints=False)
    assert "look" not in text and "focus" not in text and "of 3000 rows omitted" in text
    assert len(results) == 0  # Nobody could open it.
    assert Results.look.__name__ == "look" and "look" not in tool()  # The class doesn't count.
    look = results.look
    assert (look.__name__, look.__self__) == ("look", results)
    assert list(inspect.signature(look).parameters) == ["handle", "focus", "find"]
    assert look(handle_in(tool()), focus="[3]") == "{id: 3, city: 'Rome'}"


def test_look_that_is_called_later_can_be_announced():
    results = Results(budget=150, look=True)
    assert handle_in(results.tool(lambda: ROWS)())


def test_a_result_too_large_to_keep_has_no_paths():
    results = with_look(budget=150, max_bytes=1000)
    text = results.tool(lambda: ROWS)()
    assert "too large to keep" in text and "focus" not in text


@pytest.mark.parametrize("form", ["'{}'", '"{}"', " {}\n", "`{}`"])
def test_a_handle_in_quotes(form):
    results = with_look(budget=150)
    handle = handle_in(results.tool(lambda: ROWS)())
    assert results.look(form.format(handle), focus="[3]") == "{id: 3, city: 'Rome'}"


def test_wrong_types_come_back_as_text():
    results = with_look(budget=150)
    handle = handle_in(results.tool(lambda: ROWS)())
    assert results.look(handle, focus=3).startswith("Error: focus must be a path in a string")
    with pytest.raises(TypeError, match="directly above def"):
        results.tool({"a": "tool object"})


def test_json_text_that_fits_as_a_structure_is_not_called_cut():
    results = with_look(budget=150)
    text = json.dumps([{"id": i, "city": "Rome"} for i in range(9)], indent=40)
    out = results.tool(lambda: text)()
    assert out.startswith("JSON in str, ") and "look(" not in out and len(results) == 0
    out = results.tool(lambda: json.dumps(ROWS))()
    assert results.look(handle_in(out), focus="{json}[3]") == "{id: 3, city: 'Rome'}"
