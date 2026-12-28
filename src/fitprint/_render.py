"""show(): render within limits, and search for the loosest limits that fit."""

from __future__ import annotations

from . import _errors
from ._json import MAX_JSON, STEP, looks_like_json, parse_json
from ._kinds import Kind, key_text, keys_of, kind_of, listed
from ._note import note
from ._path import FocusError, at, is_name, join, key_step, parse
from ._search import search as find_text
from ._shapes import (
    MISSING,
    Column,
    Line,
    Map,
    Seq,
    Table,
    Text,
    attributes,
    counted,
    custom_repr,
    describe,
    guard,
    one_encoding,
    safe_repr,
    step_for,
    type_name,
)
from ._tokens import estimate_tokens

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence
    from typing import Any, TypeVar

    from ._lines import Lines

    Range = tuple[int, int]
    Node = str | list[str]  # One line, or a block whose first line is its header.
    Hook = Callable[[Any, int], str]
    F = TypeVar("F", bound=Hook)

INF = float("inf")
LEAST_LINES = 12  # Text with fewer lines than this is shown as one string.
WIDTH = 88
# Each step loosens all three limits: items per container, characters per string, depth.
# The first step is for tight budgets: one key (a third of an item, see mapping()) and a
# marker for the rest, so that there is still a path to follow.
ITEMS: list[float] = [1 / 3, 1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 96]
CHARS = [8, 16, 24, 32, 48, 64, 96, 128, 192, 256, 384, 512, 768, 1024]
DEPTH = [1, 1, 2, 2, 3, 3, 4, 4, 5, 6, 7, 8, 10, 12]
while len(ITEMS) < 46:
    ITEMS.append(ITEMS[-2] * 2)
    CHARS.append(CHARS[-2] * 2)
    DEPTH.append(min(DEPTH[-1] + 4, 40))
# How many names of keys to give for parts that are left out.
NAMES: list[float] = [0, 1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256, 384, 512, INF]
PLAIN = ("", "list", "tuple", "set", "dict")
NUMBERS = (int, float, bool, complex, type(None))

_registry: dict[type, Hook] = {}


def register(kind: type) -> Callable[[F], F]:
    """Say how to show a type you do not own.

    >>> @register(Fraction)
    ... def _(value, budget):
    ...     return f"{value.numerator}/{value.denominator}"

    The function gets the object and a token budget, and returns text. It covers
    subclasses, and wins over ``__agent_repr__`` and the built-in handling.
    """
    if not isinstance(kind, type):
        raise TypeError("register() takes a type: @register(MyType)")

    note("own_types")

    def add(function: F) -> F:
        _registry[kind] = function
        return function

    return add


def _find_hook(kind: type) -> Hook | None:
    if _registry:
        for base in kind.__mro__:
            if base in _registry:
                return _registry[base]
    for base in kind.__mro__:
        if "__agent_repr__" in base.__dict__:
            return getattr(kind, "__agent_repr__", None)
    return None


class _TooBig(Exception):
    """This attempt is certain not to fit, so stop early."""


class _Session:
    """What one call to show() works out once and reuses in every attempt."""

    def __init__(self, count: Callable[[str], int], budget: int, hints: bool | str = True) -> None:
        self.count = count
        self.budget = budget
        self.guide = hints is True  # Say how to see what is left out, with focus and find.
        self.hint = one_encoding(hints) if isinstance(hints, str) else ""  # The caller's own.
        self.whole: set[str] = set()  # Texts that leave nothing out.
        self.shapes: dict[int, tuple[Any, Seq | Map | Text | Line]] = {}
        self.hooks: dict[tuple[int, int], tuple[Any, str | None]] = {}
        self.chains: dict[int, tuple[Any, list[_errors.Link]]] = {}
        self.messages: dict[int, tuple[BaseException, str]] = {}
        self.details: dict[int, tuple[Any, dict[str, Any]]] = {}
        self.frames: dict[int, tuple[Any, list[_errors.Frame]]] = {}
        self.plains: dict[int, tuple[Any, str]] = {}
        self.logs: dict[tuple[int, int, int], tuple[str, Lines | None]] = {}
        self.kinds: dict[int, tuple[Seq, Kind]] = {}
        self.jsons: dict[str | bytes, Any] = {}
        self.json_room = MAX_JSON
        self.json_refused = False  # Some text was too long to parse.

    def json(self, text: Any) -> Any:
        """The dict or list that a str or bytes holds as JSON, or None. The same one each time."""
        plain: Any = _plain(text)
        if type(plain) is bytearray:
            plain = bytes(plain)
        if not looks_like_json(plain):
            return None
        if plain not in self.jsons:
            if len(plain) > self.json_room:
                self.json_refused = True
                return None
            self.json_room -= len(plain)
            self.jsons[plain] = parse_json(plain)
        return self.jsons[plain]

    def lines(self, text: str, start: int, stop: int) -> Lines | None:
        """The lines of a log or other long text, or None to show it as one string."""
        key = (id(text), start, stop)
        if key not in self.logs:
            found = None
            if text.count("\n", start, stop) >= LEAST_LINES - 1:
                from ._lines import Lines  # Here, because re is slow to import.

                found = Lines(text, start, stop)
            self.logs[key] = (text, found if found and found.useful() else None)
        return self.logs[key][1]

    # Each cache keeps the object too, so that its id cannot be reused.
    def shape(self, obj: Any) -> Seq | Map | Text | Line:
        known = self.shapes.get(id(obj))
        if known is None:
            known = self.shapes[id(obj)] = (obj, describe(obj))
        return known[1]

    def kind(self, shape: Seq) -> Kind:
        """What the items are."""
        known = self.kinds.get(id(shape))
        if known is None:
            known = self.kinds[id(shape)] = (shape, kind_of(shape, _find_hook))
        return known[1]

    def plain(self, text: Any) -> str:
        """A str subclass as a plain str, the same one each time."""
        return self.plains.setdefault(id(text), (text, str.__getitem__(text, slice(None))))[1]

    def chain(self, error: BaseException) -> list[_errors.Link]:
        known = self.chains.get(id(error))
        if known is None:
            known = self.chains[id(error)] = (error, _errors.chain(error))
        return known[1]

    def message(self, error: BaseException) -> str:
        known = self.messages.get(id(error))
        if known is None:
            known = self.messages[id(error)] = (error, _errors.message(error))
        return known[1]

    def details_of(self, error: BaseException) -> dict[str, Any]:
        known = self.details.get(id(error))
        if known is None:
            known = self.details[id(error)] = (error, _errors.details(error))
        return known[1]

    def frames_of(self, error: BaseException) -> list[_errors.Frame]:
        known = self.frames.get(id(error))
        if known is None:
            known = self.frames[id(error)] = (error, _errors.frames(error))
        return known[1]

    def hook(self, obj: Any, budget: int) -> str | None:
        """Text from ``register`` or ``__agent_repr__``; None to use the default."""
        function = _find_hook(type(obj))
        if function is None:
            return None
        key = (id(obj), budget)
        if key not in self.hooks:
            try:
                text = function(obj, budget)
                self.hooks[key] = (obj, one_encoding(text) if isinstance(text, str) else None)
            except Exception:
                self.hooks[key] = (obj, None)
        return self.hooks[key][1]


class _Attempt:
    """One rendering, with fixed limits."""

    def __init__(
        self, session: _Session, items: float, chars: float, depth: float, names: float = 0
    ) -> None:
        self.session = session
        self.items = items
        self.chars = chars
        self.depth = depth
        self.names = names
        self.told: set[str] = set()  # Said once is enough.
        self.room = session.budget * 16 + 200  # Characters. Past this, give up early.
        self.compact = False  # Inside a table row, everything goes on one line.
        self.cut: list[str] = []  # Paths of parts cut in compact form.
        self.complete = True  # Nothing was left out.
        self.open: dict[int, str] = {}  # Containers being rendered, to spot cycles.

    # --- Omissions ---

    def omit(self, omitted: int, total: int, unit: str, path: str, tail: str = "") -> str:
        self.complete = False
        path = at(path, "")
        if self.compact:
            self.cut.append(path)
            return f"...+{omitted}"
        self.spend(len(path) + len(tail) + 30)
        where = ""
        if self.session.guide:
            where = f", focus={path!r}" if path else ", raise the budget to see more"
        return f"<{omitted} of {counted(total, unit)} omitted{where}{tail}>"

    def tell(self, text: str) -> str:
        """What a part that is left out holds, as the end of its marker."""
        if not text or self.compact or text in self.told:
            return ""
        self.told.add(text)
        return f": {text}"

    def spend(self, size: int) -> None:
        self.room -= size
        if self.room < 0:
            raise _TooBig

    # --- Values ---

    def value(
        self,
        obj: Any,
        path: str,
        depth: int,
        rows: Range | None = None,
        cols: Range | None = None,
    ) -> Node:
        try:
            node = self._value(obj, path, depth, rows, cols)
        except _TooBig:
            raise
        except Exception as problem:
            node = (
                f"<{type_name(type(obj))}, not shown: {type_name(type(problem))} while reading it>"
            )
        if type(node) is str:
            self.spend(len(node) if len(node) < 200 else 200)
        return node

    def _value(
        self, obj: Any, path: str, depth: int, rows: Range | None, cols: Range | None
    ) -> Node:
        kind = type(obj)
        if rows is None and cols is None:
            hint = self.session.budget if self.chars == INF else int(max(16, self.chars))
            text = self.session.hook(obj, min(hint, self.session.budget))
            if text is not None:
                if self.session.count(text) > hint:
                    return self.raw(text, "", "chars of custom text", sliceable=False)
                return self.lines(text)
        if kind in NUMBERS or kind is str:
            return self.scalar(obj, kind, path, rows, depth)
        if issubclass(kind, BaseException):
            return self.error(obj, path, depth)
        if kind is _errors.Link:
            return self.link(obj, path, depth, "")
        if issubclass(kind, (int, float, complex, str)):
            if isinstance(getattr(kind, "_member_map_", None), dict):  # An Enum.
                return self.enum(obj, kind)
            base = next(b for b in (bool, int, float, complex, str) if issubclass(kind, b))
            return self.scalar(obj, base, path, rows, depth)
        if issubclass(kind, (bytes, bytearray)):
            data = bytes if issubclass(kind, bytes) else bytearray
            return self.scalar(obj, data, path, rows, depth)
        if isinstance(getattr(kind, "_member_map_", None), dict):
            return self.enum(obj, kind)

        shape = self.session.shape(obj)
        if type(shape) is Line:
            text = shape.text
            if rows:
                text = f"chars {rows[0]}:{rows[1]} of {len(text)}: {text[rows[0] : rows[1]]}"
            return text if not self.compact else text.replace("\n", "\\n")
        if type(shape) is Text:
            return self.raw(shape.text, path, shape.unit, shape.sliceable, rows)

        if id(obj) in self.open:
            above = self.open[id(obj)]
            where = f"{'focus=' if self.session.guide else ''}{above!r}" if above else "the root"
            return f"<cycle: same object as {where}>"
        self.open[id(obj)] = path
        try:
            if type(shape) is Map:
                return self.mapping(shape, path, depth, cols)
            assert type(shape) is Seq
            if shape.table and not self.compact and depth < self.depth and shape.table.columns:
                return self.table(shape.table, path, depth, rows, cols)
            return self.sequence(shape, path, depth, rows)
        finally:
            del self.open[id(obj)]

    def enum(self, obj: Any, kind: type) -> str:
        name = getattr(obj, "_name_", None)
        return f"{type_name(kind)}.{name}" if name else safe_repr(obj)

    def log(self, text: str, lines: Lines, path: str, rows: Range | None) -> Node:
        """Text of many lines: those that matter most, each as a string of its own."""
        total = len(lines.lines)
        lead = f", chars {rows[0]}:{rows[1]} of {len(text)}" if rows else ""
        end = "" if lines.ended or rows else ", no newline at the end"
        block = [f"str{lead}, {counted(total, 'lines')}{end}"]
        picked = lines.pick(max(1, int(min(self.items, total))))
        shown = {lines.kinds[i] for i in picked if lines.kinds[i] != lines.blank}
        starts = lines.starts
        after = 0  # The first line that is not dealt with yet.
        for i in [*picked, total]:
            if i == after + 1 and len(lines.lines[after]) <= 80:  # Shorter than a marker.
                block.append(f"  {self.log_line(lines.lines[after], starts[after], path)}")
            elif i > after:
                span = f"{path}[{starts[after]}:{starts[i]}]"
                tail = lines.about(after, i, shown)
                block.append(f"  {self.omit(i - after, total, 'lines', span, tail)}")
            if i < total:
                block.append(f"  {self.log_line(lines.lines[i], starts[i], path)}")
            after = i + 1
        return block

    def log_line(self, line: str, start: int, path: str) -> str:
        keep = max(int(min(self.chars, len(line))), 40)
        if len(line) <= keep + 40:
            self.spend(len(line))
            return repr(line)
        self.spend(keep)
        span = f"{path}[{start + keep}:{start + len(line)}]"
        return f"{line[:keep]!r} {self.omit(len(line) - keep, len(line), 'chars', span)}"

    def scalar(
        self, obj: Any, base: Any, path: str, rows: Range | None, depth: int | None = None
    ) -> Node:
        """A number, text or bytes. With a ``depth``, JSON that doesn't fit is opened."""
        if base is int:
            if int.bit_length(obj) > 4000:
                bits = int.bit_length(obj)
                return f"<int of {bits} bits, digits not shown>"
        if base is not str and base is not bytes and base is not bytearray:
            text: str = base.__repr__(obj)
            if len(text) <= 40:
                return text
            return str(self.raw(text, path, "digits", False))
        total = base.__len__(obj)
        unit = "chars" if base is str else "bytes"
        start, stop = rows or (0, total)
        size = stop - start
        prefix = f"{unit} {start}:{stop} of {total}: " if rows else ""
        piece = base.__getitem__
        if self.chars == INF and size > self.room:
            raise _TooBig

        def quote(a: int, b: int) -> str:
            part = piece(obj, slice(a, b))
            return repr(str.__str__(part) if base is str else part)

        slack = 6 if self.compact else 40
        if size <= self.chars + slack:
            text = prefix + quote(start, stop)
            self.spend(len(text))
            return text
        held = self.session.json(obj) if depth is not None and rows is None else None
        if held is not None:
            if not self.compact:
                lead = f"JSON in {base.__name__}, {counted(total, unit)}: "
                return _prefixed(lead, self.value(held, path + STEP, depth or 0))
        if base is str and not self.compact:
            whole = obj if type(obj) is str else self.session.plain(obj)
            lines = self.session.lines(whole, start, stop)
            if lines:
                return self.log(whole, lines, path, rows)
        keep = int(self.chars)
        tail = 0 if self.compact else keep // 3
        head = start + keep - tail
        self.spend(keep)
        marker = self.omit(stop - tail - head, total, unit, f"{path}[{head}:{stop - tail}]")
        if self.compact:
            if held is not None:  # What it holds says more than the rest of its characters.
                self.cut[-1] = at(path, "") + STEP
            return quote(start, head) + marker
        return f"{prefix}{quote(start, head)} {marker}" + (
            f" {quote(stop - tail, stop)}" if tail else ""
        )

    def raw(
        self, text: str, path: str, unit: str, sliceable: bool = True, rows: Range | None = None
    ) -> Node:
        """Text shown without quotes: a repr, or what a hook returned."""
        total = len(text)
        start, stop = rows or (0, total)
        prefix = f"{unit} {start}:{stop} of {total}: " if rows else ""
        slack = 6 if self.compact else 40
        if stop - start <= self.chars + slack:
            return self.lines(prefix + text[start:stop])
        keep = int(self.chars)
        tail = 0 if self.compact else keep // 3
        head = start + keep - tail
        where = f"{path}[{head}:{stop - tail}]" if sliceable else path
        marker = self.omit(stop - tail - head, total, unit, where)
        ending = f" {text[stop - tail : stop]}" if tail else ""
        gap = "" if self.compact else " "
        return self.lines(f"{prefix}{text[start:head]}{gap}{marker}{ending}")

    def lines(self, text: str) -> Node:
        self.spend(len(text))
        if self.compact:
            return text.replace("\r", "\\r").replace("\n", "\\n")
        return text.splitlines() if "\n" in text else text

    # --- Containers ---

    def pick(self, start: int, stop: int, cap: float) -> tuple[int, int]:
        """Which positions to leave out: from the first number up to the second."""
        slack = 1 if self.items >= 1 else 0
        cap = max(cap, 1)
        if stop - start <= cap + slack:
            return stop, stop
        tail = int(cap) // 4 or (1 if cap >= 2 else 0)
        return start + int(cap) - tail, stop - tail

    def sequence(self, shape: Seq, path: str, depth: int, rows: Range | None) -> Node:
        total = shape.total
        start, stop = rows or (0, total)
        about = shape.name if shape.name not in PLAIN or rows else ""
        if shape.info:
            about += f" {shape.info}"
        if rows:
            about += f", {shape.unit} {start}:{stop} of {total}:"
        lead = f"{about} " if about else ""
        if start == stop:
            return (
                "set()" if shape.name == "set" and not rows else f"{lead}{shape.open}{shape.close}"
            )
        if depth >= self.depth:
            what = self.tell(self.session.kind(shape).text(self.names)) if self.names else ""
            marker = self.omit(stop - start, total, shape.unit, path, what)
            return f"{lead}{shape.open}{marker}{shape.close}"

        cap = self.items
        first = type(shape.get(start))
        if first in NUMBERS or first.__module__ == "numpy":
            cap *= 3
        gap, resume = self.pick(start, stop, cap)
        parts: list[Node] = []
        longest = 0
        simple = True
        for i in [*range(start, gap), *range(resume, stop)] if cap != INF else range(start, stop):
            item = shape.get(i)
            node = self.value(item, at(path, f"[{i}]"), depth + 1)
            if shape.label is not None:
                node = _prefixed(f"{self.inline(shape.label(i), at(path, f'[{i}]'))}: ", node)
            if type(node) is str:
                longest = max(longest, len(node))
                simple = simple and "<" not in node and type(item) is not dict
            else:
                simple = False
            parts.append(node)
        if gap < resume:
            what = ""
            if self.names and not self.compact and (kind := self.session.kind(shape)).some:
                what = self.tell(kind.text(self.names))  # The items shown don't have every key.
            span = at(path, f"[{gap}:{resume}]")
            marker = self.omit(resume - gap, total, shape.unit, span, what)
            parts.insert(gap - start, marker)
        if all(type(part) is str for part in parts):
            size = sum(map(len, parts))
            if self.compact or size <= WIDTH or (simple and longest <= 60):
                comma = "," if shape.name == "tuple" and len(parts) == 1 else ""
                return f"{lead}{shape.open}{', '.join(parts)}{comma}{shape.close}"  # type: ignore[arg-type]
        header = shape.name or "array"
        if shape.info:
            header += f" {shape.info}"
        header += f", {shape.unit} {start}:{stop} of {total}" if rows else ""
        if not rows and not shape.info:
            header += f", {counted(total, shape.unit)}"
        block = [header]
        for part in parts:
            _add(block, "- " if type(part) is not str or part[:1] != "<" else "", part)
        return block

    def mapping(self, shape: Map, path: str, depth: int, cols: Range | None) -> Node:
        total = shape.total
        start, stop = cols or (0, total)
        unit = "fields" if shape.record else "keys"
        left, right, sep = ("(", ")", "=") if shape.record else ("{", "}", ": ")
        lead = shape.name if shape.name != "dict" or cols else ""
        if cols:
            lead += f", {unit} {start}:{stop} of {total}: "
        elif lead and not shape.record:
            lead += " "
        notes = [f"<{shape.note}>"] if shape.note else []
        if start == stop:
            return f"{lead}{left}{''.join(notes)}{right}"
        if depth >= self.depth:
            what = self.tell(keys_of(shape, start, stop, self.names))
            marker = self.omit(stop - start, total, unit, path, what)
            return f"{lead}{left}{', '.join([marker, *notes])}{right}"

        cap = self.items * 3
        slack = 1 if self.items >= 1 else 0
        gap = stop if stop - start <= cap + slack else start + int(cap)
        keys: list[str] = []
        parts: list[Node] = []
        for i, (key, item) in enumerate(shape.entries(start, gap), start):
            if type(key) is str and is_name(key) and len(key) <= 40:
                keys.append(key)
            else:
                keys.append(self.inline(key, f"{path}{{{i}:{i + 1}}}"))
            parts.append(self.value(item, join(path, step_for(shape, key, i)), depth + 1))
        end = list(notes)
        if gap < stop:
            what = self.tell(keys_of(shape, gap, stop, self.names))
            end.insert(0, self.omit(stop - gap, total, unit, f"{path}{{{gap}:{stop}}}", what))
        if all(type(part) is str for part in parts):
            flat = [f"{key}{sep}{part}" for key, part in zip(keys, parts, strict=True)] + end
            if self.compact or sum(map(len, flat)) <= WIDTH:
                return f"{lead}{left}{', '.join(flat)}{right}"
        header = f"{shape.name}, {counted(total, unit)}"
        if cols:
            header = f"{shape.name}, {unit} {start}:{stop} of {total}"
        block = [header]
        for key, part in zip(keys, parts, strict=True):
            _add(block, f"{key}: ", part)
        for text in end:
            _add(block, "", text)
        return block

    def inline(self, obj: Any, path: str) -> str:
        """A key or a label on one line. ``path`` leads to the entry it belongs to."""
        cuts = len(self.cut)
        before, self.compact = self.compact, True
        try:
            node = self.value(obj, path, max(0, int(min(self.depth, 1e6)) - 2))
        finally:
            self.compact = before
        if len(self.cut) > cuts:
            self.cut[cuts:] = [path]
        return node if type(node) is str else " ".join(node)

    def label(self, key: Any, path: str) -> str:
        """The name of a column or a row. A short tuple, from a MultiIndex, is not cut."""
        if type(key) is tuple and len(key) <= 5:
            text = f"({', '.join(self.inline(part, path) for part in key)})"
            if len(text) <= 60:
                return text
        return self.inline(key, path)

    def table(
        self, table: Table, path: str, depth: int, rows: Range | None, cols: Range | None
    ) -> Node:
        first, last = cols or (0, len(table.columns))
        start, stop = rows or (0, table.rows)
        row_part = f"[{start}:{stop}]" if rows else ""
        col_part = f"{{{first}:{last}}}" if cols else ""

        header = table.header
        if rows:
            header += f"; rows {start}:{stop} of {table.rows}"
        if cols:
            header += f"; {table.unit} {first}:{last} of {len(table.columns)}"
        wide = max(self.items * 3, 4) if self.items >= 1 else 1
        shown = last if last - first <= wide + 1 else first + int(wide)
        names = []
        for j in range(first, shown):
            key, about = table.columns[j]
            plain = is_name(key) and len(key) <= 40
            name = key if plain else self.label(key, f"{path}{{{j}:{j + 1}}}")
            names.append(f"{name} {about}")
            self.spend(len(names[-1]))
        block = [header, f"  {table.unit}: {', '.join(names)}"]
        if shown < last:
            ahead = table.columns[shown : last if self.names == INF else shown + int(self.names)]
            texts = [key_text(key) if type(key) is str else safe_repr(key)[:60] for key, _ in ahead]
            what = self.tell(listed(texts, INF, last - shown)) if texts else ""
            where = f"{path}{row_part}{{{shown}:{last}}}"
            marker = self.omit(last - shown, len(table.columns), table.unit, where, what)
            block.append(f"  {marker}")

        gap, resume = self.pick(start, stop, self.items)
        steps = [
            f".{key}" if is_name(key) else f"[{key!r}]" if type(key) is str else f"{{{j}}}"
            for j, (key, _) in enumerate(table.columns[:shown])
        ]
        body: list[tuple[int, str]] = []
        cuts = len(self.cut)
        for i in (
            [*range(start, gap), *range(resume, stop)] if self.items != INF else range(start, stop)
        ):
            cells = []
            for j in range(first, shown):
                item = table.cell(i, j)
                if item is MISSING:
                    cells.append("-")
                    self.spend(1)
                    continue
                before, self.compact = self.compact, True
                try:
                    cells.append(str(self.value(item, f"{path}[{i}]{steps[j]}", depth + 1)))
                finally:
                    self.compact = before
            line = ", ".join(cells)
            if table.label is not None:
                line = f"{self.label(table.label(i), f'{path}[{i}]')}: {line}"
            more = table.extra(i) if table.extra else 0
            if more:
                self.cut.append(f"{path}[{i}]")
                line += f", ...+{counted(more, 'keys')} not in the schema"
            body.append((i, line))
        numbered = len(self.cut) > cuts and self.session.guide
        text = [f"  [{i}] {line}" if numbered else f"  {line}" for i, line in body]
        if gap < resume:
            span = f"{path}[{gap}:{resume}]"
            tail = ""
            guide = self.session.guide and not cols and self.items >= 2
            if guide and (name := _example(table)):
                tail = f", or one {table.unit[:-1]}: {f'{span}.{name}'!r}"
            marker = self.omit(resume - gap, table.rows, "rows", span + col_part, tail)
            text.insert(gap - start, f"  {marker}")
        return block + text

    # --- Exceptions ---

    def error(self, error: BaseException, path: str, depth: int) -> Node:
        name = type_name(type(error))
        if self.compact or depth >= self.depth:
            text = self.session.message(error)
            return f"{name}({self.scalar(text, str, join(path, '.message'), None)})"
        if id(error) in self.open:
            return f"<cycle: {name} already shown above>"
        self.open[id(error)] = path
        try:
            links = self.session.chain(error)
            if len(links) == 1:
                return self.link(links[0], path, depth, links[0].how)
            block = [f"{name}, last of a chain of {len(links)} exceptions, root cause first"]
            # The root cause and the last one always stay.
            gap, resume = self.pick(0, len(links), max(self.items, 2))
            where = join(path, ".chain")
            own = any(
                not frame.library for link in links for frame in self.session.frames_of(link.error)
            )
            for i, link in enumerate(links):
                if i == gap and gap < resume:
                    marker = self.omit(
                        resume - gap, len(links), "exceptions", f"{where}[{gap}:{resume}]"
                    )
                    _add(block, "", marker)
                if not gap <= i < resume:
                    _add(block, "- ", self.link(link, f"{where}[{i}]", depth, link.how, own))
            return block
        finally:
            del self.open[id(error)]

    def link(self, link: _errors.Link, path: str, depth: int, how: str, own: bool = False) -> Node:
        error = link.error
        name = type_name(type(error))
        if self.compact:
            return self.error(error, path, depth)
        text = self.session.message(error)
        where = join(path, ".message")
        if "\n" in text:
            head: Any = self.scalar(text, str, where, None)
        else:
            head = self.raw(text, where, "chars")
        rest: list[str] = []
        if type(head) is list:  # A message of many lines.
            head, *rest = head
        first = f"{name}: {head}" if text else name
        block = [f"{first} ({how})" if how else first, *rest]

        notes = _errors.notes(error)
        if notes:
            _add(block, "notes: ", self.value(notes, join(path, ".__notes__"), depth + 1))
        for key, value in self.session.details_of(error).items():
            _add(block, f"{key}: ", self.value(value, join(path, f".{key}"), depth + 1))
        self.trace(block, error, join(path, ".frames"), own)
        inside = _errors.members(error)
        if inside:
            where = join(path, ".exceptions")
            gap, resume = self.pick(0, len(inside), self.items)
            block.append(f"  {counted(len(inside), 'exceptions')} inside:")
            for i in [*range(gap), *range(resume, len(inside))]:
                node = self.value(inside[i], f"{where}[{i}]", depth + 1)
                _add(block, "- ", node)
            if gap < resume:
                marker = self.omit(
                    resume - gap, len(inside), "exceptions", f"{where}[{gap}:{resume}]"
                )
                _add(block, "", marker)
        return block

    def trace(self, block: list[str], error: BaseException, path: str, own: bool) -> None:
        frames = self.session.frames_of(error)
        if not frames:
            return
        total = sum(frame.times for frame in frames)
        mine = [frame for frame in reversed(frames) if not frame.library]
        cap = max(self.items, 1)
        shown = [frames[-1]] if frames[-1].library else []
        # Library frames only stand in when there are none of yours in the whole chain.
        rest = mine or ([] if own else list(reversed(frames))[1:])
        shown += rest if len(rest) <= cap else rest[: int(cap)]
        for i, frame in enumerate(shown):
            text = frame.text(max(self.chars, 40))
            if "...+" in text:
                self.cut.append(path)
            self.spend(len(text))
            word = "raised at" if i == 0 else "called from"
            if i == 0 and frame.library and mine:
                word = "raised in a library at"
            block.append(f"  {word} {text}")
        left = total - sum(frame.times for frame in shown)
        if left:
            library = sum(f.times for f in frames if f.library and f not in shown)
            unit = f"frames ({library} from libraries)" if library else "frames"
            block.append(f"  {self.omit(left, total, unit, path)}")


def _prefixed(prefix: str, node: Node) -> Node:
    return prefix + node if type(node) is str else [prefix + node[0], *node[1:]]


def _add(block: list[str], prefix: str, node: Node) -> None:
    """Append a child to a block, indented under its header."""
    if type(node) is str:
        block.append(f"  {prefix}{node}")
        return
    for i, line in enumerate(node):
        block.append(f"  {prefix}{line}" if i == 0 else f"  {line}")


# --- Focus ----------------------------------------------------------------------


def _bounds(span: tuple[int | None, int | None], total: int) -> Range:
    start, stop, _ = slice(*span).indices(total)
    return start, max(start, stop)


def _nearby(shape: Map) -> str:
    keys = [safe_repr(key)[:40] for key, _ in shape.entries(0, 8)]
    more = f" and {shape.total - len(keys)} more" if shape.total > len(keys) else ""
    return f"; there are {', '.join(keys)}{more}" if keys else "; it is empty"


def _example(table: Table) -> str:
    """A key that is easy to write in a path, or nothing."""
    names = [key for key, _ in table.columns]
    if len(names) > 1:
        for name in names[:20]:
            if is_name(name) and len(name) <= 40 and names.count(name) == 1:
                return str(name)
    return ""


def _member(session: _Session, obj: Any, key: str) -> Any:
    """What ``.key`` leads to, or MISSING."""
    if isinstance(obj, (str, bytes, bytearray, BaseException)) or type(obj) is _errors.Link:
        return MISSING
    shape = session.shape(obj)
    found = shape.find(key) if isinstance(shape, Map) else MISSING
    if found is MISSING and not custom_repr(type(obj)):
        found = guard(key, attributes(obj).get(key, MISSING))
    return found


def _column(session: _Session, shape: Seq, rows: Range, keys: list[str], here: str) -> Column:
    """One key of many rows. ``keys`` has more than one for a key inside a key."""
    table = shape.table if shape.table and shape.table.unit == "columns" else None
    get, rest = shape.get, keys
    if table:
        spots = [j for j, (name, _) in enumerate(table.columns) if name == keys[0]]
        if len(spots) != 1:
            names = ", ".join(safe_repr(name)[:40] for name, _ in table.columns[:8])
            raise FocusError(f"{here} has no single column {keys[0][:80]!r}. Columns: {names}")
        rest = keys[1:]

        def get(i: int) -> Any:
            return table.cell(i, spots[0])

    def value(i: int) -> Any:
        try:
            found = get(i)
            for key in rest:
                if found is not MISSING:
                    found = _member(session, found, key)
        except Exception as problem:
            return Line(f"<not shown: {type_name(type(problem))} while reading it>")
        return Line("-") if found is MISSING else found

    def has(i: int) -> bool:
        found = value(i)
        return not (type(found) is Line and found.text == "-")

    start, stop = rows
    if rest and not any(map(has, range(start, stop))) and not any(map(has, range(shape.total))):
        names = ""
        if shape.table:
            names = ". Keys: " + ", ".join(safe_repr(k)[:40] for k, _ in shape.table.columns[:8])
        raise FocusError(f"{here}: no row has {'.'.join(keys)[:80]!r}{names}")
    name = "".join(key_step(key, 0) if len(key) <= 60 else f"[{key!r}]" for key in keys)
    return Column(Seq(name, shape.total, value, unit=shape.unit))


def _resolve(
    session: _Session, obj: Any, focus: str
) -> tuple[Any, str, Range | None, Range | None]:
    """Follow a focus path. Returns the object, its path, and the ranges to show."""
    path = ""
    rows: Range | None = None
    cols: Range | None = None
    many: Seq | None = None  # Set after a range of rows, which can be followed by names.
    names: list[str] = []
    for what, arg in parse(focus):
        if many and not cols and (what == "name" or (what == "item" and type(arg) is str)):
            names.append(arg)
            continue
        if cols is not None or (rows is not None and (what != "keys" or names)):
            raise FocusError(f"focus {focus[:200]!r}: a range has to come last")
        here = f"focus {focus[:200]!r}: " + (f"{path[:200]!r}" if path else "the root")
        kind = type(obj)
        if what == "json":
            text = issubclass(kind, (str, bytes, bytearray))
            held = session.json(obj) if text else None
            if held is None:
                why = ", or is too long to parse" if text and session.json_refused else ""
                raise FocusError(f"{here} is not text that holds a JSON object or list{why}")
            obj = held
            path += STEP
            continue
        if issubclass(kind, (str, bytes, bytearray)) and what in ("slice", "item"):
            size = len(_plain(obj))
            unit = "chars" if issubclass(kind, str) else "bytes"
            if what == "slice":
                rows = _bounds(arg, size)
                continue
            if type(arg) is int and -size <= arg < size:
                rows = (arg % size, arg % size + 1)
                continue
            raise FocusError(f"{here} has {counted(size, unit)}, no [{arg!r}]")
        if kind is _errors.Link:
            obj = obj.error
            kind = type(obj)
        if issubclass(kind, BaseException):
            try:
                if what != "name":
                    raise KeyError
                obj = _errors.find(obj, arg)
            except KeyError:
                raise FocusError(
                    f"{here} is an exception; it has frames, chain, message, args and exceptions"
                ) from None
            path = join(path, f".{arg}")
            continue

        shape = session.shape(obj)
        size = shape.total if isinstance(shape, (Seq, Map)) else 0
        if what == "slice":
            if isinstance(shape, Seq):
                rows = _bounds(arg, size)
                many = shape
                continue
            if isinstance(shape, (Text, Line)):
                rows = _bounds(arg, len(shape.text))
                continue
            raise FocusError(f"{here} has keys, so use {{a:b}} rather than [a:b]")
        if what == "keys":
            if isinstance(shape, Map):
                cols = _bounds(arg, size)
                continue
            if isinstance(shape, Seq) and shape.table:
                cols = _bounds(arg, len(shape.table.columns))
                continue
            raise FocusError(f"{here} has no keys or columns")
        if isinstance(shape, Map):
            if what == "nth":
                if not -size <= arg < size:
                    raise FocusError(f"{here} has {size} entries, no {{{arg}}}")
                arg %= size
                key, obj = next(iter(shape.entries(arg, arg + 1)))
                path = join(path, step_for(shape, key, arg))
                continue
            try:
                found = shape.find(arg)
            except TypeError:  # Unhashable.
                found = MISSING
            if found is MISSING and what == "name" and not custom_repr(kind):
                found = guard(arg, attributes(obj).get(arg, MISSING))
            if found is MISSING:
                raise FocusError(f"{here} has no key {safe_repr(arg)[:80]}{_nearby(shape)}")
            obj = found
            path = join(path, f".{arg}" if what == "name" else f"[{arg!r}]")
            continue
        if isinstance(shape, Seq) and what == "item" and type(arg) is int:
            if not -size <= arg < size:
                raise FocusError(f"{here} has {counted(size, shape.unit)}, no [{arg}]")
            obj = shape.get(arg % size)
            path = f"{path}[{arg % size}]"
            continue
        if isinstance(shape, Seq) and shape.table and what in ("name", "nth"):
            columns = [key for key, _ in shape.table.columns]
            if shape.table.column is not None:
                spots = [j for j, key in enumerate(columns) if key == arg]
                j = arg if what == "nth" else spots[0] if len(spots) == 1 else -1
                if 0 <= j < len(columns):
                    obj = shape.table.column(j)
                    path = join(path, f".{arg}" if what == "name" else f"{{{j}}}")
                    continue
            listed = ", ".join(safe_repr(key)[:40] for key in columns[:8])
            name = arg if what == "name" and arg in columns else _example(shape.table)
            both = f", or {f'{path}[0:{min(size, 100)}].{name}'!r} for many" if name else ""
            raise FocusError(
                f"{here} has rows: use {f'{path}[0]'!r} for one row{both}. Keys: {listed}"
            )
        if what == "name":
            found = guard(arg, attributes(obj).get(arg, MISSING))
            if found is not MISSING:
                obj = found
                path = join(path, f".{arg}")
                continue
        size_text = f" with {counted(size, shape.unit)}" if isinstance(shape, Seq) else ""
        hint = ""
        if isinstance(shape, Seq) and what == "name" and size:
            if _member(session, shape.get(0), arg) is not MISSING:
                hint = f"; for that key of many, use {f'{path}[0:{min(size, 100)}].{arg}'!r}"
        if issubclass(kind, (str, bytes, bytearray)) and session.json(obj) is not None:
            hint = f"; it holds JSON, which starts at {path + STEP!r}"
        raise FocusError(
            f"{here} is a {type_name(kind)}{size_text}; {safe_repr(arg)[:80]} is not in it{hint}"
        )
    if names and many and rows:
        here = f"focus {focus[:200]!r}"
        obj = _column(session, many, rows, names, here)
        path += "\0" + obj.seq.name  # The index goes at the NUL: see at().
    return obj, path, rows, cols


def _plain(obj: Any) -> Sequence[Any]:
    """The text or bytes itself, whatever a subclass says about its length."""
    base: Any
    for base in (str, bytes, bytearray):
        if isinstance(obj, base):
            whole: Sequence[Any] = base.__getitem__(obj, slice(None))
            return whole
    raise TypeError


# --- show() ---------------------------------------------------------------------


def show(
    obj: object,
    budget: int = 1000,
    *,
    focus: str | None = None,
    find: str | None = None,
    count: Callable[[str], int] | None = None,
    hints: bool | str = True,
) -> str:
    """Describe ``obj`` in at most ``budget`` tokens, and say what was left out.

    Every omission says how much is missing and gives a ``focus`` path. Pass that
    path back, with the same object, to see the missing part.

    ``find`` searches for a text instead, ignoring case, in all values and keys, or
    only in the part that ``focus`` leads to. The result has the number of matches and
    a focus path to each one that fits, and says so if anything could not be searched.

    ``count`` counts the tokens in a string. The default is an estimate that errs
    high; pass your model's tokenizer to make the budget exact.

    ``hints=False`` leaves out the advice that needs ``focus``, ``find`` or a larger
    budget, for readers who can't call show() themselves. All counts stay. A text, such as
    ``hints="Use LIMIT and OFFSET to see more rows."``, does the same and is the last line
    when something was left out, if the budget has room for it. It counts towards the budget.

    Raises FocusError if ``focus`` does not lead anywhere, and ValueError if
    ``budget`` is not positive or ``find`` is empty. It does not raise because of what ``obj`` is.
    """
    if isinstance(budget, (str, bytes)) or not hasattr(type(budget), "__int__"):
        raise TypeError(f"budget must be a number of tokens, such as 1000, not {_brief(budget)}")
    if budget < 1:
        raise ValueError("budget must be at least 1 token")
    if focus is not None and not isinstance(focus, str):
        one = f"'[{focus}]'" if type(focus) is int else "'orders[10:20]'"
        raise TypeError(f"focus must be a path in a string, such as {one}, not {_brief(focus)}")
    if find is not None and not isinstance(find, str):
        raise TypeError("find must be a string")
    if find == "":
        raise ValueError("find must not be empty")
    if not isinstance(hints, (bool, str)):
        raise TypeError("hints must be True, False or a string")
    note("runs")
    if find:
        note("find")
    if count and count is not estimate_tokens:
        note("own_counter")
    counter = count or estimate_tokens
    session = _Session(counter, int(budget), hints)
    rows: Range | None = None
    cols: Range | None = None
    path = ""
    if focus:
        note("focus")
        try:
            obj, path, rows, cols = _resolve(session, obj, focus)
        except FocusError:
            note("not_found")
            raise
        except Exception as problem:
            raise FocusError(
                f"focus {focus[:200]!r}: {type_name(type(problem))} while following it"
            ) from None

    if find is not None:
        if cols and not isinstance(session.shape(obj), Map):
            raise FocusError(
                f"focus {str(focus)[:200]!r}: find cannot search a range of columns; "
                "use one key, such as [0:100].name"
            )
        return find_text(session, obj, path, rows or cols, find, _find_hook)
    return _fit(session, obj, path, rows, cols)[0]


def _brief(obj: object) -> str:
    text = safe_repr(obj)
    return text if len(text) <= 40 else f"a {type_name(type(obj))}"


def render(
    obj: Any, budget: int, count: Callable[[str], int], hints: bool = True
) -> tuple[str, bool]:
    """What show() returns, and whether that is everything."""
    return _fit(_Session(count, budget, hints), obj, "", None, None)


def _fit(
    session: _Session, obj: Any, path: str, rows: Range | None, cols: Range | None
) -> tuple[str, bool]:
    """The fullest text that fits, and whether nothing was left out."""
    counter, budget = session.count, session.budget
    complete = False

    names: float = 0

    def attempt(items: float, chars: float, depth: float) -> str | None:
        run = _Attempt(session, items, chars, depth, names)
        try:
            node = run.value(obj, path, 0, rows, cols)
        except _TooBig:
            return None
        nonlocal complete
        complete = run.complete
        lines = [node] if type(node) is str else list(node)
        if run.cut:
            see = f"; to see one: focus={run.cut[0]!r}" if session.guide else ""
            lines.append(f"(...+N: N more cut there{see})")
        whole = run.complete and not run.cut
        if session.hint and not whole:
            lines.append(session.hint)
        text = "\n".join(lines)
        if counter(text) > budget:
            return None
        if whole:
            session.whole.add(text)
        return text

    best = attempt(INF, INF, 40)
    if best is not None:
        return best, complete

    # Loosen everything together as far as it fits, then each limit on its own.
    def search(low: int, high: int, limits: Callable[[int], tuple[float, int, int]]) -> int:
        """The highest step that fits, given that ``low`` does (or is -1)."""
        nonlocal best
        while low < high:
            middle = (low + high + 1) // 2
            text = attempt(*limits(middle))
            if text is None:
                high = middle - 1
            else:
                low, best = middle, text
        return low

    top = len(ITEMS) - 1
    level = search(-1, top, lambda k: (ITEMS[k], CHARS[k], DEPTH[k]))
    names = INF
    if level < 0:
        # One item in full can take less than a cut one, which needs a marker.
        text = attempt(1, 64, 1)
        if text is None and session.hint:
            # The object comes before the caller's hint, which is added if there is room.
            hint, session.hint = session.hint, ""
            text = _fit(session, obj, path, rows, cols)[0]
            session.hint = hint
            both = f"{text}\n{hint}"
            if text and text not in session.whole and counter(both) <= budget:
                text = both
        return text or _smallest(session, obj, path, rows, cols), False
    text = attempt(ITEMS[level], CHARS[level], DEPTH[level])
    if text is not None:
        best = text
    else:
        # The names of keys come before more items: without them there is no way to ask.
        floor = min(level, 1)
        low, high = 0, len(NAMES) - 1
        while low < high:
            middle = (low + high + 1) // 2
            names = NAMES[middle]
            text = attempt(ITEMS[floor], CHARS[floor], DEPTH[floor])
            if text is None:
                high = middle - 1
            else:
                low, best = middle, text
        names = NAMES[low]
        if low:
            level = search(floor, level, lambda k: (ITEMS[k], CHARS[k], DEPTH[k]))

    def widen(level: int, depth: int) -> None:
        """More items, then longer texts, as far as they fit."""
        wide = search(level, top, lambda k: (ITEMS[k], CHARS[level], depth))
        items = ITEMS[wide]
        if wide < top and ITEMS[wide + 1] - items > 1:
            items = search(int(items), int(ITEMS[wide + 1]) - 1, lambda n: (n, CHARS[level], depth))
        long = search(level, top, lambda k: (items, CHARS[k], depth))
        if long < top:
            # In steps of an eighth, to use what is left of the budget.
            base, step = CHARS[long], (CHARS[long + 1] - CHARS[long]) // 8 or 1
            search(0, 7, lambda n: (items, base + n * step, depth))

    deep = search(level, top, lambda k: (ITEMS[level], CHARS[level], DEPTH[k]))
    widen(level, DEPTH[deep])
    if best is not None and counter(best) * 2 < budget:
        # Much is left, because what is deeper down doesn't fit in full. Show a little of it.
        before, best = best, None
        level = search(-1, level, lambda k: (ITEMS[k], CHARS[k], DEPTH[top]))
        if level >= 1:
            widen(level, DEPTH[top])
        if level < 1 or best is None or counter(best) <= counter(before):
            best = before
    assert best is not None
    if isinstance(obj, BaseException) and rows is None:
        # A message cut in the middle says less than the message without some frames.
        chain = session.chain(obj)
        said = [session.message(link.error) for link in (chain[0], chain[-1])]
        said = [text for text in said if "\n" not in text and len(text) <= 300]
        if not all(text in best for text in said):
            for text in _small_error(session, obj, path):
                if counter(text) <= budget:
                    if all(part in text for part in said):
                        return text, False
                    break
    # Text of JSON can be longer than all that it holds.
    return best, bool(session.jsons) and best in session.whole


def _small_error(session: _Session, error: Any, path: str) -> Iterator[str]:
    """An exception in ever fewer words. The message is what a reader needs most."""
    links = [error] if type(error) is _errors.Link else session.chain(error)
    ends = links if len(links) == 1 else [links[0], links[-1]]

    def cut(text: str, limit: float) -> str:
        text = text.replace("\r", "\\r").replace("\n", "\\n")
        return text if len(text) <= limit + 8 else f"{text[: int(limit)]}...+{len(text) - limit}"

    def marker(what: str) -> str:
        see = f", focus={join(path, '.chain' if len(links) > 1 else '.frames')!r}"
        return f"<{what}more omitted{see if session.guide else ''}>"

    def reason(error: BaseException, limit: int) -> Iterator[str]:
        for key, value in session.details_of(error).items():
            if key != "stdout":
                # The end, because the last lines of an error output tend to say what is wrong.
                text = value.strip() if type(value) is str else safe_repr(value)
                gone = len(text) - limit
                tail = f"<{gone} chars omitted> {text[gone:]}" if gone > 25 else text
                yield f"  {key}: {cut(tail, INF)}"

    def lines(kept: list[_errors.Link], limit: int, end: int, frame: bool) -> Iterator[str]:
        for link in kept:
            text = session.message(link.error)
            name = type_name(type(link.error))
            yield f"{name}: {cut(text, limit)}" if text else name
            if end:
                yield from reason(link.error, end)
            frames = session.frames_of(link.error) if frame else []
            if frames:
                mine = [found for found in frames if not found.library]
                yield f"  at {(mine or frames)[-1].text(min(limit, 80))}"
        left = len(links) - len(kept)
        what = f"{left} of {len(links)} exceptions and " if left else ""
        yield marker(what)

    for limit in (1000, 300, 120, 50, 20):
        for end, frame in ((300, True), (100, True), (100, False), (40, False), (0, False)):
            yield "\n".join(lines(ends, limit, end, frame))
        if len(ends) > 1:
            yield "\n".join(lines(ends[:1], limit, 0, False))


def _smallest(
    session: _Session, obj: Any, path: str, rows: Range | None, cols: Range | None
) -> str:
    """For budgets too small for any content: say what it is, and that it is missing."""
    counter, budget = session.count, session.budget
    name = type_name(type(obj))
    size = ""
    texts: list[str] = []
    lead = ""
    plain: tuple[str, ...] = ()
    try:
        if isinstance(obj, (str, bytes, bytearray)):
            length = counted(len(_plain(obj)), "chars" if isinstance(obj, str) else "bytes")
            held = session.json(obj) if rows is None else None
            if held is not None:
                lead = f"JSON in {name}, {length}: "
                plain = (f"<{name}, {length} omitted>", f"<{name} omitted>")
                obj, path, name = held, path + STEP, type_name(type(held))
        if isinstance(obj, (str, bytes, bytearray)):
            size = f", {counted(len(_plain(obj)), 'chars' if isinstance(obj, str) else 'bytes')}"
        elif not isinstance(obj, BaseException):
            shape = session.shape(obj)
            hidden = cols or _find_hook(type(obj))
            if isinstance(shape, Seq):
                size = f", {counted(shape.total, shape.unit)}"
                first, stop = rows or (0, shape.total)
                if first < stop and not hidden:
                    one = f", focus={at(path, f'[{first}]')!r} for one" if session.guide else ""
                    kind = session.kind(shape)
                    texts = [
                        f"<{lead}{name}{size} omitted{one}: {what}>"
                        for limit in (*reversed(NAMES), 0.5)
                        if (what := kind.text(limit))
                    ]
            elif isinstance(shape, Map):
                size = f", {counted(shape.total, 'fields' if shape.record else 'keys')}"
                if not hidden:
                    texts = [
                        f"<{lead}{name}{size} omitted: {what}>"
                        for limit in reversed(NAMES)
                        if (what := keys_of(shape, 0, shape.total, limit))
                    ]
        elif rows is None:
            for text in _small_error(session, obj, path):
                if counter(text) <= budget:
                    return text
    except Exception:
        pass
    for text in (
        *dict.fromkeys(texts),
        f"<{lead}{name}{size}, all omitted: budget too small>",
        f"<{lead}{name}{size} omitted>",
        *plain,
        f"<{name} omitted>",
        "<omitted>",
        "...",
    ):
        if counter(text) <= budget:
            return text
    return ""
