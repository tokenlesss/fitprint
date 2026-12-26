"""Dates, polars and pyarrow tables, and web responses."""

import datetime
import json
import subprocess
import sys
import uuid
from decimal import Decimal
from pathlib import PurePosixPath
from zoneinfo import ZoneInfo

import httpx
import polars as pl
import pytest
import requests
from hypothesis import given, settings
from hypothesis import strategies as st

from fitprint import FocusError, estimate_tokens, show

try:
    import pyarrow as pa
except ImportError:  # No wheels yet for the newest Python.
    pa = None

DATA = {
    "n": [1, 2, None] * 100,
    "s": ["x", "y", "Zed"] * 100,
    "l": [[1, 2]] * 300,
    "day": [datetime.date(2026, 1, 2)] * 300,
}


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (datetime.datetime(2026, 12, 24, 18, 5), "2026-12-24T18:05:00"),
        (datetime.datetime(2026, 7, 1, tzinfo=datetime.timezone.utc), "2026-07-01T00:00:00+00:00"),
        (datetime.date(2026, 1, 2), "2026-01-02"),
        (datetime.time(3, 4), "03:04:00"),
        (datetime.timedelta(days=3, seconds=2), "timedelta(days=3, seconds=2)"),
        (uuid.UUID(int=5), "00000000-0000-0000-0000-000000000005"),
        (Decimal("1.50"), "Decimal('1.50')"),
        (PurePosixPath("/a/b"), "PurePosixPath('/a/b')"),
    ],
)
def test_standard_values(value, text):
    assert show(value) == text
    assert show({"a": value}) == f"{{a: {text}}}"


def test_named_zone_and_subclass():
    class Custom(datetime.date):
        def __repr__(self):
            return "mine"

    try:
        zone = ZoneInfo("Europe/Paris")
    except Exception:
        pytest.skip("no time zone data")
    paris = datetime.datetime(2026, 7, 1, tzinfo=zone)
    assert show(paris) == "2026-07-01T00:00:00+02:00[Europe/Paris]"
    assert show(Custom(2026, 1, 1)) == "mine"


def test_find_a_date():
    rows = [{"at": datetime.datetime(2026, 1, 1) + datetime.timedelta(days=i)} for i in range(90)]
    assert show(rows, find="2026-02-").startswith("28 matches")


def test_one_is_singular():
    assert show({"a": ["x" * 60, "y" * 60]}).startswith("dict, 1 key\n")
    assert "1 row x 1 column\n" in show(pl.DataFrame({"a": [1]}))
    assert show("x", find="y").endswith("in 1 value")
    assert show({"k" * 90: [1] * 900}, 12) == "<dict, 1 key omitted>"


tables = [lambda: pl.DataFrame(DATA)]
if pa is not None:
    tables += [lambda: pa.table(DATA), lambda: pa.table(DATA).to_batches()[0]]


@pytest.mark.parametrize("make", tables)
def test_tables(make):
    table = make()
    out = show(table, 150)
    assert "300 rows x 4 columns\n" in out
    assert "(100 null)" in out
    assert "\n  1, 'x', [1, 2], 2026-01-02\n" in out
    assert "of 300 rows omitted, focus='[" in out
    assert show(table, focus="[2]") == "{n: None, s: 'Zed', l: [1, 2], day: 2026-01-02}"
    assert show(table, focus="[3:6].s") == ".s, rows 3:6 of 300: ['x', 'y', 'Zed']"
    assert "'x', 'y', 'Zed'" in show(table, 60, focus="s")
    assert "100 null" in show(table, 60, focus="{0}")
    assert "columns 1:2 of 4" in show(table, focus="{1:2}")
    found = show(table, 100, find="zed")
    assert found.startswith("100 matches for 'zed'") and "\n  [2].s: 'Zed'\n" in found
    with pytest.raises(FocusError, match="Keys: 'n', 's', 'l', 'day'"):
        show(table, focus="nope")


@pytest.mark.skipif(pa is None, reason="no pyarrow")
def test_arrow_arrays_and_repeated_names():
    assert show(pa.array([1, None])) == "Int64Array int64, 1 null [1, None]"
    assert show(pa.chunked_array([[1], [2]]), focus="[1]") == "2"
    twice = pa.table([[1], [2]], names=["x", "x"])
    assert show(twice).endswith("\n  1, 2")
    assert "[2]" in show(twice, focus="{1}")


cells = st.none() | st.integers(-(2**60), 2**60) | st.booleans() | st.text(max_size=40)
columns = st.lists(cells.map(lambda x: None if x is None else str(x)), min_size=4, max_size=4)


@settings(max_examples=150, deadline=None)
@given(st.dictionaries(st.text(max_size=8), columns, max_size=6), st.integers(1, 300))
def test_any_table_fits_and_reads_back(data, budget):
    made = [pl.DataFrame(data, schema=dict.fromkeys(data, pl.String))]
    if pa is not None:
        made.append(pa.table({k: pa.array(v, pa.string()) for k, v in data.items()}))
    for table in made:
        out = show(table, budget)
        assert estimate_tokens(out) <= budget
        assert "not shown" not in out
        for name, values in data.items():
            for i, value in enumerate(values):
                assert show(table, focus=f"[{i}][{name!r}]") == show(value)


SECRETS = {
    "Authorization": "Bearer hunter2", "Set-Cookie": "sid=hunter2", "Cookie": "sid=hunter2",
    "X-Api-Key": "hunter2", "Proxy-Authorization": "hunter2", "X-Whatever": "hunter2",
}  # fmt: skip
URL = "https://me:hunter2@api.example.com:8080/v1/orders?key=hunter2#hunter2"


def by_requests(status, media, body):
    response = requests.Response()
    response.status_code = status
    response.url = URL
    response.headers.update({"Content-Type": media, **SECRETS})
    response.cookies.set("sid", "hunter2")
    response.request = requests.Request("GET", URL, headers=SECRETS).prepare()
    response._content = body
    return response


def by_httpx(status, media, body):
    request = httpx.Request("GET", URL, headers=SECRETS)
    headers = {"Content-Type": media, **SECRETS}
    return httpx.Response(status, headers=headers, content=body, request=request)


@pytest.mark.parametrize("make", [by_requests, by_httpx])
def test_responses(make):
    body = json.dumps({"orders": [{"id": i} for i in range(500)]}).encode()
    response = make(200, "application/json", body)
    out = show(response, 200)
    assert "  status: 200\n  url: 'https://api.example.com:8080/v1/orders'\n" in out
    assert "  type: 'application/json'\n  body: dict, 1 key\n" in out
    assert "headers and url query not shown>" in out
    assert show(response, focus="body.orders[3].id") == "3"
    for text in (show(response, 10**6), show([response]), show({"r": response}, 60)):
        assert "hunter2" not in text
    assert show(response, find="hunter2").startswith("at least 0 matches")
    for hidden in ("headers", "cookies", "request", "_content"):
        with pytest.raises(FocusError) as error:
            show(response, focus=hidden)
        assert "hunter2" not in str(error.value)
    assert "body: 'caf\u00e9'" in show(make(500, "text/plain; charset=latin-1", b"caf\xe9"))
    assert "{oops" in show(make(200, "application/json", b"{oops"))
    assert "b'\\xff\\x00'" in show(make(200, "image/png", b"\xff\x00"))
    assert "ok" in show(make(200, "text/plain; charset=nonsense", b"ok"))


def test_unread_and_bare_responses():
    stream = httpx.Response(200, stream=httpx.ByteStream(b"data"))
    assert "<not read yet>" in show(stream)
    assert stream.read() == b"data"
    bare = requests.Response()
    assert "<not read yet>" in show(bare)
    assert bare._content is False


def test_nothing_new_is_imported():
    code = (
        "import sys; from fitprint import show; show({'a': [1]});"
        "print([m for m in ('polars', 'pyarrow', 'requests', 'httpx', 'uuid', 'json')"
        " if m in sys.modules])"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"
