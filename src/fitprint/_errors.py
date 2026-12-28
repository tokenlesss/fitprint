"""Exceptions: the root cause first, then what it led to, with your own frames first.

Local variables are never read: they are where secrets tend to be.
"""

from __future__ import annotations

import os
import sys

from ._secrets import clean, scrub
from ._shapes import Line, describe, one_encoding, type_name

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any

_STDLIB = os.path.dirname(os.__file__)
_PACKAGES = ("site-packages", "dist-packages")


class Link:
    """One exception of a chain, without the ones it is linked to."""

    __slots__ = ("error", "how")

    def __init__(self, error: BaseException, how: str) -> None:
        self.error = error
        self.how = how


class Frame:
    __slots__ = ("code", "file", "function", "library", "line", "times")

    def __init__(self, file: str, line: int, function: str) -> None:
        self.library = file.startswith(("<frozen", _STDLIB)) or (
            # Compiled extensions record paths from the machine that built them.
            not file.startswith("<") and not os.path.isabs(file) and not os.path.exists(file)
        )
        for folder in _PACKAGES:
            mark = f"{os.sep}{folder}{os.sep}"
            if mark in file:
                self.library = True
                break
        self.file = file
        self.line = line
        self.function = function
        self.times = 1
        self.code: str | None = None

    def same(self, other: Frame) -> bool:
        return (self.file, self.line, self.function) == (other.file, other.line, other.function)

    def text(self, limit: float) -> str:
        if self.code is None:
            import linecache

            self.code = scrub(linecache.getline(self.file, self.line).strip())
        code = self.code
        if len(code) > limit + 20:
            cut = int(limit)
            code = f"{code[:cut]}...+{len(code) - cut}"
        where = f"{short_file(self.file)}:{self.line} in {self.function}"
        if self.times > 1:
            where += f" (repeated {self.times} times)"
        return one_encoding(f"{where}: {code}" if code else where)


def short_file(file: str) -> str:
    for folder in _PACKAGES:
        mark = f"{os.sep}{folder}{os.sep}"
        if mark in file:
            return file.rpartition(mark)[2]
    if file.startswith(_STDLIB + os.sep):
        return file[len(_STDLIB) + 1 :]
    try:
        here = os.getcwd() + os.sep
    except OSError:
        return file
    return file[len(here) :] if file.startswith(here) else file


def frames(error: BaseException) -> list[Frame]:
    """Every frame, outermost first, with immediate repeats folded into one."""
    found: list[Frame] = []
    trace = error.__traceback__
    while trace is not None:
        code = trace.tb_frame.f_code
        frame = Frame(code.co_filename, trace.tb_lineno or 0, code.co_name)
        if found and found[-1].same(frame):
            found[-1].times += 1
        else:
            found.append(frame)
        trace = trace.tb_next
    return found


def chain(error: BaseException) -> list[Link]:
    """The exception and those that led to it, the root cause first."""
    links: list[Link] = []
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if current.__cause__ is not None:
            before, how = current.__cause__, "raised from the one above"
        elif current.__context__ is not None and not current.__suppress_context__:
            before, how = current.__context__, "raised while handling the one above"
        else:
            before, how = None, ""
            if current.__context__ is not None and current.__suppress_context__:
                hidden = type_name(type(current.__context__))
                how = f"an earlier {hidden} was hidden by 'from None'"
        links.append(Link(current, how))
        current = before
    links.reverse()
    return links


def message(error: BaseException) -> str:
    try:
        text = one_encoding(str(error))
    except Exception as problem:
        return f"<message unavailable: str() raised {type_name(type(problem))}>"
    if isinstance(error, SyntaxError) and isinstance(error.text, str):
        text += f": {one_encoding(error.text.strip())}"
    return clean(text)


def notes(error: BaseException) -> Any:
    found = getattr(error, "__notes__", None)
    return _cleaned(found) if type(found) is list else None


def details(error: BaseException) -> dict[str, Any]:
    """What tells the reason, and is not in the message: what a failed command wrote, and the body
    of a failed response. Only what is in memory already."""
    kind = type(error)
    libraries = {base.__module__.partition(".")[0] for base in kind.__mro__}
    try:
        if "subprocess" in libraries:
            return {
                name: printed(value)
                for name in ("stderr", "stdout")
                if (value := _get(error, name))
            }
        if libraries & {"requests", "httpx"}:
            body = _get(describe(_get(error, "response")), "find")("body")
            return {"response.body": body} if body and type(body) is not Line else {}
    except Exception:  # Another version of the library, or no response.
        pass
    return {}


def _get(obj: Any, name: str) -> Any:
    return getattr(obj, name, None)


def printed(value: Any) -> Any:
    """What a command wrote, as text if it is text."""
    if isinstance(value, bytes):
        try:
            value = value.decode()
        except ValueError:
            return value
    return scrub(one_encoding(value)) if isinstance(value, str) else value


def _cleaned(items: Any) -> Any:
    return type(items)(clean(item) if type(item) is str else item for item in items)


def members(error: BaseException) -> tuple[Any, ...]:
    """The exceptions inside an ExceptionGroup."""
    group = getattr(sys.modules["builtins"], "BaseExceptionGroup", None)
    if group is None or not issubclass(type(error), group):
        return ()
    found = error.exceptions  # type: ignore[attr-defined]
    return found if type(found) is tuple else ()


def find(error: BaseException, name: str) -> Any:
    """Focus steps on an exception: ``frames``, ``chain``, or an attribute."""
    if name == "frames":
        return [Line(frame.text(float("inf"))) for frame in frames(error)]
    if name == "chain":
        return chain(error)
    if name == "message":
        return message(error)
    if name == "exceptions":
        return members(error)
    if name == "__notes__":
        return notes(error)
    if name == "args":
        return _cleaned(tuple(error.args))
    if name in ("stderr", "stdout", "output"):
        shown = details(error)
        name = "stdout" if name == "output" else name
        if name in shown:
            return shown[name]
    if name == "response" and "response.body" in details(error):
        return getattr(error, name)
    if name in ("__cause__", "__context__"):
        return getattr(error, name, None)
    raise KeyError(name)
