import os
import sys

import pytest

from fitprint import estimate_tokens, show


def catch(function):
    try:
        function()
    except BaseException as error:
        return error
    raise AssertionError


def parse():
    import json

    password = "hunter2"  # noqa: F841
    return json.loads("{bad")


def load():
    try:
        parse()
    except ValueError as error:
        raise RuntimeError("config load failed") from error


def test_root_cause_first_and_own_frames():
    out = show(catch(load))
    lines = out.splitlines()
    assert lines[0] == "RuntimeError, last of a chain of 2 exceptions, root cause first"
    assert lines[1].startswith("  - JSONDecodeError: Expecting property name")
    assert f"raised in a library at {os.path.join('json', 'decoder.py')}:" in lines[2]
    assert "test_errors.py" in lines[3] and "in parse" in lines[3]
    assert "RuntimeError: config load failed (raised from the one above)" in out
    assert "from libraries) omitted, focus='chain[0].frames'" in out


def test_locals_are_never_shown():
    error = catch(load)
    for focus in (None, "chain[0]", "chain[0].frames", "frames", "args"):
        assert "hunter2" not in show(error, 5000, focus=focus)


def test_focus_on_frames_lists_the_library_ones():
    out = show(catch(load), focus="chain[0].frames")
    assert os.path.join("json", "__init__.py") in out


def test_context_and_from_none():
    def handling():
        try:
            1 / 0  # noqa: B018
        except ZeroDivisionError:
            raise KeyError("k")  # noqa: B904

    def hiding():
        try:
            1 / 0  # noqa: B018
        except ZeroDivisionError:
            raise KeyError("k") from None

    assert "raised while handling the one above" in show(catch(handling))
    assert "an earlier ZeroDivisionError was hidden by 'from None'" in show(catch(hiding))


def test_recursion_is_folded():
    def again():
        again()

    out = show(catch(again), 300)
    assert "RecursionError" in out
    assert "repeated" in out
    assert estimate_tokens(out) <= 300


def test_cyclic_causes():
    a, b = ValueError("a"), ValueError("b")
    a.__cause__, b.__cause__ = b, a
    assert "chain of 2" in show(a)


def test_long_chain_keeps_root_and_last():
    error = ValueError("root")
    for i in range(50):
        outer = ValueError(f"link {i}")
        outer.__cause__ = error
        error = outer
    out = show(error, 150)
    assert "ValueError: root" in out
    assert "ValueError: link 49" in out
    assert "of 51 exceptions omitted, focus='chain[" in out


def test_message_with_secrets_is_not_redacted():
    # Documented: the library shows messages as they are.
    assert "tok_123" in show(ValueError("bad token tok_123"))


def test_long_message_and_notes():
    error = ValueError("x" * 5000)
    error.__notes__ = ["try again"]
    out = show(error, 100)
    assert "of 5000 chars omitted, focus='message[" in out
    assert "try again" in out
    assert show(error, focus="message[0:3]") == "chars 0:3 of 5000: 'xxx'"


def test_exception_in_a_container():
    assert show([ValueError("a")]) == "[ValueError('a')]" or "ValueError: a" in show(
        [ValueError("a")]
    )


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup")
def test_group():
    group = ExceptionGroup("many", [ValueError(str(i)) for i in range(30)])  # noqa: F821
    out = show(group, 120)
    assert "30 exceptions inside" in out
    assert "of 30 exceptions omitted, focus='exceptions[" in out
    assert "ValueError: 7" in show(group, focus="exceptions[7]")


def test_a_message_of_many_lines_is_shown_as_lines():
    out = show(ValueError("\n".join(f"line {i} INFO ok" for i in range(400))), 120)
    assert out.startswith("ValueError: str, 400 lines, no newline at the end\n  'line 0 INFO ok'\n")
    assert "\\n" not in out and '"' not in out
