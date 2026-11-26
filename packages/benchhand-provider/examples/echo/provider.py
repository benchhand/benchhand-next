"""The reference provider: ``cli/run`` echoes its input back as ``output``, and as an artifact when the
host offers the ``artifacts`` feature.

Input keys it reads: ``sleep`` (seconds to wait, cancellable), ``format`` (only ``json`` is covered; any
other value gets UNKNOWN coverage) and ``barrier`` (when true, the call returns only once as many barrier
calls are in flight together as its ``maxInFlight``, capped at 16: the kit's ``overlap`` input). Run it
with ``python provider.py``.

The artifact is named after the digest of its bytes, ``echo-<sha256[:16]>.json``: the same input gives the
same file (section 4, reproducible), and concurrent calls that share an ``outDir`` never write one name
with different bytes.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time

from benchhand_provider import (
    Context,
    Coverage,
    HookParamsBase,
    HookResultBase,
    InputUnsupported,
    Provider,
    RequestCancelled,
    contract,
)

provider = Provider("echo", "1.0.0", max_in_flight=4)
BARRIER_SECONDS = 30.0
_barrier = threading.Condition()
_arrived = [0]


def _await_overlap(ctx: Context) -> None:
    """Return once ``maxInFlight`` barrier calls (capped at 16) have arrived; fail after 30 s."""
    need = min(provider.max_in_flight, contract.MAX_IN_FLIGHT_CAP)
    deadline = time.monotonic() + BARRIER_SECONDS
    with _barrier:
        _arrived[0] += 1
        _barrier.notify_all()
        while _arrived[0] < need:
            if ctx.cancelled:
                raise RequestCancelled()
            if time.monotonic() > deadline:
                raise InputUnsupported(f"only {_arrived[0]} of {need} barrier calls arrived")
            _barrier.wait(0.05)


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
    if params.input.get("barrier") is True:
        _await_overlap(ctx)
    if ctx.wait_cancelled(seconds):
        raise RequestCancelled()
    artifacts = []
    if ctx.artifacts:
        data = json.dumps(params.input, sort_keys=True).encode("utf-8")
        name = f"echo-{hashlib.sha256(data).hexdigest()[:16]}.json"
        artifacts.append(ctx.write_artifact(name, data, "application/json", "report"))
    ctx.progress(1.0, message="echoed")
    return HookResultBase(
        coverage=Coverage.model_validate({"status": "pass"}), artifacts=artifacts, output=params.input
    )


if __name__ == "__main__":
    provider.run()
