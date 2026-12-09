# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The run: the synthetic tools on a record copy, then the checks. It prints counts, digests and times, never a
file name or a value from the record (constitution X)."""

from __future__ import annotations

import json
import statistics
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus
from benchhand_core.middleware.audit import AUDIT_PATH

from .checks import audit_problems, content_probes, envelope_problems, tree_digest
from .synthetic import READ, WRITE, Bench, arguments

RECORD_FOLDER = "hw"
OVERHEAD_CALLS = 200
OVERHEAD_GOAL_MS = 5.0
"""The plan's goal for the chain's overhead per call (plan.md, Performance Goals): an estimate, reported and never
a failure."""
ARGUMENT_BYTES = 10_000
MAX_INPUT_BYTES = 1 << 20


@dataclass(frozen=True)
class Overhead:
    tool: str
    argument_bytes: int
    calls: int
    median_ms: float
    p95_ms: float


@dataclass(frozen=True)
class Report:
    record_files: int
    record_digest: str
    unchanged_after_read: bool
    unchanged_after_write: bool
    envelope_count: int
    audit_lines: int
    overheads: list[Overhead]
    problems: list[str]


def first_record_input(record: Path) -> str:
    """The first regular file directly under the record folder, by name, up to 1 MiB, as a project-relative path."""
    for path in sorted(record.iterdir()):
        if path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_INPUT_BYTES:
            return path.relative_to(record.parent).as_posix()
    raise SystemExit("the record folder holds no regular file of 1 MiB or less for the read tool to read")


def padded(marker: str) -> bytes:
    """Arguments just under ``ARGUMENT_BYTES`` that the input contract accepts."""
    points: list[dict[str, Any]] = []
    while len(json.dumps(arguments(marker, points=points))) < ARGUMENT_BYTES - 60:
        index = len(points)
        points.append({"x": index, "y": index * 2, "label": f"p{index:04d}"})
    return json.dumps(arguments(marker, points=points)).encode()


def measure(
    bench: Bench, tool: str, raw: bytes, calls: int
) -> tuple[Overhead, list[tuple[str, dict[str, Any]]]]:
    """Time ``calls`` of ``tool`` on ``raw``; the overhead of each is its time less its body's, the audit append
    included. Returns the overhead and each call's id and envelope."""
    first = bench.context()  # the first call creates and prunes the audit folder, so it isn't timed
    results: list[tuple[str, dict[str, Any]]] = [
        (first.call_id, bench.chain.call(tool, raw, first).to_wire())
    ]
    bench.body_seconds.clear()
    totals: list[float] = []
    for _ in range(calls):
        context = bench.context()
        started = time.perf_counter()
        result = bench.chain.call(tool, raw, context)
        totals.append(time.perf_counter() - started)
        results.append((context.call_id, result.to_wire()))
    overheads = sorted((t - b) * 1000 for t, b in zip(totals, bench.body_seconds, strict=True))
    figures = Overhead(tool, len(raw), calls, statistics.median(overheads), overheads[int(calls * 0.95) - 1])
    return figures, results


def run(record_copy: Path, out: Path, calls: int = OVERHEAD_CALLS) -> Report:
    """Run the tools on ``record_copy`` (a project folder holding ``hw/``), write the envelopes and the audit lines
    under ``out``, and check them."""
    record = record_copy / RECORD_FOLDER
    if not record.is_dir():
        raise SystemExit(f"{record_copy} holds no {RECORD_FOLDER}/ folder")
    if (record_copy / AUDIT_PATH).exists():
        raise SystemExit(
            f"{record_copy} already holds an audit from an earlier run; use a fresh copy of the record"
        )
    out.mkdir(parents=True, exist_ok=True)
    before, files = tree_digest(record)
    input_path = first_record_input(record)
    marker = uuid.uuid4().hex
    bench = Bench(record_copy, input_path)
    problems: list[str] = []
    sent: dict[str, dict[str, Any]] = {}
    expected = [
        (READ, json.dumps(arguments(marker)).encode(), EnvelopeStatus.ok),
        (READ, json.dumps({"kind": "synthetic/sweep", "arguments": [marker]}).encode(), EnvelopeStatus.error),
    ]
    for tool, raw, status in expected:
        context = bench.context()
        result = bench.chain.call(tool, raw, context)
        sent[context.call_id] = result.to_wire()
        if result.status is not status:
            problems.append(f"{tool} answered {result.status.value}, not {status.value}")
    read_overhead, read_results = measure(bench, READ, padded(marker), calls)
    after_read, _ = tree_digest(record)
    context = bench.context()
    sent[context.call_id] = bench.chain.call(WRITE, json.dumps(arguments(marker)).encode(), context).to_wire()
    write_overhead, write_results = measure(bench, WRITE, padded(marker), calls)
    after_all, _ = tree_digest(record)
    sent.update(dict(read_results))
    sent.update(dict(write_results))
    for index, (call_id, wire) in enumerate(sent.items()):
        (out / f"envelope-{index:04d}.json").write_text(json.dumps(wire, sort_keys=True), encoding="utf-8")
        problems += envelope_problems(call_id, wire)
    lines = [
        line
        for path in sorted((record_copy / AUDIT_PATH).iterdir())
        for line in path.read_text("utf-8").splitlines()
    ]
    (out / "audit.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    forbidden = [marker, *content_probes((record_copy / input_path).read_bytes())]
    problems += audit_problems(lines, sent, forbidden)
    return Report(
        files,
        before,
        after_read == before,
        after_all == before,
        len(sent),
        len(lines),
        [read_overhead, write_overhead],
        problems,
    )
