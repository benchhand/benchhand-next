# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Results computed from a candidate's material profile (spec 013 FR-015; IR-069; RULE-34). A criterion on a
material property is judged against the profile's recorded values, under the route's material form, the use case's
operating temperature and, for a production or safety-critical service, a design allowable:

- a typical value never passes a stress criterion of a production service, and family guidance never passes any;
- a value tested at another temperature than the operating one is never used for it;
- when the recorded variants (conditioning, orientation) disagree or straddle the limit, the result is unknown.

Whatever the profile does not state stays unknown. The bound itself is `bounds.verdict`."""

from __future__ import annotations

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


@dataclass(frozen=True)
class Terms:
    """What a property must be resolved under: the form the route gives the part, the operating temperature when
    the property depends on it and the use case states one, and whether a design allowable is needed."""

    form: materials_schema.Form | None
    temperature: Quantity | None
    allowable: bool


@dataclass(frozen=True)
class Computed:
    """One criterion's result from the profile: its outcome and reasons, and the value it rests on."""

    outcome: Outcome
    reason: str
    value: Quantity | None = None
    uncertainty: str | None = None
    source: common_schema.Source | None = None


def needs_allowable(use_case: product_schema.UseCase) -> bool:
    """Whether a release of the use case's service class needs design allowables for stress properties: the
    service-class table (spec 007, FR-033) gives a class that resolves every obligation and permits no unvalidated
    trial. An unknown class asks nothing of the profile, which leaves the use case incomplete; a refused table gives
    no policy, so a known class then asks for the allowable."""
    service = use_case.service_class
    if isinstance(service, common_schema.FactUnknown):
        return False
    table = shipped()
    policy = table.policy(service.value.value)
    if policy is None:
        return table.table is None
    return policy.families == "all" and not policy.trial


def terms(ctx: Context, view: PartView, name: str) -> Terms:
    """The conditions property `name` of the candidate part resolves under."""
    use_case = ctx.record.product.use_case
    stated = use_case.environment.temperature
    temperature = stated.value if isinstance(stated, common_schema.QuantityFact2) else None
    return Terms(
        form=FORM_OF_KIND.get(shaping_kind(view) or ""),
        temperature=temperature if name in TEMPERATURE_QUALIFIED else None,
        allowable="stress" in MATERIAL_PROPERTIES[name] and needs_allowable(use_case),
    )


def _orientation(prop: Property) -> str | None:
    stated = prop.conditions.orientation
    return (
        " ".join(str(stated.value).split()).casefold()
        if isinstance(stated, common_schema.TextFact2)
        else None
    )


def _mismatch(prop: Property, wanted: Terms, *, allowable: bool) -> str | None:
    """Why a recorded value is not the one that is asked for, or None when it is."""
    gaps = []
    if wanted.temperature is not None:
        tested = prop.conditions.temperature
        if not isinstance(tested, common_schema.QuantityFact2) or not covers(
            tested.value, wanted.temperature
        ):
            was = (
                show(tested.value)
                if isinstance(tested, common_schema.QuantityFact2)
                else "an unstated temperature"
            )
            gaps.append(f"tested at {was}, {show(wanted.temperature)} requested")
    if allowable and not (
        isinstance(prop.value, common_schema.QuantityFact2)
        and prop.value.basis is common_schema.Basis.allowable
    ):
        gaps.append("a typical or estimated value, an allowable requested")
    return "; ".join(gaps) or None


def _variants(profile: MaterialProfile, name: str) -> list[list[Property]]:
    """The known values of `name`, grouped by the conditioning and orientation they were tested in."""
    groups: dict[tuple[str, str | None], list[Property]] = {}
    for prop in profile.properties:
        if prop.name == name and isinstance(prop.value, common_schema.QuantityFact2):
            key = (prop.conditions.conditioning.value, _orientation(prop))
            groups.setdefault(key, []).append(prop)
    return list(groups.values())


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


def _resolve(
    profile: MaterialProfile, name: str, wanted: Terms, *, allowable: bool
) -> tuple[list[Property], list[str]]:
    """Each variant's value under `wanted`, and why the others are not used. A profile of another form, and for an
    allowable a family or typical-only profile, resolves nothing."""
    if wanted.form is not None and profile.form is not wanted.form:
        return [], [
            f"{profile.id} is {profile.form.value} material; {wanted.form.value} properties were requested"
        ]
    if allowable and (profile.level is materials_schema.Level.family or profile.typical_not_allowable):
        guidance = (
            "family guidance" if profile.level is materials_schema.Level.family else "typical_not_allowable"
        )
        return [], [f"{profile.id} is {guidance}: it holds no design allowables"]
    variants = _variants(profile, name)
    if not variants:
        return [], [f"{profile.id} records no known {name}"]
    found: list[Property] = []
    reasons: list[str] = []
    for variant in variants:
        prop, why = _pick(variant, wanted, allowable=allowable)
        if prop is not None:
            found.append(prop)
        elif why:
            reasons.append(why)
    return found, reasons


def _verdicts(found: list[Property], criterion: common_schema.Criterion) -> list[tuple[Outcome, str]]:
    return [
        verdict(prop.value.value, criterion)
        for prop in found
        if isinstance(prop.value, common_schema.QuantityFact2)
    ]


def _typical(
    profile: MaterialProfile, criterion: common_schema.Criterion, wanted: Terms, why: list[str]
) -> tuple[Outcome, list[Property], list[str]]:
    """A design allowable is needed and the profile has none: a typical value can only fail it."""
    typical, _ = _resolve(profile, criterion.property, wanted, allowable=False)
    verdicts = _verdicts(typical, criterion)
    texts = [text for _, text in verdicts]
    if typical and all(outcome is Outcome.fail for outcome, _ in verdicts):
        return (
            Outcome.fail,
            typical,
            [*texts, "even the typical value fails, so no allowable of this profile can pass it"],
        )
    note = "this service class needs a justified design allowable; a typical value cannot pass it"
    return Outcome.unknown, typical, [*why, *texts, note]


def _judge(
    profile: MaterialProfile, criterion: common_schema.Criterion, wanted: Terms
) -> tuple[Outcome, list[Property], list[str]]:
    """The outcome of a material-property criterion on `profile`, the values it rests on and why. Every recorded
    variant that resolves must pass for a pass and fail for a fail."""
    found, why = _resolve(profile, criterion.property, wanted, allowable=wanted.allowable)
    if not found and wanted.allowable:
        return _typical(profile, criterion, wanted, why)
    if not found:
        return Outcome.unknown, [], why
    verdicts = _verdicts(found, criterion)
    texts = [text for _, text in verdicts]
    outcomes = {outcome for outcome, _ in verdicts}
    if outcomes == {Outcome.fail}:
        return Outcome.fail, found, texts
    if outcomes == {Outcome.pass_}:
        if profile.level is materials_schema.Level.family:
            return (
                Outcome.unknown,
                found,
                [
                    *texts,
                    f"{profile.id} is family guidance: only a grade profile with sourced evidence can pass a requirement",
                ],
            )
        return Outcome.pass_, found, texts
    return (
        Outcome.unknown,
        found,
        [
            *texts,
            "the recorded variants disagree or straddle the limit: the part's actual orientation and conditioning decide",
        ],
    )


def _uncertainty(profile: MaterialProfile, basis: common_schema.Basis, name: str, wanted: Terms) -> str:
    notes = [f"{basis.value} value from a {profile.level.value} profile"]
    if profile.typical_not_allowable:
        notes.append("typical, not a design allowable")
    if wanted.temperature is None and name in TEMPERATURE_QUALIFIED:
        notes.append("the operating temperature is unknown, so the tested temperature governs")
    return "; ".join(notes)


def computed(ctx: Context, view: PartView, criterion: common_schema.Criterion) -> Computed | None:
    """The result of `criterion` from the candidate part's material profile, or None when the criterion is not on
    a material property the part names no declared profile, or the profile records no value of it: another result then states it."""
    name = criterion.property
    material = view.cpart.material_profile
    profile = ctx.materials.get(material) if isinstance(material, str) else None
    if name not in MATERIAL_PROPERTIES or profile is None or not _variants(profile, name):
        return None
    wanted = terms(ctx, view, name)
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
