"""Results: tool functions whose results are shown within a budget, and can be reopened."""

from __future__ import annotations

import functools
import inspect
import secrets
import threading
import time
import typing
from typing import TYPE_CHECKING, Any, overload

from ._note import note
from ._path import FocusError
from ._render import render, show
from ._size import estimate_bytes
from ._tokens import estimate_tokens

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine
    from typing import ParamSpec, Protocol, TypeVar

    F = TypeVar("F", bound=Callable[..., Any])
    P = ParamSpec("P")

    class Decorator(Protocol):
        @overload
        def __call__(
            self, function: Callable[P, Coroutine[Any, Any, Any]], /
        ) -> Callable[P, Coroutine[Any, Any, str]]: ...
        @overload
        def __call__(self, function: Callable[P, Any], /) -> Callable[P, str]: ...


class _Look:
    """Notes that ``results.look`` was taken from the object, so the agent can have it."""

    def __init__(self, function: Any) -> None:
        self.function = function
        self.__doc__ = function.__doc__

    def __get__(self, results: Any, kind: Any = None) -> Any:
        if results is None:
            return self.function
        results._has_look = True
        return self.function.__get__(results, kind)


def _noticed(function: F) -> F:
    return _Look(function)  # type: ignore[return-value]


SMALLEST = 100  # Tokens. Below this there is no room for both content and a handle.


class Results:
    """Makes tool functions return their result as text, within a budget.

    >>> results = Results(budget=1000)
    >>> @results.tool
    ... def list_orders(city: str) -> list[dict]: ...

    When something had to be cut, the text ends with a handle, and the result stays in
    memory. Give the agent ``results.look`` as a second tool, to see more of it. The text
    only mentions ``look``, and results are only kept, once ``results.look`` was read from
    this object. If your own function calls it later, pass ``look=True``.

    At most ``max_results`` results are kept, of about ``max_bytes`` bytes together, each
    for ``max_age`` seconds at most. The oldest go first. The size is an estimate, and a
    result that is over ``max_bytes`` on its own isn't kept. Expired results are dropped
    when the ``Results`` is used next, or by ``len(results)``, not by a timer.

    Whoever has a handle can read the whole result it stands for, so a server with several
    users needs one ``Results`` for each of them.
    """

    def __init__(
        self,
        budget: int = 1000,
        *,
        max_results: int = 50,
        max_age: float = 3600,
        max_bytes: int = 100_000_000,
        count: Callable[[str], int] | None = None,
        look: bool = False,
    ) -> None:
        if max_results < 1:
            raise ValueError("max_results must be at least 1")
        if not max_age > 0:
            raise ValueError("max_age must be more than 0 seconds")
        if max_bytes < 1:
            raise ValueError("max_bytes must be at least 1")
        self._budget = _checked(budget)
        self._max_results = max_results
        self._max_age = max_age
        self._max_bytes = max_bytes
        self._count = count or estimate_tokens
        self._has_look = bool(look)
        self._lock = threading.Lock()
        # handle -> (when it expires, estimated bytes, budget, result), oldest first.
        self._kept: dict[str, tuple[float, int, int, Any]] = {}

    def __len__(self) -> int:
        """How many results are kept now."""
        self._drop_old()
        with self._lock:
            return len(self._kept)

    def __bool__(self) -> bool:
        return True

    def clear(self) -> None:
        """Forget all results. Their handles stop working."""
        with self._lock:
            dropped, self._kept = self._kept, {}
        del dropped  # Outside the lock: this can run the results' own __del__.

    @overload
    def tool(
        self, function: Callable[P, Coroutine[Any, Any, Any]], /
    ) -> Callable[P, Coroutine[Any, Any, str]]: ...
    @overload
    def tool(self, function: Callable[P, Any], /) -> Callable[P, str]: ...
    @overload
    def tool(self, /, *, budget: int | None = None) -> Decorator: ...
    def tool(self, function: Any = None, /, *, budget: int | None = None) -> Any:
        """Decorator: the function returns ``show(result)`` instead of the result.

        Works with ``def`` and ``async def``. Name, docstring and parameters stay as they
        are, and the return annotation becomes ``str``. Put it directly above ``def``, under
        the framework's own decorator: the other way round, the framework can keep the
        original function and send the whole result. A string that fits the budget is
        returned as it is. Exceptions pass through.
        """
        size = self._budget if budget is None else _checked(budget)
        if function is None:
            return lambda function: self._wrap(function, size)
        return self._wrap(function, size)

    @_noticed
    def look(self, handle: str, focus: str = "", find: str = "") -> str:
        """See more of an earlier tool result that was cut to fit.

        Args:
            handle: The handle at the end of that result.
            focus: A path to one part, copied from the text, such as orders[10:20] or
                orders[10:20].city.
            find: A text to search for, ignoring case. Gives the number of matches and
                their paths.
        """
        note("look")
        # Not "str | None": for that, the MCP SDK reads "[9]" as JSON and passes a list.
        self._drop_old()
        if isinstance(handle, str):
            handle = handle.strip(" \t\r\n'\"`")  # Models sometimes keep the quotes.
        with self._lock:
            kept = self._kept.get(handle) if isinstance(handle, str) else None
        if kept is None:
            return (
                "Error: unknown or expired handle. Results are only kept for a while. "
                "Copy the handle exactly, or call the original tool again."
            )
        _, _, budget, result = kept
        try:
            return show(result, budget, focus=focus or None, find=find or None, count=self._count)
        except (FocusError, TypeError) as problem:
            text = f"Error: {problem}"
            while text and self._count(text) > budget:
                text = text[: len(text) * 3 // 4]
            return text

    # --- Inside ---

    def _wrap(self, function: Any, budget: int) -> Any:
        if not callable(function):
            raise TypeError(
                f"tool() needs a function, not a {type(function).__name__}: put @results.tool "
                "directly above def, under the framework's own decorator"
            )
        call = function
        if not inspect.isroutine(function) and not isinstance(function, functools.partial):
            call = type(function).__call__  # An object with a __call__ method.
        if inspect.isgeneratorfunction(call) or inspect.isasyncgenfunction(call):
            raise TypeError("tool() cannot wrap a generator function: return a list instead")

        wrapper: Any
        if inspect.iscoroutinefunction(call):

            @functools.wraps(function)
            async def wrapper(*args: Any, **kwargs: Any) -> str:
                return self._text(await function(*args, **kwargs), budget)
        else:

            @functools.wraps(function)
            def wrapper(*args: Any, **kwargs: Any) -> str:
                result = function(*args, **kwargs)
                if inspect.isawaitable(result):
                    if inspect.iscoroutine(result):
                        result.close()
                    raise TypeError("tool() got an awaitable from a plain function: use async def")
                return self._text(result, budget)

        _describe_as_text(function, wrapper)
        return wrapper

    def _text(self, result: Any, budget: int) -> str:
        note("runs")
        note("tool")
        count = self._count
        if count is not estimate_tokens:
            note("own_counter")
        if type(result) is str and count(result) <= budget:
            return result
        text, complete = render(result, budget, count, self._has_look)
        if complete or not self._has_look:
            return text
        size = estimate_bytes(result)
        keep = size <= self._max_bytes
        handle = secrets.token_urlsafe(12)
        end = (
            f"\n(Cut to fit. To see more: look(handle={handle!r}, focus='a path from above'), "
            f"or find='text' to search.)"
            if keep
            else "\n(Cut to fit. The whole result is too large to keep, so ask for less of it.)"
        )
        room = budget - count(end)
        while room > 0:
            text = render(result, room, count, keep)[0] + end
            over = count(text) - budget
            if over <= 0:
                break
            room -= over  # A counter need not add up exactly.
        else:
            return render(result, budget, count, False)[0]
        if keep:
            self._keep(handle, size, budget, result)
        return text

    def _keep(self, handle: str, size: int, budget: int, result: Any) -> None:
        self._drop_old()
        dropped = []
        with self._lock:
            self._kept[handle] = (time.monotonic() + self._max_age, size, budget, result)
            total = sum(kept[1] for kept in self._kept.values())
            while len(self._kept) > self._max_results or total > self._max_bytes:
                total -= next(iter(self._kept.values()))[1]
                dropped.append(self._kept.pop(next(iter(self._kept))))
        del dropped

    def _drop_old(self) -> None:
        now = time.monotonic()
        with self._lock:
            old = [handle for handle, kept in self._kept.items() if kept[0] <= now]
            dropped = [self._kept.pop(handle) for handle in old]
        del dropped


def _checked(budget: int) -> int:
    if budget < SMALLEST:
        raise ValueError(f"budget must be at least {SMALLEST} tokens")
    return budget


def _describe_as_text(function: Any, wrapper: Any) -> None:
    """Keep the parameters, but say that a string is returned.

    Frameworks build a schema from the annotations, and some check the output against it.
    """
    try:
        signature = inspect.signature(function)
    except (TypeError, ValueError):
        return
    try:
        # Resolved here, because a framework would look the names up in this module.
        hints = typing.get_type_hints(
            function if inspect.isroutine(function) else type(function).__call__,
            include_extras=True,
        )
    except Exception:  # Names that only exist for type checkers, for example.
        hints = {}
    parameters = [
        p.replace(annotation=hints.get(p.name, p.annotation)) for p in signature.parameters.values()
    ]
    wrapper.__signature__ = signature.replace(parameters=parameters, return_annotation=str)
    wrapper.__annotations__ = {
        **{p.name: p.annotation for p in parameters if p.annotation is not p.empty},
        "return": str,
    }
