"""The default token estimate.

It is meant to err high. It is a heuristic, not a bound: see the README for how
it compares with real tokenizers, and pass ``count=`` for an exact budget.
"""

from __future__ import annotations

TYPE_CHECKING = False
if TYPE_CHECKING:
    import re

_pattern: re.Pattern[str] | None = None


def _wide(char: str) -> int:
    """Tokens for one character outside ASCII."""
    if char < "\u0800":  # Accents, Greek, Cyrillic, Hebrew, Arabic.
        return 1
    if char < "\u2000":  # Thai is common enough to be cheap; its neighbours are not.
        return 1 if "\u0e00" <= char <= "\u0e7f" else 3
    if char < "\u2e80":  # Punctuation, symbols, box drawing.
        return 2
    return 1 if char <= "\uffff" else 3  # Chinese, Japanese, Korean; then emoji.


def estimate_tokens(text: str) -> int:
    """Estimate how many LLM tokens ``text`` takes, erring high."""
    global _pattern
    if _pattern is None:
        import re  # Imported here to keep `import fitprint` fast.

        # Groups: a long unbroken run (a hash, a key, base64), letters, digits, blanks,
        # newlines, other ASCII. What is left over is non-ASCII.
        _pattern = re.compile(
            r"((?![0-9]+(?![A-Za-z0-9]))[A-Za-z0-9]{24,})|([A-Z]?[a-z]+|[A-Z]+)|([0-9]+)"
            r"|([ \t]+)|([\r\n]+)|([\x00-\x7f])|[^\x00-\x7f]+"
        )
    total = 0
    for match in _pattern.finditer(text):
        kind = match.lastindex
        size = match.end() - match.start()
        if kind == 1:
            total += (size * 3 + 3) // 4
        elif kind == 2:
            total += 1 if size <= 6 else (size + 3) // 4
        elif kind == 3:
            total += (size + 2) // 3
        elif kind == 4:
            # One blank usually joins the next word, but not the next number.
            if size > 1:
                total += (size + 15) // 16
            else:
                following = text[match.end() : match.end() + 1]
                total += following.isdigit() or not following
        elif kind == 5:
            total += (size + 3) // 4
        elif kind == 6:
            total += 1
        else:
            total += sum(map(_wide, match.group()))
    return total
