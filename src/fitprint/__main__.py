"""python -m fitprint FILE: show a JSON, JSON Lines, CSV or TSV file within a budget."""

from __future__ import annotations

import sys

from . import __version__
from ._note import note
from ._path import FocusError
from ._render import show

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any


def _json_lines(text: str) -> Any:
    import json

    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _rows(text: str, delimiter: str) -> list[list[str]]:
    import csv
    import io

    csv.field_size_limit(2**31 - 1)
    return list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))


def _csv(text: str, delimiter: str = ",") -> Any:
    rows = _rows(text, delimiter)
    if delimiter == "," and rows and len(rows[0]) == 1:
        for other in ";\t":  # Only if every row then has as many cells as the header.
            if other in rows[0][0]:
                split = [row for row in _rows(text, other) if row]
                if len(split[0]) > 1 and all(len(row) == len(split[0]) for row in split):
                    rows = split
                    break
    if not rows:
        return []
    header, body = rows[0], [row for row in rows[1:] if row]
    if len(set(header)) < len(header) or any(len(row) > len(header) for row in body):
        return [header, *body]  # Not a clean table, so do not pretend that it is one.
    return [dict(zip(header, row, strict=False)) for row in body]


def load(text: str, kind: str) -> Any:
    import json

    if kind == "csv":
        return _csv(text)
    if kind == "tsv":
        return _csv(text, "\t")
    if kind == "jsonl":
        return _json_lines(text)
    if kind == "text":
        return text
    if not text.strip():
        raise ValueError("it is empty")
    try:
        return json.loads(text)
    except ValueError:
        if kind == "json":
            raise
    try:
        return _json_lines(text)
    except ValueError:
        return text


def _like_a_table(text: str) -> bool:
    """Whether plain text looks like CSV: its first lines have as many separators each."""
    lines = text[:20_000].splitlines()[:5]
    return any(
        len(lines) > 1 and lines[0].count(mark) > 0 and len({x.count(mark) for x in lines}) == 1
        for mark in ",;\t"
    )


def main(argv: list[str] | None = None) -> int:
    import argparse

    words = sys.argv[1:] if argv is None else argv
    if words[:1] == ["usage"] and not any(word.startswith("-") for word in words):
        from . import _usage

        return _usage.command(words[1:])

    parser = argparse.ArgumentParser(
        prog="fitprint",
        description=__doc__,
        epilog="`fitprint usage` is about usage counts, which are off unless you turn them on. "
        "For a file with that name, write ./usage",
    )
    parser.add_argument(
        "file",
        nargs="?",
        help="a .json, .jsonl, .csv or .tsv file; without it, or with -, standard input",
    )
    parser.add_argument("--version", action="version", version=f"fitprint {__version__}")
    parser.add_argument("-b", "--budget", type=int, default=1000, help="tokens (default: 1000)")
    parser.add_argument("-f", "--focus", help="path from an omission marker, to see that part")
    parser.add_argument("--find", metavar="TEXT", help="search for TEXT, ignoring case")
    parser.add_argument(
        "--format",
        choices=("auto", "json", "jsonl", "csv", "tsv", "text"),
        default="auto",
        help="auto goes by the file's extension, then tries JSON, JSON Lines and plain text",
    )
    options = parser.parse_args(argv)
    if options.budget < 1:
        parser.error("--budget must be at least 1")

    if options.find == "":
        parser.error("--find must not be empty")

    if options.file is None:
        if sys.stdin is None or sys.stdin.isatty():
            parser.error("give a file, or pipe something in")
        options.file = "-"
    source = "standard input" if options.file == "-" else options.file

    kind = options.format
    if kind == "auto":
        extension = options.file.rpartition(".")[2].lower()
        known = {"ndjson": "jsonl", "tab": "tsv"}
        known |= {name: name for name in ("json", "jsonl", "csv", "tsv")}
        kind = known.get(extension, "auto")
    try:
        if options.file == "-":
            data = sys.stdin.buffer.read()
        else:
            with open(options.file, "rb") as file:
                data = file.read()
        value = load(data.decode("utf-8-sig"), kind)
    except (OSError, ValueError, RecursionError) as problem:
        print(f"fitprint: cannot read {source}: {problem}", file=sys.stderr)
        return 1
    if kind == "auto" and isinstance(value, str) and _like_a_table(value):
        print("fitprint: shown as text; if it is a table, add --format csv", file=sys.stderr)
    note("command")
    try:
        text = show(value, options.budget, focus=options.focus, find=options.find)
    except FocusError as problem:
        print(f"fitprint: {problem}", file=sys.stderr)
        return 2
    sys.stdout.buffer.write(text.encode() + b"\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
