import collections
import dataclasses
import enum
import subprocess
import sys

import pytest

from fitprint import FocusError, estimate_tokens, register, show
from fitprint._render import _registry


def test_small_values_are_shown_whole():
    assert show({"a": 1, "b c": [None, True, 1.5], "d": ("x",)}) == (
        "{a: 1, 'b c': [None, True, 1.5], d: ('x',)}"
    )
    assert show("it's") == '"it\'s"'
    assert show([]) == "[]"
    assert show({}) == "{}"
    assert show(set()) == "set()"
    assert show({3, 1, 2}) == "{1, 2, 3}"


def test_text_and_number_keys_look_different():
    assert show({1: "a", "1": "b", None: 0, "None": 1}) == "{1: 'a', '1': 'b', None: 0, 'None': 1}"


def test_omission_names_the_path():
    out = show({"log": list(range(1000))}, 60)
    assert "of 1000 items omitted, focus='log[" in out
    assert show({"log": list(range(1000))}, 60, focus="log[10:13]") == (
        "list, items 10:13 of 1000: [10, 11, 12]"
    )


def test_table():
    rows = [{"id": i, "name": f"n{i}"} for i in range(100)]
    rows[7]["extra"] = None
    out = show(rows, 100)
    assert out.splitlines()[0] == "list, 100 dicts as a table"
    assert "keys: id int, name str, extra None (in 1 rows)" in out
    assert "0, 'n0', -" in out
    assert "99, 'n99', -" in out


def test_table_schema_from_a_sample_says_so(monkeypatch):
    monkeypatch.setattr("fitprint._shapes.SCAN_ROWS", 10)
    rows = [{"id": i} for i in range(100)]
    rows[50] = {"id": 50, "odd": 1}
    assert "schema from the first and last 5 rows only" in show(rows, 60)
    assert "...+1 key not in the schema" in show(rows, 200, focus="[49:52]")


def test_cut_cells_have_a_legend():
    out = show([{"id": i, "text": "y" * 500} for i in range(20)], 150)
    assert "'...+" in out
    assert "to see one: focus='[0].text[" in out


@pytest.mark.parametrize(
    ("focus", "expected"),
    [
        ("a.b[0]", "10"),
        ("a['b'][-1]", "12"),
        ("['x y']", "'z'"),
        ("[3]", "'three'"),
        ("[(1, 'k')]", "'tuple'"),
        ("{1}", "'z'"),
        ("{1:3}", "dict, keys 1:3 of 4: {'x y': 'z', 3: 'three'}"),
        ("['x y'][0]", "chars 0:1 of 1: 'z'"),
    ],
)
def test_focus(focus, expected):
    obj = {"a": {"b": [10, 11, 12]}, "x y": "z", 3: "three", (1, "k"): "tuple"}
    assert show(obj, focus=focus) == expected


@pytest.mark.parametrize(
    "focus", ["nope", "a[5]", "a[0].x", "[", "a[1:2][0]", "a..b", "{9}", "a[x]", "a{0:1}", "[[]]"]
)
def test_bad_focus(focus):
    with pytest.raises(FocusError):
        show({"a": [1, 2]}, focus=focus)


def test_focus_error_lists_what_there_is():
    with pytest.raises(FocusError, match="no key 'nmae'; there are 'name'"):
        show({"name": 1}, focus="nmae")


def test_keys_that_cannot_be_written_are_reached_by_position():
    obj = {object(): list(range(1000))}
    out = show(obj, 80)
    assert "focus='{0}[" in out
    assert show(obj, focus="{0}[5:6]").endswith("[5]")


def test_generators_and_iterators_are_not_consumed():
    gen, it, mapped = (x for x in range(3)), iter([1, 2]), map(str, [1])
    out = show([gen, it, mapped])
    assert out.count("not consumed, item count unknown") == 3
    assert (list(gen), list(it), list(mapped)) == ([0, 1, 2], [1, 2], ["1"])


def test_defaultdict_does_not_grow():
    d = collections.defaultdict(list, a=[1])
    assert show(d) == "defaultdict {a: [1]}"
    with pytest.raises(FocusError):
        show(d, focus="b")
    assert len(d) == 1


def test_ordered_dict_order():
    d = collections.OrderedDict(a=1, b=2)
    d.move_to_end("a")
    assert show(d) == "OrderedDict {b: 2, a: 1}"


def test_cycles():
    a = {"n": 1}
    a["self"] = a
    assert show(a) == "{n: 1, self: <cycle: same object as the root>}"
    shared = [1]
    assert show([shared, shared]) == "[[1], [1]]"


def test_deep_nesting():
    deep = []
    for _ in range(100_000):
        deep = [deep]
    out = show(deep, 200)
    assert "1 of 1 item omitted" in out
    while deep:
        deep = deep.pop()  # Freed bit by bit.


class Broken:
    def __repr__(self):
        raise RuntimeError("no")


class BadClass:
    @property
    def __class__(self):
        raise RuntimeError("no")


class BadGetattribute:
    def __getattribute__(self, name):
        raise RuntimeError(name)


class NotText:
    def __repr__(self):
        return 3


class BadStr(Exception):
    def __str__(self):
        raise ValueError


class BadList(list):
    def __iter__(self):
        raise RuntimeError

    def __len__(self):
        raise RuntimeError


class BadMeta(type):
    def __getattr__(cls, name):
        raise RuntimeError(name)


class WithBadMeta(metaclass=BadMeta):
    pass


@pytest.mark.parametrize(
    "make",
    [
        Broken, BadClass, BadGetattribute, NotText, BadStr, WithBadMeta,
        lambda: BadList([1, 2]), lambda: 10**10000, lambda: "\ud800", lambda: "a\x00\x1b[31m",
        lambda: float("nan"), lambda: Broken, lambda: sys, lambda: print, lambda: NotImplemented,
        lambda: memoryview(b"abc"), lambda: bytearray(b"x" * 9999), object,
    ],
)  # fmt: skip
@pytest.mark.parametrize("budget", [1, 5, 40, 1000])
def test_odd_objects(make, budget):
    for obj in (make(), [make()], {"k": make()}, [{"k": make()}] * 5):
        out = show(obj, budget)
        assert estimate_tokens(out) <= budget
        out.encode()


def test_broken_repr_is_reported():
    assert show([1, Broken()]) == "[1, <Broken, not shown: RuntimeError while reading it>]"


def test_addresses_are_dropped():
    assert "0x" not in show([object(), test_cycles, lambda: 0])


def test_dataclass_and_hidden_fields():
    @dataclasses.dataclass
    class User:
        name: str
        password: str = dataclasses.field(repr=False)

    out = show(User("Ana", "hunter2"))
    assert out == "User(name='Ana', <1 field hidden, repr=False>)"
    with pytest.raises(FocusError):
        show(User("Ana", "hunter2"), focus="password")


def test_dataclass_with_its_own_repr():
    @dataclasses.dataclass
    class Token:
        value: str

        def __repr__(self):
            return "Token(***)"

    assert show(Token("secret")) == "Token(***)"


def test_plain_objects_slots_and_private_attributes():
    class Point:
        __slots__ = ("_z", "x")

        def __init__(self):
            self.x, self._z = 1, 2

    assert show(Point()) == "Point(x=1, <1 private attribute not shown>)"
    assert show(Point(), focus="_z") == "2"


def test_namedtuple_enum_and_subclasses():
    Pair = collections.namedtuple("Pair", "a b")
    Color = enum.Enum("Color", "RED")
    Level = enum.IntEnum("Level", "HIGH")
    assert show([Pair(1, 2), Color.RED, Level.HIGH]) == "[Pair(a=1, b=2), Color.RED, Level.HIGH]"


def test_properties_are_not_called():
    class Lazy:
        @property
        def total(self):
            raise AssertionError

    show(Lazy())
    with pytest.raises(FocusError):
        show(Lazy(), focus="total")


def test_protocol():
    class Page:
        def __agent_repr__(self, budget):
            return f"page within {budget}"

    assert show(Page(), 50) == "page within 50"
    assert show({"p": Page()}, 50) == "{p: page within 50}"


def test_protocol_that_ignores_the_budget_is_cut():
    class Page:
        def __agent_repr__(self, budget):
            return "word " * 5000

    out = show(Page(), 60)
    assert estimate_tokens(out) <= 60
    assert "of 25000 chars of custom text omitted" in out


@pytest.mark.parametrize("result", [None, 3, RuntimeError()])
def test_protocol_that_fails_falls_back(result):
    class Page:
        def __init__(self):
            self.x = 1

        def __agent_repr__(self, budget):
            if isinstance(result, Exception):
                raise result
            return result

    assert show(Page()) == "Page(x=1)"


def test_register():
    class Theirs:
        pass

    class Child(Theirs):
        pass

    @register(Theirs)
    def _(value, budget):
        return "theirs"

    try:
        assert show([Theirs(), Child()]) == "[theirs, theirs]"
    finally:
        del _registry[Theirs]
    with pytest.raises(TypeError):
        register("Theirs")


def test_custom_counter_and_bad_budget():
    assert len(show(list(range(1000)), 80, count=len)) <= 80
    with pytest.raises(ValueError):
        show(1, 0)


def test_set_order_does_not_depend_on_hashing():
    code = "from fitprint import show; print(show({'k%d' % i for i in range(99)} | {1, None}, 90))"
    outs = {
        subprocess.run(
            [sys.executable, "-c", code], env={"PYTHONHASHSEED": seed}, capture_output=True,
            check=True,
        ).stdout
        for seed in "123"
    }  # fmt: skip
    assert len(outs) == 1


def test_import_is_light():
    code = (
        "import sys; before = set(sys.modules); import fitprint;"
        "print(sorted(m for m in set(sys.modules) - before if not m.startswith('fitprint')))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    loaded = out.stdout
    for name in ("re", "ast", "typing", "dataclasses", "inspect", "numpy", "pandas", "pydantic"):
        assert f"'{name}'" not in loaded


@pytest.mark.parametrize("budget", ["100", None, [5], b"5"])
def test_a_budget_that_is_no_number(budget):
    with pytest.raises(TypeError, match="budget must be a number of tokens"):
        show([1], budget)


def test_mistakes_in_a_focus_say_what_to_write():
    rows = [{"city": "Rome"}] * 9
    with pytest.raises(TypeError, match=r"such as '\[3\]', not 3"):
        show(rows, focus=3)
    with pytest.raises(FocusError, match=r"for many, use '\[0:100\]\.city'"):
        show(rows, focus="[*].city")
    with pytest.raises(FocusError, match=r"for many, use 'x\[0:100\]\.city'"):
        show({"x": rows}, focus="x[].city")
