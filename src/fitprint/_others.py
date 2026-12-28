"""Objects of popular libraries whose own repr says too little, too much, or gives away secrets.

A handler is chosen by the package that defines the type, so nothing is imported. Handlers only
read what is in memory: no query, no request, no reading of a stream, and nothing is created in
the object. If one fails, for example with another version of the library, the object is shown
in the general way, except where that could give away a secret.
"""

from __future__ import annotations

from ._errors import printed
from ._secrets import HIDDEN, clean
from ._shapes import (
    MISSING,
    WEB,
    Line,
    Map,
    Seq,
    Text,
    _body,
    _hidden,
    _instance_dict,
    _record,
    attributes,
    counted,
    custom_repr,
    from_dict,
    one_encoding,
    safe_repr,
    type_name,
)

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any

    Shape = Seq | Map | Text | Line | None

SECRET_VALUE = Line(HIDDEN)
SECRET = ("auth", "cookie", "token", "secret", "key", "passw", "credential", "session", "signature")
URLS = ("location", "referer", "origin", "content-location")


def other(obj: Any, kind: type) -> Shape:
    for base in kind.__mro__:
        module = getattr(base, "__module__", None)
        if type(module) is not str:
            continue
        handler = HANDLERS.get(module.partition(".")[0])
        if handler:
            try:
                shape = handler(obj, kind, base)
            except Exception:
                shape = None
                if module.partition(".")[0] in WEB:
                    return Text(f"<{type_name(kind)}, not shown: it can hold secrets>")
            if shape is not None:
                return shape
    if type(getattr(kind, "__attrs_attrs__", None)) is not type(None):
        return _attrs(obj, kind)
    state = _instance_dict(obj).get("_sa_instance_state")
    if state is not None and type(state).__module__.startswith("sqlalchemy."):
        return _orm(obj, kind, state)
    return None


# --- The web: credentials are in headers, cookies, addresses and settings --------


def bare_url(url: str) -> tuple[str, bool]:
    """An address without its user, password, query and fragment, and whether it had a query."""
    bare, mark, _ = url.partition("#")[0].partition("?")
    scheme, colon, rest = bare.partition("://")
    host, slash, path = rest.partition("/")
    return f"{scheme}{colon}{host.rpartition('@')[2]}{slash}{path}" if colon else bare, bool(mark)


def _url(url: Any) -> Any:
    bare, query = bare_url(str(url))
    return Line(f"{safe_repr(bare)} <url query not shown>") if query else bare


def _text(value: Any) -> str:
    return value.decode("latin-1") if isinstance(value, bytes) else str(value)


def _headers(headers: Any, name: str = "") -> Map:
    shown: dict[str, Any] = {}
    for key, value in headers.items():
        low = _text(key).lower()
        if any(word in low for word in SECRET):
            shown[_text(key)] = SECRET_VALUE
        else:
            shown[_text(key)] = _url(_text(value)) if low in URLS else value
    return from_dict(name or type_name(type(headers)), shown)


def _cookies(jar: Any, kind: type) -> Map:
    names = [str(cookie.name) for cookie in getattr(jar, "jar", jar)]
    return from_dict(type_name(kind), dict.fromkeys(names, SECRET_VALUE))


def _request(obj: Any, kind: type, method: Any, url: Any, body: Any, headers: Any) -> Map:
    fields: dict[str, Any] = {"method": method, "url": _url(url)}
    fields["headers"] = _Shown(_headers(headers or {}, "headers"))
    if body is not None:
        fields["body"] = body
    return _record(type_name(kind), fields)


class _Shown:
    """Carries a shape that is ready to be shown."""

    __slots__ = ("shape",)

    def __init__(self, shape: Seq | Map | Text) -> None:
        self.shape = shape


def _own(obj: Any, kind: type, base: type) -> Shape:
    return obj.shape if kind is _Shown else None


def _requests(obj: Any, kind: type, base: type) -> Shape:
    name = base.__name__
    if name == "CaseInsensitiveDict":
        return _headers(obj)
    if name == "RequestsCookieJar":
        return _cookies(obj, kind)
    if name in ("PreparedRequest", "Request"):
        body = obj.body if name == "PreparedRequest" else None
        if body is not None and not isinstance(body, (str, bytes)):
            body = Line(f"<{type_name(type(body))}, not read>")
        shape = _request(obj, kind, obj.method, obj.url, body, obj.headers)
        if name == "Request":
            shape.note = "auth, cookies, params, data and files not shown"
        return shape
    if name == "Session":
        fields: dict[str, Any] = {"headers": _Shown(_headers(obj.headers, "headers"))}
        fields["auth"] = SECRET_VALUE if obj.auth else None
        fields["cookies"] = obj.cookies
        fields["params"] = SECRET_VALUE if obj.params else {}
        fields["proxies"] = {key: _url(value) for key, value in obj.proxies.items()}
        for key in ("verify", "stream", "trust_env", "max_redirects"):
            fields[key] = getattr(obj, key)
        return _record(type_name(kind), fields, "cert, hooks and adapters not shown")
    if name.startswith("HTTP") and name.endswith("Auth"):
        return Text(f"<{type_name(kind)}, not shown: it holds a password>")
    return None


def _httpx(obj: Any, kind: type, base: type) -> Shape:
    name = base.__name__
    if name == "Headers":
        return _headers(obj)
    if name == "Cookies":
        return _cookies(obj, kind)
    if name == "URL":
        bare, query = bare_url(str(obj))
        return Text(f"URL({safe_repr(bare)}{', <query not shown>' if query else ''})")
    if name == "QueryParams":
        return from_dict(type_name(kind), dict.fromkeys(obj.keys(), SECRET_VALUE))
    if name == "Request":
        content = _instance_dict(obj).get("_content")  # The public name can raise or read.
        return _request(obj, kind, obj.method, obj.url, content or None, obj.headers)
    if name == "BaseClient":
        fields: dict[str, Any] = {"base_url": obj.base_url, "headers": obj.headers}
        fields["auth"] = SECRET_VALUE if obj.auth else None
        fields["cookies"] = obj.cookies
        fields["follow_redirects"] = obj.follow_redirects
        return _record(type_name(kind), fields, "other settings not shown")
    if name.endswith("Auth"):
        return Text(f"<{type_name(kind)}, not shown: it holds a password>")
    return None


def _urllib(obj: Any, kind: type, base: type) -> Shape:
    if base.__name__ != "Request" or base.__module__ != "urllib.request":
        return None
    data = obj.data
    if data is not None and not isinstance(data, bytes):
        data = Line(f"<{type_name(type(data))}, not read>")
    headers = {**obj.headers, **obj.unredirected_hdrs}
    return _request(obj, kind, obj.get_method(), obj.full_url, data, headers)


def _aiohttp(obj: Any, kind: type, base: type) -> Shape:
    if base.__name__ != "ClientResponse":
        return None
    media = str(obj.headers.get("Content-Type", ""))
    fields: dict[str, Any] = {"status": obj.status, "url": _url(obj.url), "type": media}
    content = _instance_dict(obj).get("_body")
    fields["body"] = Line("<not read yet>") if content is None else _body(content, media)
    return _record(type_name(kind), fields, f"{counted(len(obj.headers), 'headers')} not shown")


def _multidict(obj: Any, kind: type, base: type) -> Shape:
    if "MultiDict" not in base.__name__:
        return None
    values: dict[str, Any] = {}
    for key, value in obj.items():
        values.setdefault(str(key), []).append(value)
    return _headers({k: v[0] if len(v) == 1 else v for k, v in values.items()}, type_name(kind))


def _http(obj: Any, kind: type, base: type) -> Shape:
    if base.__module__ == "http.cookiejar" and base.__name__ == "CookieJar":
        return _cookies(obj, kind)
    if base.__module__ == "http.cookiejar" and base.__name__ == "Cookie":
        return Text(f"<Cookie {obj.name}, value hidden>")
    if base.__module__ == "http.client" and base.__name__ == "HTTPResponse":
        return Text(f"<{type_name(kind)}, status {obj.status}, body not read>")
    return None


# --- Databases ------------------------------------------------------------------


def _names(names: Any) -> str:
    texts = [safe_repr(name)[:60] for name in names]
    more = f" and {len(texts) - 20} more" if len(texts) > 20 else ""
    return ", ".join(texts[:20]) + more


def _sqlite(obj: Any, kind: type, base: type) -> Shape:
    if base.__name__ == "Row":
        names, values = obj.keys(), tuple(obj)
        if len(set(names)) == len(names):
            return _record(type_name(kind), dict(zip(names, values, strict=True)))
        return Seq(type_name(kind), len(values), values.__getitem__, "()")
    if base.__name__ == "Cursor":
        columns = obj.description
        if columns:
            return Text(
                f"<{type_name(kind)}, not consumed, columns {_names(c[0] for c in columns)}>"
            )
    return None


def _sqlalchemy(obj: Any, kind: type, base: type) -> Shape:
    name = base.__name__
    if name == "URL":
        return Text(f"{type_name(kind)}({clean(safe_repr(obj.render_as_string()))})")
    if name == "Row":
        names = obj._fields
        if len(set(names)) == len(names):
            return _record(type_name(kind), dict(zip(names, tuple(obj), strict=True)))
        return None
    if name == "Result":
        return Text(f"<{type_name(kind)}, not consumed, columns {_names(obj.keys())}>")
    if name == "Session":
        return _session(obj, kind)
    if name == "AsyncSession":
        return _record(type_name(kind), {"sync_session": obj.sync_session})
    # The SQL, made without a connection. Values stay out of it: they are parameters.
    if name in ("Select", "CompoundSelect", "Insert", "Update", "Delete", "Query"):
        return Text(f"<{type_name(kind)}, not run> {one_encoding(str(obj))}")
    return None


def _session(obj: Any, kind: type) -> Map:
    """What a session holds. Only the names of loaded classes: there can be many objects."""
    loaded: dict[str, int] = {}
    for state in obj.identity_map.all_states():
        name = type_name(state.class_)
        loaded[name] = loaded.get(name, 0) + 1
    fields = {"bind": obj.bind, "in_transaction": obj.in_transaction(), "loaded": loaded}
    fields.update(new=list(obj.new), changed=list(obj.dirty), deleted=list(obj.deleted))
    return _record(type_name(kind), fields)


def _orm(obj: Any, kind: type, state: Any) -> Shape:
    """A mapped object. What is not loaded stays so: reading it would run a query."""
    if custom_repr(kind):
        return None
    values = attributes(obj)
    known = list(dict.keys(state.manager))
    fields = {key: values[key] for key in known if key in values}
    fields.update((k, v) for k, v in values.items() if not k.startswith("_"))
    fields.update((key, Line("<not loaded>")) for key in known if key not in values)
    return _record(type_name(kind), fields)


# --- Data -----------------------------------------------------------------------


def _attrs(obj: Any, kind: type) -> Shape:
    code = getattr(kind.__repr__, "__code__", None)
    if "attrs generated" not in getattr(code, "co_filename", ""):
        return None  # A hand-written __repr__ is the author's choice of what to show.
    values = attributes(obj)
    shown: dict[str, Any] = {}
    hidden = 0
    for field in kind.__attrs_attrs__:  # type: ignore[attr-defined]
        if field.repr is False:
            hidden += 1
        elif field.name not in values:
            shown[field.name] = Line("<not set>")
        elif field.repr is True:
            shown[field.name] = values[field.name]
        else:
            shown[field.name] = Line(one_encoding(str(field.repr(values[field.name]))))
    return _record(type_name(kind), shown, _hidden(hidden, "repr=False"))


def _pandas_more(obj: Any, kind: type, base: type) -> Shape:
    if base.__name__ in ("DataFrameGroupBy", "SeriesGroupBy"):
        fields = {"keys": obj.keys, "obj": obj.obj}
        return _record(type_name(kind), fields, "groups not computed")
    if base.__name__ in ("Interval", "Period"):
        return Text(str(obj))
    return None


def _polars_more(obj: Any, kind: type, base: type) -> Shape:
    return Text(f"<{type_name(kind)}, not collected>") if base.__name__ == "LazyFrame" else None


def _xarray(obj: Any, kind: type, base: type) -> Shape:
    """Dimensions and variables. Values only if they are in memory already."""

    def about(variable: Any) -> Line:
        return Line(f"{variable.dtype} ({', '.join(map(str, variable.dims))})")

    def named(names: list[Any]) -> _Shown:
        lines = {name: about(obj.variables[name]) for name in names}
        shape = from_dict("dict", lines)
        shape.find = lambda key: obj[key] if key in lines else MISSING
        return _Shown(shape)

    if base.__name__ == "Dataset":
        coords = set(obj.coords)
        fields: dict[str, Any] = {"sizes": dict(obj.sizes)}
        fields["data_vars"] = named([name for name in obj.variables if name not in coords])
        fields["coords"] = named([name for name in obj.variables if name in coords])
        fields["attrs"] = dict(obj.attrs)
        return _record(type_name(kind), fields)
    if base.__name__ == "DataArray":
        variable = obj.variable
        data = variable._data
        fields = {"name": obj.name, "sizes": dict(obj.sizes), "dtype": Line(str(variable.dtype))}
        fields["coords"] = {name: about(c.variable) for name, c in obj.coords.items()}
        loaded = type(data).__module__.partition(".")[0] == "numpy"
        fields["values"] = data if loaded else Line("<not loaded>")
        fields["attrs"] = dict(obj.attrs)
        return _record(type_name(kind), fields)
    return None


def _networkx(obj: Any, kind: type, base: type) -> Shape:
    if base.__name__ != "Graph":
        return None
    # obj.nodes, obj.adj and obj.number_of_edges() would do, but store something in the graph.
    edges = loops = 0
    for node, near in obj._adj.items():
        several = obj.is_multigraph()
        edges += sum(map(len, near.values())) if several else len(near)
        if node in near:
            loops += len(near[node]) if several else 1
    if not obj.is_directed():
        edges = (edges + loops) // 2
    size = f"{counted(len(obj._node), 'nodes')}, {counted(edges, 'edges')}"
    fields = {"size": Line(size), "nodes": obj._node, "adj": obj._adj, "graph": obj.graph}
    return _record(type_name(kind), fields)


def _element(obj: Any, kind: type, base: type) -> Shape:
    """An XML or HTML element, from the standard library or lxml."""
    if base.__name__ in ("ElementTree", "_ElementTree"):
        root = obj.getroot()
        return None if root is None else _record(type_name(kind), {"root": root})
    if base.__name__ not in ("Element", "_Element") or type(obj.tag) is not str:
        return None
    fields: dict[str, Any] = {"tag": obj.tag}
    if len(obj.attrib):
        fields["attrib"] = dict(obj.attrib)
    if obj.text and obj.text.strip():
        fields["text"] = obj.text
    if len(obj):
        fields["children"] = _Shown(Seq("list", len(obj), obj.__getitem__))
    if obj.tail and obj.tail.strip():
        fields["tail"] = obj.tail
    return _record(type_name(kind).lstrip("_"), fields)


def _soup(obj: Any, kind: type, base: type) -> Shape:
    """A page or a tag of BeautifulSoup: short ones as HTML, longer ones as a tree."""
    if base.__name__ != "Tag":
        return None
    page = hasattr(obj, "is_xml") and obj.parent is None and obj.name == "[document]"
    if not page:
        size = 0
        for i, item in enumerate(obj.descendants):
            size += len(item) if isinstance(item, str) else len(str(item.attrs)) + 10
            if i == 12 or size > 200:
                break
        else:
            return None  # Its repr, which is the HTML.
    children: list[Any] = []
    for item in obj.contents:
        what = type(item).__name__
        if what == "Comment":
            children.append(f"<!--{item}-->")  # Not to be taken for text of the page.
        elif not isinstance(item, str) or (item.strip() and what != "Doctype"):
            children.append(item)
    fields: dict[str, Any] = {}
    if page:
        title = obj.find("title")
        if title is not None:
            fields["title"] = title.get_text(" ", strip=True)
        tags = sum(not isinstance(item, str) for item in obj.descendants)
        fields["size"] = Line(counted(tags, "tags"))
        fields["text"] = obj.get_text(" ", strip=True)
    else:
        fields["tag"] = obj.name
        if obj.attrs:
            fields["attrs"] = {
                key: " ".join(value) if isinstance(value, list) else value
                for key, value in obj.attrs.items()
            }
    fields["children"] = children
    return _record(type_name(kind), fields)


def _matplotlib(obj: Any, kind: type, base: type) -> Shape:
    """What a chart says and the data in it. Limits and ticks are left out: asking for them
    can change the chart."""
    name = base.__name__

    def label(artist: Any) -> dict[str, Any]:
        text = str(artist.get_label())
        return {} if text.startswith("_") else {"label": text}

    if name == "Figure":
        wide, high = obj.get_size_inches()
        fields: dict[str, Any] = {"size": Line(f"{wide:g} x {high:g} inches, {obj.dpi:g} dpi")}
        if obj._suptitle is not None:
            fields["title"] = obj._suptitle.get_text()
        return _record(type_name(kind), {**fields, "axes": list(obj.axes)})
    if name == "Line2D":
        x, y = obj.get_xdata(orig=True), obj.get_ydata(orig=True)
        return _record(type_name(kind), {**label(obj), "x": x, "y": y})
    if name == "PathCollection":
        return _record(type_name(kind), {**label(obj), "points": obj.get_offsets()})
    if name == "AxesImage":
        return _record(type_name(kind), {**label(obj), "data": obj.get_array()})
    if name != "_AxesBase":
        return None
    titles = [t.get_text() for t in (obj._left_title, obj.title, obj._right_title)]
    fields = {"title": " | ".join(filter(None, titles))}
    for side, axis in (("x", obj.xaxis), ("y", obj.yaxis)):
        if axis.label.get_text():
            fields[f"{side}label"] = axis.label.get_text()
        if axis.get_scale() != "linear":
            fields[f"{side}scale"] = axis.get_scale()
        names = getattr(axis.units, "_mapping", None)
        if names:
            fields[f"{side}_categories"] = list(names)
    bars = [c for c in obj.containers if type(c).__name__ == "BarContainer"]
    inside = {id(bar) for group in bars for bar in group}
    drawn: dict[str, list[Any]] = {"lines": [], "bars": [], "points": [], "images": []}
    for group in bars:
        flat = getattr(group, "orientation", None) == "horizontal"
        sizes = [bar.get_width() if flat else bar.get_height() for bar in group]
        drawn["bars"].append({**label(group), "sizes": sizes})
    rest: dict[str, int] = {}
    kinds = {"Line2D": "lines", "PathCollection": "points", "AxesImage": "images"}
    for artist in obj.get_children():
        what = type(artist).__name__
        if what in kinds:
            drawn[kinds[what]].append(artist)
        elif what == "Text" and artist.get_text() and artist not in _own_texts(obj):
            drawn.setdefault("texts", []).append(artist.get_text())
        elif what not in ("Text", "Spine", "XAxis", "YAxis") and artist is not obj.patch:
            if id(artist) not in inside:
                rest[what] = rest.get(what, 0) + 1
    fields.update((key, found) for key, found in drawn.items() if found)
    if rest:
        fields["others"] = rest
    return _record(type_name(kind), fields)


def _own_texts(axes: Any) -> tuple[Any, ...]:
    return axes.title, axes._left_title, axes._right_title


def _ast(obj: Any, kind: type, base: type) -> Shape:
    """A node of a syntax tree, without positions, contexts and what is empty."""
    if base.__name__ != "AST":
        return None
    values = attributes(obj)
    shown: dict[str, Any] = {}
    body = values.get("body")
    if isinstance(body, list):
        if "lineno" in values:
            shown["line"] = values["lineno"]
        defines = {n.name: n.lineno for n in body if hasattr(n, "name") and hasattr(n, "lineno")}
        if defines:
            shown["defines"] = _Shown(from_dict("lines of", defines))
    for name in kind._fields:  # type: ignore[attr-defined]
        value = values.get(name)
        empty = value is None and (name != "value" or kind.__name__ != "Constant")
        if name != "ctx" and not empty and value != []:
            shown[name] = value
    shape = _record(type_name(kind), shown)
    find = shape.find

    def every(key: Any) -> Any:
        found = find(key)
        return values.get(key, MISSING) if found is MISSING else found

    shape.find = every
    return shape


def _openpyxl(obj: Any, kind: type, base: type) -> Shape:
    name = base.__name__
    if name == "Workbook":
        return from_dict(type_name(kind), {sheet.title: sheet for sheet in obj._sheets})
    if name == "Worksheet":
        cells = obj._cells  # Not obj.cell() or obj["A1"], which add empty cells.
        rows = max((row for row, _ in dict.keys(cells)), default=0)
        width = max((column for _, column in dict.keys(cells)), default=0)

        def get(i: int) -> list[Any]:
            found = [cells.get((i + 1, column)) for column in range(1, width + 1)]
            return [None if cell is None else cell.value for cell in found]

        info = f"{safe_repr(obj.title)}, {counted(rows, 'rows')} x {counted(width, 'columns')}"
        return Seq(type_name(kind), rows, get, unit="rows", info=info, label=lambda i: i + 1)
    if name == "ReadOnlyWorksheet":
        return Text(f"<{type_name(kind)} {safe_repr(obj.title)}, not read>")
    if name == "Cell":
        return _record(type_name(kind), {"coordinate": obj.coordinate, "value": obj.value})
    return None


# --- The standard library ---------------------------------------------------------


def _subprocess(obj: Any, kind: type, base: type) -> Shape:
    if base.__name__ != "CompletedProcess" or kind.__repr__ is not base.__repr__:
        return None
    # As one text, so that the value after an argument such as '--password' is hidden.
    fields: dict[str, Any] = {"args": _Shown(Text(safe_repr(obj.args)))}
    fields["returncode"] = obj.returncode
    for name in ("stderr", "stdout"):  # What went wrong first. None was not captured.
        value = getattr(obj, name)
        if value is not None:
            fields[name] = printed(value)
    return _record(type_name(kind), fields)


def _argparse(obj: Any, kind: type, base: type) -> Shape:
    if base.__name__ != "Namespace" or kind.__repr__ is not base.__repr__:
        return None
    return _record(type_name(kind), attributes(obj))


def _email(obj: Any, kind: type, base: type) -> Shape:
    """Who, when, what about, and the text. Other headers are counted: there can be dozens."""
    if base.__name__ != "Message" or base.__module__ != "email.message":
        return None
    from email.header import decode_header, make_header

    def plain(value: Any) -> str:
        try:
            return str(make_header(decode_header(str(value))))
        except (LookupError, ValueError):
            return str(value)

    names = ("from", "to", "cc", "date", "subject")
    fields: dict[str, Any] = {}
    others = 0
    for key, value in obj.items():
        if key.lower() in names and key.lower() not in fields:
            fields[key.lower()] = plain(value)
        elif key.lower() not in ("content-type", "mime-version", "content-transfer-encoding"):
            others += 1
    fields = {name: fields[name] for name in names if name in fields}
    fields["type"] = obj.get_content_type()
    file = obj.get_filename()
    if file:
        fields["filename"] = file
    if obj.is_multipart():
        fields["parts"] = list(obj.get_payload())
    else:
        body = obj.get_payload(decode=True)
        if isinstance(body, bytes) and obj.get_content_maintype() == "text":
            body = body.decode(obj.get_content_charset() or "utf-8", "replace")
        fields["body"] = body
    note = f"{counted(others, 'other headers')} not shown" if others else ""
    return _record(type_name(kind), fields, note)


def _archive(obj: Any, kind: type, base: type) -> Shape:
    """The files in a zip or tar archive, as far as its list was read."""
    if base.__name__ == "ZipFile":
        files = [{"name": f.filename, "size": f.file_size} for f in obj.filelist]
        return _record(type_name(kind), {"filename": obj.filename, "files": files})
    if base.__name__ == "TarFile":
        fields: dict[str, Any] = {"filename": obj.name}
        fields["files"] = [{"name": f.name, "size": f.size} for f in obj.members]
        loaded = obj._loaded or obj.mode != "r"
        return _record(
            type_name(kind), fields, "" if loaded else "list of files not read to its end"
        )
    return None


HANDLERS: dict[str, Callable[[Any, type, type], Shape]] = {
    "fitprint": _own,
    "subprocess": _subprocess,
    "argparse": _argparse,
    "email": _email,
    "zipfile": _archive,
    "tarfile": _archive,
    "requests": _requests,
    "httpx": _httpx,
    "urllib": _urllib,
    "http": _http,
    "aiohttp": _aiohttp,
    "multidict": _multidict,
    "sqlite3": _sqlite,
    "sqlalchemy": _sqlalchemy,
    "pandas": _pandas_more,
    "polars": _polars_more,
    "xarray": _xarray,
    "networkx": _networkx,
    "xml": _element,
    "lxml": _element,
    "openpyxl": _openpyxl,
    "bs4": _soup,
    "matplotlib": _matplotlib,
    "ast": _ast,
    "_ast": _ast,
}
