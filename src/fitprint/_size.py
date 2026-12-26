"""An estimate of the memory that an object holds, for the limit in Results."""

from __future__ import annotations

import sys
from itertools import islice

from ._shapes import attributes

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterable
    from typing import Any

SAMPLE = 200  # Entries looked at in each longer container.
MOST = 20_000  # Objects looked at in all, so that a huge result takes milliseconds.


def estimate_bytes(obj: Any) -> int:
    """Roughly how many bytes ``obj`` and what it refers to take. Never raises.

    Long containers are sampled at even steps. Tables and arrays are asked for their size.
    What is reached twice counts once.
    """
    total = weights = 0.0
    seen: set[int] = set()
    todo: list[tuple[Any, float]] = [(obj, 1.0)]
    while todo and len(seen) < MOST:
        value, weight = todo.pop()
        if id(value) in seen or isinstance(value, type) or callable(value):
            continue
        seen.add(id(value))
        try:
            size, inside, count = _look(value)
        except Exception:
            size, inside, count = 0, (), 0
        total += size * weight
        weights += weight
        step = max(1, -(-count // SAMPLE))
        chosen = list(islice(inside, 0, None, step))
        if chosen:
            todo += [(item, weight * count / len(chosen)) for item in chosen]
    if todo and weights:  # The rest is taken to be like what was seen.
        total += total / weights * sum(weight for _, weight in todo)
    return int(total)


def _look(value: Any) -> tuple[int, Iterable[Any], int]:
    """The size of one object, what it holds, and how many of those."""
    size = _buffers(value)
    if size is not None:
        return size, (), 0
    size = sys.getsizeof(value, 0)
    base: Any  # Its own methods, so that a subclass cannot run code.
    for base in (list, tuple, set, frozenset):
        if isinstance(value, base):
            return size, base.__iter__(value), base.__len__(value)
    if isinstance(value, dict):
        pairs = dict.items(value)
        return size, (part for pair in pairs for part in pair), 2 * len(pairs)
    if isinstance(value, (str, bytes, bytearray, int, float, complex, type(None))):
        return size, (), 0
    held = attributes(value)
    return size, held.values(), len(held)


def _buffers(value: Any) -> int | None:
    """What a table or an array says about its own size."""
    module = type(value).__module__.partition(".")[0]
    if module == "numpy" and hasattr(value, "nbytes"):
        size = int(value.nbytes)
        if value.dtype.hasobject and value.size:
            size += _average(value.flat[:: max(1, value.size // SAMPLE)]) * value.size
        return size
    if module == "polars" and hasattr(value, "estimated_size"):
        return int(value.estimated_size())
    if module == "pyarrow" and hasattr(value, "nbytes"):
        return int(value.nbytes)
    if module == "pandas" and hasattr(value, "memory_usage"):
        table = hasattr(value, "columns")
        used = value.memory_usage(deep=False)
        size = int(used.sum() if table else used)
        for j in range(value.shape[1] if table else 1):
            column = value.iloc[:, j] if table else value
            if column.dtype == object and len(column):
                size += _average(column.iloc[:: max(1, len(column) // SAMPLE)]) * len(column)
        return size
    return None


def _average(values: Iterable[Any]) -> int:
    sizes = [sys.getsizeof(value, 0) for value in values]
    return sum(sizes) // len(sizes) if sizes else 0
