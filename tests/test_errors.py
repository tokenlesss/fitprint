import os
import subprocess
import sys

import pytest

from fitprint import FocusError, estimate_tokens, show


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


def failed_command(**kwargs):
    script = "import sys; print('step 1'); sys.exit('no such table: users')"
    return catch(lambda: subprocess.run([sys.executable, "-c", script], check=True, **kwargs))


@pytest.mark.parametrize("text", [True, False])
def test_failed_command_says_what_it_wrote(text):
    error = failed_command(capture_output=True, text=text)
    out = show(error)
    assert "stderr: 'no such table: users" in out and "stdout: 'step 1" in out
    assert "no such table" in show(error, focus="stderr")
    assert "step 1" in show(error, focus="output")
    assert "stderr: 'no such table: users" in show(error, find="such table: users")


def test_failed_command_without_captured_output():
    error = failed_command(stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    assert "stderr:" not in show(error)
    with pytest.raises(FocusError):
        show(error, focus="stderr")


def test_output_of_a_failed_command_hides_the_password_of_an_address():
    error = subprocess.CalledProcessError(1, "git", None, "at https://me:hunter2@example.com/x")
    for budget in (30, 60, 200, 2000):
        assert "hunter2" not in show(error, budget)
    assert "hunter2" not in show(error, focus="stderr") + show(error, find="example")
    assert "hunter2" in error.stderr


def test_the_message_comes_before_the_frames_when_there_is_little_room():
    error = catch(load)
    out = show(error, 80)
    assert "JSONDecodeError: Expecting property name" in out
    assert "RuntimeError: config load failed" in out
    assert "focus='chain'" in out and "focus" not in show(error, 80, hints=False)
    command = subprocess.CalledProcessError(1, "make", None, "warning: old\n" * 500 + "No rule: x")
    assert "No rule: x" in show(command, 60)
    for budget in range(1, 200):
        assert estimate_tokens(show(error, budget)) <= budget
        assert estimate_tokens(show(command, budget)) <= budget


def test_failed_response_shows_its_body():
    requests = pytest.importorskip("requests")
    response = requests.Response()
    response.status_code, response.url = 422, "https://example.com/v1"
    response.headers["content-type"] = "application/json"
    response._content = b'{"error": {"field": "start"}}'
    error = catch(response.raise_for_status)
    assert "response.body: {error: {field: 'start'}}" in show(error)
    assert show(error, focus="response.body.error") == "{field: 'start'}"
    response._content, response._content_consumed = False, False
    assert "response.body" not in show(error)  # Not read, and not read for this.


def test_failed_httpx_response_shows_its_body():
    httpx = pytest.importorskip("httpx")
    request = httpx.Request("GET", "https://example.com/v1")
    error = catch(httpx.Response(400, text="missing q", request=request).raise_for_status)
    assert "response.body: 'missing q'" in show(error)
