# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""A scripted stand-in for ``benchhand mcp`` in the agent tests: newline-delimited JSON-RPC on stdio, as spec
014's server speaks it. It dumps its environment to ``server-environ.json`` in its working directory, so a test
can check that no credential reached it (FR-047).

- ``flow.guide`` leaves a next action waiting on the user at the ``variant`` gate;
- ``flow.ask`` leaves one waiting on the user at a gate no task scripts, ``clarify``;
- ``flow.transition`` records a gate decision for ``variant`` quoting ``arguments.quote``, in chat;
- ``model.build`` prints a provider host trace line, ``freecad-runtime`` ``build``, on stderr;
- ``fail.write`` refuses, after writing ``design/notes.txt``."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

PROJECT = Path(sys.argv[sys.argv.index("--project") + 1])
DECISION = """---
id: DR-001
kind: gate
title: Concept approved
date: 2026-12-12
status: approved
gate: variant
stage: concept
approval:
  channel: chat
  by: The owner
  quote: {quote}
---

Approved.
"""


def _envelope(status: str = "ok", actions: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    envelope: dict[str, Any] = {"status": status, "warm": True, "findings": [], "next_actions": actions or []}
    if status == "refused":
        envelope["reason"] = "refused for the test"
    return envelope


def _wait(gate: str) -> dict[str, Any]:
    return {
        "tool": "flow.transition",
        "reason": "waits on you",
        "needs_user": True,
        "arguments": {"gate": gate},
    }


def _call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "flow.guide":
        return _envelope(actions=[_wait("variant")])
    if name == "flow.ask":
        return _envelope(actions=[_wait("clarify")])
    if name == "flow.transition":
        decisions = PROJECT / "design" / "decisions"
        decisions.mkdir(parents=True, exist_ok=True)
        text = DECISION.format(quote=json.dumps(arguments["quote"]))
        (decisions / "DR-001-variant.md").write_text(text, encoding="utf-8")
        return _envelope()
    if name == "model.build":
        print("a line that isn't a trace", file=sys.stderr, flush=True)
        print(json.dumps({"runtime": "freecad-runtime", "step": "build"}), file=sys.stderr, flush=True)
        return _envelope()
    if name == "fail.write":
        (PROJECT / "design").mkdir(exist_ok=True)
        (PROJECT / "design" / "notes.txt").write_text("left behind\n", encoding="utf-8")
        return _envelope("refused")
    return _envelope("error")


def main() -> None:
    Path("server-environ.json").write_text(json.dumps(dict(os.environ)), encoding="utf-8")
    for line in sys.stdin:
        message = json.loads(line)
        if "id" not in message:
            continue
        method = message["method"]
        if method == "initialize":
            result: dict[str, Any] = {"protocolVersion": "2025-06-18", "capabilities": {}}
        elif method == "tools/list":
            result = {"tools": [{"name": "flow.guide"}, {"name": "flow.transition"}]}
        else:
            params = message["params"]
            result = {"structuredContent": _call(params["name"], params.get("arguments") or {})}
        print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}), flush=True)


if __name__ == "__main__":
    main()
