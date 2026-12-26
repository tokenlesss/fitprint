"""What looks like a credential, and hiding it. What is hidden always says ``<hidden>``.

A safety net: it goes by names and by the form of addresses, so it can miss a secret.
"""

from __future__ import annotations

TYPE_CHECKING = False
if TYPE_CHECKING:
    import re
    from typing import Any

HIDDEN = "<hidden>"
_ENDS = tuple(
    """password passwd passphrase pwd secret secretkey apikey privatekey accesskey accesskeyid
    secretaccesskey secretvalue token""".split()
)
# Tokens that are places in a list, or parts of a text.
_TOKENS = tuple(
    "next page continuation cursor sync eos bos pad unk sep cls mask start end stop special".split()
)
_HEADERS = ("authorization", "cookie", "auth")
_QUERY = ("key", "sig", "signature", "auth", "code", "credential", "sid", "sessionid")
_known: dict[str, bool] = {}
_patterns: tuple[re.Pattern[str], ...] = ()


def secret_name(name: object) -> bool:
    """Whether a field with this name holds a secret, going by the name alone."""
    if type(name) is not str:
        return False
    found = _known.get(name)
    if found is None:
        low = name.lower().replace("_", "").replace("-", "")
        found = low.endswith(_ENDS)
        if found and low.endswith("token"):
            found = not low[:-5].endswith(_TOKENS)
        if len(_known) < 10_000:
            _known[name] = found
    return found


def _compiled() -> tuple[re.Pattern[str], ...]:
    global _patterns
    if not _patterns:
        import re  # Here, so that importing the package stays quick.

        # A quote ends an address, unless it is inside a word.
        inside = r"""'(?=[\w%])"""
        _patterns = (
            re.compile(rf"""(://)((?:[^\s/?#'"<>]|{inside})+)@"""),
            re.compile(r"""(?:[?&]|&amp;)([\w.%$\[\]-]{1,80})="""),
            re.compile(rf"""(?:[^\s&#'"<>]|{inside})*[^\s&#'"<>)\],;]"""),
            re.compile(
                r"""(?<![\w-])(?:(\w{1,80})\s?=\s?|b?['"]([\w-]{1,80})['"](?::\s?|,\s))(?=b?['"])"""
            ),
            re.compile(r"""b?(?:'(?:[^'\\]|\\.)+'|"(?:[^"\\]|\\.)+")""", re.DOTALL),
        )
    return _patterns


def _hide(text: str, name: re.Pattern[str], value: re.Pattern[str], secret: Any) -> str:
    """Hide each value that follows the name of a secret. Names inside other values count."""
    parts: list[str] = []
    done = at = 0
    while found := name.search(text, at):
        at = found.end()
        if secret(found) and (match := value.match(text, at)):
            parts += (text[done:at], HIDDEN)
            done = at = match.end()
    return "".join([*parts, text[done:]]) if parts else text


def without_user(text: str) -> str:
    """The text, with the user and password of the addresses in it hidden."""
    if "://" not in text or "@" not in text:
        return text

    def hide(match: re.Match[str]) -> str:
        info = match[2]
        if info == "git" or info.endswith((":***", ":[secure]", HIDDEN)):
            return match[0]  # Not a secret, or hidden by the library already.
        return f"{match[1]}{HIDDEN}@"

    return _compiled()[0].sub(hide, text)


def _in_query(found: re.Match[str]) -> bool:
    low = found[1].lower().replace("_", "").replace("-", "")
    return secret_name(found[1]) or low.endswith(_QUERY)


def _in_repr(found: re.Match[str]) -> bool:
    if found[1]:
        return secret_name(found[1])
    return secret_name(found[2]) or found[2].lower().endswith(_HEADERS)


def clean(text: str) -> str:
    """Also hides values in the query of an address that go by the name of a secret.

    The address can lack its start, as in "Max retries exceeded with url: /items?token=...".
    """
    text = without_user(text)
    if "=" not in text or ("?" not in text and "&" not in text):
        return text
    _, name, value, *_ = _compiled()
    return _hide(text, name, value, _in_query)


def scrub(text: str) -> str:
    """For reprs and lines of code: also hides ``password='...'`` and ``'Cookie': '...'``."""
    text = clean(text)
    if "'" not in text and '"' not in text:
        return text
    *_, name, value = _compiled()
    return _hide(text, name, value, _in_repr)
