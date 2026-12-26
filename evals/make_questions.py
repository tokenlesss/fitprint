"""Work out the answers from the data and write questions.json. Run once, then frozen.

Answers come from the data itself, never from the output of show().

kind      omitted  the answer is in one place, far from the start and the end
          whole    every record is needed: a preview cannot be enough
          shape    counts, columns, missing keys: what a header can state
          edge     near the start or the end
          control  the data is small enough that nothing is cut
favours   our guess, before any run, at which preview does better without a tool
"""

from __future__ import annotations

import json
from pathlib import Path

from .datasets import load

FILE = Path(__file__).parent / "questions.json"


def build():
    data = {name: obj for name, (obj, _) in load().items()}
    tickets = data["tickets"]["tickets"]
    sales = data["sales"].to_dict("records")
    log = data["log"].split("\n")
    job = log[155].split(" job ")[1].split()[0]
    metrics = data["metrics"]
    versions = [m["version"] for m in metrics.values()]
    assert versions.count(metrics["stock"]["version"]) == 1
    assert max(s["units"] for s in sales[:171] + sales[172:]) < 97

    rows = [
        # dataset, kind, favours, answer type, question, answer
        ("tickets", "shape", "show", "number", "How many tickets are in the response?", len(tickets)),
        ("tickets", "shape", "show", "number", "How many tickets have a 'merged_into' key?",
         sum("merged_into" in t for t in tickets)),
        ("tickets", "omitted", "none", "text", f"What is the status of the ticket with id {tickets[45]['id']}?",
         tickets[45]["status"]),
        ("tickets", "omitted", "none", "text",
         f"Which country is the customer of the ticket with id {tickets[58]['id']} from?",
         tickets[58]["customer"]["country"]),
        ("tickets", "omitted", "none", "number",
         f"Which ticket id was the ticket with id {tickets[37]['id']} merged into?", tickets[37]["merged_into"]),
        ("tickets", "whole", "none", "number", "How many tickets have the priority 'urgent'?",
         sum(t["priority"] == "urgent" for t in tickets)),
        ("tickets", "edge", "show", "number", "What is the id of the last ticket in the list?",
         tickets[-1]["id"]),
        ("tickets", "edge", "cut", "text", "What is the last word of the first ticket's body?",
         tickets[0]["body"].split()[-1]),
        ("sales", "shape", "show", "number", "How many rows of data does the table have?", len(sales)),
        ("sales", "shape", "show", "number", "How many rows have no value for 'discount'?",
         int(data["sales"]["discount"].isna().sum())),
        ("sales", "shape", "none", "list", "What are the names of the table's columns?",
         list(data["sales"].columns)),
        ("sales", "omitted", "none", "text", f"Which region is the sale with code {sales[187]['code']} in?",
         sales[187]["region"]),
        ("sales", "omitted", "none", "number", f"How many units did the sale with code {sales[104]['code']} have?",
         sales[104]["units"]),
        ("sales", "whole", "none", "text",
         "What is the code of the sale with the most units?", sales[171]["code"]),
        ("sales", "whole", "none", "number", "How many sales are in the region 'West'?",
         sum(s["region"] == "West" for s in sales)),
        ("sales", "edge", "show", "text", "What product is in the last row?", sales[-1]["product"]),
        ("sales", "edge", "cut", "number", f"How many units did the sale with code {sales[11]['code']} have?",
         sales[11]["units"]),
        ("log", "omitted", "none", "text", "What error code does the ERROR line give?", "E4417"),
        ("log", "omitted", "none", "text",
         f"At what time (HH:MM:SS) did job {job} finish?", log[155][11:19]),
        ("log", "whole", "none", "number", "How many WARN lines are there?",
         sum(" WARN " in line for line in log)),
        ("log", "edge", "show", "text", "What is the time (HH:MM:SS) on the last line?",
         log[-1][11:19]),
        ("log", "edge", "none", "text", "Which worker is on the first line? Answer in the form worker-N.",
         log[0].split()[3]),
        ("log", "edge", "cut", "text", "Which worker is on the 9th line? Answer in the form worker-N.",
         log[8].split()[3]),
        ("metrics", "shape", "show", "number", "How many services are there?", len(metrics)),
        ("metrics", "shape", "show", "number", "How many latency samples does 'cart' have?",
         len(metrics["cart"]["latency_ms"])),
        ("metrics", "omitted", "show", "text", "Which version is the service 'stock' on?",
         metrics["stock"]["version"]),
        ("metrics", "omitted", "none", "number",
         "What is the latency_ms value of 'search' at index 137, counting from 0?",
         metrics["search"]["latency_ms"][137]),
        ("metrics", "whole", "show", "text", "Which service is not healthy?", "images"),
        ("metrics", "whole", "none", "number", "What is the highest latency_ms value of 'auth'?",
         max(metrics["auth"]["latency_ms"])),
        ("settings", "control", "none", "number", "What is the font size in the editor?", 13),
        ("settings", "control", "none", "list", "Which plugins are listed?",
         ["git", "spelling", "outline"]),
        ("traceback", "shape", "show", "number",
         "How many exceptions are linked in this chain, counting the last one?", 3),
        ("traceback", "edge", "none", "text",
         "What is the class name of the first exception, the root cause?", "JSONDecodeError"),
        ("traceback", "edge", "show", "text", "What is the message of the last exception raised?",
         "nightly import stopped after 2 orders"),
        ("traceback", "omitted", "show", "text",
         "Which function of the program itself, not of a library, called json.loads?", "read_price"),
        ("traceback", "omitted", "cut", "text",
         "In the json package's decoder.py, which method called raw_decode? Give its name only.",
         "decode"),
    ]  # fmt: skip
    return [
        {
            "id": f"{name}-{i:02}",
            "data": name,
            "kind": kind,
            "favours": favours,
            "type": form,
            "question": question,
            "answer": answer,
        }
        for i, (name, kind, favours, form, question, answer) in enumerate(rows, 1)
    ]


if __name__ == "__main__":
    if FILE.exists():
        raise SystemExit(f"{FILE.name} is frozen. Changing it makes a new version of the test.")
    FILE.write_text(json.dumps(build(), indent=1) + "\n", encoding="utf-8")
