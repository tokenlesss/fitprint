"""Ask each question under each condition, and score the answers. See DESIGN.md."""

from __future__ import annotations

import hashlib
import json
import random
import re
import subprocess
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol

from fitprint import FocusError, estimate_tokens, show

from .datasets import DESCRIPTION, load

HERE = Path(__file__).parent
FROZEN = ("DESIGN.md", "datasets.py", "harness.py", "make_questions.py", "questions.json",
          "shop_app.py")  # fmt: skip
CONDITIONS = ("raw", "cut", "cut+read", "show", "show+focus")
BUDGET = 500  # Tokens for each view and each tool result, by estimate_tokens.
MAX_TOOL_CALLS = 16

SYSTEM = (
    "Answer a question about some data. Use only what you are shown. If you cannot tell for "
    "certain, answer UNKNOWN rather than guess. End with one line: ANSWER: <the answer only>. "
    "Separate several values with commas."
)


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class Reply:
    text: str
    input_tokens: int  # All input tokens of this call, cached ones included.
    output_tokens: int
    tool_calls: list[ToolCall] = field(default_factory=list)


class Model(Protocol):
    name: str

    def reply(
        self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> Reply: ...


@dataclass
class Result:
    question: str
    condition: str
    trial: int
    outcome: str  # right, wrong, unknown or none (no ANSWER line)
    answer: str
    input_tokens: int
    output_tokens: int
    model_calls: int
    tool_calls: int
    tool_errors: int


# --- Conditions -------------------------------------------------------------------


def cut_to_budget(text: str, start: int = 0) -> str:
    """The longest piece from ``start`` that is within the budget."""
    low, high = 0, min(len(text) - start, BUDGET * 16)
    while low < high:
        middle = (low + high + 1) // 2
        if estimate_tokens(text[start : start + middle]) <= BUDGET - 20:
            low = middle
        else:
            high = middle - 1
    return text[start : start + low]


def read(text: str, arguments: dict[str, Any]) -> tuple[str, bool]:
    """The tool for cut+read. Returns the result and whether it was an error."""
    start, stop = arguments.get("start"), arguments.get("stop")
    if type(start) is not int or type(stop) is not int or not 0 <= start < stop:
        return "Error: start and stop have to be whole numbers, with 0 <= start < stop.", True
    if start >= len(text):
        return f"Error: the text has {len(text)} characters.", True
    piece = cut_to_budget(text[:stop], start)
    return f"[characters {start}:{start + len(piece)} of {len(text)}]\n{piece}", False


def search(text: str, arguments: dict[str, Any]) -> tuple[str, bool]:
    """The second tool for cut+read: a literal search, like grep -i -F."""
    wanted, start = arguments.get("text"), arguments.get("start", 0)
    if not isinstance(wanted, str) or not wanted or type(start) is not int or start < 0:
        return "Error: text has to be some text, and start a whole number from 0.", True
    spots = [m.start() for m in re.finditer(re.escape(wanted), text, re.IGNORECASE)]
    after = [spot for spot in spots if spot >= start]
    out = f"[{len(spots)} matches in {len(text)} characters" + (
        f", {len(after)} of them from {start} on]" if start else "]"
    )
    for i, spot in enumerate(after):
        before = text[max(0, spot - 40) : spot]
        snippet = (before + text[spot : spot + len(wanted) + 120]).replace("\n", " | ")
        line = f"\n{spot}: {snippet}"
        # Leave room for the note about the rest.
        if estimate_tokens(out + line) > BUDGET - 25:
            return f"{out}\n[{len(after) - i} more, from start={spot}]", False
        out += line
    return out, False


def focus(obj: object, arguments: dict[str, Any]) -> tuple[str, bool]:
    """The tool for show+focus."""
    path = arguments.get("path")
    if not isinstance(path, str):
        return "Error: path has to be text.", True
    try:
        return show(obj, BUDGET, focus=path), False
    except FocusError as error:
        return f"Error: {error}", True


READ_TOOL = {
    "name": "read",
    "description": (
        "Read another part of the text, by character position. Returns at most about "
        f"{BUDGET} tokens, starting at start."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"start": {"type": "integer"}, "stop": {"type": "integer"}},
        "required": ["start", "stop"],
    },
}
SEARCH_TOOL = {
    "name": "search",
    "description": (
        "Find literal text in the whole text, ignoring case. Returns the number of matches, and "
        f"the position and surroundings of each, in at most about {BUDGET} tokens. Pass start "
        "to see matches from that position on."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"text": {"type": "string"}, "start": {"type": "integer"}},
        "required": ["text"],
    },
}
FOCUS_TOOL = {
    "name": "focus",
    "description": (
        "Show another part of the data, by path, such as a path from an omission marker, "
        f"or users[3].name or users[10:20]. Returns at most about {BUDGET} tokens."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
    },
}


def first_view(name: str, condition: str) -> str:
    obj, text = load()[name]
    if condition == "raw":
        return text
    if condition.startswith("show"):
        return show(obj, BUDGET)
    piece = cut_to_budget(text)
    if len(piece) == len(text):
        return text
    return f"{piece}\n[cut: characters 0:{len(piece)} of {len(text)}]"


def opening(question: dict[str, Any], condition: str) -> str:
    return (
        f"The data is {DESCRIPTION[question['data']]}.\n\n<data>\n"
        f"{first_view(question['data'], condition)}\n</data>\n\n{question['question']}"
    )


def tools_for(condition: str) -> list[dict[str, Any]]:
    return {"cut+read": [READ_TOOL, SEARCH_TOOL], "show+focus": [FOCUS_TOOL]}.get(condition, [])


def use_tool(data: str, condition: str, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
    """Carry out one tool call. Returns the result and whether it was an error."""
    if name not in [tool["name"] for tool in tools_for(condition)]:
        return "Error: there is no such tool.", True
    obj, text = load()[data]
    if name == "focus":
        return focus(obj, arguments)
    return (read if name == "read" else search)(text, arguments)


# --- Scoring ----------------------------------------------------------------------


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip("`'\"*. \t\n")).casefold()


def extract(text: str) -> str | None:
    found = re.findall(r"^\W*ANSWER\W*?:\s*(.*)$", text, re.M)
    return found[-1].strip() if found else None


def score(question: dict[str, Any], text: str) -> tuple[str, str]:
    """Outcome and extracted answer. No model judges anything."""
    answer = extract(text)
    if answer is None:
        return "none", ""
    cleaned = _clean(answer)
    if cleaned == "unknown":
        return "unknown", answer
    wanted = question["answer"]
    if question["type"] == "number":
        try:
            right = float(cleaned.replace(",", "")) == wanted
        except ValueError:
            right = False
    elif question["type"] == "list":
        parts = [_clean(part) for part in cleaned.strip("[]()").split(",")]
        right = sorted(parts) == sorted(_clean(item) for item in wanted)
    else:
        right = cleaned == _clean(str(wanted))
    return ("right" if right else "wrong"), answer


# --- Running ----------------------------------------------------------------------


def ask(model: Model, question: dict[str, Any], condition: str, trial: int = 0) -> Result:
    tools = tools_for(condition)
    messages: list[dict[str, Any]] = [{"role": "user", "content": opening(question, condition)}]
    spent_in = spent_out = calls = used = errors = 0
    while True:
        reply = model.reply(SYSTEM, messages, tools if used < MAX_TOOL_CALLS else [])
        calls += 1
        spent_in += reply.input_tokens
        spent_out += reply.output_tokens
        if not reply.tool_calls or not tools or used >= MAX_TOOL_CALLS:
            break
        messages.append(
            {"role": "assistant", "content": reply.text, "tool_calls": reply.tool_calls}
        )
        for call in reply.tool_calls:
            if used >= MAX_TOOL_CALLS:
                result, failed = "Error: no tool calls left. Answer now.", True
            else:
                result, failed = use_tool(question["data"], condition, call.name, call.arguments)
            used += 1
            errors += failed
            messages.append({"role": "tool", "id": call.id, "content": result})
    outcome, answer = score(question, reply.text)
    return Result(
        question["id"], condition, trial, outcome, answer, spent_in, spent_out, calls, used, errors
    )


def questions() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = json.loads((HERE / "questions.json").read_text(encoding="utf-8"))
    return found


def run(
    model: Model, conditions: tuple[str, ...] = CONDITIONS, trials: int = 1,
    record: Callable[[Result], None] = lambda result: None,
) -> list[Result]:  # fmt: skip
    results = []
    for trial in range(trials):
        for question in questions():
            for condition in conditions:
                results.append(ask(model, question, condition, trial))
                record(results[-1])
    return results


# --- Freezing ---------------------------------------------------------------------


def fingerprint() -> dict[str, str]:
    """Hashes of the test and of the library under test."""
    test = hashlib.sha256()
    for name in FROZEN:
        test.update(name.encode() + (HERE / name).read_bytes())
    library = hashlib.sha256()
    for file in sorted((HERE.parent / "src" / "fitprint").glob("*.py")):
        library.update(file.name.encode() + file.read_bytes())
    views = hashlib.sha256()  # These also depend on the versions of Python and pandas.
    for name in load():
        for condition in ("raw", "cut", "show"):
            views.update(first_view(name, condition).encode())
    return {
        "test": test.hexdigest(),
        "library": library.hexdigest(),
        "views": views.hexdigest(),
    }


def check_frozen() -> dict[str, str]:
    now = fingerprint()
    if now != json.loads((HERE / "FROZEN.json").read_text()):
        raise SystemExit(
            "The test or the library has changed since it was frozen. Results would not be "
            "comparable: see 'Changing anything' in DESIGN.md."
        )
    return now


def revision() -> str:
    done = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=HERE, capture_output=True, text=True, check=False
    )
    return done.stdout.strip()


# --- Reporting --------------------------------------------------------------------


def difference(results: list[Result], first: str, second: str) -> tuple[float, float, float]:
    """Accuracy of ``first`` minus ``second``, with a 95% interval over questions."""
    by_question: dict[str, dict[str, list[bool]]] = {}
    for r in results:
        by_question.setdefault(r.question, {}).setdefault(r.condition, []).append(
            r.outcome == "right"
        )
    gaps = [
        sum(c[first]) / len(c[first]) - sum(c[second]) / len(c[second])
        for c in by_question.values()
    ]
    rng = random.Random(0)
    means = sorted(sum(rng.choices(gaps, k=len(gaps))) / len(gaps) for _ in range(10_000))
    return sum(gaps) / len(gaps), means[249], means[9749]


def report(results: list[Result]) -> str:
    kinds = {q["id"]: q["kind"] for q in questions()}
    names = list(dict.fromkeys(kinds.values()))
    present = [c for c in CONDITIONS if any(r.condition == c for r in results)]
    lines = [
        "| condition | right | wrong | unknown | no answer | input tokens | output tokens "
        "| model calls | tool calls | tool errors |",
        "|---|" + "--:|" * 9,
    ]
    for condition in present:
        mine = [r for r in results if r.condition == condition]
        tally = [sum(r.outcome == o for r in mine) for o in ("right", "wrong", "unknown", "none")]
        sums = [
            sum(getattr(r, name) for r in mine)
            for name in (
                "input_tokens",
                "output_tokens",
                "model_calls",
                "tool_calls",
                "tool_errors",
            )
        ]
        lines.append(
            f"| {condition} | {tally[0]}/{len(mine)} | "
            + " | ".join(f"{n:,}" for n in tally[1:] + sums)
            + " |"
        )
    lines += ["", f"| right, by kind | {' | '.join(names)} |", "|---|" + "--:|" * len(names)]
    for condition in present:
        cells = []
        for kind in names:
            mine = [r for r in results if r.condition == condition and kinds[r.question] == kind]
            cells.append(f"{sum(r.outcome == 'right' for r in mine)}/{len(mine)}")
        lines.append(f"| {condition} | {' | '.join(cells)} |")
    pairs = [("show+focus", "cut+read"), ("show", "cut"), ("show+focus", "raw")]
    lines.append("")
    for first, second in pairs:
        if first in present and second in present:
            gap, low, high = difference(results, first, second)
            lines.append(
                f"{first} minus {second}: {gap:+.1%} accuracy (95% interval {low:+.1%} to {high:+.1%})"
            )
    return "\n".join(lines)


def save(path: Path, model: Model, results: list[Result], frozen: dict[str, str]) -> None:
    head = {"model": model.name, "revision": revision(), "budget": BUDGET, **frozen}
    rows = [json.dumps(head), *(json.dumps(asdict(r)) for r in results)]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
