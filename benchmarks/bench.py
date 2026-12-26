"""Token counts and times: json.dumps, repr and format_exc against show().

    uv run --group bench python benchmarks/bench.py

The data is made up here, from a fixed seed. show() leaves data out whenever the
whole does not fit, so fewer tokens do not mean that an agent does better with it.
"""

from __future__ import annotations

import json
import random
import time
import traceback

import numpy as np
import pandas as pd
import tiktoken

from fitprint import estimate_tokens, show

random.seed(7)
WORDS = (
    "the server returned an unexpected response while loading user settings from cache and "
    "retry failed after timeout please check network configuration before deploying again"
).split()


def words(n):
    return " ".join(random.choices(WORDS, k=n))


def issue(i):
    return {
        "id": 910_000 + i,
        "title": words(7),
        "state": random.choice(["open", "closed"]),
        "user": {"login": f"dev{i % 17}", "id": 4000 + i % 17, "type": "User"},
        "labels": random.sample(["bug", "docs", "api", "ui"], 2),
        "comments": random.randrange(30),
        "created_at": f"2026-{i % 12 + 1:02}-11T09:{i % 60:02}:00Z",
        "body": words(random.randrange(20, 120)),
        "assignee": None if i % 3 else {"login": "maria", "id": 9, "type": "User"},
    }


def failing():
    try:
        pd.DataFrame({"price": [1, 2]})["cost"]
    except KeyError as error:
        raise RuntimeError("could not total the order") from error


def short_failing():
    raise ValueError("quantity must be positive")


def caught(function):
    try:
        function()
    except Exception as error:
        return error


frame = pd.DataFrame(
    {
        "order": range(5000),
        "country": random.choices(["DE", "FR", "IN", "US"], k=5000),
        "total": np.random.default_rng(1).gamma(2, 40, 5000).round(2),
    }
)
CASES = {
    "API response, 100 issues": {"total": 100, "items": [issue(i) for i in range(100)]},
    "20 flat records": [{"id": i, "name": f"user{i}", "ok": i % 2 == 0} for i in range(20)],
    "nested config, small": {
        "debug": False,
        "db": {"host": "localhost", "port": 5432, "pool": {"min": 1, "max": 20}},
        "cache": {"url": "redis://localhost:6379/0", "ttl": 300},
        "features": ["search", "export", "sso"],
        "limits": {"upload_mb": 25, "requests_per_minute": 600, "burst": [10, 20, 40]},
    },
    "one small dict": {"status": "ok", "count": 3},
    "one short string": "deployment finished",
    "log text, 2000 lines": "\n".join(
        f"2026-12-01T10:{i // 60 % 60:02}:{i % 60:02}Z INFO {words(8)}" for i in range(2000)
    ),
    "10,000 integers": list(range(10_000)),
    "300 random hex ids": [f"{random.getrandbits(160):040x}" for _ in range(300)],
    "Chinese text": "数据库连接失败，请检查网络配置后重试。" * 300,  # noqa: RUF001
    "DataFrame, 5000 x 3": frame,
    "array, 1000 x 8": np.random.default_rng(2).random((1000, 8)),
    "exception through pandas": caught(failing),
    "exception, one own frame": caught(short_failing),
}


def baselines(obj):
    if isinstance(obj, Exception):
        return {"format_exc": "".join(traceback.format_exception(obj))}
    found = {"repr": repr(obj)}
    if isinstance(obj, pd.DataFrame):
        found["json"] = obj.to_json(orient="records")
    elif not isinstance(obj, np.ndarray):
        found["json"] = json.dumps(obj, ensure_ascii=False)
        found["json indent=2"] = json.dumps(obj, indent=2, ensure_ascii=False)
    return found


def main():
    real = {name: tiktoken.get_encoding(name) for name in ("o200k_base", "cl100k_base")}

    def tokens(text, name="o200k_base"):
        return len(real[name].encode(text, disallowed_special=()))

    print("Tokens are o200k_base. 'whole' is show() with an unlimited budget.\n")
    print("| data | json | json indent=2 | repr / format_exc | whole | budget 1000 | cut? | ms |")
    print("|---|--:|--:|--:|--:|--:|---|--:|")
    outputs = []
    for name, obj in CASES.items():
        base = baselines(obj)
        whole = show(obj, 10**9)
        times = []
        for _ in range(5):
            start = time.perf_counter()
            small = show(obj, 1000)
            times.append(time.perf_counter() - start)
        for budget in (100, 300, 1000, 4000):
            outputs.append((name, budget, show(obj, budget)))
        row = [
            tokens(base["json"]) if "json" in base else "",
            tokens(base["json indent=2"]) if "json indent=2" in base else "",
            tokens(base.get("repr") or base["format_exc"]),
            tokens(whole),
            tokens(small),
            "yes" if small != whole else "no",
            f"{sorted(times)[2] * 1000:.1f}",
        ]
        print(f"| {name} | {' | '.join(map(str, row))} |")

    print("\nDefault estimate / real tokens, over show() output at four budgets:\n")
    print("| tokenizer | lowest | median | highest | outputs over budget |")
    print("|---|--:|--:|--:|---|")
    for name in real:
        ratios = sorted((estimate_tokens(t) / tokens(t, name), n, b) for n, b, t in outputs)
        over = [f"{n} at {b}: {tokens(t, name)}" for n, b, t in outputs if tokens(t, name) > b]
        middle = ratios[len(ratios) // 2][0]
        print(
            f"| {name} | {ratios[0][0]:.3f} ({ratios[0][1]}) | {middle:.2f} "
            f"| {ratios[-1][0]:.2f} ({ratios[-1][1]}) | {'; '.join(over) or 'none'} |"
        )


if __name__ == "__main__":
    main()
