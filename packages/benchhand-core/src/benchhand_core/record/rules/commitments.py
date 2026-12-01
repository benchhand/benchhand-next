# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Commitments in product.yaml flow.commitments (spec 001, FR-068 and FR-069), for the two rules record/product
leaves to validation: the latest freeze commitment and flow.frozen name the same version and decision, and each
item appears once in a commitment's basis. A finding names the commitment's kind and the differing field, and its
pointer locates the item; it never quotes a basis item name, a version or a sha256."""

from __future__ import annotations

from collections.abc import Iterator

from benchhand_contracts.models.record.decision_schema import CommitmentKind
from benchhand_contracts.models.record.product_schema import Commitment, Frozen

from benchhand_core.record import documents
from benchhand_core.record.finding import Finding, error, pointer
from benchhand_core.record.model import Product


def _latest_freeze(commitments: list[Commitment]) -> tuple[int, Commitment] | None:
    """The index and entry of the last freeze commitment, which supersedes every earlier one."""
    freezes = [(index, item) for index, item in enumerate(commitments) if item.kind is CommitmentKind.freeze]
    return freezes[-1] if freezes else None


def _frozen_mismatch(index: int, commitment: Commitment, frozen: Frozen) -> Finding | None:
    differ = [
        field
        for field, ours, theirs in (
            ("version", commitment.version, frozen.version),
            ("decision", commitment.decision, frozen.decision),
        )
        if ours != theirs
    ]
    if not differ:
        return None
    fields = " and ".join(differ)
    message = (
        f"flow/commitments/{index}, the latest freeze commitment, and flow/frozen name a different {fields}; "
        "a freeze commitment records the freeze that flow/frozen holds"
    )
    at = pointer("flow", "commitments", index)
    return error(
        "product.commitment_frozen_mismatch",
        documents.PRODUCT.path,
        message,
        pointer=at,
        subject=commitment.decision,
    )


def _basis_duplicates(index: int, commitment: Commitment) -> Iterator[Finding]:
    """One finding per item name the basis repeats, at its first repeat. The name is never quoted: a sealed path
    can carry a version."""
    seen: set[str] = set()
    reported: set[str] = set()
    for position, entry in enumerate(commitment.basis):
        name = entry.item
        if name in seen and name not in reported:
            reported.add(name)
            message = (
                f"the {commitment.kind.value} commitment at flow/commitments/{index} repeats a basis item, "
                "which the pointer locates; each item appears once in a basis"
            )
            at = pointer("flow", "commitments", index, "basis", position)
            path = documents.PRODUCT.path
            yield error(
                "product.commitment_basis_duplicate", path, message, pointer=at, subject=commitment.decision
            )
        seen.add(name)


def check(product: Product) -> list[Finding]:
    """The commitment findings on a contract-valid product.yaml."""
    commitments = product.flow.commitments or []
    findings = [
        finding for index, item in enumerate(commitments) for finding in _basis_duplicates(index, item)
    ]
    latest = _latest_freeze(commitments)
    frozen = product.flow.frozen
    if (
        latest is not None
        and frozen is not None
        and (mismatch := _frozen_mismatch(*latest, frozen)) is not None
    ):
        findings.append(mismatch)
    return findings
