"""Long text such as a log: which of its lines to show first."""

from __future__ import annotations

import re
from itertools import accumulate, islice

_DIGITS = str.maketrans("123456789", "0" * 9)
_NUMBERED = re.compile(r"\w*0\w*")
_TROUBLE = re.compile(
    r"\b(?:ERROR|FATAL|CRITICAL|PANIC|WARN|WARNING|FAILED)\b"
    r"|^(?=\S).*\b(?:error|fatal|panic|warning)(?:\[\w+\])?:"  # Indented, it may be code.
    r"|^(?:[\w.]*(?:Error|Exception)(?::|$)|Traceback \()"
)


class Lines:
    """The lines of ``text[start:stop]``, and the order in which they matter.

    Two lines are alike if they differ only in words that hold a digit: numbers, times, ids.
    Lines that look like an error or a warning come first, then one of each kind.
    """

    def __init__(self, text: str, start: int, stop: int) -> None:
        body = text[start:stop]
        self.lines = body.split("\n")
        self.ended = self.lines[-1] == ""
        if self.ended:
            self.lines.pop()
        self.starts = list(accumulate((len(line) + 1 for line in self.lines), initial=start))
        self.starts[-1] = stop
        raw = body.translate(_DIGITS).split("\n")
        names: dict[str, int] = {}
        number = {line: names.setdefault(_NUMBERED.sub("0", line), len(names)) for line in set(raw)}
        self.kinds = [number[line] for line in raw[: len(self.lines)]]
        self.blank = names.get("", -1)
        bad = {number[line] for line in number if _TROUBLE.search(line)}
        self.trouble = [kind in bad for kind in self.kinds]
        # The first line of each kind, in the order of the text.
        firsts: dict[int, int] = {}
        for i, kind in enumerate(self.kinds):
            firsts.setdefault(kind, i)
        firsts.pop(self.blank, None)
        self.firsts = list(firsts.values())

    def useful(self) -> bool:
        """Whether this is better than the start and the end of the text."""
        total = len(self.lines)
        troubles = sum(self.trouble)
        return 3 * len(self.firsts) <= total or 0 < 4 * troubles <= total

    def pick(self, count: int) -> list[int]:
        """The ``count`` lines that matter most, in the order of the text."""
        total = len(self.lines)
        if count >= total:
            return list(range(total))
        chosen = dict.fromkeys([0, total - 1][:count])

        def add(lines: list[int]) -> None:
            for i in lines:
                if len(chosen) >= count:
                    return
                chosen[i] = None

        add([i for i in self.firsts if self.trouble[i]])
        add(self.firsts)
        add([i for i, bad in enumerate(self.trouble) if bad])
        while len(chosen) < count:  # Then more of the start, and half as much of the end.
            left = count - len(chosen)
            tail = left // 3
            add(list(islice((i for i in range(total) if i not in chosen), left - tail)))
            add(list(islice((i for i in reversed(range(total)) if i not in chosen), tail)))
        return sorted(chosen)

    def about(self, first: int, last: int, shown: set[int]) -> str:
        """What the omitted lines from ``first`` up to ``last`` are, for their marker."""
        kinds = self.kinds[first:last]
        alike = sum(kind in shown for kind in kinds)
        parts = []
        if alike:
            some = "all" if alike == len(kinds) else str(alike)
            parts.append(f"{some} like lines shown except for numbers")
        troubles = sum(self.trouble[first:last])
        if troubles:
            parts.append(f"{troubles} with an error or warning")
        return "".join(f", {part}" for part in parts)
