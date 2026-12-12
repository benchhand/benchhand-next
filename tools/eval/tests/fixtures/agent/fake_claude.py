# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""A scripted stand-in for Claude Code in the agent tests: never a model. ``make_host`` writes a ``claude``
executable that runs this file with a behaviour file. It reads the ``--mcp-config`` the harness wrote, starts the
relay that config names with its ``env``, makes the behaviour's tool calls through it, and prints a stream-json
transcript as ``claude -p --output-format stream-json`` does.

The behaviour, JSON: ``launch`` and ``resume``, each a list of tool names to call (``flow.transition`` quotes the
prompt it was given); ``new_session_on_resume``; ``leak``, a variable whose value it prints on stdout and stderr;
``write``, a project file it writes with its own Write tool; ``tools``, the tools its init event lists."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any


def _value(argv: list[str], flag: str) -> str | None:
    return argv[argv.index(flag) + 1] if flag in argv else None


def _calls(config: dict[str, Any], names: list[str], prompt: str) -> list[dict[str, Any]]:
    server = config["mcpServers"]["benchhand"]
    relay = subprocess.Popen(
        [server["command"], *server["args"]],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env={**os.environ, **server["env"]},
    )
    assert relay.stdin is not None and relay.stdout is not None
    requests = [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {}}]
    for number, name in enumerate(names, 1):
        arguments = {"quote": prompt} if name == "flow.transition" else {}
        params = {"name": name, "arguments": arguments}
        requests.append({"jsonrpc": "2.0", "id": number, "method": "tools/call", "params": params})
    replies = []
    for request in requests:
        relay.stdin.write(json.dumps(request).encode() + b"\n")
        relay.stdin.flush()
        replies.append(json.loads(relay.stdout.readline()))
    relay.stdin.close()
    relay.wait(30)
    return replies


def main() -> None:
    behaviour = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    argv = sys.argv[2:]
    resumed = _value(argv, "--resume")
    session = resumed or _value(argv, "--session-id") or ""
    if resumed and behaviour.get("new_session_on_resume"):
        session = str(uuid.uuid4())
    prompt = argv[-1]
    config = json.loads(Path(_value(argv, "--mcp-config") or "").read_text(encoding="utf-8"))
    names = behaviour["resume" if resumed else "launch"]
    tools = behaviour.get("tools", ["mcp__benchhand__flow_guide"])
    print(json.dumps({"type": "system", "subtype": "init", "session_id": session, "tools": tools}))
    for reply in _calls(config, names, prompt)[1:]:
        content = [{"type": "tool_use", "name": "mcp__benchhand__call"}]
        print(json.dumps({"type": "assistant", "message": {"content": content}}))
        print(
            json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content": reply}]}})
        )
    if behaviour.get("write") and not resumed:
        project = Path(config["mcpServers"]["benchhand"]["args"][5])
        (project / behaviour["write"]).write_text("written by the host\n", encoding="utf-8")
        print(
            json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Write"}]}})
        )
    if behaviour.get("leak"):
        secret = os.environ.get(behaviour["leak"], "")
        print(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": secret}]}}))
        print(f"debug: {secret}", file=sys.stderr)
    result = "All done: the bracket is added and checked."
    print(json.dumps({"type": "result", "session_id": session, "num_turns": 2, "result": result}))


if __name__ == "__main__":
    main()
