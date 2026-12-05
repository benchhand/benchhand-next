# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The limit registry: precedence over the four layers, the range check at each, a project's raise, the
loader's minimum rule for registered limits, and the ceilings derived from the two constants (spec 009, FR-071
to FR-074; ADR-0024).

``BenchhandConfig`` 0.1.0 has no tables yet, so the files load against the ``provider/settings`` contract, the
future ``providers`` table, and each layer is placed under that table. The entries are declared by an owner of
the test's own, in a ``LimitRegistry`` of its own, so the module's ``REGISTRY`` holds no test entry."""

from __future__ import annotations

import itertools
import sys
import types
from dataclasses import replace
from pathlib import Path

import pytest
from benchhand_contracts import Finding
from benchhand_contracts.models.cel.settings_schema import BenchhandCelSettingsProvisional
from benchhand_contracts.models.provider.settings_schema import BenchhandProviderSettingsProvisional
from benchhand_core.config import (
    SETTINGS_INVALID_VALUE,
    SETTINGS_LIMIT_OUT_OF_RANGE,
    SETTINGS_LIMIT_PROJECT_RAISE,
    SETTINGS_LIMIT_UNKNOWN,
    ConfigLayer,
    ConfigPaths,
    LimitEntry,
    LimitRegistry,
    LimitSource,
    LimitUnit,
    LimitValue,
    ResolvedLimits,
    limit_refusals,
    load_config,
    resolve_limits,
)
from benchhand_core.config import limits as limits_module
from benchhand_core.record.finding import Severity

SETTINGS_ID = "https://benchhand.github.io/benchhand/contracts/provider/settings.schema.json"
USER_DISPLAY = "~/.config/benchhand/benchhand.toml"

HOOK = LimitEntry(
    name="providers.hook_timeout_s",
    owner="010",
    settings=BenchhandProviderSettingsProvisional,
    unit=LimitUnit.seconds,
)
"""Default 300 and minimum 1 from the generated field, so the derived ceiling is 4800."""
LONG_HOOK_RAISABLE = LimitEntry(
    name="providers.long_hook_timeout_s",
    owner="010",
    settings=BenchhandProviderSettingsProvisional,
    unit=LimitUnit.seconds,
    project_may_raise=True,
)
"""Default 3600. Marked ``project_may_raise`` here only to show the flag; spec 010 leaves it unset."""
JSON_DEPTH = LimitEntry(
    name="cel.max_json_depth",
    owner="002",
    settings=BenchhandCelSettingsProvisional,
    unit=LimitUnit.levels,
)


def _registry(*entries: LimitEntry) -> LimitRegistry:
    """A registry over one owner of the test's own that declares ``entries``, published before it returns, so
    the owner module leaves ``sys.modules`` again."""
    name = f"_test_limit_owner_{next(_OWNER_NUMBERS)}"
    owner = types.ModuleType(name)
    owner.LIMITS = tuple(entries or (HOOK,))  # type: ignore[attr-defined]
    sys.modules[name] = owner
    try:
        registry = LimitRegistry((name,))
        registry.entries()
    finally:
        del sys.modules[name]
    return registry


_OWNER_NUMBERS = itertools.count()


def _paths(tmp_path: Path, user: str | None = None, project: str | None = None) -> ConfigPaths:
    home = tmp_path / "home"
    user_file = home / ".config" / "benchhand" / "benchhand.toml"
    project_file = tmp_path / "project" / "benchhand.toml"
    for file, text in ((user_file, user), (project_file, project)):
        if text is not None:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text, encoding="utf-8")
    return ConfigPaths(user_file=user_file, project_file=project_file, home=home)


def _resolve(
    tmp_path: Path,
    user: str | None = None,
    project: str | None = None,
    cli: dict[str, int] | None = None,
    registry: LimitRegistry | None = None,
) -> tuple[tuple[Finding, ...], ResolvedLimits]:
    """Load the files as the ``providers`` table, then resolve: the loader's findings and the resolution."""
    registry = registry or _registry()
    limit_paths = [(field,) for table, field in registry.key_paths() if table == "providers"]
    loaded = load_config(
        _paths(tmp_path, user, project),
        schema_id=SETTINGS_ID,
        model=BenchhandProviderSettingsProvisional,
        limit_paths=limit_paths,
    )
    layers = [_as_providers_table(layer) for layer in loaded.layers]
    return loaded.findings, resolve_limits(layers, cli, registry=registry)


def _as_providers_table(layer: ConfigLayer) -> ConfigLayer:
    positions = {("providers", *parts): position for parts, position in layer.positions.items()}
    return replace(layer, values={"providers": layer.values}, positions=positions)


def _only(findings: tuple[Finding, ...]) -> Finding:
    assert len(findings) == 1, findings
    return findings[0]


def test_each_layer_overrides_the_ones_below(tmp_path: Path) -> None:
    user, project = "hook_timeout_s = 600\n", "hook_timeout_s = 450\n"
    cases = [
        ({}, LimitValue(HOOK.name, 300, LimitSource.default)),
        ({"user": user}, LimitValue(HOOK.name, 600, LimitSource.user, USER_DISPLAY)),
        (
            {"user": user, "project": project},
            LimitValue(HOOK.name, 450, LimitSource.project, "benchhand.toml"),
        ),
        (
            {"user": user, "project": project, "cli": {HOOK.name: 900}},
            LimitValue(HOOK.name, 900, LimitSource.cli),
        ),
    ]
    for index, (layers, expected) in enumerate(cases):
        found, resolved = _resolve(tmp_path / str(index), **layers)
        assert found == ()
        assert resolved.findings == ()
        assert resolved.values == {HOOK.name: expected}


@pytest.mark.parametrize("value", [4801, -5], ids=["over the ceiling", "under the minimum"])
def test_a_user_value_out_of_range_refuses_a_reader_of_the_limit(tmp_path: Path, value: int) -> None:
    """FR-073 (owner ruling REFUSE, 2026-12-05): the finding refuses every reader of the limit through
    ``limit_refusals``; the default resolved under it is only what a reporter shows."""
    found, resolved = _resolve(tmp_path, user=f"# timeouts\nhook_timeout_s = {value}\n")

    assert resolved.values[HOOK.name] == LimitValue(HOOK.name, 300, LimitSource.default)
    finding = _only(found + resolved.findings)
    assert limit_refusals((), resolved, [HOOK.name], registry=_registry()) == (finding,)
    assert (finding.code, finding.severity, finding.host_path) == (
        SETTINGS_LIMIT_OUT_OF_RANGE,
        Severity.error,
        USER_DISPLAY,
    )
    assert finding.message == (
        f"{USER_DISPLAY} line 2: providers.hook_timeout_s is out of range: it must be 1 to 4800 seconds"
    )
    assert str(value) not in finding.message


@pytest.mark.parametrize("value", [4801, -5], ids=["over the ceiling", "under the minimum"])
def test_a_project_value_out_of_range_refuses_a_reader_of_the_limit(tmp_path: Path, value: int) -> None:
    """FR-073: as for the user's file; the user's value resolved under it is only what a reporter shows."""
    found, resolved = _resolve(
        tmp_path, user="hook_timeout_s = 600\n", project=f"\nhook_timeout_s = {value}\n"
    )

    assert resolved.values[HOOK.name] == LimitValue(HOOK.name, 600, LimitSource.user, USER_DISPLAY)
    finding = _only(found + resolved.findings)
    assert limit_refusals((), resolved, [HOOK.name], registry=_registry()) == (finding,)
    assert (finding.code, finding.path, finding.line, finding.pointer) == (
        SETTINGS_LIMIT_OUT_OF_RANGE,
        "benchhand.toml",
        2,
        "/providers/hook_timeout_s",
    )
    assert (
        finding.message
        == "benchhand.toml line 2: providers.hook_timeout_s is out of range: it must be 1 to 4800 seconds"
    )
    assert str(value) not in finding.message


@pytest.mark.parametrize("value", [4801, -5], ids=["over the ceiling", "under the minimum"])
def test_a_cli_value_out_of_range_refuses_a_reader_of_the_limit(tmp_path: Path, value: int) -> None:
    """FR-073 and FR-064: a ``--limit`` out of range refuses as well; the project's value resolved under it is
    only what a reporter shows."""
    found, resolved = _resolve(tmp_path, project="hook_timeout_s = 200\n", cli={HOOK.name: value})

    assert found == ()
    assert resolved.values[HOOK.name] == LimitValue(HOOK.name, 200, LimitSource.project, "benchhand.toml")
    finding = _only(resolved.findings)
    assert limit_refusals((), resolved, [HOOK.name], registry=_registry()) == (finding,)
    assert (finding.code, finding.subject, finding.path, finding.host_path) == (
        SETTINGS_LIMIT_OUT_OF_RANGE,
        "--limit",
        None,
        None,
    )
    assert (
        finding.message == "--limit: providers.hook_timeout_s is out of range: it must be 1 to 4800 seconds"
    )


def test_a_project_raise_is_ignored_with_the_value_in_force(tmp_path: Path) -> None:
    found, resolved = _resolve(tmp_path, user="hook_timeout_s = 600\n", project="hook_timeout_s = 900\n")

    assert found == ()
    assert resolved.values[HOOK.name] == LimitValue(HOOK.name, 600, LimitSource.user, USER_DISPLAY)
    finding = _only(resolved.findings)
    assert (finding.code, finding.severity, finding.path, finding.line) == (
        SETTINGS_LIMIT_PROJECT_RAISE,
        Severity.warning,
        "benchhand.toml",
        1,
    )
    assert finding.message == (
        "benchhand.toml line 1: providers.hook_timeout_s can't be raised by a project's file; "
        f"the value in force is 600 seconds, from {USER_DISPLAY}"
    )


def test_a_project_raise_over_the_default_is_ignored(tmp_path: Path) -> None:
    _, resolved = _resolve(tmp_path, project="hook_timeout_s = 301\n")

    assert resolved.values[HOOK.name] == LimitValue(HOOK.name, 300, LimitSource.default)
    assert _only(resolved.findings).message.endswith("the value in force is 300 seconds, from default")


def test_the_user_file_and_the_cli_raise_up_to_the_ceiling(tmp_path: Path) -> None:
    _, by_user = _resolve(tmp_path / "user", user="hook_timeout_s = 4800\n")
    _, by_cli = _resolve(tmp_path / "cli", project="hook_timeout_s = 100\n", cli={HOOK.name: 4800})

    assert by_user.findings == by_cli.findings == ()
    assert by_user.values[HOOK.name] == LimitValue(HOOK.name, 4800, LimitSource.user, USER_DISPLAY)
    assert by_cli.values[HOOK.name] == LimitValue(HOOK.name, 4800, LimitSource.cli)


def test_a_project_raise_applies_to_an_entry_that_allows_it(tmp_path: Path) -> None:
    registry = _registry(HOOK, LONG_HOOK_RAISABLE)

    _, resolved = _resolve(tmp_path, project="long_hook_timeout_s = 7200\n", registry=registry)

    assert resolved.findings == ()
    assert resolved.values[LONG_HOOK_RAISABLE.name] == LimitValue(
        LONG_HOOK_RAISABLE.name, 7200, LimitSource.project, "benchhand.toml"
    )


@pytest.mark.parametrize("layer", ["user", "project"])
def test_an_under_minimum_file_value_gives_one_range_finding_and_no_contract_finding(
    tmp_path: Path, layer: str
) -> None:
    text = "hook_timeout_s = 0\n"
    found, resolved = _resolve(tmp_path, user=text) if layer == "user" else _resolve(tmp_path, project=text)

    assert found == (), "the loader leaves a registered limit's minimum to the registry"
    assert _only(resolved.findings).code == SETTINGS_LIMIT_OUT_OF_RANGE


def test_an_under_minimum_limit_never_reaches_the_merged_config(tmp_path: Path) -> None:
    loaded = load_config(
        _paths(tmp_path, user="hook_timeout_s = 0\n"),
        schema_id=SETTINGS_ID,
        model=BenchhandProviderSettingsProvisional,
        limit_paths=[("hook_timeout_s",)],
    )

    assert loaded.config.hook_timeout_s == 300
    assert loaded.layers[0].values == {"hook_timeout_s": 0}


def test_a_key_that_is_no_limit_keeps_its_contract_finding_under_its_minimum(tmp_path: Path) -> None:
    found, resolved = _resolve(tmp_path, project="long_hook_timeout_s = 0\n")

    assert _only(found).code == SETTINGS_INVALID_VALUE
    assert resolved.findings == ()


@pytest.mark.parametrize("text", ['"ten"', "4801.0", "600.0"], ids=["string", "float over", "float in range"])
def test_a_limit_of_the_wrong_type_keeps_its_contract_finding(tmp_path: Path, text: str) -> None:
    loaded = load_config(
        _paths(tmp_path, user=f"hook_timeout_s = {text}\n"),
        schema_id=SETTINGS_ID,
        model=BenchhandProviderSettingsProvisional,
        limit_paths=[("hook_timeout_s",)],
    )
    found, resolved = _resolve(tmp_path, user=f"hook_timeout_s = {text}\n")

    finding = _only(found)
    assert finding.code == SETTINGS_INVALID_VALUE
    assert finding.message == f"{USER_DISPLAY} line 1: hook_timeout_s must be an integer"
    assert loaded.config.hook_timeout_s == 300, "the merge never coerces the refused value"
    assert loaded.layers[0].values == {}
    assert resolved.findings == ()
    assert resolved.values[HOOK.name].source is LimitSource.default


def test_only_a_minimum_is_left_to_the_registry(tmp_path: Path) -> None:
    loaded = load_config(
        _paths(tmp_path, user="manifests = 5\n"),
        schema_id=SETTINGS_ID,
        model=BenchhandProviderSettingsProvisional,
        limit_paths=[("manifests",)],
    )

    assert _only(loaded.findings).code == SETTINGS_INVALID_VALUE, (
        "an integer that breaks its type stays refused"
    )
    assert loaded.layers[0].values == {}


def test_a_cli_name_no_entry_has_is_unknown(tmp_path: Path) -> None:
    _, resolved = _resolve(tmp_path, cli={"providers.hook_timeout": 5, "not a name": 1})

    assert [(finding.code, finding.message) for finding in resolved.findings] == [
        (SETTINGS_LIMIT_UNKNOWN, "--limit: providers.hook_timeout is not a limit"),
        (SETTINGS_LIMIT_UNKNOWN, "--limit: the name given is not a limit"),
    ]


def test_the_units_are_the_six_of_adr_0024_and_the_two_the_moved_limits_count() -> None:
    """``attempts`` for ``flow.escalate_after_attempts`` and ``chars`` for the excerpt and quote lengths, which
    ADR-0024's list of six lacks."""
    assert set(LimitUnit) == {
        LimitUnit.bytes,
        LimitUnit.entries,
        LimitUnit.levels,
        LimitUnit.seconds,
        LimitUnit.milliseconds,
        LimitUnit.days,
        LimitUnit.attempts,
        LimitUnit.chars,
    }


def test_an_entry_takes_its_default_and_minimum_from_the_owner_field() -> None:
    assert (HOOK.default, HOOK.minimum, HOOK.ceiling) == (300, 1, 4800)
    assert (JSON_DEPTH.default, JSON_DEPTH.minimum, JSON_DEPTH.ceiling) == (64, 1, 256)
    assert replace(HOOK, stated_ceiling=1000).ceiling == 1000


def test_the_derived_ceilings_move_with_the_constants(monkeypatch: pytest.MonkeyPatch) -> None:
    stated = replace(HOOK, stated_ceiling=1000)
    monkeypatch.setattr(limits_module, "DEFAULT_CEILING_FACTOR", 4)
    monkeypatch.setattr(limits_module, "DEPTH_CEILING", 128)

    assert (HOOK.ceiling, JSON_DEPTH.ceiling, stated.ceiling) == (1200, 128, 1000)


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"name": "hook_timeout_s"}, "isn't <table>.<field>"),
        ({"name": "providers.no_such_field"}, "has no field no_such_field"),
        ({"stated_ceiling": 299}, "minimum <= default <= ceiling"),
        ({"name": "providers.manifests"}, "has no integer minimum in its contract"),
    ],
)
def test_an_entry_that_breaks_its_shape_is_refused(changes: dict[str, object], problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        replace(HOOK, **changes)


SPEC_009_LIMITS = {
    "doctor.probe_timeout_s": (5, 1, 80, LimitUnit.seconds),
    "doctor.probe_max_output_bytes": (65_536, 1, 1_048_576, LimitUnit.bytes),
    "setup.download_timeout_s": (1800, 1, 28_800, LimitUnit.seconds),
    "setup.download_max_bytes": (2_147_483_648, 1, 34_359_738_368, LimitUnit.bytes),
    "setup.extract_max_bytes": (8_589_934_592, 1, 137_438_953_472, LimitUnit.bytes),
    "setup.extract_max_entries": (200_000, 1, 3_200_000, LimitUnit.entries),
    "rules.max_walk_entries": (10_000, 1, 160_000, LimitUnit.entries),
    "rules.max_walk_depth": (32, 1, 256, LimitUnit.levels),
    "rules.max_lists": (256, 1, 4096, LimitUnit.entries),
}
"""Research R16's table: each limit's default, minimum, ceiling and unit."""


def _spec_009_entries() -> tuple[LimitEntry, ...]:
    """Spec 009's entries, read through the module's ``REGISTRY`` alone, which loads its owners."""
    return tuple(entry for entry in limits_module.REGISTRY.entries() if entry.owner == "009")


def test_spec_009_registers_the_nine_limits_of_research_r16() -> None:
    registered = {entry.name: entry for entry in _spec_009_entries()}

    assert set(registered) == set(SPEC_009_LIMITS)
    for name, expected in SPEC_009_LIMITS.items():
        entry = registered[name]
        assert (entry.default, entry.minimum, entry.ceiling, entry.unit) == expected, name
        assert entry.project_may_raise is False, name


def test_spec_009_limits_resolve_from_their_tables_in_benchhand_toml(tmp_path: Path) -> None:
    registry = _registry(*_spec_009_entries())
    user = "[setup]\ndownload_timeout_s = 3600\n"
    project = "[doctor]\nprobe_timeout_s = 0\n\n[rules]\nmax_walk_depth = 64\nmax_lists = 8\n"
    loaded = load_config(_paths(tmp_path, user, project), limit_paths=registry.key_paths())
    resolved = resolve_limits(loaded.layers, registry=registry)

    assert loaded.findings == (), "the loader leaves each registered limit's minimum to the registry"
    assert [(f.code, f.pointer) for f in resolved.findings] == [
        (SETTINGS_LIMIT_OUT_OF_RANGE, "/doctor/probe_timeout_s"),
        (SETTINGS_LIMIT_PROJECT_RAISE, "/rules/max_walk_depth"),
    ]
    values = resolved.values
    assert values["setup.download_timeout_s"] == LimitValue(
        "setup.download_timeout_s", 3600, LimitSource.user, USER_DISPLAY
    )
    assert values["doctor.probe_timeout_s"] == LimitValue("doctor.probe_timeout_s", 5, LimitSource.default)
    assert values["rules.max_walk_depth"] == LimitValue("rules.max_walk_depth", 32, LimitSource.default)
    assert values["rules.max_lists"] == LimitValue(
        "rules.max_lists", 8, LimitSource.project, "benchhand.toml"
    )


MOVED_LIMITS = {
    # spec 001, research R19
    "flow.max_file_bytes": (1_048_576, 1, 16_777_216, LimitUnit.bytes, False),
    "flow.max_depth": (64, 1, 256, LimitUnit.levels, False),
    "flow.max_issues": (100, 1, 1600, LimitUnit.entries, False),
    "flow.max_activation_entries": (10_000, 1, 160_000, LimitUnit.entries, False),
    "flow.excerpt_max_chars": (200, 1, 3200, LimitUnit.chars, True),
    "flow.settled_retention_days": (14, 1, 224, LimitUnit.days, True),
    "flow.escalate_after_attempts": (3, 1, 48, LimitUnit.attempts, False),
    "flow.max_view_packets": (200, 1, 3200, LimitUnit.entries, False),
    # spec 002, research R20
    "cel.max_source_bytes": (262_144, 1, 4_194_304, LimitUnit.bytes, False),
    "cel.max_artifact_bytes": (4_194_304, 1, 67_108_864, LimitUnit.bytes, False),
    "cel.max_json_depth": (64, 1, 256, LimitUnit.levels, False),
    "cel.max_expression_depth": (64, 1, 256, LimitUnit.levels, False),
    "cel.compile_timeout_seconds": (10, 1, 160, LimitUnit.seconds, False),
    "cel.max_output_bytes": (1_048_576, 1, 16_777_216, LimitUnit.bytes, False),
    "cel.max_error_bytes": (65_536, 1, 1_048_576, LimitUnit.bytes, False),
    "cel.max_authored_text_bytes": (1024, 1, 16_384, LimitUnit.bytes, False),
    # spec 003, research R18
    "storage.max_path_bytes": (4096, 1, 4096, LimitUnit.bytes, False),
    "storage.max_git_file_bytes": (65_536, 1, 1_048_576, LimitUnit.bytes, False),
    # spec 004, research R21
    "jobs.journal_retention_days": (30, 1, 480, LimitUnit.days, True),
    "jobs.journal_max_rows": (20_000, 1, 320_000, LimitUnit.entries, True),
    "jobs.max_running_jobs": (8, 1, 128, LimitUnit.entries, False),
    "jobs.max_arguments_bytes": (65_536, 1, 1_048_576, LimitUnit.bytes, False),
    "jobs.log_max_bytes": (16_777_216, 1, 268_435_456, LimitUnit.bytes, False),
    "jobs.result_max_bytes": (8_388_608, 1, 134_217_728, LimitUnit.bytes, False),
    "jobs.writer_wait_ms": (5000, 1, 80_000, LimitUnit.milliseconds, False),
    "jobs.writer_hold_ms": (2000, 1, 32_000, LimitUnit.milliseconds, False),
    # spec 006, research R21
    "assembly.max_occurrences": (5000, 1, 80_000, LimitUnit.entries, False),
    "assembly.max_subassemblies": (1000, 1, 16_000, LimitUnit.entries, False),
    "assembly.max_steps": (2000, 1, 32_000, LimitUnit.entries, False),
    "assembly.max_retained_by_ids": (10_000, 1, 160_000, LimitUnit.entries, False),
    "assembly.max_depth": (32, 1, 256, LimitUnit.levels, False),
    # spec 007, research R16
    "record.max_matrix_bytes": (4_194_304, 1, 67_108_864, LimitUnit.bytes, False),
    "record.max_matrix_rows": (10_000, 1, 160_000, LimitUnit.entries, False),
    "record.max_bom_bytes": (2_097_152, 1, 33_554_432, LimitUnit.bytes, False),
    "record.max_bom_rows": (5000, 1, 80_000, LimitUnit.entries, False),
    "record.max_document_bytes": (4_194_304, 1, 67_108_864, LimitUnit.bytes, False),
    "record.max_document_depth": (64, 1, 256, LimitUnit.levels, False),
    "evidence.yaml_aliases": (1000, 1, 16_000, LimitUnit.entries, False),
    "record.max_part_folders": (5000, 1, 80_000, LimitUnit.entries, False),
    # spec 005, FR-081
    "record.max_journal_entries": (10_000, 1, 160_000, LimitUnit.entries, False),
    "record.max_journal_bytes": (67_108_864, 1, 1_073_741_824, LimitUnit.bytes, False),
    "record.quote_max_chars": (120, 1, 1920, LimitUnit.chars, True),
    # spec 010, research R9
    "providers.hook_timeout_s": (300, 1, 4800, LimitUnit.seconds, False),
    "providers.long_hook_timeout_s": (3600, 1, 57_600, LimitUnit.seconds, False),
    # spec 011, research R21
    "chain.max_arguments_bytes": (1_048_576, 1, 16_777_216, LimitUnit.bytes, False),
    "chain.max_arguments_depth": (64, 1, 256, LimitUnit.levels, False),
    "audit.retention_days": (30, 1, 480, LimitUnit.days, True),
    "audit.budget_bytes": (67_108_864, 1, 1_073_741_824, LimitUnit.bytes, False),
    "audit.rotate_bytes": (8_388_608, 1, 134_217_728, LimitUnit.bytes, False),
    "audit.lock_wait_ms": (1000, 1, 16_000, LimitUnit.milliseconds, False),
}
"""The limits moved into the registry from the constants marked before it existed (bead bhn-ektj): each one's
default, minimum, ceiling, unit and whether a project may raise it, from its owner's limits table. The minimum is
1 for each, held by its contract field."""


def test_each_moved_limit_has_the_values_of_its_owners_table() -> None:
    registered = {entry.name: entry for entry in limits_module.REGISTRY.entries() if entry.owner != "009"}

    assert set(registered) == set(MOVED_LIMITS)
    for name, expected in MOVED_LIMITS.items():
        entry = registered[name]
        assert (
            entry.default,
            entry.minimum,
            entry.ceiling,
            entry.unit,
            entry.project_may_raise,
        ) == expected, name


def test_moved_limits_resolve_from_their_tables_in_benchhand_toml(tmp_path: Path) -> None:
    moved = {entry.name: entry for entry in limits_module.REGISTRY.entries()}
    registry = _registry(
        *(
            moved[name]
            for name in (
                "flow.excerpt_max_chars",
                "flow.escalate_after_attempts",
                "record.max_bom_rows",
                "storage.max_path_bytes",
                "audit.lock_wait_ms",
            )
        )
    )
    user = "[audit]\nlock_wait_ms = 2000\n"
    project = (
        "[flow]\nexcerpt_max_chars = 400\nescalate_after_attempts = 5\n\n"
        "[record]\nmax_bom_rows = 10\n\n[storage]\nmax_path_bytes = 4097\n"
    )
    loaded = load_config(_paths(tmp_path, user, project), limit_paths=registry.key_paths())
    resolved = resolve_limits(loaded.layers, registry=registry)

    assert loaded.findings == ()
    assert [(f.code, f.pointer) for f in resolved.findings] == [
        (SETTINGS_LIMIT_PROJECT_RAISE, "/flow/escalate_after_attempts"),
        (SETTINGS_LIMIT_OUT_OF_RANGE, "/storage/max_path_bytes"),
    ]
    values = resolved.values
    assert values["flow.excerpt_max_chars"] == LimitValue(
        "flow.excerpt_max_chars", 400, LimitSource.project, "benchhand.toml"
    )
    assert values["flow.escalate_after_attempts"].value == 3
    assert values["record.max_bom_rows"].value == 10
    assert values["storage.max_path_bytes"] == LimitValue("storage.max_path_bytes", 4096, LimitSource.default)
    assert values["audit.lock_wait_ms"] == LimitValue(
        "audit.lock_wait_ms", 2000, LimitSource.user, USER_DISPLAY
    )


@pytest.mark.parametrize("name", ["record.max_journal_entries", "record.max_journal_bytes"])
def test_a_project_may_lower_a_record_journal_limit_and_never_raise_it(tmp_path: Path, name: str) -> None:
    """Spec 005 FR-081's journal bounds under spec 009 FR-073 and FR-074: a project's value below the default
    takes effect, one above it is ignored with settings.limit_project_raise, and one below the minimum of 1 is
    refused with settings.limit_out_of_range, which refuses a reader of the bound (``limit_refusals``). The default
    is what a reporter shows in the last two."""
    entry = next(entry for entry in limits_module.REGISTRY.entries() if entry.name == name)
    registry = _registry(entry)
    key = name.removeprefix("record.")
    default = MOVED_LIMITS[name][0]
    cases = {
        "lower": (default - 1, [], LimitValue(name, default - 1, LimitSource.project, "benchhand.toml")),
        "raise": (
            default + 1,
            [SETTINGS_LIMIT_PROJECT_RAISE],
            LimitValue(name, default, LimitSource.default),
        ),
        "under": (0, [SETTINGS_LIMIT_OUT_OF_RANGE], LimitValue(name, default, LimitSource.default)),
    }
    for case, (value, codes, in_force) in cases.items():
        project = f"[record]\n{key} = {value}\n"
        loaded = load_config(_paths(tmp_path / case, None, project), limit_paths=registry.key_paths())
        resolved = resolve_limits(loaded.layers, registry=registry)

        assert loaded.findings == (), case
        assert [(f.code, f.pointer) for f in resolved.findings] == [
            (code, f"/record/{key}") for code in codes
        ], case
        assert resolved.values[name] == in_force, case
        refused = limit_refusals(loaded.layers, resolved, [name], registry=registry)
        assert [f.code for f in refused] == [c for c in codes if c == SETTINGS_LIMIT_OUT_OF_RANGE], case
