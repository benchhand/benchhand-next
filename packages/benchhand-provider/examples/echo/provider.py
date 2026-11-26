"""The reference provider: ``cli/run`` echoes its input back as ``output`` and as an ``echo.json`` artifact.

Input keys it reads: ``sleep`` (seconds to wait, cancellable) and ``format`` (only ``json`` is covered; any
other value gets UNKNOWN coverage). Run it with ``python provider.py``.
"""

from __future__ import annotations

import json
from pathlib import Path

from benchhand_provider import (
    Context,
    Coverage,
    HookParamsBase,
    HookResultBase,
    InputUnsupported,
    Provider,
    RequestCancelled,
)

provider = Provider("echo", "1.0.0", max_in_flight=4)


@provider.hook("cli", "run")
def run(params: HookParamsBase, ctx: Context) -> HookResultBase:
    if params.input.get("format", "json") != "json":
        reason = f"echo writes json only, not {params.input['format']}"
        return HookResultBase(
            coverage=Coverage.model_validate({"status": "unknown", "reason": reason}), artifacts=[]
        )
    seconds = params.input.get("sleep", 0)
    if isinstance(seconds, bool) or not isinstance(seconds, int | float) or seconds < 0:
        raise InputUnsupported("sleep must be a number of seconds, 0 or more")
    ctx.progress(0.0, stage="echo")
    if ctx.wait_cancelled(seconds):
        raise RequestCancelled()
    path = Path(params.out_dir) / "echo.json"
    path.write_text(json.dumps(params.input, sort_keys=True), encoding="utf-8")
    ctx.progress(1.0, message="echo.json written")
    return HookResultBase(
        coverage=Coverage.model_validate({"status": "pass"}),
        artifacts=[ctx.artifact(path, "application/json", "report")],
        output=params.input,
    )


if __name__ == "__main__":
    provider.run()
