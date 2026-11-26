"""A provider with one deliberate defect, chosen by ``argv[1]``, for the conformance kit's own tests."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from benchhand_provider import Context, Coverage, HookParamsBase, HookResultBase, Needs, Provider

MODE = sys.argv[1]

provider = Provider(
    "faulty",
    "0.0.0",
    needs=Needs(freecad=False, chromium=False, network=MODE == "needs-network"),
    cancel_answer_seconds=0.2 if MODE == "stubborn" else 3600.0,
    required_features=("cancel",) if MODE == "requires-cancel" else (),
)


@provider.hook("cli", "run")
def run(params: HookParamsBase, ctx: Context) -> HookResultBase:
    if MODE == "unknown-without-reason":
        # The generated model can't express the schema's if/then; the runtime's validation catches it.
        return HookResultBase(coverage=Coverage.model_validate({"status": "unknown"}), artifacts=[])
    if MODE == "raises":
        raise RuntimeError("a hook bug")
    if MODE in ("hang", "stubborn") and params.input.get("sleep"):
        time.sleep(60)  # ignores the cancel
    if MODE == "crash":
        os._exit(3)
    if MODE == "stray-stdout":
        os.write(int(os.environ.get("FAULTY_FRAMES_FD", "3")), b"hello\n")
    if MODE == "write-outside":
        Path(params.project_root, "stray.txt").write_text("outside outDir", encoding="utf-8")
    path = Path(params.out_dir) / "out.txt"
    path.write_text("out", encoding="utf-8")
    artifact = ctx.artifact(path, "text/plain", "report")
    if MODE == "bad-digest":
        artifact = artifact.model_copy(update={"sha256": "0" * 64})
    return HookResultBase(coverage=Coverage.model_validate({"status": "pass"}), artifacts=[artifact])


if MODE == "kernel-hook":

    @provider.hook("kernel", "build")
    def build(params: HookParamsBase, ctx: Context) -> HookResultBase:
        return HookResultBase(coverage=Coverage.model_validate({"status": "pass"}), artifacts=[])


if __name__ == "__main__":
    if MODE == "stray-stdout":
        # The runtime moves descriptor 1 to stderr; write to the duplicate it keeps for frames.
        os.environ["FAULTY_FRAMES_FD"] = str(os.dup(1))
    provider.run()
