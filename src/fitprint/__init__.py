"""A tidy way to print any Python object within a token limit.

>>> from fitprint import show
>>> show(list(range(1000)), budget=60)
"""

from __future__ import annotations

from ._path import FocusError
from ._render import register, show
from ._tokens import estimate_tokens

TYPE_CHECKING = False
if TYPE_CHECKING:
    from ._tools import Results

__all__ = ["FocusError", "Results", "estimate_tokens", "register", "show"]
__version__ = "0.1.0"


def __getattr__(name: str) -> object:
    if name == "Results":  # Loaded on first use, to keep the import light.
        from ._tools import Results

        return Results
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
