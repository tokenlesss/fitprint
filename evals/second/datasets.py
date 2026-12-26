"""The second test's data: the object, and its full plain text. Nothing is shared with the first."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from functools import cache

import pandas as pd

ADJECTIVES = "Quiet Broken Seventh Paper Winter Hollow Copper Narrow Distant Salt".split()
NOUNS = "Harbour Orchard Lantern Ferry Staircase Meadow".split()


def _codes(rng, prefix, count):
    """Codes in no order, so that a code says nothing about where its record is."""
    return [f"{prefix}-{n}" for n in rng.sample(range(100, 1000), count)]


def _library():
    rng = random.Random(201)
    titles = [f"The {a} {n}" for a in ADJECTIVES for n in NOUNS]
    books = [
        {"code": code, "title": title, "shelf": rng.choice("ABCDE"), "copies": copies}
        for code, title, copies in zip(
            _codes(rng, "B", 36), rng.sample(titles, 36), rng.sample(range(2, 60), 36), strict=True
        )
    ]
    members = [
        {"code": code, "name": f"{first} {last}.", "town": town}
        for code, first, last, town in zip(
            _codes(rng, "M", 20),
            rng.choices(["Edda", "Joren", "Mirela", "Tomas", "Yusuf"], k=20),
            rng.choices("BDFGHT", k=20),
            rng.choices(["Alvik", "Brenna", "Corvo", "Dunmere"], k=20),
            strict=True,
        )
    ]
    loans = []
    for i, code in enumerate(_codes(rng, "L", 60)):
        day = rng.randrange(1, 20)
        out, back = f"2026-{i // 10 + 3:02}-{day:02}", f"2026-{i // 10 + 3:02}-{day + 8:02}"
        member = members[6 if i % 9 == 4 else rng.randrange(20)]["code"]
        loans.append(
            {
                "code": code,
                "out": out,
                "book": books[rng.choice([j for j in range(36) if j != 17])]["code"],
                "member": member,
                "back": None if rng.random() < 0.35 else back,
            }
        )
    loans[33]["book"] = books[17]["code"]  # The only loan of this book.
    loans[41]["back"] = "2026-06-28"  # Before it went out, in July.
    return {"books": books, "members": members, "loans": loans}


def _machine():
    rng = random.Random(202)
    codes = iter(_codes(rng, "P", 200))
    kilos = iter(rng.sample(range(11, 999), 200))

    def part(level):
        made = {
            "part": next(codes),
            "material": rng.choice(["brass", "steel", "resin"]),
            "maker": rng.choice(["Norvik", "Tessel", "Omarro", "Quill"]),
            "grams": next(kilos),
        }
        if level < 3:
            made["holds"] = [part(level + 1) for _ in range(rng.randrange(3, 6))]
        return made

    whole = part(0)
    del whole["holds"][2]["holds"][1]["holds"][1]["maker"]
    return whole


STATIONS = ["Aske", "Berg", "Drev", "Hult", "Kolm", "Sund", "Tarn", "Voss"]


def _weather():
    rng = random.Random(203)
    winds = {station: rng.sample(range(3, 60), 24) for station in STATIONS}
    rows = []
    for hour in range(24):
        for station in STATIONS:
            rows.append(
                {
                    "hour": hour,
                    "station": station,
                    "temperature": round(rng.uniform(8, 19), 1),
                    "wind": winds[station][hour],
                    "sky": rng.choice(["clear", "cloud", "fog", "rain"]),
                    "alert": rng.choice(["none", "none", "amber"]),
                }
            )
    rows[13 * 8 + 3]["temperature"] = 141.0
    return pd.DataFrame(rows)


def _handbook():
    rng = random.Random(204)
    things = (
        "ladder trolley pump freezer forklift boiler scanner ramp gate locker crane kettle "
        "press mixer sprayer winch hoist lathe grinder oven chute belt valve tank"
    ).split()
    who = ["the shift leader", "the store keeper", "the duty nurse", "the site manager"]
    counts = [10, 11, 9, 12, 10, 11, 9, 11]
    rules = [(s, n) for s, count in enumerate(counts, 1) for n in range(1, count + 1)]
    missing = (4, 6)
    days = iter(rng.sample(range(5, 700), 90))
    pairs = rng.sample(
        [(t, u) for t in things for u in ("cleaning", "repair", "loan", "check")], 95
    )
    points = {(2, 5): (5, 3), (5, 3): (3, 4)}
    lines = []
    for section, number in rules:
        if number == 1:
            lines.append(f"\nPART {section}\n")
        if (section, number) == missing:
            continue
        thing, use = pairs[len(lines)]
        text = f"{section}.{number} Every {use} of a {thing} is written down by {rng.choice(who)}."
        if (section, number) in points:
            to = points[section, number]
            text += f" How long the record is kept is set by rule {to[0]}.{to[1]}."
        else:
            text += f" The record is kept for {next(days)} days."
        if rng.random() < 0.3:
            text += " A copy goes to the front office."
        lines.append(text)
    return "\n".join(lines).strip()


@dataclass
class Shipment:
    number: str
    town: str
    kilos: int
    carrier: str
    status: str
    boxes_sent: int
    boxes_received: int
    replaces: str | None


def _shipments():
    rng = random.Random(205)
    numbers, kilos = _codes(rng, "SH", 70), rng.sample(range(20, 900), 70)
    found = []
    for i in range(70):
        boxes = rng.randrange(2, 40)
        found.append(
            Shipment(
                numbers[i],
                rng.choice(["Lunde", "Marrow", "Ostby", "Pell"]),
                kilos[i],
                rng.choice(["Dolna", "Ferrand", "Kite"]),
                rng.choice(["held", "moving", "done", "done"]),
                boxes,
                boxes - (rng.randrange(1, 3) if rng.random() < 0.2 else 0),
                None,
            )
        )
    for later, earlier in ((29, 11), (44, 23), (52, 38), (61, 7)):
        found[later].replaces = numbers[earlier]
    found[36].boxes_received = found[36].boxes_sent + 3
    return found


def _devices():
    rng = random.Random(206)
    kinds = ["lamp", "lock", "valve", "camera"]
    numbers = rng.sample(range(100, 1000), 60)
    battery = rng.sample(range(5, 99), 60)
    devices = {}
    names = []
    for i in range(60):
        kind = "hub" if i % 6 == 0 else rng.choice(kinds)
        name = f"{kind}-{numbers[i]}"
        devices[name] = {
            "kind": kind if i != 34 else next(k for k in kinds if k != kind),
            "room": rng.choice(["attic", "cellar", "hall", "porch"]),
            "battery": battery[i],
            "net": {"via": None, "signal": rng.randrange(-90, -30)},
            "model": rng.choice(["T4", "T7", "T9"]),
            "state": rng.choice(["online", "online", "asleep"]),
            "firmware": f"{rng.randrange(1, 9)}.{rng.randrange(10)}.{rng.randrange(10)}",
        }
        names.append(name)
    hubs = names[::6]
    for i, name in enumerate(names):
        if i % 6:
            devices[name]["net"]["via"] = rng.choice(hubs)
    for i, hub in enumerate(hubs[1:]):  # Hubs reach the network through an earlier hub.
        devices[hub]["net"]["via"] = hubs[rng.randrange(i + 1)]
    return devices


@cache
def load() -> dict[str, tuple[object, str]]:
    library, machine, weather = _library(), _machine(), _weather()
    handbook, shipments, devices = _handbook(), _shipments(), _devices()
    return {
        "library": (library, json.dumps(library)),
        "machine": (machine, json.dumps(machine)),
        "weather": (weather, weather.to_csv(index=False)),
        "handbook": (handbook, handbook),
        "shipments": (shipments, repr(shipments)),
        "devices": (devices, json.dumps(devices)),
    }


DESCRIPTION = {
    "library": "a lending library's books, members and loans, as a Python dict",
    "machine": "a machine and the parts that it holds, as nested Python dicts",
    "weather": "one day of weather readings, as a pandas DataFrame",
    "handbook": "a workplace handbook, as a string",
    "shipments": "a list of shipments, as Python dataclass objects",
    "devices": "the devices in a house by name, as a Python dict",
}
