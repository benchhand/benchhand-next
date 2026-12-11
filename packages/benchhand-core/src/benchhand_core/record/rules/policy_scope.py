# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""A policy change needs the decision that names it (spec 012, FR-052).

A policy change is a design decision whose `policy` scope holds the sha256 of design/policy.yaml before and after
the change. Validate reads the record as it stands, so it judges the change from the decisions and the file:

- the scope of each approving policy decision begins where the previous one ended: its `before` equals the previous
  decision's `after`, by decision number. A break is a change no decision names;
- the latest decision's `after` equals the sha256 of the file now. A mismatch is a hand edit made after the latest
  recorded change.

Both give `decision.policy_scope`. A record with no approving policy decision, and a project with no policy file
that can be read, give no finding: a policy written by hand before any change was recorded is not flagged.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from pathlib import Path

from benchhand_contracts.models.record.decision_schema import DesignDecision

from benchhand_core.record import documents
from benchhand_core.record.finding import Finding, error, pointer
from benchhand_core.record.formats import MAX_TEXT_BYTES
from benchhand_core.record.model import Decision
from benchhand_core.record.store import RecordRead
from benchhand_core.storage.inside import read_regular


def _policy_decisions(read: RecordRead) -> list[tuple[Decision, DesignDecision]]:
    """The approving design decisions that carry a `policy` scope, by decision number."""
    found = [
        (decision, decision.front)
        for decision in read.decisions.values()
        if isinstance(decision.front, DesignDecision)
        and decision.front.policy is not None
        and decision.approves
    ]
    return sorted(found, key=lambda pair: pair[0].id)


def _file_sha256(root: Path) -> str | None:
    """The sha256 of design/policy.yaml as it stands, or None when it is absent or can't be read within the bound
    (the record store reports that on its own)."""
    try:
        return hashlib.sha256(read_regular(root / documents.POLICY.path, MAX_TEXT_BYTES)).hexdigest()
    except OSError:  # absent, not a regular file or over the bound: FileNotFoundError, NotRegularFileError, FileOverCapError
        return None


def _chain(decisions: list[tuple[Decision, DesignDecision]]) -> Iterator[Finding]:
    for (_, earlier), (decision, front) in zip(decisions, decisions[1:], strict=False):
        assert earlier.policy is not None and front.policy is not None
        if front.policy.before != earlier.policy.after:
            message = (
                f"{decision.id} changes the policy from a state that {earlier.id} did not leave: its before "
                f"is not {earlier.id}'s after, so a change between them has no decision that names it"
            )
            yield error(
                "decision.policy_scope",
                documents.decision_path(decision.file_name),
                message,
                pointer=pointer("policy", "before"),
                subject=decision.id,
            )


def _current(root: Path, decisions: list[tuple[Decision, DesignDecision]]) -> Iterator[Finding]:
    decision, front = decisions[-1]
    assert front.policy is not None
    now = _file_sha256(root)
    if now is not None and now != front.policy.after:
        message = (
            f"{documents.POLICY.path} differs from the state {decision.id} recorded, the latest decision of a "
            "policy change, so a later change has no decision that names it"
        )
        yield error("decision.policy_scope", documents.POLICY.path, message, subject=decision.id)


def check(root: Path, read: RecordRead) -> list[Finding]:
    """The `decision.policy_scope` findings of the record at `root`."""
    if documents.POLICY.path in read.refused_paths:
        return []
    decisions = _policy_decisions(read)
    if not decisions:
        return []
    return [*_chain(decisions), *_current(root, decisions)]
