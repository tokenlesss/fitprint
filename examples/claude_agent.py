"""fitprint in the Claude Agent SDK: pip install fitprint claude-agent-sdk

A tool there gets a dict and returns a dict of content, so the function stays separate.
"""

from claude_agent_sdk import ClaudeAgentOptions, create_sdk_mcp_server, tool

from fitprint import Results

results = Results(budget=300)


@results.tool
def orders_of(city: str) -> list[dict]:
    return [{"id": i, "city": city, "total": i * 1.5} for i in range(5000)]


def text(value: str) -> dict:
    return {"content": [{"type": "text", "text": value}]}


@tool("list_orders", "List the orders of a city.", {"city": str})
async def list_orders(args):
    return text(orders_of(args["city"]))


LOOK = {
    "type": "object",
    "properties": {name: {"type": "string"} for name in ("handle", "focus", "find")},
    "required": ["handle"],
}


@tool("look", results.look.__doc__, LOOK)
async def look(args):
    return text(results.look(**args))


server = create_sdk_mcp_server("shop", tools=[list_orders, look])
options = ClaudeAgentOptions(
    mcp_servers={"shop": server},
    allowed_tools=["mcp__shop__list_orders", "mcp__shop__look"],
)
