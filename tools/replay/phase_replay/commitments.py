# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Commitments: the owner's approvals of the brief, the approach, a freeze and an issue, each with basis items.

A brief or approach binds named items of a version, as ADR-0019 binds approved items: each requirement and its
verification plan, the chosen variant (``variant:chosen``, read from the version's selection), each candidate's
scores, and each interface. It is judged on every later version up to the one
assessed, so a change on any of them invalidates it, and a later version that restores the bytes doesn't undo
that. A freeze or issue binds the sealed bytes of its version and of the evidence it judged. A change the replay
observes is written to the hybrid record as an invalidation, so restoring the bytes doesn't undo it either. Only a
new commitment of the same kind, an explicit re-confirmation, makes the kind current again.

A commitment is unconfirmed when it was migrated from a legacy approval, or its decision isn't an accepted owner
decision in the record whose ``commits`` scope names the commitment's kind, its version and the sha256 of its
basis. An unconfirmed commitment blocks freeze and issue (ADR-0019, amendment 2026-11-28).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CommitmentState:
    kind: str
    version: str
    decision: str
    changed: tuple[str, ...]
    migrated: bool
    decision_ok: bool

    @property
    def stale(self) -> bool:
        return bool(self.changed)

    @property
    def unconfirmed(self) -> bool:
        return self.migrated or not self.decision_ok

    @property
    def current(self) -> bool:
        return not self.stale and not self.unconfirmed

    @property
    def text(self) -> str:
        if self.migrated:
            how = f"migrated from {self.decision}, unconfirmed"
        elif not self.decision_ok:
            how = f"{self.decision}, which doesn't scope this commitment"
        else:
            how = self.decision
        n = len(self.changed)
        changed = f" · {n} item{'s' if n > 1 else ''} changed since" if n else ""
        return f"{self.kind}: approved on {self.version} ({how}){changed}"


def requirement_items(requirements: list[dict], hashed) -> dict[str, str]:
    items = {}
    for req in requirements:
        rest = {k: v for k, v in req.items() if k != "verification"}
        items[f"requirement:{req['id']}"] = hashed(rest)
        items[f"verification:{req['id']}"] = hashed(req.get("verification"))
    return items


def changed_items(basis: dict[str, str], now: dict[str, str]) -> set[str]:
    """The items of ``basis`` that ``now`` lacks or holds with other bytes. An item only ``now`` has is an addition,
    which leaves the basis current."""
    return {item for item, sha in basis.items() if now.get(item) != sha}
