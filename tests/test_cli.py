import json
import subprocess
import sys

import pytest

import fitprint


def run(*args, stdin=b""):
    done = subprocess.run(
        [sys.executable, "-m", "fitprint", *map(str, args)], input=stdin, capture_output=True
    )
    return done.returncode, done.stdout.decode(), done.stderr.decode()


def test_json_and_focus(tmp_path):
    file = tmp_path / "a.json"
    file.write_text(json.dumps({"items": list(range(999))}))
    code, out, _ = run(file, "--budget", 50)
    assert code == 0 and "of 999 items omitted, focus='items[" in out
    assert run(file, "--focus", "items[998]")[1] == "998\n"
    code, out, err = run(file, "--focus", "nope")
    assert (code, out) == (2, "") and "no key 'nope'" in err


def test_csv(tmp_path):
    file = tmp_path / "a.csv"
    file.write_text("\ufeffid,name\n1,Ana\n2,Bo\n3,Cy\n", encoding="utf-8")
    assert run(file)[1].splitlines()[-1].strip() == "'3', 'Cy'"
    file.write_text("id,id\n1,2\n")
    assert run(file)[1] == "[['id', 'id'], ['1', '2']]\n"


@pytest.mark.parametrize(
    ("data", "expected"),
    [(b'{"a": 1}', "{a: 1}"), (b'{"a": 1}\n{"a": 2}\n', "[{a: 1}, {a: 2}]"), (b"hi", "'hi'")],
)
def test_stdin(data, expected):
    assert run("-", stdin=data)[1].strip() == expected


def test_unreadable(tmp_path):
    bad = tmp_path / "a.json"
    bad.write_text("{")
    assert run(bad)[0] == 1
    assert run(tmp_path / "missing.json")[0] == 1


def test_a_pipe_needs_no_dash():
    assert run(stdin=b'{"a": 1}')[1].strip() == "{a: 1}"
    assert run("--budget", 50, stdin=b'{"a": 1}')[1].strip() == "{a: 1}"


def test_tables_with_other_separators(tmp_path):
    tabs = tmp_path / "a.tsv"
    tabs.write_text("id\tname\n1\tAna, B\n2\tBo\n")
    assert run(tabs)[1] == "[{id: '1', name: 'Ana, B'}, {id: '2', name: 'Bo'}]\n"
    file = tmp_path / "a.csv"
    file.write_text('id;price\n1;"2,5"\n2;3,5\n')
    assert run(file)[1] == "[{id: '1', price: '2,5'}, {id: '2', price: '3,5'}]\n"
    # One column whose texts have a semicolon now and then is still one column.
    file.write_text("note; more\na\nb; c\n")
    assert run(file)[1] == "[{'note; more': 'a'}, {'note; more': 'b; c'}]\n"
    file.write_text('"a;b"\n1\n')
    assert run(file)[1] == "[{'a;b': '1'}]\n"


def test_piped_csv_gets_a_tip():
    data = b"id,name\n1,Ana\n2,Bo\n"
    code, out, err = run("-", stdin=data)
    assert (code, out) == (0, repr(data.decode()) + "\n") and "--format csv" in err
    code, out, err = run("--format", "csv", stdin=data)
    assert out == "[{id: '1', name: 'Ana'}, {id: '2', name: 'Bo'}]\n" and not err
    assert run("-", stdin=b"Hello, you.\nBye.\n")[2] == ""


def test_empty_and_version(tmp_path):
    empty = tmp_path / "a.json"
    empty.write_text(" \n")
    assert run(empty)[0] == 1 and run(empty)[2].strip().endswith("a.json: it is empty")
    assert run(stdin=b"")[2].strip() == "fitprint: cannot read standard input: it is empty"
    assert run("--version")[1].split() == ["fitprint", fitprint.__version__]
