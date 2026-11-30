# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Renders a replay as the Markdown table that docs/phases/phase-hybrid-replay.md quotes."""

from __future__ import annotations

from collections import Counter

from .replay import Assessment, Verdict


def _verdict(verdict: Verdict) -> str:
    return "allowed" if verdict.allowed else f"refused ({len(verdict.reasons)})"


def _routes(assessment: Assessment) -> str:
    counts = Counter(f.activity for f in assessment.findings)
    return ", ".join(f"{activity} ×{n}" for activity, n in sorted(counts.items())) or "none"


def table(assessments: list[Assessment]) -> str:
    rows = [
        "| Version | Stage | Phase | Legacy freeze | Legacy issue | Hybrid freeze | Hybrid issue | Stale | Accepted, not verified | Findings by route |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for a in assessments:
        cells = [
            a.label,
            a.stage,
            a.phase,
            _verdict(a.legacy_freeze),
            _verdict(a.legacy_issue),
            _verdict(a.hybrid_freeze),
            _verdict(a.hybrid_issue),
            ", ".join(a.stale) or "none",
            str(len(a.accepted_not_verified)),
            _routes(a),
        ]
        rows.append("| " + " | ".join(cells) + " |")
    return "\n".join(rows)


def detail(assessment: Assessment) -> str:
    lines = [f"### {assessment.label}", ""]
    for name, verdict in (
        ("Legacy freeze", assessment.legacy_freeze),
        ("Legacy issue", assessment.legacy_issue),
        ("Hybrid freeze", assessment.hybrid_freeze),
        ("Hybrid issue", assessment.hybrid_issue),
    ):
        lines.append(f"- **{name}:** {_verdict(verdict)}")
        lines += [f"  - {reason}" for reason in verdict.reasons]
    lines.append("- **Commitments:** " + ("; ".join(c.text for c in assessment.commitments) or "none"))
    lines.append("- **Accepted, not verified:** " + ("; ".join(assessment.accepted_not_verified) or "none"))
    lines.append("- **Findings:**")
    lines += [f"  - {f.kind} {f.code} {f.subject} ({f.outcome}) → {f.activity}" for f in assessment.findings]
    return "\n".join(lines)
