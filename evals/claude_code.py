"""Run the comparison through the Claude Code login on this computer. SPENDS USAGE.

    python -m evals.claude_code RESULTS.jsonl            # says what it would do, runs nothing
    python -m evals.claude_code RESULTS.jsonl --spend    # makes model calls

Both run the first test. Add --test second for the second one.

- Claude Code signs in by itself. This file reads no credentials, and hides API keys and
  other Claude settings in the environment from it, so that only the saved login can be used.
- Claude gets the condition's own tools or none. Shell, file, web and other built-in tools are
  off, and so are CLAUDE.md files, memory, settings, hooks, plugins and other MCP servers. It
  works in an empty folder.
- One results file can hold at most CEILING model calls, TOKEN_CEILING input tokens (cached
  input included) and OUTPUT_CEILING output tokens, counted over restarts. Usage is watched
  while a question runs, and Claude Code is killed before a call that would pass a ceiling.
- Questions go in a fixed shuffled order, each in all of RUN before the next. A run that stops
  early still has complete questions, and is reported as incomplete.
- Every question is written to the results file as it ends, with its usage. Running the same
  command again carries on with what is missing. Any failure stops the run.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import random
import subprocess
import sys
import tempfile
import threading
from dataclasses import asdict
from pathlib import Path

from fitprint import estimate_tokens

from . import harness

MODEL = "claude-sonnet-5-6"
EFFORT = "medium"
CEILING = 1332
TOKEN_CEILING = 400_000
OUTPUT_CEILING = 60_000
RUN = ("cut", "cut+read", "show", "show+focus")  # Not "raw", to save tokens.
ORDER_SEED = 60
SECONDS = 600  # For one question.
ROOT = Path(__file__).parent.parent


TEST_MODULES = {"first": "evals.harness", "second": "evals.second.harness"}
test = "first"


def choose(name):
    """Switch to one of TESTS."""
    global harness, test
    harness, test = importlib.import_module(TEST_MODULES[name]), name


class Stop(Exception):
    """Something is wrong, so make no more calls."""


def environment(room_out):
    """This process's environment without anything that would change how Claude Code runs."""
    clean = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("CLAUDE", "ANTHROPIC", "MCP_", "AWS_", "GOOGLE_", "VERTEX_"))
    }
    on = (
        "CLAUDE_CODE_DISABLE_CLAUDE_MDS",
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY",
        "CLAUDE_CODE_DISABLE_ARTIFACT",
        "CLAUDE_CODE_DISABLE_ATTACHMENTS",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
        "CLAUDE_CODE_DISABLE_NONSTREAMING_FALLBACK",
        "CLAUDE_CODE_DISABLE_MODEL_ACCESS_FALLBACK",
        "DISABLE_COMPACT",
    )
    clean.update(dict.fromkeys(on, "1"))
    clean["CLAUDE_CODE_MAX_RETRIES"] = "0"  # A retry would be a call that is not counted.
    clean["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = str(max(1, min(32_000, room_out)))
    clean["ENABLE_TOOL_SEARCH"] = "false"  # Put the tool in the prompt from the start.
    return clean


def turns(condition):
    return harness.MAX_TOOL_CALLS + 1 if harness.tools_for(condition) else 1


def reserve(condition):
    """The most calls one question can make before it is stopped: one over its limit."""
    return turns(condition) + 1


def reserve_tokens(question, condition):
    """The most input tokens one question should ever need. It is stopped if it would pass this.

    Every call sends the prompt and all earlier tool results again. On top come 30% for the
    difference between tokenizers, and for each call 1,000 tokens for what Claude Code adds
    and 400 for each earlier reply.
    """
    calls = reserve(condition)
    first = estimate_tokens(harness.SYSTEM) + estimate_tokens(harness.opening(question, condition))
    first += 200 * len(harness.tools_for(condition))
    earlier = calls * (calls - 1) // 2
    sent = calls * first + earlier * (harness.BUDGET + 60)
    return int(1.3 * sent) + 1000 * calls + 400 * earlier


def ordered():
    """The questions in the fixed order of every run."""
    if test == "second":
        return harness.ordered()
    found = harness.questions()
    random.Random(ORDER_SEED).shuffle(found)
    return found


def _input(usage):
    names = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    return sum(usage.get(name) or 0 for name in names)


def command(program, dataset, condition, calls_file):
    names = [f"mcp__data__{tool['name']}" for tool in harness.tools_for(condition)]
    servers = {}
    if names:
        servers["data"] = {
            "command": sys.executable,
            "args": ["-m", "evals.tool_server", dataset, condition, str(calls_file), test],
            "env": {"PYTHONPATH": os.pathsep.join((str(ROOT), str(ROOT / "src")))},
        }
    return [
        *program, "-p",
        "--model", MODEL,
        "--effort", EFFORT,
        "--system-prompt", harness.SYSTEM,
        "--tools", "",
        "--restricted",
        "--setting-sources", "",
        "--disable-slash-commands",
        "--no-chrome",
        "--no-session-persistence",
        "--strict-mcp-config",
        "--mcp-config", json.dumps({"mcpServers": servers}),
        *(["--allowedTools", ",".join(names)] if names else []),
        "--permission-mode", "dontAsk",
        "--max-turns", str(turns(condition)),
        "--output-format", "stream-json",
        "--verbose",
    ]  # fmt: skip


def one(program, question, condition, room_in=TOKEN_CEILING, room_out=OUTPUT_CEILING):
    """Ask one question, within the tokens left. Returns the Result and a usage record."""
    allowed = {f"mcp__data__{tool['name']}" for tool in harness.tools_for(condition)}
    calls: dict[str, int] = {}  # Input tokens of each model call, by message id.
    said: dict[str, int] = {}  # Output tokens, as far as they are known while it runs.
    most = min(reserve_tokens(question, condition), room_in)
    final = None
    problem = ""
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder) / "empty"
        work.mkdir()
        calls_file = Path(folder) / "calls.jsonl"
        calls_file.touch()
        prompt = Path(folder) / "prompt.txt"
        prompt.write_text(harness.opening(question, condition), encoding="utf-8")
        with prompt.open("rb") as stdin, (Path(folder) / "errors.txt").open("w+b") as errors:
            process = subprocess.Popen(
                command(program, question["data"], condition, calls_file),
                stdin=stdin, stdout=subprocess.PIPE, stderr=errors, cwd=work, env=environment(room_out),
            )  # fmt: skip
            timer = threading.Timer(SECONDS, process.kill)
            timer.start()
            try:
                for line in process.stdout:
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    kind = event.get("type")
                    if kind == "system" and event.get("subtype") == "init":
                        extra = set(event.get("tools", ())) - allowed
                        missing = allowed - set(event.get("tools", ()))
                        if extra or missing:
                            problem = (
                                f"wrong tools: extra {sorted(extra)}, missing {sorted(missing)}"
                            )
                    elif kind == "system" and event.get("subtype") == "api_retry":
                        problem = "Claude Code retried a request"
                    elif kind == "assistant":
                        message = event["message"]
                        size = _input(message.get("usage") or {})
                        calls[message["id"]] = max(size, calls.get(message["id"], 0))
                        out = (message.get("usage") or {}).get("output_tokens") or 0
                        said[message["id"]] = max(out, said.get(message["id"], 0))
                        if not str(message.get("model", "")).startswith(MODEL):
                            problem = f"another model answered: {message.get('model')}"
                        elif len(calls) > turns(condition):
                            problem = "more model calls than allowed"
                        elif sum(calls.values()) > most or (
                            # Would one more call, a little larger than this one, still fit?
                            message.get("stop_reason") != "end_turn"
                            and len(calls) < turns(condition)
                            and sum(calls.values()) + size * 1.1 + 1500 > most
                        ):
                            problem = "about to use more input tokens than allowed"
                        elif sum(said.values()) >= room_out:
                            problem = "used all the output tokens allowed"
                    elif kind == "result":
                        final = event
                    if problem:
                        process.kill()
                        break
            finally:
                timer.cancel()
                if final is None:
                    process.kill()
                process.stdout.close()
                process.wait()
            used = [json.loads(row) for row in calls_file.read_text().splitlines()]
    out_of_turns = final is not None and final.get("subtype") == "error_max_turns"
    if not problem and (final is None or (final.get("is_error") and not out_of_turns)):
        # Not the message itself: it could name the account.
        problem = f"no result (exit code {process.returncode}): is Claude Code signed in, and within its limits?"
    usage = (final or {}).get("usage", {})
    models = sorted((final or {}).get("modelUsage", {}))
    if not problem and any(not name.startswith(MODEL) for name in models):
        problem = f"other models were used as well: {models}"
    tokens_in = max(_input(usage), sum(calls.values()))
    tokens_out = max(usage.get("output_tokens") or 0, sum(said.values()))
    if final is None:  # One more call may have been under way. Count it, a bit too high.
        first = estimate_tokens(harness.opening(question, condition)) + 2000
        tokens_in += int(max([first, *calls.values()]) * 1.1) + 1500
        tokens_out += 2000
    record = {
        "kind": "end",
        "question": question["id"],
        "condition": condition,
        "model_calls": len(calls),
        "input_tokens": tokens_in,
        "output_tokens": tokens_out,
        "problem": problem,
        "usage": {
            name: usage.get(name, 0)
            for name in (
                "input_tokens",
                "cache_creation_input_tokens",
                "cache_read_input_tokens",
                "output_tokens",
            )
        },
        "models": models,
        "tool_uses": [{"tool": row["tool"], **row["arguments"]} for row in used],
    }
    if problem:
        return None, record
    text = "" if out_of_turns else str(final.get("result", ""))
    outcome, answer = harness.score(question, text)
    tokens = record["usage"]
    result = harness.Result(
        question["id"], condition, 0, outcome, answer,
        record["input_tokens"],
        tokens["output_tokens"], len(calls), len(used), sum(row["error"] for row in used),
    )  # fmt: skip
    return result, {**record, "text": text, "result": asdict(result)}


def spent(rows):
    """Model calls, input tokens and output tokens so far.

    A question that started and never ended counts as everything it was allowed.
    """
    total = [0, 0, 0]
    started = {}
    for row in rows:
        key = (row.get("question"), row.get("condition"))
        if row["kind"] not in ("start", "end"):
            continue
        before = started.pop(key, None)
        if row["kind"] == "start":
            started[key] = (row["reserved"], row["reserved_tokens"], row.get("reserved_output", 0))
            now = before or (0, 0, 0)
        else:
            out = row.get("output_tokens", row.get("usage", {}).get("output_tokens", 0))
            now = (row["model_calls"] + bool(row["problem"]), row["input_tokens"], out)
        total = [a + b for a, b in zip(total, now, strict=True)]
    for worst in started.values():
        total = [a + b for a, b in zip(total, worst, strict=True)]
    return tuple(total)


def complete(rows):
    """Results of the questions that have every condition in RUN, by question."""
    asked = {}
    for row in rows:
        if row.get("result") and row["condition"] in RUN:
            asked.setdefault(row["question"], []).append(harness.Result(**row["result"]))
    return {question: found for question, found in asked.items() if len(found) == len(RUN)}


def expected(rows):
    """What the next question will probably need: half as much again as the average so far."""
    whole = complete(rows).values()
    if not whole:
        return 20_000, 3_000
    return tuple(
        int(1.5 * sum(getattr(r, name) for found in whole for r in found) / len(whole))
        for name in ("input_tokens", "output_tokens")
    )


def summary(rows):
    """The report over complete questions, and whether that is all of them."""
    whole = complete(rows)
    total = len(harness.questions())
    calls, tokens, out = spent(rows)
    lines = [
        f"Used at most {calls:,} model calls, {tokens:,} input tokens and {out:,} output tokens.",
        f"Not in the tables: full output (raw) was asked "
        f"{sum(bool(r.get('result')) and r['condition'] == 'raw' for r in rows)} times.",
    ]
    if len(whole) < total:
        lines.append(f"INCOMPLETE: a smaller test, with {len(whole)} of {total} questions.")
    if whole:
        lines += ["", harness.report([r for found in whole.values() for r in found])]
    return "\n".join(lines)


def run(path, program=("claude",), limit=None, amend=None):
    """Ask whatever is missing from the results file. Returns all results so far.

    ``amend`` gives the reason for carrying on after a change to the written plan or the
    harness. The prompts and the library have to be the same as before.
    """
    frozen = harness.check_frozen()
    head = {"kind": "head", "model": MODEL, "effort": EFFORT, "budget": harness.BUDGET, **frozen}
    rows = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    extra = []
    if rows:
        before = {k: rows[0].get(k) for k in head}
        for row in rows:
            if row["kind"] == "amend":
                before["test"] = row["test"]
        if amend and before["test"] != head["test"]:
            extra = [{"kind": "amend", "test": head["test"], "reason": amend}]
            before["test"] = head["test"]
        if before != head:
            raise Stop(f"{path.name} belongs to a different test, model or library version")
    done = {(r["question"], r["condition"]) for r in rows if r.get("result")}
    left = [(q, [c for c in RUN if (q["id"], c) not in done]) for q in ordered()]

    with path.open("a", encoding="utf-8") as file:

        def write(row):
            rows.append(row)
            file.write(json.dumps(row) + "\n")
            file.flush()
            os.fsync(file.fileno())

        for row in extra if rows else [{**head, "revision": harness.revision()}]:
            write(row)
        asked = 0
        for question, conditions in left:
            if not conditions:
                continue
            if limit is not None and asked >= limit:
                break
            calls, tokens, out = spent(rows)
            if calls + sum(map(reserve, conditions)) > CEILING:
                raise Stop(f"{question['id']} could pass {CEILING} model calls")
            next_in, next_out = expected(rows)
            if tokens + next_in > TOKEN_CEILING:
                raise Stop(f"{question['id']} would probably pass {TOKEN_CEILING} input tokens")
            if out + next_out > OUTPUT_CEILING:
                raise Stop(f"{question['id']} would probably pass {OUTPUT_CEILING} output tokens")
            for condition in conditions:
                if limit is not None and asked >= limit:
                    break
                asked += 1
                _, tokens, out = spent(rows)
                room_in, room_out = TOKEN_CEILING - tokens, OUTPUT_CEILING - out
                first = int(1.3 * estimate_tokens(harness.opening(question, condition))) + 2000
                if room_in < first or room_out < 1000:
                    raise Stop(f"too few tokens left for {question['id']}, {condition}")
                write(
                    {
                        "kind": "start",
                        "question": question["id"],
                        "condition": condition,
                        "reserved": reserve(condition),
                        "reserved_tokens": min(reserve_tokens(question, condition), room_in),
                        "reserved_output": room_out,
                    }
                )
                _, record = one(program, question, condition, room_in, room_out)
                write(record)
                if record["problem"]:
                    raise Stop(f"{question['id']}, {condition}: {record['problem']}")
    return [harness.Result(**r["result"]) for r in rows if r.get("result")]


def main():
    parser = argparse.ArgumentParser(description="Run the comparison with Claude Code.")
    parser.add_argument("results", type=Path)
    parser.add_argument("--spend", action="store_true", help="really make model calls")
    parser.add_argument("--test", choices=TEST_MODULES, default="first")
    parser.add_argument("--limit", type=int, help="ask at most this many questions now")
    parser.add_argument("--amend", metavar="REASON", help="carry on after a change to the plan")
    options = parser.parse_args()
    choose(options.test)
    if not options.spend:
        print(f"Would ask {len(harness.questions()) * len(RUN)} questions of {MODEL}, effort {EFFORT}, "
              f"with at most {CEILING:,} model calls, {TOKEN_CEILING:,} input tokens and {OUTPUT_CEILING:,} output tokens. "
              "Nothing was run. Add --spend to run it.")  # fmt: skip
        return
    try:
        run(options.results, limit=options.limit, amend=options.amend)
    except Stop as stop:
        print(f"Stopped: {stop}\n")
    if options.results.exists():
        rows = [json.loads(line) for line in options.results.read_text().splitlines()]
        print(summary(rows))
        if test == "second":
            print("\n" + harness.tool_use(rows))


if __name__ == "__main__":
    main()
