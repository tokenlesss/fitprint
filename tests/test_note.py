"""Usage counts in fitprint: what gets noted, when, and that nothing private does.

The flow behind it is shared with other packages, and tested in test_usage.py.
"""

import getpass
import json
import os
import platform
import re
import subprocess
import sys
import threading
import time
from datetime import date
from pathlib import Path

import pytest

import fitprint
from fitprint import FocusError, Results, _note, _usage, register, show


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    """Never the real usage counts of the person who runs the tests."""
    for name in ("CI", "DO_NOT_TRACK"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(_note, "_on", None)
    monkeypatch.setattr(_note, "_used", {})
    monkeypatch.setattr(_note, "_daily", None)
    return tmp_path / "config" / "fitprint" / "usage"


@pytest.fixture
def person(monkeypatch):
    """Someone at a terminal who answers the question."""

    def answer(text):
        monkeypatch.setattr("fitprint._usage._someone_is_there", lambda: True)
        monkeypatch.setattr("builtins.input", lambda prompt: text)
        return _usage.command(["on"])

    return answer


def stored(store):
    """The totals. Every line has to hold one 1 and nothing else."""
    lines = [json.loads(line) for line in (store / "counts").read_text().splitlines()]
    assert all(set(line) == {"day", "counts"} for line in lines)
    assert all(list(line["counts"].values()) == [1] for line in lines)
    assert {line["day"] for line in lines} <= {date.today().isoformat()}
    totals = {}
    for line in lines:
        for name in line["counts"]:
            totals[name] = totals.get(name, 0) + 1
    return totals


def use_everything():
    """Every feature, with something private everywhere it could leak from."""

    @register(type("SecretType", (), {}))
    def secret_hook(value, budget):
        return "secret"

    def secret_tool(secret_parameter):
        return [{"secret": secret_parameter}] * 3000

    show({"secret": "secret"}, focus="secret", count=len)
    show({"secret": "secret"}, find="secret")
    with pytest.raises(FocusError):
        show({"secret": "secret"}, focus="secret_path")
    results = Results(budget=150, look=True)
    text = results.tool(secret_tool)("secret")
    handle = text.split("handle='")[1][:16]
    results.look(handle, focus="[5]")
    return handle


def test_off_means_nothing_is_stored(store):
    use_everything()
    assert not store.parent.exists()
    assert _note._used == {}


def test_only_known_names_and_ones_are_stored(person, store, tmp_path, capsys):
    person("y")
    handle = use_everything()
    secret = tmp_path / "secret.json"
    secret.write_text('{"secret": 1}')
    from fitprint.__main__ import main

    assert main([str(secret)]) == 0
    use_everything()  # Only counted once.
    assert stored(store) == dict.fromkeys(_usage.COUNTS, 1)
    raw = (store / "counts").read_text()
    capsys.readouterr()
    assert main(["usage"]) == 0
    shown = capsys.readouterr().out
    report = shown[shown.index("{") : shown.rindex("}") + 1]
    assert set(json.loads(report)) == {"package", "version", "python", "system", "counts"}
    assert "stay on this computer" in shown
    for text in (raw, report):
        for private in ("secret", handle, str(tmp_path), platform.node(), getpass.getuser()):
            assert private not in text


def test_every_name_the_code_notes_is_explained():
    folder = Path(fitprint.__file__).parent
    source = "".join(file.read_text(encoding="utf-8") for file in folder.glob("*.py"))
    assert set(re.findall(r'\bnote\("(\w+)"\)', source)) == set(_usage.COUNTS)


def test_same_folder_in_both_modules(person, monkeypatch, tmp_path):
    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    assert _note._start() is False
    person("y")
    assert str(_usage._folder()).startswith(str(tmp_path))
    assert _note._start() is True


def test_problems_never_reach_the_program(person, store, monkeypatch):
    def fail(*args):
        raise RuntimeError

    person("y")
    monkeypatch.setattr(_usage, "send_if_due", fail)
    monkeypatch.setattr(_usage, "count", fail)
    for on in (None, True):
        monkeypatch.setattr(_note, "_on", on)
        assert show([1]) == "[1]"
    monkeypatch.setattr("os.path.expanduser", fail)
    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.setattr(_note, "_on", None)
    assert show([1]) == "[1]"


def test_many_calls_write_once(person, store, monkeypatch):
    person("y")
    calls = []
    count = _usage.count
    monkeypatch.setattr(_usage, "count", lambda run: calls.append(run) or count(run))
    for _ in range(500):
        show({"a": 1}, focus="a")
    assert calls == [{"runs": 1}, {"focus": 1}]
    assert stored(store) == {"runs": 1, "focus": 1}


def test_a_server_that_runs_for_months_looks_once_a_day(person, store, monkeypatch):
    person("y")
    looks = []
    monkeypatch.setattr(_usage, "send_if_due", lambda: looks.append(1))
    monkeypatch.setattr(_usage, "_looked", time.monotonic())
    for day in range(1, 4):
        for _ in range(50):
            show({"a": 1}, focus="a")
        assert len(looks) == day
        monkeypatch.setattr(_usage, "_looked", time.monotonic() - 90_000)
    assert stored(store) == {"runs": 1, "focus": 1}  # The same program isn't counted again.


def test_a_server_with_it_off_looks_once_and_never_again(store, monkeypatch):
    show([1])
    monkeypatch.setattr(_usage, "_looked", time.monotonic() - 90_000)
    monkeypatch.setattr(_usage, "daily", lambda: pytest.fail("asked while it is off"))
    monkeypatch.setattr("os.path.exists", lambda path: pytest.fail("looked for a file again"))
    show([1])
    assert _note._daily is None


def test_threads_count_once(person, store, monkeypatch):
    person("y")
    before = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        for rounds in range(1, 21):
            monkeypatch.setattr(_note, "_on", None)
            monkeypatch.setattr(_note, "_used", {})
            start = threading.Barrier(8)

            def work(start=start):
                start.wait()
                show({"a": 1}, focus="a")
                show([1], find="1")

            threads = [threading.Thread(target=work) for _ in range(8)]
            [t.start() for t in threads]
            [t.join() for t in threads]
            assert stored(store) == {"runs": rounds, "focus": rounds, "find": rounds}
    finally:
        sys.setswitchinterval(before)


def test_turned_off_while_the_program_runs(person, store):
    person("y")
    show([1])
    _usage.command(["off"])
    show([1], find="1")
    assert not store.exists()


PROGRAM = """
import os, sys
events = []
def hook(name, args):
    if name.startswith(("socket.", "urllib.")):
        events.append(name)
    if name == "open" and isinstance(args[1], str) and set(args[1]) & set("wax+"):
        events.append(f"write {args[0]}")
    if name in ("os.mkdir", "os.rename", "os.remove"):
        events.append(f"{name} {args[0]}")
sys.addaudithook(hook)
import atexit
atexit.register(lambda: print(events))  # Runs last.
from fitprint import Results, show
show({"a": 1}, focus="a"); show([1], find="1")
results = Results(budget=150, look=True)
text = results.tool(lambda: [1] * 9999)()
results.look(text.split("handle='")[1][:16], "[5]")
print("fitprint._usage" in sys.modules, "json" in sys.modules, "socket" in sys.modules)
"""


def run_program():
    command = [sys.executable, "-B", "-c", PROGRAM]
    done = subprocess.run(command, capture_output=True, text=True, check=True, env=os.environ)
    assert done.stderr == ""
    return done.stdout.splitlines()


def test_a_real_program_with_it_off_loads_writes_and_sends_nothing(store):
    assert run_program() == ["False False False", "[]"]
    assert not store.parent.exists()


def test_a_real_program_with_it_on_writes_a_line_per_feature_and_sends_nothing(person, store):
    person("y")
    for runs in (1, 2):
        _, events = run_program()
        assert "socket" not in events and "urllib" not in events
        assert events.count("write") == 5 and events.count("counts") == 5
        names = ("runs", "focus", "find", "tool", "look")
        assert stored(store) == dict.fromkeys(names, runs)


@pytest.mark.skipif(sys.platform == "win32", reason="no such signal")
def test_a_server_stopped_by_a_signal_is_counted(person, store):
    person("y")
    code = "import os, signal; from fitprint import show; show([1]); os.kill(os.getpid(), 9)"
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == -9
    assert stored(store) == {"runs": 1}


@pytest.mark.skipif(not hasattr(os, "fork"), reason="no fork")
def test_forked_processes(person, store):
    """Forks while other threads are noting things: no child hangs, and none counts again."""
    person("y")
    code = """
import os, sys, threading, warnings
warnings.simplefilter("ignore")
from fitprint import Results, _note, show
show([1])
def busy():
    for i in range(3000):
        _note._used.pop("find", None); show([1], find="1")
thread = threading.Thread(target=busy); thread.start()
children = []
for _ in range(10):
    child = os.fork()
    if not child:
        show([1]); show([1], find="1"); os._exit(0)
    children.append(child)
print([os.waitpid(child, 0)[1] for child in children])
thread.join()
"""
    command = [sys.executable, "-c", code]
    done = subprocess.run(command, capture_output=True, text=True, check=True, timeout=60)
    assert done.stdout.strip() == str([0] * 10)
    assert stored(store)["runs"] == 1


def test_the_command_line(store):
    def run(*words, **stdin):
        command = [sys.executable, "-m", "fitprint", "usage", *words]
        return subprocess.run(command, capture_output=True, text=True, **(stdin or {"input": ""}))

    assert "Usage counts are off. Nothing is stored or sent." in run().stdout
    assert run("on").returncode == 1  # Not a person at a terminal.
    assert run("on", stdin=subprocess.DEVNULL).returncode == 1  # Windows calls this a terminal.
    assert not store.exists()
    assert run("nonsense").returncode == 2
    assert run("off").returncode == 0
    assert not store.exists()
