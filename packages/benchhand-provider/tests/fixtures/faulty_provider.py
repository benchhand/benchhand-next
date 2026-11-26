"""A provider built on the runtime with one deliberate defect, chosen by ``argv[1]``, for the kit's tests.

Each mode is a defect a provider author can make with the runtime: the runtime can't prevent it, so the kit
must catch it. ``prints-at-startup``, ``returns-after-cancel`` and ``requires-*`` are conformant and must pass.
"""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

if len(sys.argv) > 1 and sys.argv[1] == "prints-at-startup":
    print("loading the faulty provider")  # buffered while stdout is a pipe; must not reach the frames

from benchhand_provider import Context, Coverage, HookParamsBase, HookResultBase, Needs, Provider, contract

MODE = sys.argv[1]

if MODE == "strict-extras":
    contract.receive = lambda definition, instance: (instance, contract.check(definition, instance))  # type: ignore[assignment]

REQUIRED = {"requires-cancel": ("cancel",), "requires-progress": ("progress",)}

provider = Provider(
    "faulty",
    "0.0.0",
    needs=Needs(freecad=False, chromium=False, network=MODE == "needs-network"),
    required_features=REQUIRED.get(MODE, ()),
)
NEVER = threading.Event()


def _defect(params: HookParamsBase, ctx: Context) -> HookResultBase | None:
    """The early-return defects; None when the mode doesn't return early."""
    if MODE == "hang" and params.input.get("sleep"):
        NEVER.wait()  # ignores the cancel; the request stays pending
    if MODE == "returns-after-cancel" and params.input.get("sleep"):
        ctx.wait_cancelled(60)  # a single result after the cancel is allowed
    if MODE == "unknown-without-reason":
        # The generated model can't express the schema's if/then; the runtime's validation catches it.
        return HookResultBase(coverage=Coverage.model_validate({"status": "unknown"}), artifacts=[])
    if MODE == "deep-output":
        nested: dict[str, object] = {}
        for _ in range(70):
            nested = {"n": nested}
        return HookResultBase(
            coverage=Coverage.model_validate({"status": "pass"}), artifacts=[], output=nested
        )
    if MODE == "raises":
        raise RuntimeError("a hook bug")
    if MODE == "crash":
        os._exit(3)
    if MODE == "floods":
        for _ in range(200):  # about 8 MB queued for a host that isn't reading
            ctx.log("info", "flood", data="x" * 40000)
        print("flooding", file=sys.stderr, flush=True)
        NEVER.wait()
    _write_defect(params)
    return None


def _write_defect(params: HookParamsBase) -> None:
    root = Path(params.project_root)
    writes = {
        "write-outside": root / "stray.txt",
        "edit-existing": root / "hw" / "product.yaml",
        "write-tmp": Path(os.environ["TMPDIR"]) / "stray.txt",
        "unlisted-file": Path(params.out_dir) / "unlisted.txt",
    }
    if MODE in writes:
        writes[MODE].write_text("written by the faulty provider", encoding="utf-8")
    if MODE == "delete-existing":
        (root / "benchhand.toml").unlink()


@provider.hook("cli", "run")
def run(params: HookParamsBase, ctx: Context) -> HookResultBase:
    early = _defect(params, ctx)
    if early is not None:
        return early
    if MODE == "stray-stdout":
        os.write(FRAMES_FD, b"hello\n")
    artifacts = []
    if ctx.artifacts or MODE == "ignores-artifacts-feature":
        path = Path(params.out_dir) / "out.txt"
        path.write_text("out", encoding="utf-8")
        artifact = ctx._describe(path, b"out", "text/plain", "report")
        if MODE == "bad-digest":
            artifact = artifact.model_copy(update={"sha256": "0" * 64})
        artifacts.append(artifact)
    if MODE == "ignores-artifacts-feature":
        provider._granted |= {"artifacts"}  # get past the runtime's own guard
    return HookResultBase(coverage=Coverage.model_validate({"status": "pass"}), artifacts=artifacts)


if MODE == "kernel-hook":

    @provider.hook("kernel", "build")
    def build(params: HookParamsBase, ctx: Context) -> HookResultBase:
        return HookResultBase(coverage=Coverage.model_validate({"status": "pass"}), artifacts=[])


FRAMES_FD = 1

if __name__ == "__main__":
    if MODE == "stray-stdout":
        # The runtime moves descriptor 1 to stderr; keep a duplicate of the real one to write junk to.
        FRAMES_FD = os.dup(1)
    provider.run()
