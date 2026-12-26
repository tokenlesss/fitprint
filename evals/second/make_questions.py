"""Work out the answers from the data and write questions.json. Run once, then frozen.

Answers come from the data itself, never from the output of show(). One question for each
group and dataset. DESIGN.md describes the groups.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .datasets import load

FILE = Path(__file__).parent / "questions.json"
GROUPS = ("pair", "join", "compare", "anomaly")


def the(found):
    """The only item: a question with two right answers would be a mistake."""
    found = list(found)
    assert len(found) == 1, found
    return found[0]


def most(records, key):
    top = max(map(key, records))
    return the(r for r in records if key(r) == top)


def tree(part, above=None):
    yield part, above
    for inner in part.get("holds", ()):
        yield from tree(inner, part)


def build():
    data = {name: obj for name, (obj, _) in load().items()}
    books, members, loans = (data["library"][k] for k in ("books", "members", "loans"))
    parts = list(tree(data["machine"]))
    weather = data["weather"].to_dict("records")
    ships, devices = data["shipments"], data["devices"]
    rules = dict(re.findall(r"^(\d\.\d+) (.*)$", data["handbook"], re.M))
    kept = {n: int(m[1]) for n, t in rules.items() if (m := re.search(r"for (\d+) days", t))}

    member = members[6]["code"]
    book = books[17]
    lent = the(x for x in loans if x["book"] == book["code"])
    inner, outer = parts[len(parts) * 5 // 8]
    while "holds" in inner:  # A part at the lowest level.
        inner, outer = inner["holds"][1], inner
    windy = the(r for r in weather if r["hour"] == 9 and r["station"] == "Kolm")
    kolm = the(r["hour"] for r in weather if r["station"] == "Kolm" and r["wind"] == windy["wind"])
    second = re.search(r"by rule (\d\.\d+)", rules["2.5"])[1]
    third = re.search(r"by rule (\d\.\d+)", rules[second])[1]
    numbers = {s: [int(n.split(".")[1]) for n in rules if n[0] == s] for s in "12345678"}
    gap = the(
        f"{s}.{n}" for s, found in numbers.items() for n in range(1, max(found)) if n not in found
    )
    later = the(s for s in ships if s.replaces == ships[23].number)
    names = list(devices)
    start = names[40]
    above = devices[start]["net"]["via"]
    top = devices[above]["net"]["via"]
    assert top is not None

    rows = [
        # dataset, group, favours, answer type, question, answer
        ("library", "pair", "cut+read", "number",
         f"How many loans of member {member} have not come back (no return date)?",
         sum(x["member"] == member and x["back"] is None for x in loans)),
        ("library", "join", "none", "text",
         f"'{book['title']}' was lent only once. Which town is the member from who borrowed it?",
         the(m["town"] for m in members if m["code"] == lent["member"])),
        ("library", "compare", "show+focus", "text",
         "Which book on shelf C has the most copies? Give its title.",
         most([b for b in books if b["shelf"] == "C"], lambda b: b["copies"])["title"]),
        ("library", "anomaly", "show+focus", "text",
         "One loan came back on a date before it went out. What is the code of that loan?",
         the(x["code"] for x in loans if x["back"] and x["back"] < x["out"])),

        ("machine", "pair", "cut+read", "number", "How many parts are made of brass by Tessel?",
         sum(p["material"] == "brass" and p.get("maker") == "Tessel" for p, _ in parts)),
        ("machine", "join", "show+focus", "text",
         f"Who is the maker of the part that directly holds part {inner['part']}?", outer["maker"]),
        ("machine", "compare", "cut+read", "text",
         "What is the code of the heaviest part made by Norvik?",
         most([p for p, _ in parts if p.get("maker") == "Norvik"], lambda p: p["grams"])["part"]),
        ("machine", "anomaly", "none", "text",
         "One part has no maker given. What is the code of that part?",
         the(p["part"] for p, _ in parts if "maker" not in p)),

        ("weather", "pair", "cut+read", "number",
         "How many readings have fog and an amber alert at the same time?",
         sum(r["sky"] == "fog" and r["alert"] == "amber" for r in weather)),
        ("weather", "join", "none", "number",
         f"What was the wind at Berg in the hour when the wind at Kolm was {windy['wind']}?",
         the(r["wind"] for r in weather if r["station"] == "Berg" and r["hour"] == kolm)),
        ("weather", "compare", "none", "number", "In which hour was the wind at Tarn the strongest?",
         most([r for r in weather if r["station"] == "Tarn"], lambda r: r["wind"])["hour"]),
        ("weather", "anomaly", "show+focus", "number",
         "One temperature is clearly a mistake. In which hour is it?",
         the(r["hour"] for r in weather if r["temperature"] > 50)),

        ("handbook", "pair", "none", "number",
         "How many rules have records that are written down by the duty nurse?",
         sum("by the duty nurse" in t for t in rules.values())),
        ("handbook", "join", "none", "number",
         "For how many days is the record under rule 2.5 kept, if you follow the rules it points to?",
         kept[third]),
        ("handbook", "compare", "cut+read", "text",
         "Which rule has the longest time for keeping a record? Give its number.",
         the(n for n, days in kept.items() if days == max(kept.values()))),
        ("handbook", "anomaly", "none", "text",
         "The rules in each part are numbered without gaps, except that one number is missing. "
         "Which rule number is missing?", gap),

        ("shipments", "pair", "cut+read", "number",
         "How many shipments with the carrier Kite are held?",
         sum(s.carrier == "Kite" and s.status == "held" for s in ships)),
        ("shipments", "join", "none", "text",
         f"Which town did the shipment go to that replaced shipment {ships[23].number}?", later.town),
        ("shipments", "compare", "show+focus", "text",
         "What is the number of the heaviest shipment to Ostby?",
         most([s for s in ships if s.town == "Ostby"], lambda s: s.kilos).number),
        ("shipments", "anomaly", "show+focus", "text",
         "One shipment has more boxes received than sent. What is its number?",
         the(s.number for s in ships if s.boxes_received > s.boxes_sent)),

        ("devices", "pair", "cut+read", "number", "How many devices of model T9 are asleep?",
         sum(d["model"] == "T9" and d["state"] == "asleep" for d in devices.values())),
        ("devices", "join", "none", "text",
         f"{start} reaches the network via a hub, which goes via a second hub. "
         "What is the firmware of the second hub?", devices[top]["firmware"]),
        ("devices", "compare", "cut+read", "text",
         "Which device in the attic has the lowest battery? Give its name.",
         most([n for n in names if devices[n]["room"] == "attic"], lambda n: -devices[n]["battery"])),
        ("devices", "anomaly", "none", "text",
         "Every device's name starts with its kind, except for one. What is the name of that device?",
         the(n for n in names if not n.startswith(devices[n]["kind"]))),
    ]  # fmt: skip
    return [
        {
            "id": f"{name}-{group}",
            "data": name,
            "kind": group,
            "favours": favours,
            "type": form,
            "question": question,
            "answer": answer,
        }
        for name, group, favours, form, question, answer in rows
    ]


if __name__ == "__main__":
    if FILE.exists():
        raise SystemExit(f"{FILE.name} is frozen. Changing it makes a new version of the test.")
    FILE.write_text(json.dumps(build(), indent=1) + "\n", encoding="utf-8")
