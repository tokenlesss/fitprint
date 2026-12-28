# fitprint, for agents

A tidy way to print any Python object within a token limit: `from fitprint import show`.

## Use it when

- You are about to print something whose size you don't know: an API response, parsed JSON, a query result, a DataFrame, a long log.
- You caught an exception and want the cause without the whole traceback: `print(show(error))`. For a failed `subprocess.run(..., check=True)` or web request it includes stderr or the body of the response.
- You want a look at a JSON, JSON Lines, CSV or TSV file: `python -m fitprint FILE --budget 500`.

## Don't use it when

- You need every value. The output is a view, not the data. Compute on the object itself: count, filter and sum in Python, not by reading the output.
- The output will be parsed by a program or written to a file. Use `json.dumps`.
- The object is small. `print(obj)` is as good.
- The object holds secrets. Some credentials are hidden, by name, but that is a safety net and not a guarantee. A plain dict, also one of headers, is shown as it is.
- You already have cut-off text with tools to read on and search. In two small tests `show()` with its tools did no better: 20 against 23 of 23 right (before `find` existed), then 16 of 16 for both. See `evals/results/README.md`.

## In a tool or an MCP server

```python
from fitprint import Results
from mcp.server.mcpserver import MCPServer

server = MCPServer("shop")
results = Results(budget=150)


@server.tool()
@results.tool  # Directly above def.
def list_orders(city: str) -> list[dict]:
    """List the orders of a city."""
    return [{"id": i, "city": city, "total": i * 1.5} for i in range(5000)]


server.tool()(results.look)
```

- Order: the framework's decorator outside, `@results.tool` directly on the function. The other way round sends the whole result, without an error. `def` and `async def` both work.
- OpenAI Agents SDK, LangChain and Claude Agent SDK: see `examples/`.
- The tool now returns `str`. Don't use it where a program reads the result.
- A cut result ends with `look(handle='...')`. Call the `look` tool with that handle and a `focus` path or a `find` text. It answers mistakes with a text that starts with `Error:`.
- Handles expire, and only work in the process that made them. Then call the original tool again.
- Several users on one server: one `Results` for each, since a handle opens the whole result.

## How to use it

```python
print(show(obj, budget=500))
print(show(obj, budget=500, focus="items[20:40]"))  # A path copied from the output.
print(show(obj, budget=500, focus="items[0:90].price"))  # One key of many rows.
print(show(obj, budget=500, find="timeout"))  # Count matches, with a path to each.
print(show(obj, budget=500, hints=False))  # No focus paths, for a reader who can't call show().
```

- `<96 of 100 items omitted, focus='x[2:98]'>` means that 96 items are missing at that spot. Pass the path as `focus`, with the same object. After the path it can say what the items are and which keys they have: `dicts with id int, user dict`. Use those names in the next `focus`.
- `JSON in str, 9690 chars: list, ...` is a text that holds JSON. The path step `{json}` goes inside: `body{json}[3].id`. Don't confuse it with a key called json, which is `.json`.
- A log keeps as many errors and warnings as fit, in their place. A marker there says how many omitted lines are alike, and how many look like an error: follow its path, or use `find`.
- `...+391` in a table row means that 391 more characters, items or keys were cut. The last line gives an example path.
- `-` in a table row means that the key is absent. `None` means that the value is `None`.
- To find something, use `find` rather than paging through rows. It ignores case. `SEARCH LIMITED` and "at least" mean that something wasn't searched.
- Never describe the shown rows as the full data. The header has the real total.
- `fitprint usage on` is for the person to run, not for you. It asks for their own yes.
- `FocusError` means that the path is wrong. Its message lists keys that exist.
- If a marker comes back unchanged, raise the budget.

## Working on this repository

- `uv sync --group bench`, then `uv run pytest`, `uv run mypy` and `uv run ruff check .`.
- No runtime dependencies, and nothing heavy at import: `tests/test_show.py::test_import_is_light` checks it.
- Every omission needs an exact count and a path that leads to the missing part. `tests/test_properties.py` checks both.
- `uv sync --group agents`, then `uv run pytest tests/test_examples.py`, calls the examples through the three agent SDKs, without a model. Otherwise they are skipped.
- `tests/test_mcp.py` runs the tool decorator in the official MCP SDK, without a model.
- `_usage.py` and `tests/test_usage.py` are shared with other packages: change only `PACKAGE`, `COUNTS` and what the text says is left out. `_note.py` connects it, tested in `tests/test_note.py`.
- `evals/` holds two frozen tests of whether agents do better with `show()`. Read `evals/DESIGN.md` and `evals/second/DESIGN.md` first. Don't tune the library on their questions. A new run needs new questions.
- The examples in README.md are run by `tests/test_readme.py`.
