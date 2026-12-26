"""Plays the part of the claude program in tests. Contacts nothing.

It takes the same options, starts the tool server it is given, and prints events in the
shape of Claude Code's stream-json output. The first argument says how to behave.
"""

import json
import os
import subprocess
import sys

mode, args = sys.argv[1], sys.argv[2:]


def option(name):
    return args[args.index(name) + 1]


def say(**event):
    print(json.dumps(event), flush=True)


prompt = sys.stdin.read()
servers = json.loads(option("--mcp-config"))["mcpServers"]
model = "claude-other" if mode == "other-model" else option("--model")
server, tools = None, []


def ask(method, **params):
    server.stdin.write(
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}) + "\n"
    )
    server.stdin.flush()
    return json.loads(server.stdout.readline())["result"]


if servers:
    spec = servers["data"]
    server = subprocess.Popen(
        [spec["command"], *spec["args"]], env={**os.environ, **spec["env"]}, text=True,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )  # fmt: skip
    ask("initialize", protocolVersion="2025-06-18")
    tools = [f"mcp__data__{tool['name']}" for tool in ask("tools/list")["tools"]]
if mode == "extra-tool":
    tools.append("Bash")
say(type="system", subtype="init", tools=tools)
if mode == "crash":
    sys.exit(1)

calls = 0
hungry = (
    {"usage": {"input_tokens": 10_000, "cache_read_input_tokens": 90_000}}
    if mode == "hungry"
    else {}
)
wanted = (
    {"normal": 2, "greedy": 50, "hungry": 9}.get(mode, 0) if server else {"greedy": 5}.get(mode, 0)
)
for _ in range(wanted):
    calls += 1
    for _part in range(2):  # Claude Code repeats a message's id for each part of it.
        say(type="assistant", message={"id": f"m{calls}", "model": model, **hungry})
    if server:
        name = tools[0].rpartition("__")[2]
        arguments = {"start": 0, "stop": 50} if name == "read" else {"path": "nope"}
        ask("tools/call", name=name, arguments=arguments)
if mode == "talkative":
    hungry = {"usage": {"output_tokens": 2000}}
calls += 1
say(type="assistant", message={"id": f"m{calls}", "model": model, **hungry})
usage = {
    "input_tokens": 10,
    "cache_creation_input_tokens": 20,
    "cache_read_input_tokens": 30,
    "output_tokens": 5,
}
say(
    type="result", subtype="success", is_error=mode == "refused", usage=usage,
    modelUsage={model: {}}, total_cost_usd=0.01,
    result=json.dumps({"args": args, "env": sorted(os.environ), "cwd": os.listdir()}) + "\nANSWER: 90",
)  # fmt: skip
if server:
    server.stdin.close()
    server.wait()
