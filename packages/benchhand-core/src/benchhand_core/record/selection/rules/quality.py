# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Results computed from a candidate's material profile (spec 013 FR-015; IR-069; RULE-34). A criterion on a
material property is judged against the profile's recorded values, under the route's material form, the use case's
operating temperature and, for a production or safety-critical service, a design allowable:

- a typical value never passes a stress criterion of a production service, and family guidance never passes any;
- when the use case's service class does not say whether a design allowable is needed, a typical value does not
  pass a stress criterion either;
- a value tested at another temperature than the operating one is never used for it, and a property that depends
  on the operating temperature is unknown while the use case states none;
- a value passes a criterion only under the test conditions the criterion states (a conditioning, an elongation's
  gauge), and an elongation that states no gauge is unknown;
- every recorded variant (conditioning, orientation) of the property must resolve and pass for a pass; one that
  does not resolve, or whose value is unknown, leaves the result unknown, and variants that disagree or straddle
  the limit do too.

Whatever the profile does not state stays unknown. The bound itself is `bounds.verdict`."""

from __future__ import annotations

import re
from dataclasses import dataclass

from benchhand_contracts.models.record import (
    common_schema,
    product_schema,
)
from benchhand_contracts.models.record import (
    manufacturing_materials_schema as materials_schema,
)

from benchhand_core.record.evidence.scope import shipped
from benchhand_core.record.selection.rules.bounds import verdict
from benchhand_core.record.selection.rules.constraints import shaping_kind
from benchhand_core.record.selection.rules.context import Context, MaterialProfile, PartView
from benchhand_core.record.selection.rules.identity import Quantity, covers, criterion_text, show
from benchhand_core.record.selection.rules.results import Outcome

# Material property name -> the dimensions its value may have (the prototype's MATERIAL_PROPERTIES, which the
# materials contract names as the list of property names).
MATERIAL_PROPERTIES: dict[str, tuple[str, ...]] = {
    "density": ("mass_density",),
    "youngs_modulus": ("stress",),
    "flexural_modulus": ("stress",),
    "shear_modulus": ("stress",),
    "creep_modulus": ("stress",),
    "poisson_ratio": ("ratio",),
    "fu_fy_ratio": ("ratio",),
    "yield_strength": ("stress",),
    "tensile_strength": ("stress",),
    "flexural_strength": ("stress",),
    "compressive_strength": ("stress",),
    "shear_strength": ("stress",),
    "interlayer_strength": ("stress",),
    "fatigue_strength": ("stress",),
    "elongation_at_yield": ("ratio",),
    "elongation_at_break": ("ratio",),
    "impact_strength_charpy_notched": ("energy_per_area",),
    "impact_strength_charpy_unnotched": ("energy_per_area",),
    "impact_strength_izod_notched": ("energy_per_area", "energy_per_length"),
    "hardness_shore_d": ("ratio",),
    "hardness_rockwell": ("ratio",),
    "hardness_brinell": ("ratio",),
    "coefficient_of_friction": ("ratio",),
    "thermal_expansion": ("thermal_expansion",),
    "thermal_conductivity": ("thermal_conductivity",),
    "heat_deflection_temperature": ("temperature",),
    "vicat_softening_temperature": ("temperature",),
    "glass_transition_temperature": ("temperature",),
    "melting_temperature": ("temperature",),
    "max_service_temperature": ("temperature",),
    "water_absorption": ("ratio",),
    "moisture_absorption_equilibrium": ("ratio",),
    "shrinkage": ("ratio",),
    "light_transmission": ("ratio",),
    "haze": ("ratio",),
    "refractive_index": ("ratio",),
}
# Mechanical properties change with temperature, so they resolve only at the operating temperature when it is
# known. Temperatures themselves (heat deflection, glass transition) do not.
TEMPERATURE_QUALIFIED = frozenset(
    name
    for name, dimensions in MATERIAL_PROPERTIES.items()
    if {"stress", "energy_per_area", "energy_per_length"} & set(dimensions)
) | {"elongation_at_yield", "elongation_at_break"}
# The material form whose properties describe a part shaped by a route kind; other kinds take stock.
FORM_OF_KIND = {
    "fdm": materials_schema.Form.printed,
    "resin": materials_schema.Form.printed,
    "casting": materials_schema.Form.cast,
    "moulding": materials_schema.Form.moulded,
}
Property = materials_schema.Property
GAUGED_PROPERTY = "elongation_at_break"
# The words of a criterion's test-conditions text that name a conditioning.
CONDITIONING_WORDS = {
    "dry": materials_schema.Conditioning.dry,
    "wet": materials_schema.Conditioning.conditioned,
    "conditioned": materials_schema.Conditioning.conditioned,
    "saturated": materials_schema.Conditioning.conditioned,
    "as_received": materials_schema.Conditioning.as_received,
}


@dataclass(frozen=True)
class Terms:
    """What a property must be resolved under: the form the route gives the part; the operating temperature when
    the property depends on it, and whether the use case leaves it unknown; whether a design allowable is needed
    (None when the use case's service class does not say); and the test conditions the criterion states."""

    form: materials_schema.Form | None
    temperature: Quantity | None
    temperature_unknown: bool
    allowable: bool | None
    conditioning: frozenset[materials_schema.Conditioning] = frozenset()
    gauges: frozenset[materials_schema.Gauge] = frozenset()
    gauge_required: bool = False


@dataclass(frozen=True)
class Resolved:
    """The values a property resolves to under `Terms`, one per relevant variant; the reasons the others are not
    used; and whether every relevant variant resolved."""

    found: list[Property]
    reasons: list[str]
    complete: bool = False


@dataclass(frozen=True)
class Computed:
    """One criterion's result from the profile: its outcome and reasons, and the value it rests on."""

    outcome: Outcome
    reason: str
    value: Quantity | None = None
    uncertainty: str | None = None
    source: common_schema.Source | None = None


def needs_allowable(use_case: product_schema.UseCase) -> bool | None:
    """Whether a release of the use case's service class needs design allowables for stress properties: the
    service-class table (spec 007, FR-033) gives a class that resolves every obligation and permits no unvalidated
    trial. None when that is not known: the use case states no class, or the table gives no policy for it (a
    refused table)."""
    service = use_case.service_class
    if isinstance(service, common_schema.FactUnknown):
        return None
    policy = shipped().policy(service.value.value)
    if policy is None:
        return None
    return policy.families == "all" and not policy.trial


def stated_conditions(
    criterion: common_schema.Criterion,
) -> tuple[frozenset[materials_schema.Conditioning], frozenset[materials_schema.Gauge]]:
    """The conditioning and the elongation gauge the criterion's test-conditions text names, such as `wet,
    A50mm`. Words that name neither (a temperature) are left to the operating temperature."""
    tokens = re.findall(
        r"[a-z0-9_.]+", (criterion.conditions or "").casefold().replace("as received", "as_received")
    )
    conditioning = frozenset(CONDITIONING_WORDS[t] for t in tokens if t in CONDITIONING_WORDS)
    gauges = frozenset(
        g
        for g in materials_schema.Gauge
        if g is not materials_schema.Gauge.other and g.value.casefold() in tokens
    )
    return conditioning, gauges


def terms(ctx: Context, view: PartView, criterion: common_schema.Criterion) -> Terms:
    """The conditions the criterion's property of the candidate part resolves under."""
    name = criterion.property
    use_case = ctx.record.product.use_case
    stated = use_case.environment.temperature
    temperature = stated.value if isinstance(stated, common_schema.QuantityFact2) else None
    qualified = name in TEMPERATURE_QUALIFIED
    conditioning, gauges = stated_conditions(criterion)
    return Terms(
        form=FORM_OF_KIND.get(shaping_kind(view) or ""),
        temperature=temperature if qualified else None,
        temperature_unknown=qualified and temperature is None,
        allowable=needs_allowable(use_case) if "stress" in MATERIAL_PROPERTIES[name] else False,
        conditioning=conditioning,
        gauges=gauges,
        gauge_required=name == GAUGED_PROPERTY,
    )


def _orientation(prop: Property) -> str | None:
    stated = prop.conditions.orientation
    return (
        " ".join(str(stated.value).split()).casefold()
        if isinstance(stated, common_schema.TextFact2)
        else None
    )


def _temperature_gap(prop: Property, wanted: Terms) -> str | None:
    if wanted.temperature is None:
        return None
    tested = prop.conditions.temperature
    if isinstance(tested, common_schema.QuantityFact2) and covers(tested.value, wanted.temperature):
        return None
    was = show(tested.value) if isinstance(tested, common_schema.QuantityFact2) else "an unstated temperature"
    return f"tested at {was}, {show(wanted.temperature)} requested"


def _conditions_gap(prop: Property, wanted: Terms) -> str | None:
    """Why the value's test conditions are not those the criterion states: conditioning, and for an elongation the
    gauge, which a value must always state."""
    conditions = prop.conditions
    if wanted.conditioning and conditions.conditioning not in wanted.conditioning:
        asked = " or ".join(sorted(c.value for c in wanted.conditioning))
        return f"tested {conditions.conditioning.value}, {asked} requested"
    if wanted.gauge_required and conditions.gauge is None:
        return "no gauge is recorded, so the elongation cannot be compared with a threshold"
    return None


def _mismatch(prop: Property, wanted: Terms, *, allowable: bool) -> str | None:
    """Why a recorded value is not the one that is asked for, or None when it is."""
    if not isinstance(prop.value, common_schema.QuantityFact2):
        return "the recorded value is not known"
    gaps = [_temperature_gap(prop, wanted), _conditions_gap(prop, wanted)]
    if allowable and prop.value.basis is not common_schema.Basis.allowable:
        gaps.append("a typical or estimated value, an allowable requested")
    return "; ".join(gap for gap in gaps if gap) or None


def _variants(profile: MaterialProfile, name: str) -> list[list[Property]]:
    """The values of `name`, grouped by the conditioning, orientation and gauge they were tested in."""
    groups: dict[tuple[str, str | None, str | None], list[Property]] = {}
    for prop in profile.properties:
        if prop.name == name:
            gauge = prop.conditions.gauge
            key = (prop.conditions.conditioning.value, _orientation(prop), gauge.value if gauge else None)
            groups.setdefault(key, []).append(prop)
    return list(groups.values())


def _relevant(variant: list[Property], wanted: Terms) -> bool:
    """Whether the variant can be the one the criterion asks for. A variant tested in another stated conditioning
    or on another stated gauge is not; one that states neither is, and must then resolve."""
    conditions = variant[0].conditions
    other_conditioning = (
        bool(wanted.conditioning)
        and conditions.conditioning is not materials_schema.Conditioning.unknown
        and conditions.conditioning not in wanted.conditioning
    )
    other_gauge = (
        bool(wanted.gauges) and conditions.gauge is not None and conditions.gauge not in wanted.gauges
    )
    return not (other_conditioning or other_gauge)


def _pick(variant: list[Property], wanted: Terms, *, allowable: bool) -> tuple[Property | None, str | None]:
    """The one value of a variant that matches `wanted`; none, with the reasons, when none matches or matching
    values differ."""
    reasons = [_mismatch(prop, wanted, allowable=allowable) for prop in variant]
    matching = [prop for prop, reason in zip(variant, reasons, strict=True) if reason is None]
    if not matching:
        return None, "; ".join(reason for reason in reasons if reason)
    if any(prop.value != matching[0].value for prop in matching):
        return None, f"{len(matching)} {matching[0].name} values match with different values"
    return matching[0], None


def _resolve(profile: MaterialProfile, name: str, wanted: Terms, *, allowable: bool) -> Resolved:
    """Each relevant variant's value under `wanted`, and why the others are not used. A profile of another form,
    and for an allowable a family or typical-only profile, resolves nothing."""
    if wanted.form is not None and profile.form is not wanted.form:
        return Resolved(
            [],
            [f"{profile.id} is {profile.form.value} material; {wanted.form.value} properties were requested"],
        )
    if allowable and (profile.level is materials_schema.Level.family or profile.typical_not_allowable):
        guidance = (
            "family guidance" if profile.level is materials_schema.Level.family else "typical_not_allowable"
        )
        return Resolved([], [f"{profile.id} is {guidance}: it holds no design allowables"])
    recorded = _variants(profile, name)
    if not recorded:
        return Resolved([], [f"{profile.id} records no known {name}"])
    variants = [variant for variant in recorded if _relevant(variant, wanted)]
    if not variants:
        return Resolved(
            [], [f"{profile.id} records no {name} tested under the criterion's stated conditions"]
        )
    found: list[Property] = []
    reasons: list[str] = []
    for variant in variants:
        prop, why = _pick(variant, wanted, allowable=allowable)
        if prop is not None:
            found.append(prop)
        elif why:
            reasons.append(why)
    return Resolved(found, reasons, complete=not reasons)


def _verdicts(found: list[Property], criterion: common_schema.Criterion) -> list[tuple[Outcome, str]]:
    return [
        verdict(prop.value.value, criterion)
        for prop in found
        if isinstance(prop.value, common_schema.QuantityFact2)
    ]


def _typical(
    profile: MaterialProfile, criterion: common_schema.Criterion, wanted: Terms, why: list[str]
) -> tuple[Outcome, list[Property], list[str]]:
    """A design allowable is, or may be, needed and the profile has none: a typical value can only fail it."""
    typical = _resolve(profile, criterion.property, wanted, allowable=False).found
    verdicts = _verdicts(typical, criterion)
    texts = [text for _, text in verdicts]
    if typical and all(outcome is Outcome.fail for outcome, _ in verdicts):
        return (
            Outcome.fail,
            typical,
            [*texts, "even the typical value fails, so no allowable of this profile can pass it"],
        )
    if wanted.allowable:
        note = "this service class needs a justified design allowable; a typical value cannot pass it"
    else:
        note = (
            "the use case's service class does not say whether a design allowable is needed, "
            "so a typical value cannot pass it"
        )
    return Outcome.unknown, typical, [*why, *texts, note]


def _unsettled(
    resolved: Resolved, texts: list[str], *, agree: bool
) -> tuple[Outcome, list[Property], list[str]]:
    """Variants that all pass but not all resolve, or that disagree or straddle the limit, decide nothing: the
    part's actual orientation and conditioning do."""
    note = (
        "a recorded variant does not resolve, and a pass needs every variant to pass"
        if agree
        else "the recorded variants disagree or straddle the limit: the part's actual orientation and conditioning decide"
    )
    return Outcome.unknown, resolved.found, [*texts, *resolved.reasons, note]


def _judge_variants(
    profile: MaterialProfile, criterion: common_schema.Criterion, wanted: Terms
) -> tuple[Outcome, list[Property], list[str]]:
    """The outcome of a material-property criterion on `profile`, the values it rests on and why. Every relevant
    variant must resolve and pass for a pass; the resolved variants must all fail for a fail. An allowable is
    asked for unless the use case's service class says it is not needed."""
    strict = wanted.allowable is not False
    resolved = _resolve(profile, criterion.property, wanted, allowable=strict)
    if not resolved.found and strict:
        return _typical(profile, criterion, wanted, resolved.reasons)
    if not resolved.found:
        return Outcome.unknown, [], resolved.reasons
    verdicts = _verdicts(resolved.found, criterion)
    texts = [text for _, text in verdicts]
    outcomes = {outcome for outcome, _ in verdicts}
    if outcomes == {Outcome.fail}:
        return Outcome.fail, resolved.found, texts
    if outcomes != {Outcome.pass_}:
        return _unsettled(resolved, texts, agree=False)
    if not resolved.complete:
        return _unsettled(resolved, texts, agree=True)
    if profile.level is materials_schema.Level.family:
        note = f"{profile.id} is family guidance: only a grade profile with sourced evidence can pass a requirement"
        return Outcome.unknown, resolved.found, [*texts, note]
    return Outcome.pass_, resolved.found, texts


def _judge(
    profile: MaterialProfile, criterion: common_schema.Criterion, wanted: Terms
) -> tuple[Outcome, list[Property], list[str]]:
    """`_judge_variants`, but unknown when the property depends on the operating temperature and the use case
    states none: no tested temperature can then be matched to it."""
    outcome, found, reasons = _judge_variants(profile, criterion, wanted)
    if wanted.temperature_unknown and outcome is not Outcome.unknown:
        note = "the operating temperature is unknown, so no tested temperature can be matched to it"
        return Outcome.unknown, found, [*reasons, note]
    return outcome, found, reasons


def _uncertainty(profile: MaterialProfile, basis: common_schema.Basis, name: str, wanted: Terms) -> str:
    notes = [f"{basis.value} value from a {profile.level.value} profile"]
    if profile.typical_not_allowable:
        notes.append("typical, not a design allowable")
    if wanted.temperature is None and name in TEMPERATURE_QUALIFIED:
        notes.append("the operating temperature is unknown, so the tested temperature governs")
    return "; ".join(notes)


def _known(profile: MaterialProfile, name: str) -> bool:
    return any(
        prop.name == name and isinstance(prop.value, common_schema.QuantityFact2)
        for prop in profile.properties
    )


def computed(ctx: Context, view: PartView, criterion: common_schema.Criterion) -> Computed | None:
    """The result of `criterion` from the candidate part's material profile, or None when the criterion is not on
    a material property the part names no declared profile, or the profile records no value of it: another result then states it."""
    name = criterion.property
    material = view.cpart.material_profile
    profile = ctx.materials.get(material) if isinstance(material, str) else None
    if name not in MATERIAL_PROPERTIES or profile is None or not _known(profile, name):
        return None
    wanted = terms(ctx, view, criterion)
    outcome, found, reasons = _judge(profile, criterion, wanted)
    first = found[0] if found else None
    if first is None or not isinstance(first.value, common_schema.QuantityFact2):
        return Computed(outcome, "; ".join(reasons) or f"{name} is not resolved")
    return Computed(
        outcome,
        "; ".join(reasons) or criterion_text(criterion),
        first.value.value,
        _uncertainty(profile, first.value.basis, name, wanted),
        first.value.sources[0],
    )
