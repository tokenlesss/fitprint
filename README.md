# fitprint

A tidy way to print any Python object within a token limit, for language models, agents and people.

`show()` keeps the structure, prints a few real rows, and marks each gap with its size and the path that shows it.

```text
pip install fitprint
```

```python
from fitprint import show

cities = ["Rome", "Oslo", "Lima"]
orders = [{"id": i, "city": cities[i % 3], "total": i * 1.5} for i in range(5000)]
response = {"status": "ok", "orders": orders, "next": "/orders?page=2"}

print(show(response, budget=150))
```

```text
dict, 3 keys
  status: 'ok'
  orders: list, 5000 dicts as a table
    keys: id int, city str, total float
    0, 'Rome', 0.0
    1, 'Oslo', 1.5
    2, 'Lima', 3.0
    <4996 of 5000 rows omitted, focus='orders[3:4999]', or one key: 'orders[3:4999].id'>
    4999, 'Oslo', 7498.5
  next: '/orders?page=2'
```

Pass a path from the output back to see that part, or search:

```python
print(show(response, budget=150, focus="orders[2500:2503]"))
print(show(response, budget=100, find="lima"))
```

```text
list, 5000 dicts as a table; rows 2500:2503 of 5000
  keys: id int, city str, total float
  2500, 'Oslo', 3750.0
  2501, 'Lima', 3751.5
  2502, 'Rome', 3753.0
1666 matches for 'lima' in 20004 values
  orders[2].city: 'Lima'
  orders[5].city: 'Lima'
  orders[8].city: 'Lima'
  orders[11].city: 'Lima'
  <1662 of 1666 matches omitted, repeat the find with focus='orders[14:5000]'>
```

It has no dependencies, needs Python 3.10 or later, and is an alpha (0.2.0): the output and the API may still change. See the [changelog](https://github.com/tokenlesss/fitprint/blob/main/CHANGELOG.md).

## Logs

A long log keeps as many errors and warnings as fit, and says how much of the rest is alike:

```python
log = "".join(f"10:{i // 60:02}:{i % 60:02} INFO saved order {i}\n" for i in range(3000))
log = log.replace("INFO saved order 1337", "ERROR lost order 1337")

print(show(log, budget=150))
```

```text
str, 3000 lines
  '10:00:00 INFO saved order 0'
  '10:00:01 INFO saved order 1'
  '10:00:02 INFO saved order 2'
  <1334 of 3000 lines omitted, focus='[84:40337]', all like lines shown except for numbers>
  '10:22:17 ERROR lost order 1337'
  <1661 of 3000 lines omitted, focus='[40368:91859]', all like lines shown except for numbers>
  '10:49:59 INFO saved order 2999'
```

## In agent tools and MCP servers

Put `@results.tool` on a function, and it returns its result through `show()`, within the budget:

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

The agent gets this for Oslo:

```text
list, 5000 dicts as a table
  keys: id int, city str, total float
  0, 'Oslo', 0.0
  1, 'Oslo', 1.5
  <4997 of 5000 rows omitted, focus='[2:4999]', or one key: '[2:4999].id'>
  4999, 'Oslo', 7498.5
(Cut to fit. To see more: look(handle='kV3xQm0Zt9aLw2Rb', focus='a path from above'), or find='text' to search.)
```

With the handle, the agent can open another part or search through `results.look`, without a new call to `list_orders`. A result that fits is returned without a handle, and isn't kept. If you don't register `results.look`, the text doesn't mention it.

**Keep the order of the decorators.** With `@results.tool` on top, the server keeps the function below it and sends the whole, uncut result, without an error.

It works with `def` and `async def`. Each of these is called through the SDK's own code in the tests, without a model:

- the official `mcp` SDK (2.4), as above. FastMCP 4.2 was tried by hand.
- [OpenAI Agents SDK](https://github.com/tokenlesss/fitprint/blob/main/examples/openai_agents.py) (0.30): `@function_tool` above `@results.tool`.
- [LangChain](https://github.com/tokenlesss/fitprint/blob/main/examples/langchain_agent.py) (1.7): `@tool` above `@results.tool`.
- [Claude Agent SDK](https://github.com/tokenlesss/fitprint/blob/main/examples/claude_agent.py) (0.2): a tool there takes and returns a dict, so it needs a few more lines.

**Whoever has a handle can read the whole result**, so a server with several users needs a separate `Results` for each of them. Results stay in memory, up to about 100 MB and an hour. [More about tools](https://github.com/tokenlesss/fitprint/blob/main/docs/guide.md#tools-what-to-know).

## In a database tool, without focus

Where the reader can't call `show()` again, a `focus` path is no help. `hints=False` leaves such advice out and keeps every count. Your own text instead is added as the last line, when something was left out and there is room:

```python
import sqlite3

db = sqlite3.connect(":memory:")
db.execute("CREATE TABLE orders (id, city, total)")
db.executemany("INSERT INTO orders VALUES (:id, :city, :total)", orders)


def run_query(sql: str) -> str:
    cursor = db.execute(sql)
    names = [column[0] for column in cursor.description]
    rows = [dict(zip(names, row)) for row in cursor.fetchmany(200)]
    return show(rows, budget=100, hints="At most 200 rows are read. Use LIMIT and OFFSET for others.")


print(run_query("SELECT * FROM orders"))
```

```text
list, 200 dicts as a table
  keys: id int, city str, total float
  0, 'Rome', 0.0
  1, 'Oslo', 1.5
  2, 'Lima', 3.0
  <196 of 200 rows omitted>
  199, 'Oslo', 298.5
At most 200 rows are read. Use LIMIT and OFFSET for others.
```

Limit the rows when you fetch them, as `fetchmany` does here: `show()` can't undo loading too much into memory. Its counts are about the rows it gets, not about the whole table.

## What it handles

Strings, logs, bytes, numbers, dicts, lists, tuples, sets, dataclasses, named tuples, enums, exceptions, dates, UUIDs, pydantic models, numpy arrays, pandas, polars and pyarrow tables, responses from requests and httpx, finished commands, emails, and zip and tar archives. Lists of similar dicts become a table. Text that holds JSON, such as the body of a response, is shown as what it holds when it doesn't fit: `body: JSON in str, 9690 chars: list, 200 dicts as a table`. Anything else is shown by its own `repr`, or by its attributes if it doesn't define one. For [your own types](https://github.com/tokenlesss/fitprint/blob/main/docs/guide.md#your-own-types), define `__agent_repr__` or use `register`.

- **It stays in budget**, as measured by the token counter in use. The default is an estimate; pass your model's counter for an exact budget: `show(obj, 1000, count=my_counter)`. [Details](https://github.com/tokenlesss/fitprint/blob/main/docs/guide.md#counting-tokens).
- **It says what is missing.** Omitted counts are exact, or marked as unknown.
- **It leaves your object alone.** Iterators aren't consumed, properties aren't called, nothing is changed.
- **It doesn't raise because of the object.** A broken `__repr__` or a cycle is reported in the text.

`show(error)` puts the root cause of an exception first, and your own frames before those of libraries. For a failed command or web request it also shows what the command wrote, or the body of the response.

## Command line

```text
fitprint data.json --budget 300
fitprint data.csv --focus "[100:110]"
fitprint data.json --find "timeout"
curl -s https://example.com/api | fitprint
```

`python -m fitprint` does the same. It reads JSON, JSON Lines, CSV (with commas or semicolons), TSV and plain text; for CSV from a pipe, add `--format csv`. The whole file is loaded into memory. CSV values stay strings.

## Limits

- **Hiding secrets is a safety net, not a guarantee.** It goes by names and by the form of addresses, so it can miss a secret. Don't rely on it for data you must not leak. What is hidden always says `<hidden>`, or counts what isn't shown. The tests check these:
  - Objects of requests, httpx, aiohttp and `urllib`: `auth`, cookies, and headers whose names suggest a secret. In a SQLAlchemy URL, the password.
  - Fields of classes, when they hold text and are named like `password`, `secret`, `token` or `api_key`: dataclasses, attrs, pydantic, named tuples, database rows, plain objects and botocore credentials. `repr=False` and `SecretStr` are respected.
  - Addresses in error messages, their notes and causes: the user and password, and query values with names such as `token` or `api_key`. The rest of a message is shown as it is.
  - The same names in a `repr` and in the source lines of a traceback, when written like `password='...'`.

  Shown as they are: plain dicts and strings, also a dict of headers, a DataFrame, the body of a response or an email, and a traceback you pass as text.
- **It doesn't make data safe to read.** Text from outside can still contain a prompt injection, or something that looks like an omission marker.
- **Tiny budgets.** Below roughly 100 tokens there may be room only for what is there, such as `<list, 5000 items omitted, focus='[0]' for one: dicts with id int, p str>`. Below roughly 30, even that may not fit, and with 1 or 2 tokens the result can be `...` or empty.
- **An object's own `repr` runs.** If it's slow or does I/O (a lazy database query, for example), so does `show()`. Use `register` for such types.
- **Tables over 100,000 rows** take their schema from the first and last 50,000, and say so.
- **Sets** are sorted when they hold plain values. Other sets keep Python's order, which can differ between runs.
- **It isn't shown to make agents better.** In two small tests, agents did no better with it than with cut-off text and tools to read on and search. [The results](https://github.com/tokenlesss/fitprint/blob/main/docs/guide.md#do-agents-do-better-with-it).

## Usage counts

Off, unless you turn them on with `fitprint usage on`. Even then, **nothing is sent in this version**: the counts stay on your computer, and never hold what you show. [What is counted](https://github.com/tokenlesss/fitprint/blob/main/docs/guide.md#usage-counts).

## More

The [guide](https://github.com/tokenlesss/fitprint/blob/main/docs/guide.md) explains the output, search, tools and the benchmark. Coding agents can read [AGENTS.md](https://github.com/tokenlesss/fitprint/blob/main/AGENTS.md).

## Disclaimer

fitprint comes as is, without any warranty. You use it at your own risk. As far as the law allows, its author isn't liable for any damage or loss that comes from using it. The full terms are in the [LICENSE](https://github.com/tokenlesss/fitprint/blob/main/LICENSE) file.

## License

MIT
