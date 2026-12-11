# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""What a change between two record states affects (spec 013 FR-019 to FR-025, FR-030, FR-031, FR-041, FR-056,
FR-057, FR-070; research R6).

`compare(before, after)` composes spec 007's `subject_fingerprints`, `changed_domains`, `stale_obligations` and
`evidence_staleness` (`record/evidence/fingerprints.py`) and defines no second fingerprint set (FR-019). It reads
the two sides of `record/impact/sides.py` and writes nothing (FR-030). The in-process `Impact` is never cut;
`payload` sorts each list of the `flow.impact` payload by its key and keeps its first `IMPACT_MAX_ENTRIES`
(FR-056).

A side that could not be read is a `NoSide`. The comparison is then `incomplete`, never `unchanged`, and proves
no domain change (FR-070). The stale evidence and the carry-forward candidates read only the current side, so
an unread earlier side leaves them as they are (FR-076).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from benchhand_contracts.models.record.change_impact_schema import (
    BenchhandChangeImpactFlowImpactPayloadProvisional as ChangeImpact,
)

from benchhand_core.record.evidence import fingerprints as fp
from benchhand_core.record.evidence.obligations import required_checks, subject_of
from benchhand_core.record.evidence.view import RecordView, items, mapping, view
from benchhand_core.record.finding import Finding, pointer
from benchhand_core.record.impact.limits import IMPACT_MAX_ENTRIES
from benchhand_core.record.impact.sides import NoSide, Side, Since
from benchhand_core.record.model import Record, as_json
from benchhand_core.record.rules.assembly import Occurrence
from benchhand_core.record.selection.digest import input_digest
from benchhand_core.record.selection.occurrences import INTERFACES, Placement, occurrence_of

ImpactStatus = Literal["unchanged", "impact", "incomplete"]
CARRY_FORWARD_NOTE = (
    "candidate only: counts for the new version once a new ledger entry for it cites the same evidence and an "
    "approving impact decision"
)
# The selection document, as a path of the current record or of a sealed snapshot ends.
_SELECTION_INPUT = "manufacturing/selection.yaml"


@dataclass(frozen=True)
class CarryForward:
    """Evidence whose inputs did not change: a candidate only, which impact never accepts (FR-021, IR-053)."""

    evidence: str
    note: str = CARRY_FORWARD_NOTE


@dataclass(frozen=True)
class SelectionComparison:
    """Whether the selection inputs changed, by each side's own `input_digest()` (FR-022). `changed` is None when
    the selection is not compared: either side has no selection.yaml, or a side could not be read."""

    compared: bool
    changed: bool | None = None


@dataclass(frozen=True)
class UnreadInput:
    """An input of a side that could not be read, by project-relative path, with the subjects it might affect."""

    input: str
    subjects: tuple[str, ...]


@dataclass(frozen=True)
class Impact:
    """The whole comparison, never cut (FR-056). `changed` holds the subjects on both sides, each with the domains
    that changed; a subject on one side only is an addition or a removal (FR-057). `since` is the earlier side's
    sealed version, absent for an in-process comparison of two records."""

    status: ImpactStatus
    changed: Mapping[str, tuple[str, ...]]
    additions: tuple[str, ...]
    removals: tuple[str, ...]
    stale_obligations: Mapping[str, tuple[str, ...]]
    stale_evidence: Mapping[str, tuple[str, ...]]
    carry_forward: tuple[CarryForward, ...]
    selection: SelectionComparison
    since: Since | None = None
    incomplete: tuple[UnreadInput, ...] = ()
    findings: tuple[Finding, ...] = ()


def _evidence(
    record: RecordView, current: Mapping[str, Mapping[str, str]], since: Since | None
) -> tuple[dict[str, tuple[str, ...]], tuple[CarryForward, ...]]:
    """The stale evidence of the current ledger, each entry with its domains or `unrecorded` (FR-020), and the
    current entries of the earlier side's version as carry-forward candidates (FR-021). The ledger is never a
    fingerprint input (FR-024); it is only judged against the current fingerprints."""
    stale: dict[str, tuple[str, ...]] = {}
    carry: list[CarryForward] = []
    for entry in record.evidence:
        ident = str(entry.get("id"))
        domains = fp.evidence_staleness(entry, current.get(fp.subject_key(mapping(entry.get("subject"))), {}))
        if domains:
            stale[ident] = domains
        elif since is not None and mapping(entry.get("configuration")).get("version") == since.version:
            carry.append(CarryForward(ident))
    return stale, tuple(carry)


def _selection(before: Record, after: Record) -> SelectionComparison:
    """Each side's `input_digest()` of its own inputs, never the digest its assessment records (FR-022)."""
    if "selection" not in before.manufacturing or "selection" not in after.manufacturing:
        return SelectionComparison(compared=False)
    return SelectionComparison(compared=True, changed=input_digest(before) != input_digest(after))


def _unresolved_ends(side: Side) -> tuple[Finding, ...]:
    """One `selection.occurrence_unresolved` finding on each `@occurrence` end of an interface of `side` that
    names no occurrence, through the resolver selection reads (FR-025, IR-068)."""
    placed = Placement(side.inventory, ())
    found: list[Finding] = []
    for index, interface in enumerate(items(as_json(side.record.interfaces).get("interfaces"))):
        ends = [("from", mapping(interface).get("from")), ("to", mapping(interface).get("to"))]
        ends += [(position, end) for position, end in enumerate(items(mapping(interface).get("pair")))]
        for key, end in ends:
            if not (isinstance(end, str) and end.startswith("@")):
                continue
            at = (
                pointer("interfaces", index, "pair", key)
                if isinstance(key, int)
                else pointer("interfaces", index, key)
            )
            resolved = occurrence_of(placed, end, at, path=INTERFACES)
            if not isinstance(resolved, Occurrence):
                found.extend(resolved)
    return tuple(found)


def _compared(before: Side, after: Side) -> Impact:
    old, new = before.fingerprints(), after.fingerprints()
    changed = {
        key: domains for key, domains in fp.changed_domains(old, new).items() if key in old and key in new
    }
    additions, removals = tuple(sorted(new.keys() - old.keys())), tuple(sorted(old.keys() - new.keys()))
    record = view(after.record)
    obligations = [
        fp.SubjectOf(obligation, subject_of(obligation)) for obligation in required_checks(record).obligations
    ]
    stale_evidence, carry_forward = _evidence(record, new, before.since)
    selection = _selection(before.record, after.record)
    status: ImpactStatus = "impact" if changed or additions or removals or selection.changed else "unchanged"
    return Impact(
        status,
        changed,
        additions,
        removals,
        fp.stale_obligations(obligations, changed),
        stale_evidence,
        carry_forward,
        selection,
        before.since,
        findings=_unresolved_ends(after),
    )


def _decided_parts(record: Record) -> set[str]:
    """The parts a selection decision is on: each PN a candidate of selection.yaml names."""
    selection = record.manufacturing.get("selection")
    candidates = items(as_json(selection).get("candidates")) if selection is not None else []
    parts = (
        mapping(part).get("PN") for candidate in candidates for part in items(mapping(candidate).get("parts"))
    )
    return {pn for pn in parts if isinstance(pn, str)}


def _unread_inputs(unread: Iterable[NoSide], read: Sequence[Side]) -> tuple[UnreadInput, ...]:
    """Each input an unread side names, with the subjects it might affect on the sides that were read: the
    decision-bearing parts for the selection document, and every subject for any other input (FR-070)."""
    decided = sorted(set().union(*(_decided_parts(side.record) for side in read)))
    every = sorted(set(decided).union(*(side.fingerprints() for side in read)))
    paths = dict.fromkeys(found.path for side in unread for found in side.findings if found.path)
    return tuple(
        UnreadInput(path, tuple(decided if path.endswith(_SELECTION_INPUT) else every)) for path in paths
    )


def _incomplete(before: Side | NoSide, after: Side | NoSide) -> Impact:
    """A comparison with a side that could not be read: no domain change is proved, the selection is not
    compared, and the current side's stale evidence and carry-forward stand as computed (FR-070, FR-076)."""
    read = [side for side in (before, after) if isinstance(side, Side)]
    unread = [side for side in (before, after) if isinstance(side, NoSide)]
    since = before.since
    stale_evidence: dict[str, tuple[str, ...]] = {}
    carry_forward: tuple[CarryForward, ...] = ()
    if isinstance(after, Side):
        stale_evidence, carry_forward = _evidence(view(after.record), after.fingerprints(), since)
    return Impact(
        "incomplete",
        {},
        (),
        (),
        {},
        stale_evidence,
        carry_forward,
        SelectionComparison(compared=False),
        since,
        _unread_inputs(unread, read),
        tuple(found for side in unread for found in side.findings),
    )


def compare(before: Side | NoSide, after: Side | NoSide) -> Impact:
    """The impact of changing the record state `before` into `after`, usually the current record. A side that
    could not be read gives an `incomplete` comparison (FR-070). A refused side (`impact.version_unknown`)
    refuses the whole call before any comparison (FR-064), so it raises ValueError here."""
    if any(isinstance(side, NoSide) and side.refused for side in (before, after)):
        raise ValueError("a refused side has no comparison: refuse the call with its findings")
    if isinstance(before, Side) and isinstance(after, Side):
        return _compared(before, after)
    return _incomplete(before, after)


def _cut(name: str, entries: Sequence[Any], truncated: dict[str, int]) -> list[Any]:
    """`entries`, already sorted by their key, cut at IMPACT_MAX_ENTRIES; the count left out goes in `truncated`."""
    if len(entries) > IMPACT_MAX_ENTRIES:
        truncated[name] = len(entries) - IMPACT_MAX_ENTRIES
    return list(entries[:IMPACT_MAX_ENTRIES])


def _cut_map(
    name: str, entries: Mapping[str, tuple[str, ...]], truncated: dict[str, int]
) -> dict[str, list[str]]:
    return {key: list(domains) for key, domains in _cut(name, sorted(entries.items()), truncated)}


def payload(impact: Impact) -> ChangeImpact:
    """The `flow.impact` payload of `impact`: each list and map sorted by its key (subject key, obligation id,
    evidence id or input path) and cut at IMPACT_MAX_ENTRIES, with `truncated` naming each cut list and the count
    left out (FR-056). Findings have no key and keep their order. A reader treats a non-empty `truncated` as an
    incomplete result."""
    truncated: dict[str, int] = {}
    since = (
        {}
        if impact.since is None
        else {"version": impact.since.version, "manifest_sha256": impact.since.manifest_sha256}
    )
    incomplete = _cut("incomplete", sorted(impact.incomplete, key=lambda unread: unread.input), truncated)
    carry_forward = _cut(
        "carry_forward", sorted(impact.carry_forward, key=lambda item: item.evidence), truncated
    )
    data = {
        "since": since,
        "status": impact.status,
        "incomplete": [{"input": unread.input, "subjects": list(unread.subjects)} for unread in incomplete],
        # B5(bhn-7894a): the window of stages a gate treats as not passed, from the stages' recheck_domains.
        "recheck": {"status": "incomplete" if impact.status == "incomplete" else "complete", "stages": []},
        "changed": _cut_map("changed", impact.changed, truncated),
        "additions": _cut("additions", sorted(impact.additions), truncated),
        "removals": _cut("removals", sorted(impact.removals), truncated),
        "stale_obligations": _cut_map("stale_obligations", impact.stale_obligations, truncated),
        "stale_evidence": _cut_map("stale_evidence", impact.stale_evidence, truncated),
        "carry_forward": [{"evidence": item.evidence, "note": item.note} for item in carry_forward],
        "selection": {"compared": impact.selection.compared}
        | ({} if impact.selection.changed is None else {"changed": impact.selection.changed}),
        # B5(bhn-7894a): the changed parts and their dependents after design freeze.
        "affected_parts": [],
        "findings": [as_json(found) for found in _cut("findings", impact.findings, truncated)],
        "truncated": truncated,
    }
    return ChangeImpact.model_validate(data)
