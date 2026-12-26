"""The examples, called through each SDK's own code, without a model.

They need ``uv sync --group agents``. Without it, they are skipped.
"""

import asyncio
import json
import re
import runpy
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).parent.parent / "examples"


def check(call):
    """``call(name, arguments)`` calls a tool the way the SDK does, and returns its text."""
    text = call("list_orders", {"city": "Oslo"})
    assert text.startswith("list, 5000 dicts as a table\n")
    handle = re.search(r"look\(handle='([\w-]{16})'", text)[1]
    assert call("look", {"handle": handle, "focus": "[9]"}) == "{id: 9, city: 'Oslo', total: 13.5}"
    assert call("look", {"handle": handle, "find": "7498.5"}).startswith("1 match for '7498.5'")
    assert call("look", {"handle": "made-up"}).startswith("Error: unknown or expired handle")


def test_openai_agents():
    pytest.importorskip("agents")
    from agents.tool_context import ToolContext

    tools = {t.name: t for t in runpy.run_path(str(EXAMPLES / "openai_agents.py"))["agent"].tools}
    listed = tools["list_orders"]
    assert listed.description == "List the orders of a city."
    assert listed.params_json_schema["properties"]["city"]["description"] == "The name of the city."
    look = tools["look"].params_json_schema["properties"]
    assert set(look) == {"handle", "focus", "find"}
    assert all(about["type"] == "string" and about["description"] for about in look.values())

    def call(name, arguments):
        text = json.dumps(arguments)
        context = ToolContext(None, tool_name=name, tool_call_id="1", tool_arguments=text)
        return asyncio.run(tools[name].on_invoke_tool(context, text))

    check(call)


def test_langchain():
    pytest.importorskip("langchain_core")
    tools = {t.name: t for t in runpy.run_path(str(EXAMPLES / "langchain_agent.py"))["tools"]}
    assert tools["list_orders"].description == "List the orders of a city."
    assert set(tools["list_orders"].args) == {"city"}
    assert set(tools["look"].args) == {"handle", "focus", "find"}
    check(lambda name, arguments: tools[name].invoke(arguments))
    message = {"name": "list_orders", "args": {"city": "Oslo"}, "id": "1", "type": "tool_call"}
    assert tools["list_orders"].invoke(message).content.startswith("list, 5000 dicts")


def test_claude_agent_sdk():
    pytest.importorskip("claude_agent_sdk")
    import mcp

    server = runpy.run_path(str(EXAMPLES / "claude_agent.py"))["server"]["instance"]

    async def ask(name, arguments):
        async with mcp.Client(server) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            assert set(tools) == {"list_orders", "look"}
            assert "handle at the end" in tools["look"].description
            return (await client.call_tool(name, arguments)).content[0].text

    check(lambda name, arguments: asyncio.run(ask(name, arguments)))
