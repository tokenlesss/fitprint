"""numpy, pandas and pydantic objects."""

import numpy as np
import pandas as pd
import pydantic
import pytest

from fitprint import FocusError, estimate_tokens, show


def test_arrays():
    assert show(np.array([0.1, 2], dtype="float32")) == "ndarray float32 (2,) [0.1, 2.0]"
    out = show(np.arange(10_000), 60)
    assert out.startswith("ndarray int64 (10000,), min 0, max 9999 [0, 1, 2")
    assert "of 10000 items omitted" in out
    assert "2 nan" in show(np.array([1.0, np.nan, np.nan, *range(9)]))
    assert show(np.arange(6).reshape(2, 3)) == "ndarray int64 (2, 3) [[0, 1, 2], [3, 4, 5]]"
    assert show(np.arange(6).reshape(2, 3), focus="[1][2]") == "5"
    assert show(np.float64(1.5)) == "1.5"
    assert show(np.array(7)) == "ndarray int64 (): 7"


@pytest.mark.parametrize(
    "array",
    [
        np.empty((0, 3)), np.zeros((2, 0)), np.full(20, np.nan), np.array(["a", None], object),
        np.array(["2026-01-01"], "datetime64[D]"), np.zeros(3, [("a", int), ("b", "U3")]),
        np.ma.masked_array([1, 2], [0, 1]), np.zeros((3,) * 6), np.array([1 + 2j] * 30),
        np.array([True, False] * 20),
    ],
)  # fmt: skip
def test_odd_arrays(array):
    for budget in (10, 60, 1000):
        out = show(array, budget)
        assert "not shown" not in out
        assert estimate_tokens(out) <= budget


@pytest.fixture
def frame():
    return pd.DataFrame(
        {"n": range(500), "x": np.arange(500) / 4, "s": ["a", None] * 250},
    )


def test_frame(frame):
    out = show(frame, 100)
    assert out.startswith("DataFrame, 500 rows x 3 columns\n  columns: n int64, x float64, s ")
    assert "(250 null)" in out
    assert "\n  0, 0.0, 'a'\n" in out
    assert "of 500 rows omitted, focus='[" in out
    # An int next to a float column stays an int.
    assert show(frame, focus="[2]") == "{n: 2, x: 0.5, s: 'a'}"
    assert "rows 7:9 of 500" in show(frame, focus="[7:9]")
    assert "columns 1:2 of 3" in show(frame, focus="{1:2}")
    assert show(frame, 60, focus="x").startswith("Series float64, name 'x'")
    with pytest.raises(FocusError, match="Keys: 'n', 'x', 's'"):
        show(frame, focus="nope")


def test_frame_index_and_repeated_names(frame):
    out = show(frame.set_index(pd.date_range("2026-01-01", periods=500, name="day")), 150)
    assert "index DatetimeIndex 'day'" in out
    assert "2026-01-01 00:00:00: 0, 0.0, 'a'" in out
    twice = pd.DataFrame([[1, 2], [3, 4]], columns=["a", "a"])
    assert "1, 2" in show(twice)
    assert "Series" in show(twice, focus="{1}")


def test_series_and_index(frame):
    assert show(pd.Series([1, 2], index=["a", "b"], name="z")) == (
        "Series int64, name 'z', index Index ['a': 1, 'b': 2]"
    )
    assert "of 500 rows omitted, focus='[" in show(frame["n"], 50)
    assert show(pd.Index([1, 2])) == "Index int64 [1, 2]"


@pytest.mark.parametrize(
    "obj",
    [
        pd.DataFrame(), pd.DataFrame(index=range(5)), pd.DataFrame(columns=["a"]),
        pd.DataFrame({"a": [[1] * 99, {"k": 1}, pd.NaT]}),
        pd.DataFrame(np.zeros((3, 300))), pd.Series([], dtype=float),
        pd.DataFrame({"a": [1, 2]}, index=pd.MultiIndex.from_tuples([(1, "x"), (2, "y")])),
        pd.DataFrame({"c": pd.Categorical(["a", "b"])}), pd.DataFrame({("a", 1): [1], ("b", 2): 2}),
    ],
)  # fmt: skip
def test_odd_frames(obj):
    for budget in (10, 60, 1000):
        for value in (obj, {"df": obj}, [{"df": obj}] * 4):
            out = show(value, budget)
            assert "not shown" not in out
            assert estimate_tokens(out) <= budget


def test_frame_is_not_changed(frame):
    before = frame.copy()
    show(frame, 80)
    pd.testing.assert_frame_equal(frame, before)


def test_pydantic():
    class User(pydantic.BaseModel):
        model_config = {"extra": "allow"}
        id: int
        key: pydantic.SecretStr
        token: str = pydantic.Field(repr=False)

    user = User(id=1, key="k-123", token="t-123", more=2)
    out = show(user)
    assert out == "User(id=1, key=SecretStr('**********'), more=2, <1 field hidden, repr=False>)"
    assert show(user, focus="id") == "1"
    with pytest.raises(FocusError):
        show(user, focus="token")
