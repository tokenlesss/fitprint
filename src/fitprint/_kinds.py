"""What the items of a collection are, in a few words, for when the items themselves do not fit."""

from __future__ import annotations

from ._path import is_name
from ._shapes import Map, Part, Seq, describe, type_name

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from typing import Any

READ = 1000  # Look at this many items at most,
READ_FIELDS = 20  # and at the fields of this many objects.
MANY_KEYS = 100  # A dict with more keys than this holds data, not named parts.
TYPED = 8  # Up to this many keys are named with their types.


def key_text(key: str) -> str:
    if is_name(key) and len(key) <= 40:
        return key
    return repr(key) if len(key) <= 60 else f"{key[:40]!r}..."


def listed(names: list[str], limit: float, total: int | None = None) -> str:
    """The first names, and how many more there are."""
    total = len(names) if total is None else total
    shown = names if len(names) <= limit else names[: int(limit)]
    more = total - len(shown)
    return ", ".join(shown) + (f" and {more} more" if more else "")


class Kind:
    """The kind of the items, and the names of their keys, fields or columns."""

    __slots__ = ("lead", "names", "note", "some", "typed")

    def __init__(
        self,
        lead: str,
        names: list[str] | None = None,
        typed: list[str] | None = None,
        some: list[str] | None = None,
        note: str = "",
    ) -> None:
        self.lead = lead
        self.names = names or []  # Every item that was read has these,
        self.some = some or []  # and only some have these.
        self.typed = typed
        self.note = note

    def text(self, limit: float) -> str:
        """At most ``limit`` names. Less than one gives only the kind."""
        if not limit or not self.lead:
            return ""
        if limit < 1 or not (self.names or self.some):
            return self.lead.removesuffix(" with") + self.note
        if self.typed and len(self.typed) <= min(limit, TYPED):
            return f"{self.lead} {', '.join(self.typed)}{self.note}"
        parts = []
        if self.names:
            parts.append(f"{self.lead} {listed(self.names, limit)}")
        left = limit - len(self.names)
        if self.some and (left >= 1 or not self.names):
            some = f"in some {listed(self.some, max(left, 1))}"
            parts.append(some if parts else f"{self.lead} different keys, {some}")
        elif self.some:
            parts.append(f"{len(self.some)} more in some")
        return "; ".join(parts) + self.note


def kind_of(shape: Seq, hooked: Callable[[type], Any]) -> Kind:
    """Describe the items of ``shape``. ``hooked`` says if a type has its own way to be shown."""
    try:
        return _kind_of(shape, hooked)
    except Exception:  # An odd object. Then only the number of items is known.
        return Kind("")


def _kind_of(shape: Seq, hooked: Callable[[type], Any]) -> Kind:
    table = shape.table
    if table and table.columns:
        names = [key_text(key) if type(key) is str else repr(key)[:60] for key, _ in table.columns]
        typed = [f"{name} {about}" for name, (_, about) in zip(names, table.columns, strict=True)]
        note = " (not every row read)" if table.extra else ""
        lead = "columns" if table.unit == "columns" else "dicts with"
        return Kind(lead, names, typed, note=note)
    if shape.info or not shape.total:  # An array says what it holds in its own way.
        return Kind("")

    read = min(shape.total, READ)
    items = [shape.get(i) for i in range(read)]
    kinds = list(dict.fromkeys(map(type, items)))
    if Part in kinds:
        return Kind("")
    note = f" (first {read} read)" if read < shape.total else ""
    if len(kinds) > 1:
        return Kind(listed([type_name(kind) for kind in kinds], 4) + note)
    kind = kinds[0]
    if hooked(kind):
        return Kind(type_name(kind) + note)
    if kind is dict:
        always, some = _shared(dict.keys(item) for item in items)
        return Kind("dicts with", always, some=some, note=note)
    first = describe(items[0])
    if not isinstance(first, Map) or not first.record or not first.total:
        return Kind(type_name(kind) + note)
    # A class can fix its fields. Otherwise each object can have others.
    fixed = any(hasattr(kind, name) for name in ("__dataclass_fields__", "_fields"))
    shapes = [first]
    if not fixed:
        shapes += [s for s in map(describe, items[1:READ_FIELDS]) if isinstance(s, Map)]
        if shape.total > READ_FIELDS:
            note = f" (first {READ_FIELDS} read)"
    always, some = _shared([key for key, _ in s.entries(0, s.total)] for s in shapes)
    return Kind(f"{type_name(kind)} with", always, some=some, note=note)


def _shared(rows: Iterable[Iterable[Any]]) -> tuple[list[str], list[str]]:
    """The keys that every row has, and those that only some have. Only keys that are text."""
    times: dict[str, int] = {}
    count = 0
    for keys in rows:
        count += 1
        for key in keys:
            if type(key) is not str:
                return [], []
            times[key] = times.get(key, 0) + 1
            if len(times) > MANY_KEYS:
                return [], []
    always = [key_text(key) for key, seen in times.items() if seen == count]
    return always, [key_text(key) for key, seen in times.items() if seen < count]


def keys_of(shape: Map, start: int, stop: int, limit: float) -> str:
    """The names of the entries start:stop of a dict or an object."""
    if limit < 1 or shape.total > MANY_KEYS:
        return ""
    keys = [key for key, _ in shape.entries(start, stop)]
    if any(type(key) is not str for key in keys):
        return ""
    return listed([key_text(key) for key in keys], limit)
