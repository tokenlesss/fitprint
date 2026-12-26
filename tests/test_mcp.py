"""The tool decorator in the official MCP SDK, called through its own client."""

from __future__ import annotations

import asyncio
from typing import Annotated

import pytest
from pydantic import Field

from fitprint import Results

mcp = pytest.importorskip("mcp")
MCPServer = pytest.importorskip("mcp.server.mcpserver").MCPServer  # New in 2.0.


def test_server_and_client():
    server = MCPServer("shop")
    results = Results(budget=150)

    @server.tool()
    @results.tool
    def list_orders(city: Annotated[str, Field(description="A city")], n: int = 3000) -> list[dict]:
        """List the orders of a city."""
        return [{"id": i, "city": city} for i in range(n)]

    @server.tool()
    @results.tool
    async def count_orders(city: str) -> dict[str, int]:
        """Count the orders of a city."""
        return {city: 3000}

    server.tool()(results.look)

    async def main():
        async with mcp.Client(server) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            assert set(tools) == {"list_orders", "count_orders", "look"}
            listed = tools["list_orders"]
            assert listed.description == "List the orders of a city."
            assert listed.input_schema["properties"]["city"]["description"] == "A city"
            assert listed.input_schema["required"] == ["city"]
            assert listed.output_schema["properties"]["result"]["type"] == "string"

            async def call(name, **arguments):
                result = await client.call_tool(name, arguments)
                assert not result.is_error
                return result.content[0].text

            assert await call("count_orders", city="Oslo") == "{Oslo: 3000}"
            text = await call("list_orders", city="Oslo")
            handle = text.split("handle='")[1].split("'")[0]
            assert await call("look", handle=handle, focus="[2000].id") == "2000"
            assert await call("look", handle=handle, focus="[9]") == "{id: 9, city: 'Oslo'}"
            assert await call("look", handle=handle, focus="[9]", find="9") != text
            assert "unknown or expired" in await call("look", handle="made-up")

    asyncio.run(main())
