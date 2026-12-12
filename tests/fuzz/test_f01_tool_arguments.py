# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""F1 tool arguments (spec 017 FR-027 to FR-030, US5 scenario 1, research R1 and R2).

Each tool's argument sets come from its published input schema in ``benchhand_contracts/tools/registry.json``
through ``hypothesis-jsonschema``, valid and invalid; no shape is written here (FR-029). 90% of a cell's budget
goes through the in-process debug entry and 10% over a long-lived stdio session. Each tool's seed is its schema's
first example, on the seeded lamp-arm project.

What a tool gives depends on how far it is built, read from the shipped registry and the chain's ``debug`` view:
an admin tool is refused at dispatch on ``debug``; a tool the view leaves out (its flag is off, or only its
descriptor ships) has no cell yet; a tool whose body is still a stub ends in ``tool.not_built``, so its valid
seed waits for its bead. Until spec 014 lands, the debug entry is the chain ``build_chain`` builds, with surface
``debug`` (lead ruling on bhn-ma9cz), and the stdio share is skipped."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
from collections.abc import Iterator
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest
from benchhand_core.middleware import findings as codes
from conftest import fallback_strategy
from jsonschema import Draft202012Validator
from release_eval.boundary import (
    CallCell,
    Caller,
    Intended,
    ProjectCopies,
    intended_or_named_refusal,
    refused_with,
)
from release_eval.budget import BudgetCounter, target_budget
from release_eval.fuzz import (
    MEMORY_CAP_BYTES,
    STDIO_SHARE,
    ArgumentStrategies,
    DebugWorker,
    FuzzCell,
    StdioCaller,
    argument_strategies,
    gap_report,
    invalid_variants,
    replay_roots,
)
from release_eval.oracles import CaseKind, applicable_oracles, declared_limit
from release_eval.runner import ChildLimits, Lane, Placement

pytestmark = pytest.mark.fuzz

TOOLS_FOLDER = files("benchhand_contracts") / "tools"
ENTRIES = {
    entry["descriptor"]["name"]: entry
    for entry in json.loads((TOOLS_FOLDER / "registry.json").read_text(encoding="utf-8"))["tools"]
}
TOOLS = sorted(ENTRIES)
SCHEMAS = {
    name: json.loads((TOOLS_FOLDER / entry["input_schema"]).read_text()) for name, entry in ENTRIES.items()
}
STRATEGIES = {name: argument_strategies(schema, fallback_strategy) for name, schema in SCHEMAS.items()}
NOT_BUILT = "tool.not_built"
STUB_BEADS = {
    "config.get": "bhn-4fhw",
    "config.list": "bhn-4fhw",
    "config.set": "bhn-4fhw",
    "env.doctor": "bhn-95yf",
    "env.setup": "bhn-wqqi",
    "flow.impact": "bhn-wn9bm",
    "jobs.cancel": "bhn-3ca0.1",
    "jobs.result": "bhn-3ca0.1",
    "jobs.start": "bhn-3ca0.1",
    "jobs.status": "bhn-3ca0.1",
    "provider.cli": "bhn-mol-psm3.3",
    "provider.cli_admin": "bhn-mol-psm3.3",
    "rules.compile": "bhn-iby0",
    "selection.assess": "bhn-299p8",
    "version.parts": "bhn-90es",
    "version.seal": "bhn-mol-9jv.4",
}
"""The bead that builds each tool body still stubbed in ``benchhand_core.tools.wiring``, for the skip reason."""
FAILS_CLOSED = {"recheck.stamp": "bhn-mol-opew.5"}
"""A built body that refuses every call until its bead lands: recheck.stamp's pinned assessment."""
SPEC_014 = importlib.util.find_spec("benchhand_core.middleware.bound") is not None


def seed_arguments(tool: str) -> Any:
    return SCHEMAS[tool]["examples"][0]


def invalid_seed(tool: str) -> Any:
    """The first variant of the seed that the tool's schema refuses."""
    validator = Draft202012Validator(SCHEMAS[tool])
    return next(v for v in invalid_variants(SCHEMAS[tool], seed_arguments(tool)) if not validator.is_valid(v))


def is_admin(tool: str) -> bool:
    return ENTRIES[tool]["descriptor"]["access"] == "admin"


@pytest.fixture(scope="session")
def debug_view(debug_worker: DebugWorker, seed_project: Path) -> list[str]:
    offered = debug_worker.offered(seed_project, 60.0)
    assert offered is not None, "the debug-entry worker listed no tools"
    return offered


def require_offered(tool: str, debug_view: list[str]) -> None:
    if is_admin(tool) or tool in debug_view:
        return
    flag = ENTRIES[tool]["descriptor"].get("flag")
    why = f"its flag {flag} is off" if flag else f"only its descriptor ships, until {STUB_BEADS.get(tool)}"
    pytest.skip(f"{tool} isn't offered on surface debug: {why}")


@pytest.fixture
def copies(tmp_path: Path, seed_project: Path) -> ProjectCopies:
    return ProjectCopies.plant(tmp_path, seed_project)


def envelope_of(worker: DebugWorker, copies: ProjectCopies, tool: str, arguments: Any) -> dict[str, Any]:
    _, envelope = worker.call_envelope(copies.work, tool, json.dumps(arguments), 60.0)
    assert envelope is not None, f"{tool} gave no envelope"
    return envelope


def finding_codes(envelope: dict[str, Any]) -> list[str]:
    return [finding["code"] for finding in envelope.get("findings", [])]


# The per-tool gap report (R1)


def test_the_gap_report_lists_each_unresolvable_schema(round_dir: Path) -> None:
    remote = {"$ref": "https://benchhand.invalid/remote.schema.json", "examples": [{}]}
    strategies = {**STRATEGIES, "fuzz.remote": argument_strategies(remote, fallback_strategy)}
    schemas = {**SCHEMAS, "fuzz.remote": remote}

    report = gap_report(schemas, strategies)

    assert list(report) == [*sorted(gap_report(SCHEMAS, STRATEGIES)), "fuzz.remote"]
    assert report["fuzz.remote"]["fallback"] is True
    assert "does not fetch remote references" in report["fuzz.remote"]["reason"]
    assert strategies["fuzz.remote"].valid is not None


def test_the_run_writes_its_gap_report_to_the_round(round_dir: Path) -> None:
    path = round_dir / "f01-gaps.json"
    path.write_text(json.dumps(gap_report(SCHEMAS, STRATEGIES), indent=2, sort_keys=True) + "\n")

    assert json.loads(path.read_text()) == {}


# Seeds: each tool's valid seed and invalid variant (FR-029)


@pytest.mark.parametrize("tool", TOOLS)
def test_each_tool_s_valid_seed_reaches_its_intended_result(
    tool: str, debug_worker: DebugWorker, debug_view: list[str], copies: ProjectCopies
) -> None:
    require_offered(tool, debug_view)

    envelope = envelope_of(debug_worker, copies, tool, seed_arguments(tool))

    if is_admin(tool):
        assert (envelope["status"], finding_codes(envelope)) == ("error", [codes.DISPATCH_ADMIN_REFUSED])
        return
    if finding_codes(envelope) == [NOT_BUILT]:
        pytest.skip(f"{tool}'s body is a stub until {STUB_BEADS.get(tool)}")
    if tool in FAILS_CLOSED:
        pytest.skip(f"{tool} refuses every call until {FAILS_CLOSED[tool]}: {finding_codes(envelope)}")
    assert envelope["status"] not in ("refused", "error"), envelope


@pytest.mark.parametrize("tool", TOOLS)
def test_each_tool_s_invalid_variant_gets_the_documented_refusal(
    tool: str, debug_worker: DebugWorker, debug_view: list[str], copies: ProjectCopies
) -> None:
    require_offered(tool, debug_view)

    envelope = envelope_of(debug_worker, copies, tool, invalid_seed(tool))

    refusal = codes.DISPATCH_ADMIN_REFUSED if is_admin(tool) else codes.VALIDATION_ARGUMENT_INVALID
    assert envelope["status"] == "error"
    assert refusal in finding_codes(envelope)


def test_recheck_verify_s_seed_gives_its_verdict_on_the_seeded_project(
    debug_worker: DebugWorker, copies: ProjectCopies
) -> None:
    envelope = envelope_of(debug_worker, copies, "recheck.verify", seed_arguments("recheck.verify"))

    assert (envelope["status"], envelope["payload"]["mode"]) == ("ok", "staged")


# The fuzz cells


def intended(tool: str, kind: str) -> Intended:
    if is_admin(tool):
        return refused_with(codes.DISPATCH_ADMIN_REFUSED)
    if kind == "invalid":
        return refused_with(codes.VALIDATION_ARGUMENT_INVALID, codes.VALIDATION_ARGUMENT_NOT_JSON)
    return intended_or_named_refusal


def strategy_of(built: ArgumentStrategies, kind: str) -> Any:
    strategy = built.valid if kind == "valid" else built.invalid
    if strategy is None:
        pytest.skip(f"no strategy: {built.gap}")
    return strategy


@dataclass(frozen=True)
class CellRun:
    """What every F1 cell of this session shares: the debug view, O6's dropped fields, the budget counter, the
    run's seed and the round's folder."""

    debug_view: list[str]
    volatile: dict[str, frozenset[str]]
    counter: BudgetCounter
    seed: int
    round_dir: Path

    def run(self, tool: str, kind: str, caller: Caller, copies: ProjectCopies, share: int) -> None:
        """Replay, then generate ``share`` examples of the tool's cell through ``caller``, and fail on any
        recorded failure once the cell has spent them."""
        require_offered(tool, self.debug_view)
        case_id = f"F1/{tool}/{kind}" + ("/stdio" if isinstance(caller, StdioCaller) else "")
        strategy = strategy_of(STRATEGIES[tool], kind)
        volatile = self.volatile.get(tool, frozenset())
        check = CallCell(
            case_id, tool, caller, copies, declared_limit(tool, None), intended(tool, kind), volatile
        )
        cell = FuzzCell(
            target="F1",
            cell=case_id,
            budget=self.counter.cell(case_id, share),
            check=check.check,
            applicable=lambda index: applicable_oracles(CaseKind.fuzz, "F1", index),
            seed=self.seed,
        )
        cell.replay(replay_roots(os.environ))
        cell.generate(strategy)
        written = cell.finish(self.round_dir)
        assert cell.budget.incomplete == 0, f"{cell.budget.incomplete} examples left an oracle unobserved"
        assert not cell.failures, (
            f"{len(cell.failures)} failures, written to {[str(path) for path in written]}"
        )
        assert cell.budget.unspent == 0


@pytest.fixture
def cell_run(
    debug_view: list[str],
    o6_volatile_fields: dict[str, frozenset[str]],
    fuzz_budget: BudgetCounter,
    fuzz_seed: int,
    round_dir: Path,
) -> CellRun:
    return CellRun(debug_view, o6_volatile_fields, fuzz_budget, fuzz_seed, round_dir)


def cell_budget(kind: str) -> int:
    return target_budget(os.environ.get("HYPOTHESIS_PROFILE", "ci"), "F1", kind)


@pytest.mark.parametrize("kind", ["valid", "invalid"])
@pytest.mark.parametrize("tool", TOOLS)
def test_f01_in_process_cell(
    tool: str, kind: str, debug_worker: DebugWorker, copies: ProjectCopies, cell_run: CellRun
) -> None:
    budget = cell_budget(kind)

    cell_run.run(tool, kind, debug_worker, copies, budget - budget // STDIO_SHARE)


@pytest.fixture
def stdio_caller(lane: Lane, scratch_root: Path) -> Iterator[StdioCaller]:
    benchhand = shutil.which("benchhand")
    assert benchhand is not None, "the candidate's benchhand isn't on PATH"
    caller = StdioCaller(
        lane, Path(benchhand), Placement(scratch_root, scratch_root), ChildLimits(MEMORY_CAP_BYTES)
    )
    yield caller
    caller.close()


@pytest.mark.skipif(
    not SPEC_014, reason="skip until spec 014 lands: no MCP server over stdio on main (bhn-3ca0)"
)
@pytest.mark.parametrize("kind", ["valid", "invalid"])
@pytest.mark.parametrize("tool", TOOLS)
def test_f01_stdio_cell(
    tool: str, kind: str, stdio_caller: StdioCaller, copies: ProjectCopies, cell_run: CellRun
) -> None:
    share = max(cell_budget(kind) // STDIO_SHARE, 1)

    cell_run.run(tool, kind, stdio_caller, copies, share)
