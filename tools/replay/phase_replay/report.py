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
    owner = sum(1 for f in assessment.findings if f.activity.startswith("chat"))
    agent = len(assessment.findings) - owner
    return f"{owner} / {agent}"


def table(assessments: list[Assessment]) -> str:
    rows = [
        "| Version | Stage | Phase | Legacy freeze | Legacy issue | Hybrid evidence | Hybrid freeze | Hybrid issue"
        " | Failed | Not current | Accepted, not verified | Needs confirmation | Findings to owner / agent |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for a in assessments:
        cells = [
            a.label,
            a.stage,
            a.phase,
            _verdict(a.legacy_freeze),
            _verdict(a.legacy_issue),
            _verdict(a.evidence),
            _verdict(a.hybrid_freeze),
            _verdict(a.hybrid_issue),
            ", ".join(a.failed) or "no",
            ", ".join(a.not_current) or "none",
            str(len(a.accepted_not_verified)),
            str(len(a.needs_confirmation)),
            _routes(a),
        ]
        rows.append("| " + " | ".join(cells) + " |")
    return "\n".join(rows)


def detail(assessment: Assessment) -> str:
    lines = [f"### {assessment.label}", ""]
    for name, verdict in (
        ("Legacy freeze (stage, gates, runs present)", assessment.legacy_freeze),
        ("Legacy issue", assessment.legacy_issue),
        ("Hybrid evidence (own-stage full check)", assessment.evidence),
        ("Hybrid freeze", assessment.hybrid_freeze),
        ("Hybrid issue", assessment.hybrid_issue),
    ):
        lines.append(f"- **{name}:** {_verdict(verdict)}")
        lines += [f"  - {reason}" for reason in verdict.reasons]
    lines.append("- **Commitments:** " + (", ".join(c.text for c in assessment.commitments) or "none"))
    lines.append("- **Accepted, not verified:** " + (", ".join(assessment.accepted_not_verified) or "none"))
    counts = Counter(f.activity for f in assessment.findings)
    lines.append(
        "- **Findings by route:** " + (", ".join(f"{a} ×{n}" for a, n in sorted(counts.items())) or "none")
    )
    return "\n".join(lines)
