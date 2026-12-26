"""Counts which features this program uses, if the person turned usage counts on.

Off is the normal case, and costs one look for a file in each program. Only when that file
is there is ``_usage`` loaded, which asks again before it stores anything. Each feature is
stored once, the first time it is used, so later calls cost next to nothing. A program that
runs for long looks once a day whether a report is due.
"""

from __future__ import annotations

import os
from collections.abc import Callable

_on: bool | None = None  # None: not looked yet.
_used: dict[str, object] = {}
_daily: Callable[[], bool] | None = None  # Only there while counts are on.


def note(name: str) -> None:
    """Count a name from ``_usage.COUNTS``. Never raises."""
    if _on is False or (name in _used and not (_daily and _daily())):
        return
    try:
        if not (_on or _start()):
            return
        if name in _used:  # A day has passed.
            from . import _usage

            _usage.send_if_due()
            return
        # One thread wins. Not a lock, which could stay locked for ever in a forked process.
        mine = object()
        if _used.setdefault(name, mine) is mine:
            from . import _usage

            _usage.count({name: 1})
    except Exception:
        pass


def _start() -> bool:
    global _on, _daily
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    on = os.path.exists(os.path.join(base, "fitprint", "usage", "agreed"))
    _on = on
    if on:
        from . import _usage

        _daily = _usage.daily
        _usage.send_if_due()
    return on
