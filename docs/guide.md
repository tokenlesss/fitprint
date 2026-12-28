# Guide

The details behind the [README](https://github.com/tokenlesss/fitprint/blob/main/README.md).

## Reading the output

| Text | Meaning |
|---|---|
| `<96 of 100 items omitted, focus='x[2:98]'>` | 96 items are missing here. `show(obj, focus='x[2:98]')` shows them, again within the budget. |
| `<... focus='data.items': dicts with id int, user dict>` | What the missing part holds. All of these dicts have `id` and `user`. |
| `dicts with id; in some k0, k1 and 3 more` | Every dict that was read has `id`. The other five keys are only in some of them. |
| `list (first 1000 read)` | Only these items were looked at, so later ones can be of another kind. |
| `'some te'...+391` | In a table row, 391 more characters were cut. The last line of the output gives an example path. |
| `JSON in str, 9690 chars: list, ...` | A text of 9690 characters that holds JSON, shown as what it holds. |
| `-` in a table row | This row doesn't have that key. `None` means that it does, and the value is `None`. |
| `name: 1` | The key is the string `'name'`. Keys that aren't plain names are quoted: `'1': 1` and `1: 1` differ. |

Focus paths look like Python: `users[3].name`, `['any key']`, `[10:20]`. Three forms are extra: `users[10:20].name` is one key of many rows, or one column of a table (`users[10:20].address.city` works too), `{10:20}` picks keys or columns by position, and `{4}` is the value of the fifth key. A path that leads nowhere raises `FocusError`, with the keys that do exist.

When space is tight, the names of keys, columns and fields come before more rows, because you can't ask for a key you can't see. The same description is given only once. A type with its own text (`register` or `__agent_repr__`) is only named, without its fields.

## JSON inside text

A `str` or `bytes` that doesn't fit, and is a JSON object or list as a whole, is shown as the dict or list that it holds. The path step `{json}` goes inside: `body{json}[3].id`, or `{json}[3].id` when the text is the object itself. It can't be mixed up with a key called json, which is `.json`. `body[0:500]` still gives the characters of the text.

- Text that fits is shown as it is. In a table row, long text is cut as before, and the last line gives the path inside.
- `find` searches what a text of more than 120 characters holds, and counts its keys separately. If nothing in there matches, it searches the text itself, so `'"id": 17,'` is found too.
- Text with the same key twice in one object stays text, since a dict would drop one. So does JSON nested more than 200 levels deep, and text beyond 5,000,000 characters in one call. For the last of these, `find` says that it searched some of it as plain text.
- What it holds is treated like any other dict or list, so [nothing in it is hidden](https://github.com/tokenlesss/fitprint/blob/main/README.md#limits). A field of a class that is hidden stays hidden.

## Without focus paths

`show(obj, hints=False)` is for readers who can't call `show()` themselves, such as an agent that only gets the text of your tool. It leaves out focus paths, the numbers of table rows, and the advice to search or to raise the budget. What is missing is still counted: `<190 of 200 rows omitted>`.

`hints="Use LIMIT and OFFSET to see more rows."` does the same and adds your text as the last line, once, and only if something was left out. It counts towards the budget. When the budget is too small for both, the object comes first and your text is dropped. With `find`, it is added when not all matches are listed, or when the search stopped early.

The place of each match in a `find`, and the place a cycle leads back to, are still given. What your own `__agent_repr__` or `register` function returns is used as it is, so pass `hints=False` there too if it calls `show()`. `Results` has its own hint, which names its `look` tool.

## Logs and other text of many lines

Text of 12 lines or more that doesn't fit is shown by its lines when that helps: when most lines are alike, or when a few of them look like an error or a warning. Other text keeps its start and its end.

- Two lines are alike if they differ only in words that hold a digit: numbers, times, ids.
- The first and the last line come first, then errors and warnings, then one line of each other kind, then more of the start and the end. They are shown in the order of the text.
- What looks like an error or a warning is a guess from words such as `ERROR`, `WARNING`, `FAILED`, `Traceback` or `error:`. A marker says how many such lines it left out.
- The counts are exact. The range in a marker is in characters, so it works as `focus`.

## Tools: what to know

It works with `def` and `async def`, and doesn't depend on a framework: the name, docstring and parameters stay as they are, and the return type becomes `str`. It's checked with the official `mcp` SDK 2.4 and FastMCP 4.2. Put it under the framework's own decorator, and only on tools that return data: images and other content objects would become text too. Both SDKs also send the text a second time as structured content; pass `structured_output=False` to `server.tool()` in `mcp`, or `output_schema=None` in FastMCP, to avoid that.

- **`look` has to be registered.** The text mentions `look`, and results are kept, only after `results.look` was read from the object, which registering it does. Otherwise the text has no focus paths. If your own function calls `results.look` later, use `Results(look=True)`.
- **The order of the decorators.** `@results.tool` goes directly above `def`. The other way round, most frameworks have already taken the original function, and send the whole result. That can't be detected.
- **Who can read what.** Whoever has a handle can read the whole result, including parts that were cut. Handles are random and can't be guessed, but a server with several users needs a separate `Results` for each user or session.
- **Memory.** Results stay in this process only: at most 50, about 100 MB together, each for at most an hour. Change that with `Results(max_results=..., max_bytes=..., max_age=...)`. The oldest are dropped first. A result over `max_bytes` on its own isn't kept, and its text says so.
- **How size is counted.** It's an estimate, made in a few milliseconds from samples of long containers, so it can be off, mostly when the entries differ a lot in size. Memory outside Python that an object doesn't report isn't counted.
- **No timer.** Expired results can't be opened any more, but their memory is freed at the next call to a tool or `look`, or by `len(results)`. There is no background thread. `results.clear()` drops all.
- **It's a reference, not a copy.** If your code changes the object later, `look` shows the changed object.
- **Several processes.** A handle only works in the process that made it.

## Searching

`show(obj, find="text")` looks for a literal text, ignoring case, in every value. It gives the exact number of matches, and a focus path for each one that fits in the budget. Matches in keys are counted separately. Add `focus` to search one part only.

If something wasn't searched, the first line says "at least" and `SEARCH LIMITED`, with the reason. That happens after 1,000,000 values, below 200 levels, and for iterators, private or hidden fields, and objects with their own `__agent_repr__`. Local variables in tracebacks are never searched.

## Exceptions

`show(error)` puts the root cause first and your own frames before library frames. It never reads local variables.

An error of a failed command has `stderr` and `stdout` in its output, and a failed response of requests or httpx has `response.body`, when they were captured or read. Both work as a focus: `show(error, focus="stderr")`. In the output of a command, passwords in addresses and values written like `password='...'` are hidden; everything else is shown.

## Your own types

Define `__agent_repr__`. Your library doesn't need to depend on fitprint:

```python
class Invoice:
    def __agent_repr__(self, budget: int) -> str:
        return f"Invoice {self.number}, {len(self.lines)} lines"
```

For a type you don't own, register a function:

```python
from fitprint import register


@register(Fraction)
def _(value, budget):
    return f"{value.numerator}/{value.denominator}"
```

`budget` is the space on offer, and a function can be called several times with different budgets. Text that is over it gets cut. If a function raises, or doesn't return a string, the default is used.

## Counting tokens

By default the budget is measured with an estimate that needs no tokenizer and is meant to err high. For an exact budget, pass your model's counter:

```python
import tiktoken

encoding = tiktoken.get_encoding("o200k_base")
show(obj, 1000, count=lambda text: len(encoding.encode(text)))
```

In the [benchmark](#benchmark) below the estimate was once under the real count, by one token in 221, and no output went over its budget. It isn't a bound, though. In a separate stress test it came out at about half the real count for random rare Chinese characters, and 8% under for Thai with cl100k_base. In the other direction it can be several times too high for some scripts, such as Tamil with o200k_base, which wastes budget. It hasn't been compared with Claude, Gemini or Llama tokenizers. Some tokenizers use one token per digit, so numeric data can go over with them.

## Usage counts

fitprint can count which of its features you use. This is off by default, and only you can turn it on, with `fitprint usage on` in a terminal. **Nothing is sent in this version**, even if you turn it on: there is nowhere to send it yet, so the counts stay on your computer. If a later version can send them, it won't until you say yes again.

The first time a program uses one of these, it notes the date and a 1: showed something, used the `fitprint FILE` command, a focus path, `find`, a focus path that led nowhere, an own token counter, `register`, `Results.tool`, `Results.look`. A report has the totals, the versions of fitprint and Python, and your system, such as Windows. It never has the data you show, focus paths, search texts, handles, names of functions or tools, file names, your user or computer name, or an ID.

- `fitprint usage` shows whether it's on, every name it would count, and the exact report.
- `fitprint usage off` turns it off and deletes what was stored.
- `DO_NOT_TRACK=1` keeps it off, and so does `CI`.

While it's off, fitprint looks once in each program for the file that means "on", and stores nothing.

## Benchmark

Run it with `uv run --group bench python benchmarks/bench.py`. The data is synthetic, made from a fixed seed. Counts are o200k_base tokens, on the machine it was last run on (Apple M4, Python 3.13). "cut?" says whether the 1000-token output leaves anything out compared with "whole".

| data | json | json indent=2 | repr / format_exc | whole | budget 1000 | cut? | ms |
|---|--:|--:|--:|--:|--:|---|--:|
| API response, 100 issues | 17248 | 19825 | 17248 | 14196 | 819 | yes | 17.0 |
| 20 flat records | 361 | 502 | 361 | 221 | 221 | no | 0.1 |
| nested config, small | 103 | 143 | 103 | 102 | 102 | no | 0.1 |
| one small dict | 12 | 16 | 12 | 11 | 11 | no | 0.0 |
| one short string | 4 | 4 | 4 | 4 | 4 | no | 0.0 |
| log text, 2000 lines | 46001 | 46001 | 46001 | 46001 | 805 | yes | 13.0 |
| 10,000 integers | 39000 | 49002 | 39000 | 39000 | 995 | yes | 24.5 |
| 300 random hex ids | 7511 | 7813 | 7511 | 7511 | 727 | yes | 2.3 |
| Chinese text | 3301 | 3301 | 3302 | 3302 | 578 | yes | 2.8 |
| DataFrame, 5000 x 3 | 74002 |  | 152 | 64025 | 987 | yes | 34.0 |
| array, 1000 x 8 |  |  | 281 | 81485 | 951 | yes | 9.7 |
| exception through pandas |  |  | 459 | 224 | 224 | no | 0.2 |
| exception, one own frame |  |  | 87 | 45 | 45 | no | 0.0 |

Default estimate / real tokens, over show() output at four budgets:

| tokenizer | lowest | median | highest | outputs over budget |
|---|--:|--:|--:|---|
| o200k_base | 1.00 (20 flat records) | 1.20 | 1.75 (one short string) | none |
| cl100k_base | 1.00 (20 flat records) | 1.21 | 1.58 (Chinese text) | none |

Where it doesn't help:

- Without cutting anything ("whole"), small or already compact data saves little or nothing. The large differences come from leaving data out.
- For DataFrames and arrays, their own `repr` is much shorter than a 1000-token `show()`, because it shows fewer rows.
- These numbers measure size, not usefulness. A preview loses data.

## Do agents do better with it?

Not that we could show, so don't pick it for that. Two small tests with one model compared it with plain cut-off text plus tools to read on and search:

| right answers | cut-off text, read and search | `show()` with its tools |
|---|--:|--:|
| first test, `focus` only | 23 of 23 | 20 of 23 |
| second test, other questions, `focus` and `find` | 16 of 16 | 16 of 16 |

The first is too small to be sure, but points against `show()`. In the second everything was right with either, so it can't tell them apart. The difference in tokens used could also be chance.

As a preview without any tools, `show()` got 13 of 23 and cut-off text 5 of 23 in the first test. In the second, neither could answer anything. See [the results](https://github.com/tokenlesss/fitprint/blob/main/evals/results/README.md) of both.
