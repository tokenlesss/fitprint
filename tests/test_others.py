"""Objects of popular libraries: useful at a small size, without side effects or secrets.

Most need ``uv sync --group libraries``. Those that are not installed are skipped.
"""

import argparse
import ast
import email
import http.cookiejar
import io
import sqlite3
import subprocess
import tarfile
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from email.message import EmailMessage

import pytest

from fitprint import FocusError, estimate_tokens, show

SECRET = "hunter2"
URL = f"https://user:{SECRET}@example.com/v1/items?api_key={SECRET}#x"
HEADERS = {"Accept": "text/plain", "Authorization": f"Bearer {SECRET}", "X-Api-Key": SECRET}
# Ways in, through public and private names.
PATHS = """headers headers.Authorization headers['Authorization'] headers{1:3} headers{1} auth _auth
    cookies cookies.sid cookies._cookies cookies.jar params url full_url _full_url host selector
    _store headers._store headers._headers headers._list password userinfo _uri_reference
    username _state _cookies request.headers data unredirected_hdrs base_url _base_url""".split()


def text(obj, budget=2000, **kwargs):
    out = show(obj, budget, **kwargs)
    assert estimate_tokens(out) <= budget
    return out


def keeps_its_secret(obj):
    outs = [text(obj, budget) for budget in (30, 60, 200, 3000)]
    outs += [text([obj, {"a": obj}]), text(obj, find="Bearer"), text(obj, find="a")]
    for path in PATHS:
        try:
            outs.append(text(obj, focus=path))
        except FocusError as error:
            outs.append(str(error))
    assert [out for out in outs if SECRET in out] == []
    assert "0 matches" in text(obj, find=SECRET)
    return outs[3]


# --- The web ---


def requests_objects(requests):
    session = requests.Session()
    session.headers.update(HEADERS)
    session.auth = ("user", SECRET)
    session.params = {"key": SECRET}
    session.proxies = {"https": f"http://user:{SECRET}@proxy:80"}
    session.cookies.set("sid", SECRET)
    request = requests.Request("POST", URL, headers=HEADERS, params={"k": SECRET})
    return session, request, session.prepare_request(request)


def test_requests():
    requests = pytest.importorskip("requests")
    session, request, prepared = requests_objects(requests)
    out = keeps_its_secret(session)
    assert "Authorization: <hidden>" in out and "auth: <hidden>" in out
    assert "Accept: 'text/plain'" in out and "sid: <hidden>" in out
    assert "http://proxy:80" in out
    assert "method: 'POST'" in keeps_its_secret(request)
    out = keeps_its_secret(prepared)
    assert "url: 'https://example.com/v1/items' <url query not shown>" in out
    assert "Authorization: <hidden>" in keeps_its_secret(prepared.headers)
    assert "sid: <hidden>" in keeps_its_secret(session.cookies)
    assert "password" in keeps_its_secret(requests.auth.HTTPBasicAuth("user", SECRET))
    assert prepared.headers["X-Api-Key"] == SECRET and session.auth[1] == SECRET  # Unchanged.


def test_httpx():
    httpx = pytest.importorskip("httpx")
    client = httpx.Client(headers=HEADERS, auth=("user", SECRET), cookies={"sid": SECRET})
    request = client.build_request("GET", URL)
    out = keeps_its_secret(client)
    assert "auth: <hidden>" in out and "authorization: <hidden>" in out.lower()
    out = keeps_its_secret(request)
    assert "method: 'GET'" in out and "'https://example.com/v1/items' <url query" in out
    keeps_its_secret(request.headers)
    keeps_its_secret(client.cookies)
    keeps_its_secret(httpx.QueryParams({"key": SECRET}))
    keeps_its_secret(httpx.BasicAuth("user", SECRET))
    assert keeps_its_secret(httpx.URL(URL)).startswith("URL('https://example.com/v1/items'")
    stream = httpx.Request("POST", "https://example.com", content=iter([b"x"]))
    text(stream)
    assert list(stream.stream) == [b"x"]


def test_urllib_and_cookiejar():
    request = urllib.request.Request(URL, headers=HEADERS, data=b"body")
    out = keeps_its_secret(request)
    assert "method: 'POST'" in out and "body: b'body'" in out
    keeps_its_secret(http.cookiejar.CookieJar())


def test_a_web_object_that_cannot_be_read_is_not_shown():
    requests = pytest.importorskip("requests")
    session = requests_objects(requests)[0]
    del session.headers
    session.odd = SECRET
    assert text(session) == "<Session, not shown: it can hold secrets>"


# --- Databases ---


def test_sqlite():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("create table t(id, name)")
    db.executemany("insert into t values (?, ?)", [(i, f"n{i}") for i in range(50)])
    cursor = db.execute("select * from t")
    assert text(cursor) == "<Cursor, not consumed, columns 'id', 'name'>"
    rows = cursor.fetchall()
    assert len(rows) == 50
    assert text(rows[0]) == "Row(id=0, name='n0')"
    assert "Row with id, name" in text(rows, 40)
    assert text(rows, focus="[3].name") == "'n3'"
    assert text(rows, focus="[1:3].id") == ".id, items 1:3 of 50: [1, 2]"
    twice = db.execute("select 1, 1").fetchone()
    assert text(twice) == "Row (1, 1)"


def test_sqlalchemy():
    sa = pytest.importorskip("sqlalchemy")
    orm = pytest.importorskip("sqlalchemy.orm")
    base = orm.declarative_base()

    class User(base):
        __tablename__ = "users"
        id = sa.Column(sa.Integer, primary_key=True)
        name = sa.Column(sa.String)
        orders = orm.relationship("Order", back_populates="user")

    class Order(base):
        __tablename__ = "orders"
        id = sa.Column(sa.Integer, primary_key=True)
        user_id = sa.Column(sa.ForeignKey("users.id"))
        user = orm.relationship("User", back_populates="orders")

    engine = sa.create_engine("sqlite://", poolclass=sa.pool.StaticPool)
    base.metadata.create_all(engine)
    session = orm.Session(engine)
    session.add_all([User(name=f"n{i}", orders=[Order(), Order()]) for i in range(5)])
    session.commit()
    queries = []
    sa.event.listen(engine, "before_cursor_execute", lambda *args: queries.append(args[2]))

    user = session.scalars(sa.select(User)).first()
    queries.clear()
    assert text(user) == "User(id=1, name='n0', orders=<not loaded>)"
    assert text(user, focus="orders") == "<not loaded>"
    session.expire(user)
    assert text(user).count("<not loaded>") == 3
    text(user, find="n0")
    query = sa.select(User.id).where(User.name == SECRET)
    assert "SELECT users.id" in text(query) and SECRET not in text(query)
    assert text(session.query(User)).startswith("<Query, not run> SELECT")
    assert queries == []

    assert len(user.orders) == 2  # This does run queries,
    assert "Order(id=1, user_id=1" in text(user)  # and now they are there.

    result = session.execute(sa.select(User.id, User.name))
    out = text(result)
    assert "not consumed, columns 'id', 'name'" in out
    rows = result.all()
    assert len(rows) == 5
    assert text(rows[0]) == "Row(id=1, name='n0')"
    address = sa.engine.make_url(f"postgresql://user:{SECRET}@host/db")
    assert text(address) == "URL('postgresql://user:***@host/db')"


# --- Data ---


def test_attrs():
    attrs = pytest.importorskip("attrs")

    @attrs.define
    class Item:
        id: int
        token: str = attrs.field(default=SECRET, repr=False)
        short: str = attrs.field(default="long", repr=lambda value: value[:2])

    @attrs.define
    class Cart:
        items: list

    @attrs.define(repr=False)
    class Own:
        x: int = 1

        def __repr__(self):
            return "mine"

    assert text(Item(1)) == "Item(id=1, short=lo, <1 field hidden, repr=False>)"
    cart = Cart([Item(i) for i in range(200)])
    assert "focus='items': Item with id, short" in text(cart, 50)
    assert text(cart, focus="items[7].id") == "7"
    assert text(Own()) == "mine"


def test_structured_and_masked_arrays():
    np = pytest.importorskip("numpy")
    array = np.array(
        [(i, "a", 1.5) for i in range(300)], dtype=[("id", "i4"), ("n", "U5"), ("v", "f8")]
    )
    assert "columns id int32, n <U5, v float64>" in text(array, 45)
    assert text(array, focus="[7].id") == "7"
    assert text(array, focus="v").startswith("ndarray float64 (300,)")
    assert "0 rows x 3 columns" in text(array[:0])
    masked = np.ma.array([1, 2, 3], mask=[0, 1, 0])
    assert text(masked) == "MaskedArray int64 (3,), 1 masked [1, <masked>, 3]"


def test_pandas_group_by_and_labels():
    pd = pytest.importorskip("pandas")
    frame = pd.DataFrame({"city": pd.Categorical(["a", "b"] * 50), "n": range(100)})
    out = text(frame.groupby("city", observed=True), 60)
    assert "keys: 'city'" in out and "<groups not computed>" in out
    assert text(frame.city, 60).startswith("Series category, categories: 2, name 'city'")
    assert "2026-01-02" in text(pd.period_range("2026-01-01", periods=3))
    assert "Period(" not in text(pd.period_range("2026-01-01", periods=3))
    index = pd.MultiIndex.from_product([[1, 2], ["x"]], names=["n", "letter"])
    assert text(index).startswith("MultiIndex names ['n', 'letter']")


def test_polars_lazy_frame(monkeypatch):
    pl = pytest.importorskip("polars")
    frame = pl.LazyFrame({"a": [1]})
    monkeypatch.setattr(pl.LazyFrame, "collect", lambda *args, **kw: pytest.fail("collected"))
    assert text(frame) == "<LazyFrame, not collected>"


def test_xarray():
    xr, np = pytest.importorskip("xarray"), pytest.importorskip("numpy")
    data = xr.Dataset(
        {"temp": (("time", "lat"), np.zeros((30, 20)))}, {"time": range(30)}, {"title": "weather"}
    )
    out = text(data, 100)
    assert "sizes: {time: 30, lat: 20}" in out and "temp: float64 (time, lat)" in out
    assert "coords: {time: int64 (time)}" in out and "title: 'weather'" in out
    assert "name: 'temp'" in text(data, focus="data_vars.temp")
    assert text(data.temp, focus="values[0][0]") == "0.0"


def test_networkx():
    nx = pytest.importorskip("networkx")
    graph = nx.path_graph(5000)
    before = set(vars(graph))
    assert "size=5000 nodes, 4999 edges" in text(graph, 60)
    assert text(graph, focus="adj[7]") == "{6: {}, 8: {}}"
    assert set(vars(graph)) == before
    for kind in (nx.Graph, nx.DiGraph, nx.MultiGraph, nx.MultiDiGraph):
        graph = kind([(1, 2), (1, 2), (2, 1), (3, 3), (3, 3)])
        assert f" {graph.number_of_edges()} edge" in text(graph)


def test_elements():
    parsers = [ET.fromstring]
    try:
        import lxml.etree
    except ImportError:
        pass
    else:
        parsers.append(lxml.etree.fromstring)
    source = "<shop>" + "<item id='1'><name>x</name> rest</item>" * 300 + "<!-- c --></shop>"
    for parse in parsers:
        root = parse(source)
        out = text(root, 60)
        assert "'shop'" in out and "focus='children': " in out
        assert "attrib={id: '1'}" in text(root, 200)
        assert text(root, focus="children[299].children[0].text") == "'x'"
        assert text(root, focus="children[0].children[0].tail") == "' rest'"
        assert "tag: 'shop'" in text(
            root.getroottree() if hasattr(root, "getroottree") else ET.ElementTree(root), 90
        )


def test_openpyxl(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["id", "city"])
    for i in range(300):
        sheet.append([i, "Oslo"])
    sheet["D9"] = "far"
    cells = len(sheet._cells)
    assert text(book, 60).startswith(
        "Workbook, 1 key\n  Sheet: Worksheet 'Sheet', 301 rows x 4 columns"
    )
    assert "1: ['id', 'city', None, None]" in text(sheet, 200)
    assert text(sheet, focus="[8]") == "[7, 'Oslo', None, 'far']"
    assert text(sheet["B2"]) == "Cell(coordinate='B2', value='Oslo')"
    assert len(sheet._cells) == cells  # Looking at an empty cell can create it.
    book.save(tmp_path / "a.xlsx")
    reading = openpyxl.load_workbook(tmp_path / "a.xlsx", read_only=True)
    assert text(reading.active) == "<ReadOnlyWorksheet 'Sheet', not read>"
    reading.close()


# --- Pages, charts, sessions and syntax trees ---


def test_beautifulsoup():
    bs4 = pytest.importorskip("bs4")
    rows = "".join(f"<tr id='r{i}'><td>{i}</td><td>Item {i}</td></tr>" for i in range(200))
    source = (
        "<!DOCTYPE html><html><head><title>Shop</title></head><body>\n<!-- note -->"
        f"<table class='a b'>{rows}</table></body></html>"
    )
    soup = bs4.BeautifulSoup(source, "html.parser")
    before = str(soup)
    out = text(soup, 200)
    assert "title: 'Shop'" in out and "size: 605 tags" in out and "text: 'Shop 0 Item 0" in out
    assert "tag: 'table'\n  attrs: {'class': 'a b'}" in text(soup.table, 100)
    row = '<tr id="r7"><td>7</td><td>Item 7</td></tr>'
    assert text(soup.table, focus="children[7]") == row
    assert text(soup.find_all("tr")[7]) == row
    assert "'<!-- note -->'" in text(soup.body, 200)
    assert "Doctype" not in out and str(soup) == before


def test_matplotlib():
    figures = pytest.importorskip("matplotlib.figure")
    figure = figures.Figure()
    left, right = figure.subplots(1, 2)
    left.set(title="Sales", xlabel="day", yscale="log")
    left.scatter([1, 2], [3, 4])
    left.plot([1, 2, 3], [4, 5, 60], label="sales")
    left.text(1, 5, "peak")
    right.bar(["a", "b"], [10, 20], label="cities")
    stale = [axes._stale_viewlims.copy() for axes in figure.axes]
    out = text(figure)
    assert [axes._stale_viewlims for axes in figure.axes] == stale and any(stale[0].values())
    assert "size: 6.4 x 4.8 inches, 100 dpi" in out and "title: 'Sales'" in out
    assert "xlabel: 'day'" in out and "yscale: 'log'" in out and "ylabel" not in out
    assert "label='sales'" in out and "[4, 5, 60]" in out and "texts: ['peak']" in out
    assert "x_categories=['a', 'b']" in out and "label: 'cities'" in out and "10" in out
    assert "axes" in text(figure, 60)
    assert text(figure, focus="axes[0].lines[0].y[2]") == "60"


def test_sqlalchemy_session():
    sa = pytest.importorskip("sqlalchemy")
    orm = pytest.importorskip("sqlalchemy.orm")

    class Thing(orm.declarative_base()):
        __tablename__ = "things"
        id = sa.Column(sa.Integer, primary_key=True)
        name = sa.Column(sa.String)

    engine = sa.create_engine("sqlite://", poolclass=sa.pool.StaticPool)
    Thing.metadata.create_all(engine)
    session = orm.Session(engine)
    session.add_all([Thing(name=f"n{i}") for i in range(5)])
    session.commit()
    things = session.scalars(sa.select(Thing)).all()
    things[0].name = "changed"
    session.add(Thing(name="new"))
    queries = []
    sa.event.listen(engine, "before_cursor_execute", lambda *args: queries.append(args[2]))
    out = text(session)
    assert "bind: Engine(sqlite://)" in out and "loaded: {Thing: 5}" in out
    assert "new: [Thing(name='new', id=<not loaded>)]" in out
    assert "changed: [Thing(" in out and "deleted: []" in out
    assert queries == [] and len(session.new) == 1


def test_syntax_tree():
    source = (
        "import os\n\nclass A(B):\n    def f(self, x=1): return None\n\ndef g(): pass\nx = y = 1\n"
    )
    tree = ast.parse(source)
    out = text(tree)
    assert "defines: lines of {A: 3, g: 6}" in out
    assert "targets=[Name(id='x'), Name(id='y')]" in out
    assert "lineno" not in out and "ctx" not in out and "decorator_list" not in out
    assert "defines" in text(tree, 60)
    assert text(tree, focus="body[1].body[0].body[0].value") == "Constant(value=None)"
    assert text(tree, focus="body[1].lineno") == "3"
    assert text(tree, focus="body[1].decorator_list") == "[]"
    assert "body[2].name: 'g'" in text(tree, find="g")
    assert ast.unparse(tree) == ast.unparse(ast.parse(source))


# --- The standard library ---


def test_finished_command():
    lines = "\n".join(map(str, range(3000)))
    done = subprocess.CompletedProcess(["x", "--password", SECRET], 0, lines, b"careful\n")
    out = text(done, 150)
    assert SECRET not in out and "returncode: 0" in out and "stderr: 'careful\\n'" in out
    assert "stdout: str, 3000 lines" in out
    assert text(done, focus="stdout[0:3]").endswith("'0\\n1'")
    assert "stdout" not in text(subprocess.CompletedProcess("x", 1))


def test_argparse():
    out = text(argparse.Namespace(rows=list(range(900)), api_key=SECRET), 100)
    assert "rows: [0, 1, " in out and "api_key: <hidden>" in out


def test_email():
    message = EmailMessage()
    message["Subject"], message["From"], message["X-Id"] = "Zürich", "a@example.com", "1"
    message.set_content("Hello\n")
    message.add_attachment(b"%PDF", maintype="application", subtype="pdf", filename="r.pdf")
    before = message.as_bytes()
    for mail in (message, email.message_from_bytes(before)):
        out = text(mail)
        assert "subject: 'Zürich'" in out and "body='Hello\\n'" in out
        assert "filename='r.pdf'" in out and "1 other header not shown" in out
        assert "b'%PDF'" in text(mail, focus="parts[1].body")
    assert message.as_bytes() == before


def test_archives():
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for i in range(50):
            archive.writestr(f"d/{i}.txt", "x" * i)
        assert "files: list, 50 dicts as a table" in text(archive, 120)
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as archive:
        archive.addfile(tarfile.TarInfo("a.txt"))
        assert "name: 'a.txt'" in text(archive) and "not read" not in text(archive)


def test_multiindex():
    pd = pytest.importorskip("pandas")
    columns = pd.MultiIndex.from_product([["sum", "mean"], ["price", "tax"]])
    rows = pd.MultiIndex.from_product([["Oslo", "Rome"], range(20)])
    out = text(pd.DataFrame(1.5, index=rows, columns=columns), 200)
    assert "('sum', 'price') float64" in out and "('Oslo', 0): 1.5" in out
