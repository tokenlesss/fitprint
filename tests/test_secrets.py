"""Credentials in errors, in fields of classes and in objects of web libraries.

Each is tried on its own and inside other objects, at several budgets, and by asking for it.
"""

import dataclasses
import http.cookies
import sqlite3
import sys
import traceback
import types
from collections import namedtuple

import pytest

from fitprint import FocusError, Results, estimate_tokens, show

PW = "hunter2"
URL = f"https://user:{PW}@example.com/v1/items?api_key={PW}&page=2&token={PW}"
PATHS = """password _password token _token secret api_key _api_key secret_key _secret_key url args
    args[0] message chain chain[0] chain[0].message frames frames[0] exceptions exceptions[0]
    exceptions[0].args __notes__ __notes__[0] __cause__ __cause__.args __context__ {0} {1} {0:9}
    headers headers.Authorization _headers auth _auth _default_auth query _val _url _cache [0:900]
    [1] key _credentials _credentials.secret_key _request_signer cookies _cookies sid sid._value
    sid.value _secret_value key._secret_value key.get_secret_value real_url""".split()


def answers(obj):
    """Everything there is to see of an object, found in every way that is known to us."""
    outs = [show(obj, budget) for budget in (25, 60, 200, 3000)]
    for budget, out in zip((25, 60, 200, 3000), outs, strict=True):
        assert estimate_tokens(out) <= budget
    for wanted in ("a", "user", "=", "'"):
        outs.append(show(obj, 3000, find=wanted))
    for path in PATHS:
        try:
            outs.append(show(obj, 3000, focus=path))
            outs.append(show(obj, 3000, focus=path, find="u"))
        except FocusError as error:
            outs.append(str(error))
    return outs


@dataclasses.dataclass
class Holder:
    inside: object


def hides(obj):
    """No way in shows the secret, or says whether a guess of it is right."""
    outs = answers(obj)
    for wrapped in ([obj], {"a": {"b": [obj, obj]}}, Holder(obj), types.SimpleNamespace(x=obj)):
        outs += [show(wrapped, budget) for budget in (40, 200, 3000)]
        outs.append(show(wrapped, 3000, find="user"))
        for path in ("[0]", "a.b[1]", "a.b[0:2].password", "a.b[0:2].token", "inside", "[0].args"):
            try:
                outs.append(show(wrapped, 3000, focus=path))
            except FocusError as error:
                outs.append(str(error))
    for name in vars(obj) if hasattr(obj, "__dict__") else ():
        try:
            outs.append(show(obj, 3000, focus=name))
        except FocusError:
            pass
    outs.append(Results(budget=3000).tool(lambda: obj)())
    assert [out for out in outs if PW in out] == []
    right, wrong = show(obj, 3000, find=PW), show(obj, 3000, find="hunter3")
    assert right.replace(PW, "") == wrong.replace("hunter3", "")
    assert "SEARCH LIMITED" in right or "hidden" not in outs[3]
    return outs[3]


# --- Errors ---


def test_addresses_in_errors():
    out = hides(ValueError(f"401 Client Error: None for url: {URL}"))
    assert out == (
        "ValueError: 401 Client Error: None for url: "
        "https://<hidden>@example.com/v1/items?api_key=<hidden>&page=2&token=<hidden>"
    )


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        (f"with url: /a?access_token={PW} (Caused by X)", "with url: /a?access_token=<hidden> (Caused by X)"),  # noqa: E501
        (f"(http://u:{PW}@h:80/a?b=1&X-Amz-Signature={PW})", "(http://<hidden>@h:80/a?b=1&X-Amz-Signature=<hidden>)"),
        (f"'postgresql://u:{PW}@h/db?password={PW}', x", "'postgresql://<hidden>@h/db?password=<hidden>', x"),  # noqa: E501
        (f"http://u:it's{PW}@h and redis://:{PW}@h", "http://<hidden>@h and redis://<hidden>@h"),
        (f"https://{PW}@o1.ingest.example/2", "https://<hidden>@o1.ingest.example/2"),
        (f"a?token=x&amp;token={PW}", "a?token=<hidden>&amp;token=<hidden>"),
        (f"/login?next=https://a.example/b?token={PW}", "/login?next=https://a.example/b?token=<hidden>"),
    ],
)  # fmt: skip
def test_what_is_hidden_in_a_message(text, shown):
    assert show(ValueError(text)) == f"ValueError: {shown}"
    hides(ValueError(text))


@pytest.mark.parametrize(
    "text",
    [
        "https://example.com/@user/a?page=2&next_page_token=abc&sort=name",
        "git clone ssh://git@github.com/a/b failed",
        "postgresql://u:***@h/db",
        "expected token = 'x', got password: 5; see me@example.com",
        "('http://a', 'b@c')",
        "is a? b=c & d=e",
    ],
)
def test_the_rest_of_a_message_is_left_alone(text):
    assert show(ValueError(text)) == f"ValueError: {text}"


def failing(url, password=""):
    raise ValueError(f"for url: {url}")


def test_causes_notes_and_lines_of_code():
    try:
        try:
            failing("https://user:hunter2@example.com", password="hunter2")
        except ValueError as error:
            raise RuntimeError(f"gave up on {URL}") from error
    except RuntimeError as error:
        caught = error
    if hasattr(caught, "add_note"):
        caught.add_note(f"tried {URL}")
    out = hides(caught)
    assert out.count("https://<hidden>@example.com") >= 3
    assert "password=<hidden>" in out
    assert PW in "".join(traceback.format_exception(caught))  # The error is unchanged.
    assert URL in caught.args[0]


@pytest.mark.skipif(sys.version_info < (3, 11), reason="exception groups are new in 3.11")
def test_groups():
    group = sys.modules["builtins"].ExceptionGroup(f"for {URL}", [ValueError(URL), OSError(5, URL)])
    assert hides(group).count("<hidden>") >= 6


# --- Fields of classes ---


@dataclasses.dataclass
class Config:
    user: str
    password: str
    apiKey: str
    access_token: bytes
    database: str
    max_tokens: int = 100
    next_page_token: str = "abc"
    secret: str = ""
    token: object = None


def test_dataclass():
    config = Config("ada", PW, PW, PW.encode(), f"postgres://u:{PW}@h/db?sslmode=on")
    out = hides(config)
    assert "password: <hidden>" in out and "apiKey: <hidden>" in out
    assert "access_token: <hidden>" in out
    assert "database: 'postgres://<hidden>@h/db?sslmode=on'" in out
    # What is empty or no text is shown, and so is a token that is only a place in a list.
    assert "max_tokens: 100" in out and "next_page_token: 'abc'" in out
    assert "secret: ''" in out and "token: None" in out


def test_other_classes():
    login = namedtuple("Login", "user password")("u", PW)
    assert hides(login) == "Login(user='u', password=<hidden>)"
    assert hides(types.SimpleNamespace(user="u", password=PW)) == (
        "namespace(user='u', password=<hidden>)"
    )

    class Plain:
        def __init__(self):
            self.user, self.token, self._password = "u", PW, PW

    assert "token=<hidden>" in hides(Plain())

    class Own:
        def __repr__(self):
            return f"Own({{'Authorization': 'Bearer {PW}', 'a': 'b'}}, api_key=\"{PW}\", url={URL})"

    out = hides(Own())
    assert out.startswith("Own({'Authorization': <hidden>, 'a': 'b'}, api_key=<hidden>, url=https")


def test_database_rows():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    row = db.execute("select 'u' as user, ? as password", (PW,)).fetchone()
    assert hides(row) == "Row(user='u', password=<hidden>)"


def test_attrs_and_pydantic():
    attrs, pydantic = pytest.importorskip("attrs"), pytest.importorskip("pydantic")

    @attrs.define
    class A:
        user: str
        api_key: str

    assert hides(A("u", PW)) == "A(user='u', api_key=<hidden>)"

    class P(pydantic.BaseModel):
        user: str
        password: str
        key: pydantic.SecretStr
        dsn: pydantic.PostgresDsn

    out = hides(P(user="u", password=PW, key=PW, dsn=f"postgres://u:{PW}@h/db"))
    assert "password: <hidden>" in out and "key: SecretStr('**********')" in out
    assert "<hidden>@h/db" in out
    hides(pydantic.SecretStr(PW))


def test_a_secret_inside_another_value():
    class Own:
        def __repr__(self):
            return f'Own(body=\'{{"password": "{PW}", "n": 1}}\')'

    assert hides(Own()) == 'Own(body=\'{"password": <hidden>, "n": 1}\')'


def test_plain_data_is_shown():
    data = {"password": PW, "url": URL, "headers": {"Authorization": PW}}
    assert show(data).count(PW) == 5
    assert show([URL]) == f"[{URL!r}]"


# --- Libraries ---


def test_errors_of_web_libraries():
    requests = pytest.importorskip("requests")
    httpx = pytest.importorskip("httpx")
    response = requests.Response()
    response.status_code, response.url = 401, URL
    with pytest.raises(requests.HTTPError) as caught:
        response.raise_for_status()
    assert "<hidden>@example.com" in hides(caught.value)
    response = httpx.Response(401, request=httpx.Request("GET", URL))
    with pytest.raises(httpx.HTTPStatusError) as caught:
        response.raise_for_status()
    assert "api_key=<hidden>" in hides(caught.value)


def test_sqlalchemy_address():
    sa = pytest.importorskip("sqlalchemy")
    url = sa.make_url(f"postgresql://u:{PW}@h/db?password={PW}&sslmode=on")
    assert hides(url) == "URL('postgresql://u:***@h/db?password=<hidden>&sslmode=on')"
    hides(sa.create_engine(f"sqlite:///:memory:?password={PW}"))


def test_aiohttp_yarl_and_multidict():
    aiohttp = pytest.importorskip("aiohttp")
    import multidict
    import yarl

    out = hides(aiohttp.BasicAuth("user", PW))
    assert out == "BasicAuth(login='user', password=<hidden>, encoding='latin1')"
    headers = multidict.CIMultiDict({"Authorization": PW, "Accept": "*/*", "X-Api-Key": PW})
    headers.add("Set-Cookie", f"a={PW}")
    headers.add("Set-Cookie", f"b={PW}")
    out = hides(headers)
    assert "Accept: '*/*'" in out and "Authorization: <hidden>" in out
    assert "Accept: '*/*'" in hides(multidict.CIMultiDictProxy(headers))
    assert hides(yarl.URL(URL)).startswith("URL('https://<hidden>@example.com/v1/items?api_key=<hi")
    hides(yarl.URL(URL).query)
    info = aiohttp.RequestInfo(yarl.URL(URL), "GET", multidict.CIMultiDictProxy(headers))
    hides(info)
    error = aiohttp.ClientResponseError(info, (), status=401, message="no", headers=headers)
    hides(error)


def test_botocore_credentials():
    credentials = pytest.importorskip("botocore.credentials")
    out = hides(credentials.Credentials("AKIA" + PW, PW, PW))
    assert "secret_key" in out and out.count("<hidden>") == 3
    hides(credentials.ReadOnlyCredentials("AKIA" + PW, PW, PW))
    session = pytest.importorskip("botocore.session").Session()
    session.set_credentials("AKIA" + PW, PW, PW)
    hides(session)


def test_cookies():
    cookie = http.cookies.SimpleCookie()
    cookie["sid"] = PW
    hides(cookie)
    hides(cookie["sid"])
