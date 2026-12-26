"""JSON held in a text: shown as what it holds when the text doesn't fit."""

import json
from ast import literal_eval

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from test_properties import MARKER, size_at

from fitprint import FocusError, _json, estimate_tokens, show

ROWS = [{"id": i, "city": ["Rome", "Oslo", "Lima"][i % 3]} for i in range(300)]
TEXT = json.dumps(ROWS)


def test_text_that_does_not_fit_is_opened():
    out = show(TEXT, 100)
    assert out.startswith(f"JSON in str, {len(TEXT)} chars: list, 300 dicts as a table\n")
    assert "keys: id int, city str" in out and "of 300 rows omitted, focus='{json}[" in out
    out = show({"status": 200, "body": TEXT}, 100)
    assert f"  body: JSON in str, {len(TEXT)} chars: list, 300 dicts" in out
    assert "focus='body{json}[" in out
    data = b"\xef\xbb\xbf" + TEXT.encode()
    assert show(data, 100).startswith(f"JSON in bytes, {len(data)} bytes: list, 300 dicts")
    assert show(bytearray(data), 100).startswith("JSON in bytearray, ")
    assert "focus" not in show(TEXT, 100, hints=False)
    assert show(TEXT, 40).startswith(f"<JSON in str, {len(TEXT)} chars: list, 300 items omitted")
    assert show(TEXT, 12) == f"<str, {len(TEXT)} chars omitted>"


def test_text_that_fits_stays_as_it_is():
    assert show(TEXT, 100_000) == repr(TEXT)
    assert show('{"a": 1}') == repr('{"a": 1}')
    assert show({"json": '{"a": 1}'}) == """{json: '{"a": 1}'}"""


def test_paths():
    obj = {"body": TEXT, "json": TEXT, "x": {"json": 1}}
    assert show(obj, focus="body{json}[7].city") == "'Oslo'"
    assert show(obj, focus="json{json}[7].id") == "7"
    assert show(obj, focus="x.json") == "1"
    assert show(obj, 100, focus="body[62:70]").startswith("chars 62:70 of ")
    assert show(TEXT, focus="{json}[3:5].city").endswith("['Rome', 'Oslo']")
    assert show([obj], 100, focus="[0].body{json}[299]") == "{id: 299, city: 'Lima'}"
    twice = json.dumps({"inner": TEXT})
    assert show(twice, focus="{json}.inner{json}[1].id") == "1"
    for wrong in ("x{json}", "x.json{json}", "body{json}[999]", "body[1:9]{json}", "body{JSON}"):
        with pytest.raises(FocusError):
            show(obj, focus=wrong)
    with pytest.raises(FocusError, match=r"it holds JSON, which starts at 'body\{json\}'"):
        show(obj, focus="body.id")


def test_cells_of_a_table_lead_there():
    out = show([{"n": i, "body": TEXT} for i in range(9)], 100)
    assert "to see one: focus='[0].body{json}')" in out


@pytest.mark.parametrize(
    "text",
    [
        '{"a": 1, "a": 2, "x": "' + "y" * 900 + '"}',  # A dict would drop one of them.
        "[" * 100_000 + "]" * 100_000,
        "[" + "1, " * 500 + "]",
        "[INFO] " + "word " * 300 + "[done]",
        "{" + "9" * 6000 + "}",
        "[" + "9" * 6000 + "]",
        '"' + "x" * 900 + '"',
    ],
)
def test_other_text_is_still_text(text):
    out = show(text, 80)
    assert "JSON in" not in out and "chars omitted" in out
    assert show(text, 80, find="zzz").startswith("0 matches")


def test_nested_deeply():
    assert "JSON in" in show("[" * 200 + "1" * 200 + "]" * 200, 80)
    assert "JSON in" not in show("[" * 201 + "1" * 200 + "]" * 201, 80)


def test_too_long_to_parse(monkeypatch):
    monkeypatch.setattr(_json, "MAX_JSON", 0)
    monkeypatch.setattr("fitprint._render.MAX_JSON", len(TEXT) + 5)
    assert "JSON in str" in show(TEXT, 100)
    long = TEXT + " " * 10
    assert "JSON in" not in show(long, 100)
    with pytest.raises(FocusError, match="too long to parse"):
        show(long, focus="{json}")
    found = show([TEXT, long], 200, find="lima")
    assert "some long JSON was searched as plain text" in found
    assert found.startswith("200 matches")


def test_find_looks_inside():
    obj = {"body": TEXT}
    out = show(obj, 150, find="lima")
    assert out.startswith("100 matches for 'lima'")
    assert "body{json}[2].city: 'Lima'" in out
    assert "also 300 matches in keys" in show(obj, 150, find="city")
    accents = json.dumps([{"name": "José"}] * 50)
    assert "\\u" in accents and show(accents, 100, find="josé").startswith("50 matches")
    # What is only in the text itself is found there.
    assert show(obj, 200, find='"id": 17,').startswith("1 match")


def test_what_is_hidden_stays_hidden():
    class Client:
        def __init__(self):
            self.token = json.dumps({"value": "s3cr3t" * 90})
            self.body = json.dumps({"url": "https://ana:s3cr3t@example.com/", "x": "y" * 900})

    for budget in (30, 60, 150, 5000):
        assert "s3cr3t" not in show(Client(), budget)
    assert "s3cr3t" not in show(Client(), focus="body{json}.url")
    assert "s3cr3t" not in show(Client(), focus="token")


value = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=80),
    lambda inner: st.lists(inner, max_size=20) | st.dictionaries(st.text(max_size=9), inner),
    max_leaves=40,
)


@settings(max_examples=300, deadline=None)
@given(value, st.integers(1, 300), st.booleans(), st.sampled_from([None, 2]), st.booleans())
def test_any_json_stays_in_budget_and_its_paths_lead_there(held, budget, wrap, indent, data):
    text = json.dumps(held, indent=indent)
    text = text.encode() if data else text
    obj = {"body": text, "n": 1} if wrap else text
    out = show(obj, budget)
    assert estimate_tokens(out) <= budget
    assert out == show(obj, budget)
    assert "focus=" not in show(obj, budget, hints=False)
    if '"<' in json.dumps(held) or "<" in str(held):
        return
    for omitted, _, _, focus, _ in MARKER.findall(out):
        assert size_at(obj, literal_eval(focus)) == int(omitted)
    if type(held) in (dict, list):
        path = "body{json}" if wrap else "{json}"
        assert show(obj, 10**6, focus=path) == show(held, 10**6)


@settings(max_examples=150, deadline=None)
@given(value, st.text("aAbB1", min_size=1, max_size=2), st.integers(40, 300))
def test_find_in_any_json_stays_in_budget(held, wanted, budget):
    out = show({"body": json.dumps(held)}, budget, find=wanted)
    assert estimate_tokens(out) <= budget
