"""Serves the tools of a condition to Claude Code, over MCP on standard input/output.

    python -m evals.tool_server DATASET CONDITION CALLS_FILE TEST

It can only read the named dataset, which it builds in memory. Every call is noted in
CALLS_FILE as one JSON line.
"""

from __future__ import annotations

import json
import sys

from . import claude_code


def answer(message, dataset, condition, state, log):
    """The result for one JSON-RPC request."""
    method = message["method"]
    if method == "initialize":
        return {
            "protocolVersion": message["params"]["protocolVersion"],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "data", "version": "1"},
        }
    if method == "tools/list":
        return {
            "tools": [
                {
                    "name": tool["name"],
                    "description": tool["description"],
                    "inputSchema": tool["input_schema"],
                }
                for tool in claude_code.harness.tools_for(condition)
            ]
        }
    if method == "tools/call":
        arguments = message["params"].get("arguments") or {}
        name = message["params"]["name"]
        if state["used"] >= claude_code.harness.MAX_TOOL_CALLS:
            result, failed = "Error: no tool calls left. Answer now.", True
        else:
            result, failed = claude_code.harness.use_tool(dataset, condition, name, arguments)
        state["used"] += 1
        log.write(json.dumps({"tool": name, "arguments": arguments, "error": failed}) + "\n")
        log.flush()
        return {"content": [{"type": "text", "text": result}], "isError": failed}
    if method == "ping":
        return {}
    return None


def main():
    dataset, condition, calls_file, test = sys.argv[1:]
    claude_code.choose(test)
    state = {"used": 0}
    with open(calls_file, "a", encoding="utf-8") as log:
        for line in sys.stdin.buffer:
            message = json.loads(line)
            if "id" not in message or "method" not in message:
                continue  # A notification needs no reply.
            result = answer(message, dataset, condition, state, log)
            reply = {"jsonrpc": "2.0", "id": message["id"]}
            if result is None:
                reply["error"] = {"code": -32601, "message": "not supported"}
            else:
                reply["result"] = result
            sys.stdout.buffer.write(json.dumps(reply).encode() + b"\n")
            sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
