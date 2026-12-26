"""JSON that is held in a text, such as the body of a response."""

from __future__ import annotations

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any

MAX_JSON = 5_000_000  # Characters parsed in one call, all texts together.
MAX_LEVELS = 200  # Nested deeper than this, it stays text. Python's own limit varies by version.
STEP = "{json}"  # The step of a focus path. A key called json is .json, so they can't be mixed up.


def looks_like_json(text: str | bytes) -> bool:
    """Whether it can be an object or a list, going by its two ends."""
    first, last = text[:200].lstrip()[:1], text[-200:].rstrip()[-1:]
    if isinstance(text, bytes):
        first = text[:200].removeprefix(b"\xef\xbb\xbf").lstrip()[:1]
        return (first, last) in ((b"{", b"}"), (b"[", b"]"))
    return (first, last) in (("{", "}"), ("[", "]"))


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    found = dict(pairs)
    if len(found) < len(pairs):
        raise ValueError("the same key twice")  # A dict would leave one out without saying so.
    return found


def parse_json(text: str | bytes) -> Any:
    """The dict or list that the text holds, or None if it isn't JSON of one."""
    import json

    try:
        whole = text.decode("utf-8-sig") if isinstance(text, bytes) else text
        found = json.loads(whole, object_pairs_hook=_object)
    except (ValueError, RecursionError, MemoryError):
        return None
    if type(found) not in (dict, list):
        return None
    level = [found]
    for _ in range(MAX_LEVELS):
        level = [
            item
            for held in level
            for item in (held.values() if type(held) is dict else held)
            if type(item) is dict or type(item) is list
        ]
        if not level:
            return found
    return None
