"""Models that are not models, to check the harness. Their results mean nothing."""

from __future__ import annotations

import re
from ast import literal_eval

from fitprint import estimate_tokens

from .harness import Reply, ToolCall, questions


def _size(system, messages):
    return estimate_tokens(system) + sum(estimate_tokens(m["content"]) + 4 for m in messages)


class Searcher:
    """Knows the answers, but gives one only once it has been shown on the page.

    With a tool it reads on, or follows omission markers, until the answer turns up.
    """

    name = "fake-searcher"

    def __init__(self):
        self.answers = {q["question"]: q["answer"] for q in questions()}

    def reply(self, system, messages, tools):
        first = messages[0]["content"]
        answer = next(a for q, a in self.answers.items() if first.endswith(q))
        wanted = [str(a) for a in answer] if isinstance(answer, list) else [str(answer)]
        seen = "\n".join(m["content"] for m in messages if m["role"] != "assistant")
        seen = seen.replace(first.rpartition("\n")[2], "")
        size = _size(system, messages)
        if all(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", seen) for w in wanted):
            text = f"Found it.\nANSWER: {', '.join(wanted)}"
            return Reply(text, size, estimate_tokens(text))
        if tools:
            name = tools[0]["name"]
            arguments = self.next_step(name, messages, seen)
            if arguments:
                call = ToolCall(f"call-{len(messages)}", name, arguments)
                return Reply("", size, 20, [call])
        return Reply("ANSWER: UNKNOWN", size, 5)

    def next_step(self, tool, messages, seen):
        if tool == "read":
            ends = re.findall(r"characters \d+:(\d+) of (\d+)", seen)
            if ends and int(ends[-1][0]) < int(ends[-1][1]):
                return {"start": int(ends[-1][0]), "stop": int(ends[-1][1])}
            return None
        done = {c.arguments["path"] for m in messages for c in m.get("tool_calls", ())}
        for path in re.findall(r"focus=('[^']*'|\"[^\"]*\")", seen):
            if literal_eval(path) not in done:
                return {"path": literal_eval(path)}
        return None


class Scripted:
    """Gives the same replies in order, then repeats the last one."""

    name = "fake-scripted"

    def __init__(self, *replies):
        self.replies = list(replies)
        self.tools = []

    def reply(self, system, messages, tools):
        self.tools.append(tools)
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
