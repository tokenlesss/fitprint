"""The examples in the README have to show what the code really prints."""

import asyncio
import contextlib
import io
import re
from pathlib import Path

import pytest


def test_example_outputs_are_real():
    text = (Path(__file__).parent.parent / "README.md").read_text(encoding="utf-8")
    pairs = re.findall(r"```python\n(.*?)```\n(?:\n[^\n]*\n)?\n?```text\n(.*?)```", text, re.S)
    pairs = [pair for pair in pairs if "MCPServer" not in pair[0]]
    assert len(pairs) == 4
    scope = {}
    for code, expected in pairs:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            exec(code, scope)
        assert out.getvalue() == expected


def test_links_into_the_guide_exist():
    folder = Path(__file__).parent.parent
    readme = (folder / "README.md").read_text(encoding="utf-8")
    guide = (folder / "docs" / "guide.md").read_text(encoding="utf-8")
    titles = re.findall(r"^## (.+)$", guide, re.M)
    known = {re.sub(r"[^a-z0-9 -]", "", title.lower()).replace(" ", "-") for title in titles}
    links = set(re.findall(r"guide\.md#([\w-]+)", readme)) | set(
        re.findall(r"\(#([\w-]+)\)", guide)
    )
    assert len(links) >= 5
    assert links <= known


def test_tool_example_is_real():
    mcp = pytest.importorskip("mcp")
    pytest.importorskip("mcp.server.mcpserver")  # New in 2.0.
    folder = Path(__file__).parent.parent
    text = (folder / "README.md").read_text(encoding="utf-8")
    ((code, expected),) = re.findall(
        r"```python\n([^`]*results\.look[^`]*)```\n\n[^\n]*\n\n```text\n(.*?)\n```", text, re.S
    )
    assert code in (folder / "AGENTS.md").read_text(encoding="utf-8")
    scope = {}
    exec(code, scope)

    async def call():
        async with mcp.Client(scope["server"]) as client:
            return (await client.call_tool("list_orders", {"city": "Oslo"})).content[0].text

    handle = r"handle='[\w-]{16}'"
    out = asyncio.run(call())
    assert re.sub(handle, "", out) == re.sub(handle, "", expected)
    assert re.search(handle, expected)
