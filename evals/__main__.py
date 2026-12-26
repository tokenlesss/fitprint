"""python -m evals check | estimate

check     run the whole test with a fake model, to prove that the harness works
estimate  size up a real run, from the real prompts, without any model

Neither makes a model or API call. claude_code.py does, and only with --spend.
"""

from __future__ import annotations

import sys

from fitprint import estimate_tokens

from . import harness
from .fake import Searcher


def estimate(count=estimate_tokens, out_per_call=150):
    """Model calls and tokens for one trial, at 0, 2 and the most tool calls per question."""
    rows = []
    for condition in harness.CONDITIONS:
        tools = harness.tools_for(condition)
        extra = 200 * len(tools)  # Roughly what a tool definition adds.
        base = [
            count(harness.SYSTEM) + count(harness.opening(q, condition)) + extra
            for q in harness.questions()
        ]
        for used in (0, 2, harness.MAX_TOOL_CALLS) if tools else (0,):
            calls = len(base) * (used + 1)
            # Each call sends the earlier tool results again, a full budget each plus overhead.
            sent = sum(b * (used + 1) for b in base)
            sent += len(base) * (harness.BUDGET + 60) * used * (used + 1) // 2
            rows.append((condition, used, calls, sent, calls * out_per_call))
    return rows


def main():
    what = sys.argv[1] if len(sys.argv) == 2 else ""
    if what == "check":
        harness.check_frozen()
        results = harness.run(Searcher())
        print("FAKE MODEL. This checks the harness and says nothing about fitprint.\n")
        print(harness.report(results))
    elif what == "estimate":
        import tiktoken

        encoding = tiktoken.get_encoding("o200k_base")
        print(
            "| condition | tool calls per question | model calls | input tokens | output tokens |"
        )
        print("|---|--:|--:|--:|--:|")
        for row in estimate(lambda text: len(encoding.encode(text))):
            print(f"| {row[0]} | {row[1]} | {row[2]:,} | {row[3]:,} | {row[4]:,} |")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
