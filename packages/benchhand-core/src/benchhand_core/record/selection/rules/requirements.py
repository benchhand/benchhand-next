# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Each candidate part's result per requirement (spec 013 FR-007, FR-010; RULE-34). A requirement's structured
acceptance criterion is met by an authored evaluation that states that same criterion, and by nothing else: an
authored pass against another criterion, state or conditions is never credited, and a criterion no evaluation
states is unknown. Results computed from material properties belong to the value-quality and bounds rules."""

from __future__ import annotations

from benchhand_contracts.models.record import (
    common_schema,
    manufacturing_selection_schema,
    requirements_schema,
)
from benchhand_contracts.models.record import (
    selection_assessment_schema as assessment,
)

from benchhand_core.record.selection.rules.context import Context, PartView
from benchhand_core.record.selection.rules.identity import criterion_text, same_criterion
from benchhand_core.record.selection.rules.results import Judged, Outcome, requirement_subject
from benchhand_core.record.selection.rules.scope import applies

Authored = manufacturing_selection_schema.Evaluation
_OUTCOMES = {
    common_schema.Outcome.pass_: Outcome.pass_,
    common_schema.Outcome.fail: Outcome.fail,
    common_schema.Outcome.unknown: Outcome.unknown,
    common_schema.Outcome.not_applicable: Outcome.not_applicable,
    common_schema.Outcome.not_assessed: Outcome.unknown,
}


def _judged(
    requirement: requirements_schema.Requirement,
    outcome: Outcome,
    reason: str | None,
    criterion: common_schema.Criterion | None,
) -> Judged:
    result = assessment.SelectionEvaluation(
        subject=requirement_subject(requirement.id), outcome=outcome, reason=reason, criterion=criterion
    )
    return Judged(result, mandatory=requirement.priority.value.lower() == "must")


def _authored(requirement: requirements_schema.Requirement, evaluation: Authored) -> Judged:
    """An evaluation the candidate records, as a result. A result no one assessed is unknown, never a pass."""
    outcome = _OUTCOMES[evaluation.outcome]
    reason = evaluation.note or f"authored: {evaluation.method}"
    if evaluation.outcome is common_schema.Outcome.not_assessed:
        reason = f"not assessed, so not a pass: {reason}"
    judged = _judged(requirement, outcome, reason, evaluation.criterion)
    result = judged.result.model_copy(
        update={"value": evaluation.value, "uncertainty": evaluation.uncertainty, "source": evaluation.source}
    )
    return Judged(result, judged.mandatory)


def _unstated(
    requirement: requirements_schema.Requirement, criterion: common_schema.Criterion, authored: list[Authored]
) -> Judged:
    """The result for a criterion no evaluation states. An authored pass against another criterion is named."""
    reason = f"no evaluation states {criterion_text(criterion)}: an unevaluated criterion is never a pass"
    other = [e for e in authored if e.outcome is common_schema.Outcome.pass_ and e.criterion is not None]
    if other and other[0].criterion is not None:
        reason += (
            f"; the authored pass states {criterion_text(other[0].criterion)}, which is another criterion"
        )
    return _judged(requirement, Outcome.unknown, reason, criterion)


def _blanket(authored: list[Authored]) -> list[Authored]:
    return [e for e in authored if e.outcome is common_schema.Outcome.not_applicable and e.criterion is None]


def _for_criterion(
    requirement: requirements_schema.Requirement, criterion: common_schema.Criterion, authored: list[Authored]
) -> list[Judged]:
    stated = [e for e in authored if e.criterion is not None and same_criterion(criterion, e.criterion)]
    if stated:
        return [_authored(requirement, e) for e in stated]
    if _blanket(authored):
        return [_authored(requirement, _blanket(authored)[0])]
    return [_unstated(requirement, criterion, authored)]


def _unmatched(
    requirement: requirements_schema.Requirement,
    criteria: list[common_schema.Criterion],
    authored: list[Authored],
) -> list[Judged]:
    """The failures and unknowns the candidate records against some other criterion. They still count; a pass or
    a not-applicable against another criterion does not."""
    kept = []
    for evaluation in authored:
        stated = evaluation.criterion is not None and any(
            same_criterion(c, evaluation.criterion) for c in criteria
        )
        if not stated and evaluation.outcome in (common_schema.Outcome.fail, common_schema.Outcome.unknown):
            kept.append(_authored(requirement, evaluation))
    return kept


def _for_requirement(requirement: requirements_schema.Requirement, authored: list[Authored]) -> list[Judged]:
    criteria = requirement.acceptance or []
    if not criteria:
        if authored:
            return [_authored(requirement, e) for e in authored]
        reason = f"{requirement.id} has no structured acceptance criteria and the candidate records no evaluation of it"
        return [_judged(requirement, Outcome.unknown, reason, None)]
    found = [item for c in criteria for item in _for_criterion(requirement, c, authored)]
    return found + _unmatched(requirement, criteria, authored)


def requirement_results(ctx: Context, view: PartView) -> list[Judged]:
    """The results of every requirement that is on the candidate part, from the candidate's own evaluations."""
    found: list[Judged] = []
    for requirement in ctx.record.requirements.requirements:
        if applies(ctx, requirement, view):
            authored = [e for e in view.candidate.evaluations if e.requirement == requirement.id]
            found.extend(_for_requirement(requirement, authored))
    return found
