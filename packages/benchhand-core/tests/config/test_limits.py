# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The limit registry: precedence over the four layers, the range check at each, a project's raise, the
loader's minimum rule for registered limits, and the ceilings derived from the two constants (spec 009, FR-071
to FR-074; ADR-0024).

``BenchhandConfig`` 0.1.0 has no tables yet, so the files load against the ``provider/settings`` contract, the
future ``providers`` table, and each layer is placed under that table. The entries are registered in a
``LimitRegistry`` of the test's own, so the module's ``REGISTRY`` holds no test entry."""

from __future__ import annotations

import threading
import time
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
    DuplicateLimitError,
    LimitEntry,
    LimitRegistry,
    LimitSource,
    LimitUnit,
    LimitValue,
    ResolvedLimits,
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
    registry = LimitRegistry()
    registry.register(*(entries or (HOOK,)))
    return registry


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
def test_a_user_value_out_of_range_is_refused_and_the_default_holds(tmp_path: Path, value: int) -> None:
    found, resolved = _resolve(tmp_path, user=f"# timeouts\nhook_timeout_s = {value}\n")

    assert resolved.values[HOOK.name] == LimitValue(HOOK.name, 300, LimitSource.default)
    finding = _only(found + resolved.findings)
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
def test_a_project_value_out_of_range_is_refused_and_the_user_value_holds(tmp_path: Path, value: int) -> None:
    found, resolved = _resolve(
        tmp_path, user="hook_timeout_s = 600\n", project=f"\nhook_timeout_s = {value}\n"
    )

    assert resolved.values[HOOK.name] == LimitValue(HOOK.name, 600, LimitSource.user, USER_DISPLAY)
    finding = _only(found + resolved.findings)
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
def test_a_cli_value_out_of_range_is_refused_and_the_project_value_holds(tmp_path: Path, value: int) -> None:
    found, resolved = _resolve(tmp_path, project="hook_timeout_s = 200\n", cli={HOOK.name: value})

    assert found == ()
    assert resolved.values[HOOK.name] == LimitValue(HOOK.name, 200, LimitSource.project, "benchhand.toml")
    finding = _only(resolved.findings)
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


def test_a_second_entry_with_one_name_is_refused() -> None:
    registry = _registry(HOOK)

    with pytest.raises(DuplicateLimitError, match="providers.hook_timeout_s"):
        registry.register(JSON_DEPTH, replace(HOOK, owner="another"))
    with pytest.raises(DuplicateLimitError, match="cel.max_json_depth"):
        LimitRegistry().register(JSON_DEPTH, JSON_DEPTH)
    assert registry.entries() == (HOOK,), "a refused call registers none of its entries"


class _SlowEntries(dict[str, LimitEntry]):
    """A registry's entries whose membership check pauses, so two unguarded registrations would both pass it."""

    def __contains__(self, key: object) -> bool:
        held = super().__contains__(key)
        time.sleep(0.05)
        return held


def test_two_threads_registering_one_name_leave_one_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = LimitRegistry()
    monkeypatch.setattr(registry, "_entries", _SlowEntries())
    candidates = [replace(HOOK, owner="first"), replace(HOOK, owner="second")]
    start = threading.Barrier(len(candidates))
    registered: list[LimitEntry] = []
    refused: list[DuplicateLimitError] = []

    def attempt(entry: LimitEntry) -> None:
        start.wait()
        try:
            registry.register(entry)
        except DuplicateLimitError as error:
            refused.append(error)
        else:
            registered.append(entry)

    threads = [threading.Thread(target=attempt, args=(entry,)) for entry in candidates]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert (len(registered), len(refused)) == (1, 1)
    assert registry.entries() == (registered[0],), "the winner's entry is not overwritten"


def test_the_units_are_the_six_of_adr_0024() -> None:
    assert set(LimitUnit) == {
        LimitUnit.bytes,
        LimitUnit.entries,
        LimitUnit.levels,
        LimitUnit.seconds,
        LimitUnit.milliseconds,
        LimitUnit.days,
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
