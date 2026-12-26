"""The tool decorator in FastMCP, called through its own client.

It needs ``uv sync --group agents``. Without it, this is skipped.
"""

import asyncio
import re

import pytest

from fitprint import Results

fastmcp = pytest.importorskip("fastmcp")


def test_server_and_client():
    server = fastmcp.FastMCP("shop")
    results = Results(budget=150)

    @server.tool
    @results.tool
    def list_orders(city: str, n: int = 3000) -> list[dict]:
        """List the orders of a city."""
        return [{"id": i, "city": city} for i in range(n)]

    @server.tool
    @results.tool
    def broken(city: str) -> list[dict]:
        """Always fails."""
        raise ValueError(f"no such city: {city}")

    server.tool(results.look)

    async def main():
        async with fastmcp.Client(server) as client:
            tools = {tool.name: tool for tool in await client.list_tools()}
            assert set(tools) == {"list_orders", "broken", "look"}
            assert tools["list_orders"].description == "List the orders of a city."

            # The client checks structured output against the schema of the tool.
            result = await client.call_tool("list_orders", {"city": "Oslo"})
            text = result.content[0].text
            assert text.startswith("list, 3000 dicts as a table")
            assert result.data == text
            handle = re.search(r"handle='([\w-]{16})'", text)[1]
            found = await client.call_tool("look", {"handle": handle, "focus": "[2000].id"})
            assert found.content[0].text == "2000"

            failed = await client.call_tool("broken", {"city": "Oslo"}, raise_on_error=False)
            assert failed.is_error and "no such city: Oslo" in failed.content[0].text

    asyncio.run(main())
