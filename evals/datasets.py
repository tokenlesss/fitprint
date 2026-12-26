"""The data that the questions are about: the object, and its full plain text."""

from __future__ import annotations

import json
import os
import random
import traceback
from functools import cache
from pathlib import Path

import pandas as pd

from .shop_app import failure

WORDS = (
    "invoice delivery account refund parcel login address payment order email receipt voucher "
    "arrived missing late wrong twice again never today please asked waiting changed sent"
).split()


def _ids(seed, count):
    """Ids in no order, so that an id says nothing about where its record is."""
    return random.Random(seed).sample(range(1000, 10_000), count)


def _tickets():
    rng = random.Random(41)
    ids = _ids(51, 90)
    tickets = []
    for i in range(90):
        ticket = {
            "id": ids[i],
            "title": " ".join(rng.choices(WORDS, k=5)),
            "status": rng.choice(["open", "waiting", "solved"]),
            "priority": rng.choice(["low", "normal", "normal", "urgent"]),
            "customer": {
                "name": f"{rng.choice(['Asha', 'Bruno', 'Chloe', 'Dmitri'])} {rng.choice('KLMNPR')}.",
                "country": rng.choice(["India", "Brazil", "France", "Kenya", "Japan"]),
            },
            "tags": rng.sample(["billing", "shipping", "app", "returns"], 2),
            "body": " ".join(rng.choices(WORDS, k=rng.randrange(25, 45))),
        }
        if i in (22, 37, 58, 71):
            ticket["merged_into"] = ids[rng.randrange(90)]
        tickets.append(ticket)
    return {"page": 1, "tickets": tickets, "has_more": False}


def _sales():
    rng = random.Random(42)
    ids = _ids(52, 300)
    rows = [
        {
            "code": f"S-{ids[i]}",
            "day": f"2026-{i // 28 + 1:02}-{i % 28 + 1:02}",
            "region": rng.choice(["North", "South", "East", "West"]),
            "product": rng.choice(["lamp", "chair", "desk", "shelf", "rug"]),
            "units": rng.randrange(1, 90),
            "discount": rng.choice([None, 5, 10, 15]),
        }
        for i in range(300)
    ]
    rows[171]["units"] = 97
    return pd.DataFrame(rows)


def _log():
    rng = random.Random(43)
    ids = _ids(53, 400)
    lines = []
    for i in range(400):
        stamp = f"2026-11-04 03:{i // 60:02}:{i % 60:02}"
        worker = rng.randrange(1, 9)
        if i == 233:
            lines.append(f"{stamp} ERROR worker-5 upload rejected, code E4417, bucket is read-only")
        elif rng.random() < 0.06:
            lines.append(f"{stamp} WARN worker-{worker} queue is {rng.randrange(80, 99)}% full")
        else:
            lines.append(
                f"{stamp} INFO worker-{worker} finished job J-{ids[i]} in {rng.randrange(20, 900)} ms"
            )
    return "\n".join(lines)


def _metrics():
    rng = random.Random(44)
    names = (
        "gateway auth search catalog cart billing mail images stock reviews export admin".split()
    )
    return {
        name: {
            "version": f"{rng.randrange(1, 6)}.{rng.randrange(10)}.{rng.randrange(10)}",
            "healthy": name != "images",
            "latency_ms": [rng.randrange(10, 400) for _ in range(180 + 5 * i)],
        }
        for i, name in enumerate(names)
    }


def _settings():
    return {
        "theme": "dark",
        "editor": {"tab_size": 4, "ruler": 100, "font": {"family": "Iosevka", "size": 13}},
        "sync": {"enabled": True, "every_minutes": 45, "exclude": ["*.log", "tmp/"]},
        "plugins": ["git", "spelling", "outline"],
    }


def _full_traceback(error):
    """What format_exc prints, with neutral folders instead of this computer's."""
    text = "".join(traceback.format_exception(error))
    text = text.replace(str(Path(__file__).parent), "/app")
    return text.replace(os.path.dirname(os.__file__), "/usr/lib/python3")


@cache
def load() -> dict[str, tuple[object, str]]:
    tickets, sales, log, metrics, settings = _tickets(), _sales(), _log(), _metrics(), _settings()
    error = failure()
    return {
        "tickets": (tickets, json.dumps(tickets)),
        "sales": (sales, sales.to_csv(index=False)),
        "log": (log, log),
        "metrics": (metrics, json.dumps(metrics)),
        "settings": (settings, json.dumps(settings)),
        "traceback": (error, _full_traceback(error)),
    }


DESCRIPTION = {
    "tickets": "a support API's response, as a Python dict",
    "sales": "a table of sales, as a pandas DataFrame",
    "log": "a server log, as a string",
    "metrics": "metrics for each service, as a Python dict",
    "settings": "an editor's settings, as a Python dict",
    "traceback": "an exception that a Python program raised",
}
