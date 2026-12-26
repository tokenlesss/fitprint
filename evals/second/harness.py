"""The second test. See DESIGN.md.

It runs the first test's code (views, read, search, scoring, intervals) with other data, other
questions and a find tool. That module is loaded a second time, so the first test stays as it is.
"""

from __future__ import annotations

import hashlib
import importlib.util
import random
import re
import sys
from pathlib import Path
from typing import Any

from fitprint import FocusError, show

from . import datasets

HERE = Path(__file__).parent
_spec = importlib.util.spec_from_file_location(
    "evals.harness_for_second", HERE.parent / "harness.py"
)
assert _spec and _spec.loader
base = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = base  # Its dataclasses need this.
_spec.loader.exec_module(base)

FROZEN = ("second/DESIGN.md", "second/datasets.py", "second/harness.py", "second/make_questions.py",
          "second/questions.json", "harness.py")  # fmt: skip
CONDITIONS = ("cut", "cut+read", "show", "show+focus")
GROUPS = ("pair", "join", "compare", "anomaly")
ORDER_SEED = 61

FOCUS_TOOL = {
    "name": "focus",
    "description": (
        "Show another part of the data, by path, such as a path from an omission marker, "
        "users[3].name, users[10:20], or users[10:20].name for one key of many rows. Returns at "
        f"most about {base.BUDGET} tokens."
    ),
    "input_schema": base.FOCUS_TOOL["input_schema"],
}
FIND_TOOL = {
    "name": "find",
    "description": (
        "Find literal text in all of the data, ignoring case. Returns the number of matches, and "
        f"the path and value of each, in at most about {base.BUDGET} tokens. Pass path to search "
        "only that part of the data."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"text": {"type": "string"}, "path": {"type": "string"}},
        "required": ["text"],
    },
}


def tools_for(condition: str) -> list[dict[str, Any]]:
    return {
        "cut+read": [base.READ_TOOL, base.SEARCH_TOOL],
        "show+focus": [FOCUS_TOOL, FIND_TOOL],
    }.get(condition, [])


def find(obj: object, arguments: dict[str, Any]) -> tuple[str, bool]:
    text, path = arguments.get("text"), arguments.get("path") or None
    if not isinstance(text, str) or not text or not (path is None or isinstance(path, str)):
        return "Error: text has to be some text, and path a path.", True
    try:
        return show(obj, base.BUDGET, find=text, focus=path), False
    except FocusError as error:
        return f"Error: {error}", True


def use_tool(data: str, condition: str, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
    if name not in [tool["name"] for tool in tools_for(condition)]:
        return "Error: there is no such tool.", True
    obj, text = datasets.load()[data]
    if name == "find":
        return find(obj, arguments)
    if name == "focus":
        return base.focus(obj, arguments)
    return (base.read if name == "read" else base.search)(text, arguments)


def ordered() -> list[dict[str, Any]]:
    """The fixed order: every four questions in a row have one from each group."""
    rng = random.Random(ORDER_SEED)
    groups = [[q for q in base.questions() if q["kind"] == group] for group in GROUPS]
    for group in groups:
        rng.shuffle(group)
    order = []
    for four in zip(*groups, strict=True):
        order += rng.sample(four, 4)
    return order


def fingerprint() -> dict[str, str]:
    """Hashes of this test, of the library under test, and of the first views."""
    test, library, views = hashlib.sha256(), hashlib.sha256(), hashlib.sha256()
    for name in FROZEN:
        test.update(name.encode() + (HERE.parent / name).read_bytes())
    for file in sorted((HERE.parent.parent / "src" / "fitprint").glob("*.py")):
        library.update(file.name.encode() + file.read_bytes())
    for name in datasets.load():
        for condition in ("cut", "show"):
            views.update(base.first_view(name, condition).encode())
    return {
        "test": test.hexdigest(), "library": library.hexdigest(), "views": views.hexdigest(),
    }  # fmt: skip


def per_question(results: list[Any], name: str, first: str, second: str) -> str:
    """Mean of ``name`` per question for ``first`` minus ``second``, with a 95% interval."""
    by: dict[str, dict[str, int]] = {}
    for r in results:
        by.setdefault(r.question, {})[r.condition] = getattr(r, name)
    gaps = [found[first] - found[second] for found in by.values()]
    rng = random.Random(0)
    means = sorted(sum(rng.choices(gaps, k=len(gaps))) / len(gaps) for _ in range(10_000))
    return (
        f"{first} minus {second}: {sum(gaps) / len(gaps):+,.0f} {name.replace('_', ' ')} "
        f"per question (95% interval {means[249]:+,.0f} to {means[9749]:+,.0f})"
    )


_first_report = base.report


def report(results: list[Any]) -> str:
    return _first_report(results) + "\n" + per_question(
        results, "input_tokens", "show+focus", "cut+read"
    )  # fmt: skip


def tool_use(rows: list[dict[str, Any]]) -> str:
    """How often each tool was used, and one key of many rows, from the records of a run."""
    uses = [
        (row["question"], use)
        for row in rows
        if row.get("result") and row["condition"] in ("cut+read", "show+focus")
        for use in row["tool_uses"]
    ]
    kinds = {name: [(q, u) for q, u in uses if u["tool"] == name]
             for name in ("read", "search", "focus", "find")}  # fmt: skip
    kinds["one key of many rows"] = [
        (q, u) for q, u in uses if re.search(r"\[-?\d*:-?\d*\](\.|\[['\"])", str(u.get("path")))
    ]
    kinds["{a:b}"] = [(q, u) for q, u in uses if re.search(r"\{\d*:\d*\}", str(u.get("path")))]
    return "\n".join(
        f"{name}: {len(found)} calls, in {len({q for q, _ in found})} questions"
        for name, found in kinds.items()
    )


for _name, _value in {
    "HERE": HERE, "CONDITIONS": CONDITIONS, "load": datasets.load,
    "DESCRIPTION": datasets.DESCRIPTION, "tools_for": tools_for, "use_tool": use_tool,
    "fingerprint": fingerprint,
}.items():  # fmt: skip
    setattr(base, _name, _value)

BUDGET, MAX_TOOL_CALLS, SYSTEM = base.BUDGET, base.MAX_TOOL_CALLS, base.SYSTEM
Result, ask, run, score = base.Result, base.ask, base.run, base.score
first_view, opening, questions = base.first_view, base.opening, base.questions
difference, check_frozen, revision = base.difference, base.check_frozen, base.revision
