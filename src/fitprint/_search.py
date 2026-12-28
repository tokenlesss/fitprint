"""show(find=...): a literal search over an object, with a path to every match it lists."""

from __future__ import annotations

import sys

from . import _errors
from ._json import STEP
from ._path import at, is_name, join, key_step
from ._secrets import HIDDEN
from ._shapes import Line, Map, Seq, Text, counted, describe, one_encoding, safe_repr, step_for

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from typing import Any

    Range = tuple[int, int]
    # How to get from a container to a child: the step itself, the child's position, where
    # the searched part of the container ends, and "[" or "{" for a range of positions.
    Step = tuple[str, int, int, str]

MAX_VALUES = 1_000_000
MAX_DEPTH = 200
WHOLE = 120  # Strings up to this long are shown whole.
BEFORE, AFTER = 40, 80  # Characters shown around a match in a longer one.
SCALARS = (str, int, float, bool, complex, type(None), bytes)


class Match:
    __slots__ = ("size", "steps", "text")

    def __init__(self, steps: list[Step], text: str, size: int) -> None:
        self.steps = steps
        self.text = text
        self.size = size  # How many times the text occurs here.


class Search:
    """One pass over the object. Counts everything, and keeps the first matches."""

    def __init__(
        self,
        wanted: str,
        shape: Callable[[Any], Seq | Map | Text | Line],
        custom: Callable[[type], Any],
        room: int,
        opened: Callable[[Any], Any] = lambda text: None,
    ) -> None:
        import re

        self.pattern = re.compile(re.escape(wanted), re.IGNORECASE)
        self.bytes_pattern = re.compile(
            re.escape(wanted.encode("utf-8", "surrogatepass")), re.IGNORECASE
        )
        self.shape = shape
        self.custom = custom
        self.wanted = wanted
        self.opened = opened  # What a text holds as JSON, or None.
        self.peek = False  # Stop at the first match.
        self.room = room  # Characters worth keeping.
        self.found: list[Match] = []
        self.total = 0
        self.rest: list[Step] | None = None  # What all matches that were not kept share.
        self.keys = 0
        self.key_places: list[list[Step]] = []
        self.values = 0
        self.skipped = 0
        self.stopped = ""
        # The same keys come back in every row of a list of dicts, and the same types.
        self.known_keys: dict[str, tuple[int, str]] = {}
        self.numpy: Any = getattr(sys.modules.get("numpy"), "generic", ())

    # --- Matches ---

    def add(self, steps: list[Step], text: str, size: int) -> None:
        self.total += size
        if self.rest is None and self.room > 0:
            self.room -= len(text) + 8 * len(steps)
            self.found.append(Match(list(steps), text, size))
        else:
            self.rest = list(steps) if self.rest is None else shared(self.rest, steps)

    def times(self, text: str) -> int:
        """How often the wanted text occurs."""
        return len(self.pattern.findall(text)) if self.pattern.search(text) else 0

    def key(self, key: Any, steps: list[Step]) -> None:
        text = key if type(key) is str else self.plain(key)
        times = self.times(text)
        if times:
            self.keys += times
            if len(self.key_places) < 3:
                self.key_places.append(list(steps))

    def plain(self, value: Any) -> str:
        """The text of a number or a key."""
        if type(value) is int and int.bit_length(value) > 4000:
            self.skipped += 1
            return ""
        return repr(value) if type(value) in SCALARS else safe_repr(value)

    def string(self, value: Any, steps: list[Step], rows: Range | None = None) -> None:
        """A str or bytes. In a long one, matches close together share one snippet."""
        pattern: Any = self.pattern if isinstance(value, str) else self.bytes_pattern
        start, stop = rows or (0, len(value))
        if stop - start <= WHOLE and rows is None:
            if pattern.search(value):
                self.add(steps, repr(value), len(pattern.findall(value)))
            return
        spots: list[int] = []
        size = 0

        def flush() -> None:
            low, high = max(start, spots[0] - BEFORE), min(stop, spots[0] + size + AFTER)
            step = (f"[{low}:{high}]", spots[0], stop, "[")
            self.add([*steps, step], repr(value[low:high]), len(spots))

        for match in pattern.finditer(value, start, stop):
            if spots and match.end() > spots[0] + size + AFTER:
                flush()
                spots = []
            if not spots:
                size = match.end() - match.start()
            spots.append(match.start())
        if spots:
            flush()

    def text(
        self, value: Any, steps: list[Step], rows: Range | None
    ) -> Iterator[tuple[Step, Any]] | None:
        """Search a str or bytes. For a long one that holds JSON, returns what it holds instead."""
        pattern: Any = self.pattern if isinstance(value, str) else self.bytes_pattern
        escaped = "\\" if isinstance(value, str) else b"\\"
        if (
            rows is None
            and len(value) > WHOLE
            and (pattern.search(value) or escaped in value)
            and (held := self.opened(value)) is not None
        ):
            # A search for something like '"id": 1' only has matches in the text itself.
            inside = Search(self.wanted, self.shape, self.custom, 0, self.opened)
            inside.peek = True
            inside.run(held, None)
            if inside.total or inside.keys:
                return iter([((STEP, 0, 1, ""), held)])
        self.string(value, steps, rows)
        return None

    # --- Walking ---

    def children(
        self, obj: Any, shape: Seq | Map, steps: list[Step], rows: Range | None
    ) -> Iterator[tuple[Step, Any]]:
        if isinstance(shape, Map):
            if shape.note:  # Hidden fields.
                self.skipped += 1
            start, stop = rows or (0, shape.total)
            known = self.known_keys
            for i, (key, value) in enumerate(shape.entries(start, stop), start):
                if type(key) is str and not shape.record:
                    found = known.get(key)
                    if found is None:
                        found = (self.times(key), key_step(key, -1))
                        if len(known) < 10_000:
                            known[key] = found
                    if not found[0] and found[1][0] != "{":
                        yield (found[1], i, stop, "{"), value
                        continue
                step = (step_for(shape, key, i), i, stop, "{")
                self.key(key, [*steps, step])
                yield step, value
            return
        start, stop = rows or (0, shape.total)
        table = shape.table
        if table is None or table.values is None:
            for i in range(start, stop):
                step = (f"[{i}]", i, stop, "[")
                if shape.label is not None:
                    self.key(shape.label(i), [*steps, step])
                yield step, shape.get(i)
            return
        # A DataFrame: whole columns at a time, since reading single cells is slow.
        names = [key for key, _ in table.columns]
        for j, name in enumerate(names):
            self.key(name, [*steps, (f"{{{j}}}", j, len(names), "{")])
        columns = [table.values(j, start, stop) for j in range(len(names))]
        for i in range(start, stop):
            if table.label is not None:
                self.key(table.label(i), [*steps, (f"[{i}]", i, stop, "[")])
            for j, name in enumerate(names):
                where = f".{name}" if is_name(name) else key_step(name, j)
                yield (f"[{i}]{where}", i, stop, "["), columns[j][i - start]

    def of_error(self, error: BaseException) -> Iterator[tuple[Step, Any]]:
        links = _errors.chain(error)
        if len(links) > 1:
            for i, link in enumerate(links):
                yield (f".chain[{i}]", i, len(links), ""), link
        else:
            yield from self.of_link(error)

    def of_link(self, error: BaseException) -> Iterator[tuple[Step, Any]]:
        text = _errors.message(error)
        if HIDDEN in text:
            self.skipped += 1
        yield (".message", 0, 1, ""), text
        for name in ("frames", "exceptions"):
            found = _errors.find(error, name)
            for i, item in enumerate(found):
                yield (f".{name}[{i}]", i, len(found), ""), item
        for name, value in _errors.details(error).items():
            yield (f".{name}", 0, 1, ""), value
        notes = _errors.notes(error)
        if notes:
            for i, note in enumerate(notes):
                yield (f".__notes__[{i}]", i, len(notes), ""), note

    def visit(
        self, obj: Any, steps: list[Step], rows: Range | None = None
    ) -> Iterator[tuple[Step, Any]] | None:
        """Search one value. For a container, returns its children instead."""
        self.values += 1
        kind = type(obj)
        if kind is str or kind is bytes:
            return self.text(obj, steps, rows)
        if kind in SCALARS:
            text = self.plain(obj)
            times = self.times(text)
            if times:
                self.add(steps, text, times)
            return None
        if rows is None and self.custom(kind) is not None:
            self.skipped += 1
            return None
        if issubclass(kind, self.numpy):
            text = one_encoding(str(obj))
            times = self.times(text)
            if times:
                self.add(steps, short(text), times)
            return None
        if kind is _errors.Link:
            return self.of_link(obj.error)
        if issubclass(kind, BaseException):
            return self.of_error(obj)
        if not isinstance(getattr(kind, "_member_map_", None), dict):
            for base in (str, bytes, bytearray):
                if issubclass(kind, base):
                    whole: Any = base.__getitem__(obj, slice(None))
                    return self.text(whole if base is str else bytes(whole), steps, rows)
        shape = self.shape(obj)
        if isinstance(shape, (Text, Line)):
            if "not consumed" in shape.text and shape.text[:1] == "<":
                self.skipped += 1
                return None
            if HIDDEN in shape.text:
                self.skipped += 1
                if shape.text == HIDDEN:
                    return None
            text = shape.text if rows is None else shape.text[rows[0] : rows[1]]
            times = self.times(text)
            if times:
                self.add(steps, short(text), times)
            return None
        return self.children(obj, shape, steps, rows)

    def run(self, root: Any, rows: Range | None) -> None:
        steps: list[Step] = []
        try:
            first = self.visit(root, steps, rows)
        except Exception:
            first = None
            self.skipped += 1
        walks = [first] if first is not None else []
        within = [id(root)]
        while walks:
            try:
                step, value = next(walks[-1])
            except StopIteration:
                walks.pop()
                within.pop()
                if steps:
                    steps.pop()
                continue
            except Exception:
                self.skipped += 1
                walks.pop()
                within.pop()
                if steps:
                    steps.pop()
                continue
            if self.peek and (self.total or self.keys):
                return
            if self.values >= MAX_VALUES:
                self.stopped = f"stopped after {counted(self.values, 'values')}"
                return
            steps.append(step)
            deeper = None
            if id(value) not in within or type(value) in SCALARS:
                try:
                    deeper = self.visit(value, steps)
                except Exception:
                    self.skipped += 1
            if deeper is not None and len(walks) >= MAX_DEPTH:
                self.stopped = f"did not go deeper than {MAX_DEPTH} levels"
                deeper = None
            if deeper is None:
                steps.pop()
            else:
                walks.append(deeper)
                within.append(id(value))

    # --- The answer ---

    def texts(
        self, wanted: str, base: str, examples: bool, guide: bool, hint: str, refused: bool
    ) -> Callable[[int], str]:
        """A function that writes the answer with the first n places listed."""
        shown = repr(one_encoding(wanted)) if len(wanted) <= 60 else repr(wanted[:60]) + "..."
        least = "at least " if self.stopped or self.skipped else ""
        head = f"{least}{matches(self.total)} for {shown} in {counted(self.values, 'values')}"
        limits = [self.stopped] if self.stopped else []
        if self.skipped:
            limits.append(f"{counted(self.skipped, 'values')} hidden or unreadable")
        if limits:
            head += f"; SEARCH LIMITED: {', '.join(limits)}"
        if refused:
            head += "; some long JSON was searched as plain text"
        if self.keys:
            places = ", ".join(repr(route(base, steps)) for steps in self.key_places)
            head += f"\n  also {least}{matches(self.keys)} in keys"
            head += f", such as {places}" if examples else ""
        lines = []
        for match in self.found:
            times = f" ({match.size} matches)" if match.size > 1 else ""
            lines.append(f"  {route(base, match.steps) or 'here'}: {match.text}{times}")
        # after[n] is what all matches from place n on have in common.
        after = [self.rest]
        for match in reversed(self.found):
            last = after[-1]
            after.append(list(match.steps) if last is None else shared(last, match.steps))
        after.reverse()

        def write(n: int) -> str:
            left = self.total - sum(match.size for match in self.found[:n])
            text = "\n".join([head, *lines[:n]])
            if left:
                more = f", {self.go_on(n, after[n], base)}" if guide else ""
                text += f"\n  <{left} of {self.total} matches omitted{more}>"
            if hint and (left or self.stopped):
                text += f"\n{hint}"
            return text

        return write

    def go_on(self, n: int, common: list[Step] | None, base: str) -> str:
        """Where to repeat the search to see the matches from place ``n`` on."""
        first = self.found[n].steps if n < len(self.found) else self.rest
        if n and first is not None and common is not None and len(common) < len(first):
            _, position, stop, bracket = first[len(common)]
            start = self.found[0].steps
            if bracket and (
                len(start) <= len(common)
                or start[: len(common)] != common
                or start[len(common)][1] < position
            ):
                span = f"[{position}:{stop}]" if bracket == "[" else f"{{{position}:{stop}}}"
                where = at(route(base, common, final=False), span)
                return f"repeat the find with focus={where!r}"
        return "narrow the find with focus, or raise the budget"


def short(text: str) -> str:
    cut = text if len(text) <= WHOLE else f"{text[:WHOLE]}...+{len(text) - WHOLE}"
    return cut.replace("\n", "\\n")


def matches(n: int) -> str:
    return f"{n} match" if n == 1 else f"{n} matches"


def shared(first: list[Step], second: list[Step]) -> list[Step]:
    n = 0
    while n < len(first) and n < len(second) and first[n] == second[n]:
        n += 1
    return first[:n]


def route(base: str, steps: list[Step], final: bool = True) -> str:
    path = base
    for step, *_ in steps:
        path = at(path, step) if step[0] == "[" else join(path, step)
    return at(path, "") if final else path


def search(session: Any, obj: Any, path: str, rows: Range | None, wanted: str, custom: Any) -> str:
    """Matches for ``wanted``, as many as fit in the session's budget."""
    run = Search(wanted, describe, custom, session.budget * 16 + 200, session.json)
    run.run(obj, rows)
    bare = ""  # The caller's hint, but no match.
    tries = [(hint, True) for hint in dict.fromkeys((session.hint, ""))]
    if run.keys:
        tries = [(hint, examples) for hint, _ in tries for examples in (True, False)]
    for hint, examples in tries:
        write = run.texts(wanted, path, examples, session.guide, hint, session.json_refused)
        low, high = -1, len(run.found)
        best = ""
        while low < high:
            middle = (low + high + 1) // 2
            text = write(middle)
            if session.count(text) <= session.budget:
                low, best = middle, text
            else:
                high = middle - 1
        if low == 0 and hint and run.found:  # Matches come first, if they fit without it.
            bare = bare or best
        elif low == 0 and bare:
            return bare
        elif low >= 0:
            return best
    least = "at least " if run.stopped or run.skipped else ""
    for text in (f"<{least}{matches(run.total)}, not shown: budget too small>", "<omitted>", "..."):
        if session.count(text) <= session.budget:
            return text
    return ""
