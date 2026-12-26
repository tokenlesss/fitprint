"""Describe any object as one of a few shapes, without changing or consuming it.

Everything here goes through the base types' own methods (``dict.items(obj)``
rather than ``obj.items()``), so odd subclasses cannot run code or change state.
"""

from __future__ import annotations

import sys
from itertools import islice

from ._path import is_name, key_step
from ._secrets import HIDDEN, scrub, secret_name, without_user

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from typing import Any

SCAN_ROWS = 100_000  # Tables up to this many rows get a schema from every row.
STATS_SIZE = 5_000_000  # Arrays and frames up to this many cells get statistics.
MISSING = object()


class Seq:
    """Something with items at positions 0..total-1."""

    __slots__ = ("close", "get", "info", "label", "name", "open", "table", "total", "unit")

    def __init__(
        self,
        name: str,
        total: int,
        get: Callable[[int], Any],
        brackets: str = "[]",
        unit: str = "items",
        info: str = "",
        label: Callable[[int], Any] | None = None,
        table: Table | None = None,
    ) -> None:
        self.name = name  # Always shown in a header; shown inline unless a plain literal.
        self.total = total
        self.get = get
        self.open = brackets[0]
        self.close = brackets[1]
        self.unit = unit
        self.info = info
        self.label = label
        self.table = table


class Map:
    """Something with named entries: a dict, or an object with fields."""

    __slots__ = ("entries", "find", "name", "note", "record", "total")

    def __init__(
        self,
        name: str,
        total: int,
        entries: Callable[[int, int], Iterable[tuple[Any, Any]]],
        find: Callable[[Any], Any],
        record: bool = False,
        note: str = "",
    ) -> None:
        self.name = name
        self.total = total
        self.entries = entries
        self.find = find  # Returns MISSING when there is no such key.
        self.record = record
        self.note = note


class Table:
    """Rows and columns: a list of similar dicts, or a DataFrame."""

    __slots__ = (
        "cell", "column", "columns", "extra", "header", "label", "row", "rows", "unit", "values",
    )  # fmt: skip

    def __init__(
        self,
        header: str,
        rows: int,
        columns: list[tuple[Any, str]],
        cell: Callable[[int, int], Any],
        row: Callable[[int], Any],
        unit: str,
        label: Callable[[int], Any] | None = None,
        extra: Callable[[int], int] | None = None,
        column: Callable[[int], Any] | None = None,
        values: Callable[[int, int, int], list[Any]] | None = None,
    ) -> None:
        self.header = header
        self.rows = rows
        self.columns = columns  # (key, description)
        self.cell = cell
        self.row = row
        self.unit = unit  # What a column is called: "keys" or "columns".
        self.label = label
        self.extra = extra  # Keys in a row that are not in the schema.
        # For columns that are objects of their own: such an object, and values a:b of it.
        self.column = column
        self.values = values


class Text:
    """Something best shown as text that is already written, such as a repr."""

    __slots__ = ("sliceable", "text", "unit")

    def __init__(self, text: str, unit: str = "chars of repr", sliceable: bool = True) -> None:
        self.text = text
        self.unit = unit
        self.sliceable = sliceable


class Line:
    """Text to print as it is, for lines this library writes itself."""

    __slots__ = ("text",)

    def __init__(self, text: str) -> None:
        self.text = text


class Column:
    """One key of many rows: what ``rows[a:b].name`` stands for."""

    __slots__ = ("seq",)

    def __init__(self, seq: Seq) -> None:
        self.seq = seq


class Part:
    """A sub-array, shown without repeating the dtype of the array it is in."""

    __slots__ = ("array",)

    def __init__(self, array: Any) -> None:
        self.array = array


def type_name(kind: type) -> str:
    name: str = type.__dict__["__name__"].__get__(kind)
    return name if len(name) <= 80 else name[:80] + "~"


def counted(number: int, unit: str) -> str:
    """ "1 key", "2 keys"."""
    return f"{number} {unit[:-1] if number == 1 and unit[-1] == 's' else unit}"


def one_encoding(text: str) -> str:
    """Text that can always be encoded: lone surrogates become escapes."""
    try:
        text.encode()
        return text
    except UnicodeEncodeError:
        return text.encode("utf-8", "backslashreplace").decode()


def safe_repr(obj: Any) -> str:
    text = repr(obj)
    if type(obj) is str or type(obj) is bytes:
        return one_encoding(text)
    text = scrub(text)
    if " at 0x" in text:
        import re  # Addresses differ from run to run and tell a reader nothing.

        text = re.sub(r" at 0x[0-9a-fA-F]+", "", text)
    return one_encoding(text)


# --- Containers ---------------------------------------------------------------


def _from_list(name: str, items: Any, base: Any, brackets: str) -> Seq:
    total = base.__len__(items)
    getitem = base.__getitem__

    def get(i: int) -> Any:
        return getitem(items, i)

    table = _dict_table(name, items, base, total) if total >= 3 else None
    return Seq(name, total, get, brackets, table=table)


def _dict_table(name: str, items: Any, base: Any, total: int) -> Table | None:
    getitem = base.__getitem__
    if type(getitem(items, 0)) is not dict:
        return None
    iterate = base.__iter__
    if any(type(row) is not dict for row in iterate(items)):
        return None
    if total <= SCAN_ROWS:
        scanned: Iterable[Any] = iterate(items)
        count, source = total, ""
    else:
        half = SCAN_ROWS // 2
        scanned = getitem(items, slice(0, half)) + getitem(items, slice(total - half, total))
        count = SCAN_ROWS
        source = f"; schema from the first and last {half} rows only"
    signatures: dict[Any, int] = {}
    for row in scanned:
        signature = (tuple(row), tuple(map(type, row.values())))
        signatures[signature] = signatures.get(signature, 0) + 1
        if len(signatures) > 2000:
            return None
    present: dict[str, int] = {}
    kinds: dict[str, dict[str, None]] = {}
    for (keys, types), times in signatures.items():
        for key, kind in zip(keys, types, strict=True):
            if type(key) is not str:
                return None
            present[key] = present.get(key, 0) + times
            kinds.setdefault(key, {})[type_name(kind)] = None
    if not present or sum(present.values()) < 0.6 * count * len(present):
        return None

    columns: list[tuple[Any, str]] = []
    for key, seen in present.items():
        names = sorted(kinds[key], key=lambda k: (k == "NoneType", k))
        text = "/".join(names) if len(names) <= 3 else f"{len(names)} types"
        text = text.replace("NoneType", "None")
        if seen < count:
            text += f" (in {seen} rows)" if not source else f" (in {seen} of {count} rows read)"
        columns.append((key, text))
    order = [key for key, _ in columns]
    known = set(order)

    def cell(i: int, j: int) -> Any:
        return getitem(items, i).get(order[j], MISSING)

    def extra(i: int) -> int:
        return sum(key not in known for key in getitem(items, i))

    return Table(
        f"{name}, {total} dicts as a table{source}",
        total,
        columns,
        cell,
        lambda i: getitem(items, i),
        "keys",
        extra=extra if source else None,
    )


_ORDERED = (str, bytes, int, bool, type(None))


def _set_items(obj: Any, base: Any) -> list[Any]:
    """Set items in an order that does not depend on string hashing, where possible."""
    items = list(base.__iter__(obj))
    kinds = set(map(type, items))
    if len(kinds) == 1 and kinds <= {str, bytes, int}:
        items.sort()
    elif all(k in _ORDERED or k is float or (k is tuple and _plain_tuples(items)) for k in kinds):
        items.sort(key=lambda x: (type_name(type(x)), repr(x)))
    return items


def _plain_tuples(items: list[Any]) -> bool:
    return all(
        type(x) in _ORDERED or type(x) is float
        for item in items
        if type(item) is tuple
        for x in item
    )


def from_dict(name: str, obj: Any, base: Any = dict) -> Map:
    items = base.items
    return Map(
        name,
        dict.__len__(obj),
        lambda a, b: islice(items(obj), a, b),
        # dict.get, because d[key] on a defaultdict would add the key.
        lambda key: dict.get(obj, key, MISSING),
    )


def guard(name: Any, value: Any) -> Any:
    """The value of a field of a class, or a line that says it is hidden."""
    if isinstance(value, (str, bytes)) and value:
        if secret_name(name):
            return Line(HIDDEN)
        if type(value) is str:
            return without_user(value)
    return value


def _record(name: str, fields: dict[str, Any], note: str = "") -> Map:
    fields = {key: guard(key, value) for key, value in fields.items()}
    shape = from_dict(name, fields)
    shape.record = True
    shape.note = note
    return shape


def _hidden(count: int, why: str) -> str:
    return f"{count} field{'s' * (count != 1)} hidden, {why}" if count else ""


# --- Objects ------------------------------------------------------------------


def _instance_dict(obj: Any) -> dict[str, Any]:
    try:
        found = object.__getattribute__(obj, "__dict__")
    except AttributeError:
        return {}
    return found if isinstance(found, dict) else {}


WEB = ("requests", "httpx", "urllib", "http", "aiohttp", "yarl", "multidict")


def sealed(kind: type) -> bool:
    for base in kind.__mro__:
        module = str(base.__module__).partition(".")[0]
        if module in WEB or (module == "pydantic" and base.__name__.startswith("Secret")):
            return True
    return False


def attributes(obj: Any) -> dict[str, Any]:
    """Instance attributes and slots. Properties are left alone: they can run code.

    None for requests, sessions and the like, where they can hold passwords and tokens.
    """
    found: dict[str, Any] = {}
    if sealed(type(obj)):
        return found
    for kind in reversed(type(obj).__mro__):
        slots = kind.__dict__.get("__slots__", ())
        for slot in (slots,) if isinstance(slots, str) else tuple(slots):
            if slot in ("__dict__", "__weakref__"):
                continue
            stored = f"_{kind.__name__.lstrip('_')}{slot}"
            member = kind.__dict__.get(
                stored if slot.startswith("__") and not slot.endswith("__") else slot
            )
            if type(member).__name__ == "member_descriptor":
                try:
                    found[slot] = member.__get__(obj)  # type: ignore[union-attr]
                except AttributeError:
                    pass
    found.update(dict.items(_instance_dict(obj)))
    return found


def custom_repr(kind: Any) -> bool:
    return kind.__repr__ is not object.__repr__


def _dataclass(obj: Any, kind: type) -> Map | None:
    fields = getattr(kind, "__dataclass_fields__", None)
    if type(fields) is not dict:
        return None
    # A hand-written __repr__ is the author's choice of what to show.
    code = getattr(kind.__repr__, "__code__", None)
    file = getattr(code, "co_filename", "").replace("\\", "/").rpartition("/")[2]
    if custom_repr(kind) and file not in ("dataclasses.py", "reprlib.py"):
        return None
    values = attributes(obj)
    shown: dict[str, Any] = {}
    hidden = 0
    for name, field in fields.items():
        if getattr(getattr(field, "_field_type", None), "name", "") != "_FIELD":
            continue
        if not field.repr:
            hidden += 1
        elif name in values:
            shown[name] = values[name]
        else:
            shown[name] = Line("<not set>")
    return _record(type_name(kind), shown, _hidden(hidden, "repr=False"))


def _pydantic(obj: Any, kind: type) -> Map | None:
    module = sys.modules.get("pydantic")
    base = getattr(module, "BaseModel", None)
    if base is None or not issubclass(kind, base):
        return None
    if kind.__repr__ is not base.__repr__ and not kind.__repr__.__module__.startswith("pydantic"):
        return None
    fields = kind.__dict__.get("__pydantic_fields__")
    if fields is None:  # pydantic 1
        fields = getattr(kind, "__fields__", {})
    values = dict(dict.items(_instance_dict(obj)))
    try:
        extra = object.__getattribute__(obj, "__pydantic_extra__")
    except AttributeError:
        extra = None
    if isinstance(extra, dict):
        values.update(extra)
    shown = {}
    for name, value in values.items():
        field = fields.get(name)
        field = getattr(field, "field_info", field)  # pydantic 1 wraps it once more.
        if getattr(field, "repr", True):
            shown[name] = value
    return _record(type_name(kind), shown, _hidden(len(values) - len(shown), "repr=False"))


# --- numpy and pandas, only if something else has already imported them -------


def _array_items(array: Any) -> Callable[[int], Any]:
    if array.ndim > 1:
        return lambda i: Part(array[i])
    return lambda i: array[i]


def _numpy(obj: Any, kind: type) -> Seq | Text | None:
    np = sys.modules.get("numpy")
    if np is None or not hasattr(np, "ndarray"):
        return None
    masked = getattr(np, "ma", None) if "numpy.ma" in sys.modules else None
    if masked and obj is masked.masked:
        return Text("<masked>")
    if issubclass(kind, np.generic):
        return Text(one_encoding(str(obj)))
    if not issubclass(kind, np.ndarray):
        return None
    if obj.ndim == 0:
        return Text(f"{type_name(kind)} {obj.dtype} (): {safe_repr(obj.item())}")
    if kind is np.ndarray and obj.dtype.names and obj.ndim == 1:
        fields = [(name, str(obj.dtype[name])) for name in obj.dtype.names]
        return _frame(
            kind,
            len(obj),
            fields,
            lambda j: obj[fields[j][0]],
            lambda j, a, b: obj[fields[j][0]][a:b].tolist(),
        )
    info = f"{obj.dtype} {tuple(obj.shape)}"
    if masked and issubclass(kind, masked.MaskedArray) and obj.size <= STATS_SIZE:
        info += f", {int(masked.getmaskarray(obj).sum())} masked"
    if kind is np.ndarray and obj.dtype.kind in "iuf" and 8 < obj.size <= STATS_SIZE:
        bad = int(np.isnan(obj).sum()) if obj.dtype.kind == "f" else 0
        if bad < obj.size:
            low, high = (np.nanmin(obj), np.nanmax(obj)) if bad else (obj.min(), obj.max())
            info += f", min {low!s}, max {high!s}"
        if bad:
            info += f", {bad} nan"
    return Seq(type_name(kind), obj.shape[0], _array_items(obj), info=info)


def _pandas(obj: Any, kind: type) -> Seq | Text | None:
    pd = sys.modules.get("pandas")
    if pd is None or not hasattr(pd, "DataFrame"):
        return None
    if issubclass(kind, (pd.Timestamp, pd.Timedelta)):
        return Text(str(obj))
    if issubclass(kind, pd.Index):
        info = f"{obj.dtype}"
        if issubclass(kind, pd.MultiIndex) and any(name is not None for name in obj.names):
            info = f"names {safe_repr(list(obj.names))}"
        return Seq(type_name(kind), len(obj), lambda i: obj[i], info=info)
    frame = issubclass(kind, pd.DataFrame)
    if not frame and not issubclass(kind, pd.Series):
        return None
    index = obj.index
    total = len(index)
    plain = type(index) is pd.RangeIndex and index.start == 0 and index.step == 1
    label = None if plain else (lambda i: index[i])
    about = "" if plain else f", index {type_name(type(index))}"
    if not plain and index.name is not None:
        about += f" {safe_repr(index.name)}"

    if not frame:
        info = f"{obj.dtype}"
        if info == "category":
            info += f", categories: {len(obj.dtype.categories)}"
        if obj.name is not None:
            info += f", name {safe_repr(obj.name)}"
        nulls = int(obj.isna().sum()) if total <= STATS_SIZE else 0
        if nulls:
            info += f", {nulls} null"
        return Seq(
            type_name(kind),
            total,
            lambda i: obj.iloc[i],
            unit="rows",
            info=info + about,
            label=label,
        )

    width = obj.shape[1]
    nulls_by_column = (
        [int(n) for n in obj.isna().sum().tolist()] if total * width <= STATS_SIZE else [0] * width
    )
    if total * width > STATS_SIZE:
        about += "; nulls not counted"
    names = list(obj.columns)
    columns = [
        (name, f"{dtype}" + (f" ({n} null)" if n else ""))
        for name, dtype, n in zip(names, obj.dtypes, nulls_by_column, strict=True)
    ]
    unique = len(set(names)) == width
    cells: dict[tuple[int, int], Any] = {}

    def cell(i: int, j: int) -> Any:
        if (i, j) not in cells:
            cells[i, j] = obj.iat[i, j]
        return cells[i, j]

    def row(i: int) -> Any:
        # Not obj.iloc[i], which would turn 1 into 1.0 next to a float column.
        values = [cell(i, j) for j in range(width)]
        if unique:
            return dict(zip(names, values, strict=True))
        return list(zip(names, values, strict=True))

    header = f"{type_name(kind)}, {counted(total, 'rows')} x {counted(width, 'columns')}{about}"
    table = Table(
        header,
        total,
        columns,
        cell,
        row,
        "columns",
        label,
        column=lambda j: obj.iloc[:, j],
        values=lambda j, a, b: obj.iloc[a:b, j].tolist(),
    )
    return Seq(type_name(kind), total, row, unit="rows", table=table)


def _frame(
    kind: type,
    total: int,
    columns: list[tuple[str, str]],
    column: Callable[[int], Any],
    values: Callable[[int, int, int], list[Any]],
) -> Seq:
    """A table from another library, with columns that have names and types."""
    names = [name for name, _ in columns]
    unique = len(set(names)) == len(names)

    def cell(i: int, j: int) -> Any:
        return values(j, i, i + 1)[0]

    def row(i: int) -> Any:
        pairs = zip(names, [cell(i, j) for j in range(len(names))], strict=True)
        return dict(pairs) if unique else list(pairs)

    name = type_name(kind)
    header = f"{name}, {counted(total, 'rows')} x {counted(len(names), 'columns')}"
    table = Table(header, total, columns, cell, row, "columns", column=column, values=values)
    return Seq(name, total, row, unit="rows", table=table)


def _nulls(count: int) -> str:
    return f" ({count} null)" if count else ""


def _polars(obj: Any, kind: type) -> Seq | None:
    pl = sys.modules.get("polars")
    if pl is None or not hasattr(pl, "DataFrame") or not hasattr(pl, "Series"):
        return None
    if issubclass(kind, pl.Series):
        info = f"{obj.dtype}" + (f", name {safe_repr(obj.name)}" if obj.name else "")
        nulls = obj.null_count()
        info += f", {nulls} null" if nulls else ""
        return Seq(
            type_name(kind), len(obj), lambda i: obj[i : i + 1].to_list()[0], unit="rows", info=info
        )
    if not issubclass(kind, pl.DataFrame):
        return None
    series = obj.get_columns()
    columns = [(s.name, f"{s.dtype}{_nulls(s.null_count())}") for s in series]
    return _frame(
        kind, obj.height, columns, series.__getitem__, lambda j, a, b: series[j][a:b].to_list()
    )


def _pyarrow(obj: Any, kind: type) -> Seq | Text | None:
    pa = sys.modules.get("pyarrow")
    if pa is None or not hasattr(pa, "RecordBatch") or not hasattr(pa, "ChunkedArray"):
        return None
    if issubclass(kind, (pa.Array, pa.ChunkedArray)):
        info = f"{obj.type}" + (f", {obj.null_count} null" if obj.null_count else "")
        return Seq(type_name(kind), len(obj), lambda i: obj[i].as_py(), info=info)
    if not issubclass(kind, (pa.Table, pa.RecordBatch)):
        return None
    arrays = [obj.column(j) for j in range(obj.num_columns)]
    columns = [
        (name, f"{array.type}{_nulls(array.null_count)}")
        for name, array in zip(obj.schema.names, arrays, strict=True)
    ]
    return _frame(
        kind,
        obj.num_rows,
        columns,
        arrays.__getitem__,
        lambda j, a, b: arrays[j].slice(a, b - a).to_pylist(),
    )


# --- Web responses ------------------------------------------------------------


def _response(obj: Any, kind: type) -> Map | None:
    """A response from requests or httpx: status, address, type and body.

    No header but the content type is shown, since headers and cookies hold credentials.
    For the same reason the address goes without its query, fragment, user and password.
    """
    for library in ("requests", "httpx"):
        known = getattr(sys.modules.get(library), "Response", None)
        if isinstance(known, type) and issubclass(kind, known):
            break
    else:
        return None
    headers = obj.headers
    media = str(headers.get("content-type") or "")
    fields: dict[str, Any] = {"status": obj.status_code}
    hidden = [f"{counted(len(headers), 'headers')}"] if headers else []
    try:
        url = str(obj.url or "")
    except RuntimeError:  # An httpx response that was made without a request.
        url = ""
    if url:
        bare = url.partition("#")[0].partition("?")[0]
        scheme, mark, rest = bare.partition("://")
        host, slash, path = rest.partition("/")
        fields["url"] = f"{scheme}{mark}{host.rpartition('@')[2]}{slash}{path}" if mark else bare
        if "?" in url:
            hidden.append("url query")
    fields["type"] = media or None
    content = getattr(obj, "_content", False)  # The public name would read the stream.
    if type(content) is bytes:
        fields["body"] = _body(content, media.lower())
    else:
        fields["body"] = Line("<not read yet>")
    return _record(type_name(kind), fields, f"{' and '.join(hidden)} not shown" if hidden else "")


def _body(content: bytes, media: str) -> Any:
    if "json" in media:
        import json

        try:
            return json.loads(content)
        except (ValueError, RecursionError):
            pass
    charset = media.partition("charset=")[2].partition(";")[0].strip(" \"'")
    try:
        return content.decode(charset or "utf-8")
    except (LookupError, ValueError):
        return content


# --- Dates and ids ------------------------------------------------------------


def _standard(obj: Any, kind: type) -> Text | None:
    """Shorter text than the repr for some standard types. Not for their subclasses."""
    module = kind.__module__
    if module == "datetime":
        if kind.__name__ == "timedelta":
            return Text(repr(obj).removeprefix("datetime."))
        if kind.__name__ in ("datetime", "date", "time"):
            zone = getattr(getattr(obj, "tzinfo", None), "key", None)  # A zoneinfo.ZoneInfo.
            return Text(obj.isoformat() + (f"[{zone}]" if type(zone) is str else ""))
    if module == "uuid" and kind is getattr(sys.modules.get("uuid"), "UUID", None):
        return Text(str(obj))
    return None


# --- Everything ---------------------------------------------------------------


def describe(obj: Any) -> Seq | Map | Text | Line:
    """The shape of ``obj``. Exceptions and plain scalars are handled elsewhere."""
    kind = type(obj)
    if kind is Line:
        return obj  # type: ignore[no-any-return]
    if kind is Column:
        return obj.seq  # type: ignore[no-any-return]
    if kind is Part:
        return Seq("", obj.array.shape[0], _array_items(obj.array))
    name = type_name(kind)
    if issubclass(kind, type):
        return Text(safe_repr(obj))

    if issubclass(kind, dict):
        ordered = sys.modules.get("collections")
        base: type = getattr(ordered, "OrderedDict", dict)
        return from_dict(name, obj, base if issubclass(kind, base) else dict)
    if issubclass(kind, tuple) and kind.__module__.startswith("sqlalchemy."):
        from ._others import other  # Here, because its address and row types are tuples.

        found = other(obj, kind)
        if found is not None:
            return found
    if issubclass(kind, tuple) and type(names := getattr(kind, "_fields", None)) is tuple:
        fields = dict(zip(names, tuple.__iter__(obj), strict=False))
        return _record(name, fields)
    if issubclass(kind, list):
        return _from_list(name, obj, list, "[]")
    if issubclass(kind, tuple):
        return _from_list(name, obj, tuple, "()")
    for base in (set, frozenset):
        if issubclass(kind, base):
            ordered_items = _set_items(obj, base)
            return Seq(name, len(ordered_items), ordered_items.__getitem__, "{}")
    if name == "deque" and kind.__module__ == "collections":
        items = list(obj)
        return Seq(name, len(items), items.__getitem__)
    if kind in (type({}.keys()), type({}.values()), type({}.items())):
        items = list(obj)
        return Seq(name, len(items), items.__getitem__)

    found = _dataclass(obj, kind) or _pydantic(obj, kind)
    if found is not None:
        return found
    special = (
        _standard(obj, kind)
        or _numpy(obj, kind)
        or _pandas(obj, kind)
        or _polars(obj, kind)
        or _pyarrow(obj, kind)
        or _response(obj, kind)
    )
    if special is not None:
        return special
    if kind.__module__ != "builtins":
        from ._others import other  # Here, so that importing the package stays quick.

        found = other(obj, kind)
        if found is not None:
            return found

    if name == "SimpleNamespace" and kind.__module__ == "types":
        return _record("namespace", attributes(obj))
    if name in ("generator", "coroutine", "async_generator") and kind.__module__ == "builtins":
        return Text(f"<{name} {obj.__name__}, not consumed, item count unknown>")
    if not custom_repr(kind):
        if hasattr(kind, "__next__"):
            return Text(f"<{name}, not consumed, item count unknown>")
        found_attributes = attributes(obj)
        public = {
            k: v for k, v in found_attributes.items() if type(k) is str and not k.startswith("_")
        }
        private = len(found_attributes) - len(public)
        note = f"{private} private attribute{'s' * (private != 1)} not shown" if private else ""
        if sealed(kind):
            note = "attributes not shown, they can hold secrets"
        return _record(name, public, note)
    return Text(safe_repr(obj))


def step_for(shape: Map, key: Any, position: int) -> str:
    if shape.record and is_name(key):
        return f".{key}"
    return key_step(key, position)
