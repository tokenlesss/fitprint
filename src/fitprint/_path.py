"""Focus paths: how an omission marker names the part to ask for.

name  .name   a dict key or a field      ['any key']  [3]  [(1, 'a')]   a key or index
[10:20]       items, rows or characters  {10:20}      keys or columns, by position
[10:20].name  one key of many rows, or one column; more names can follow
{4}           the value of the fifth key, for keys that cannot be written down
{json}        what a text holds as JSON; the key 'json' is .json, without braces
"""

from __future__ import annotations

import keyword

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any

    # ("name", str) | ("item", key) | ("slice", (start, stop)) | ("keys", (start, stop))
    # | ("nth", int) | ("json", None)
    Step = tuple[str, Any]


class FocusError(LookupError):
    """The ``focus`` path is malformed, or does not lead anywhere in this object."""


def is_name(key: object) -> bool:
    return type(key) is str and key.isidentifier() and not keyword.iskeyword(key)


def _literal(key: Any) -> bool:
    kind = type(key)
    if kind is str or kind is bytes:
        return len(key) <= 60
    if kind is int:
        return bool(-(10**30) < key < 10**30)
    if kind is float:
        return bool(key == key and abs(key) != float("inf"))
    if kind is tuple:
        return len(key) <= 4 and all(map(_literal, key))
    return kind is bool or key is None


def key_step(key: object, position: int) -> str:
    """The path step that leads to the value under ``key``."""
    if is_name(key) and len(key) <= 60:  # type: ignore[arg-type]
        return f".{key}"
    if _literal(key):
        return f"[{key!r}]"
    return f"{{{position}}}"


def join(path: str, step: str) -> str:
    return step[1:] if not path and step[0] == "." else path + step


def at(path: str, step: str) -> str:
    """Add an index or range. In a column such as ``rows[a:b].name`` it goes before the name.

    The path of a column has a NUL where that index goes.
    """
    return path.replace("\0", step, 1) if "\0" in path else path + step


def _closing(path: str, start: int) -> int:
    """Index of the bracket that closes the one at ``start``, minding quotes."""
    depth = 0
    quote = ""
    i = start
    while i < len(path):
        ch = path[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = ""
        elif ch in "'\"":
            quote = ch
        elif ch in "[({":
            depth += 1
        elif ch in "])}":
            depth -= 1
            if not depth:
                return i
        i += 1
    raise FocusError(f"focus {path[:200]!r}: unclosed {path[start]!r}")


def _range(text: str) -> tuple[int | None, int | None] | None:
    """Parse ``a:b``, where either end may be empty; None if it is something else."""
    start, colon, stop = text.partition(":")
    if not colon:
        return None
    try:
        return (int(start) if start.strip() else None, int(stop) if stop.strip() else None)
    except ValueError:
        return None


def parse(path: str) -> list[Step]:
    steps: list[Step] = []
    i = 0
    while i < len(path):
        ch = path[i]
        if ch in "[{":
            end = _closing(path, i)
            inner = path[i + 1 : end]
            span = _range(inner)
            if span is not None:
                steps.append(("slice" if ch == "[" else "keys", span))
            elif ch == "{" and inner == "json":
                steps.append(("json", None))
            elif ch == "{":
                try:
                    steps.append(("nth", int(inner)))
                except ValueError:
                    raise FocusError(f"focus: {{{inner[:80]}}} needs a position") from None
            else:
                import ast

                try:
                    steps.append(("item", ast.literal_eval(inner.strip())))
                except (ValueError, SyntaxError, MemoryError, RecursionError, TypeError):
                    hint = ""
                    if inner.strip() in ("*", ""):  # As in JSONPath and jq.
                        names = path[end + 1 :].partition("[")[0].partition("{")[0]
                        hint = f"; for many, use {f'{path[:i]}[0:100]{names}'[:200]!r}"
                    raise FocusError(
                        f"focus: [{inner[:80]}] is not a number, a quoted key or a range{hint}"
                    ) from None
            i = end + 1
            continue
        if ch == ".":
            i += 1
        elif i:
            raise FocusError(f"focus {path[:200]!r}: expected '.', '[' or '{{' at {i}")
        end = i
        while end < len(path) and path[end] not in ".[{":
            end += 1
        if end == i:
            raise FocusError(f"focus {path[:200]!r}: missing name at {i}")
        steps.append(("name", path[i:end]))
        i = end
    return steps
