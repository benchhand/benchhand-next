# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""CelHost.identity: the engine, its version and the profile digest of a loaded scope, from its verified
manifest (spec 002, FR-022)."""

from __future__ import annotations

import importlib.metadata
import json
import re
import tomllib
from pathlib import Path

import pytest
from benchhand_contracts.models.cel.profile_schema import CheckerEngine
from benchhand_core.cel import CelHost, ScopeIdentity, ScopeRefused
from benchhand_core.cel.findings import DESCRIPTOR_SET_MISMATCH, PROFILE_INVALID
from benchhand_core.cel.host import PACKAGED_PROFILES
from benchhand_core.cel.profile import PROFILE_SUFFIX

from .conftest import GATE, rewrite_manifest

CORE_PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"
SHIPPED_SCOPES = sorted(
    entry.name.removesuffix(PROFILE_SUFFIX)
    for entry in PACKAGED_PROFILES.iterdir()
    if entry.name.endswith(PROFILE_SUFFIX)
)


def _pinned_engine_version() -> str:
    """The version benchhand-core's dependencies pin cel-expr-python at."""
    dependencies = tomllib.loads(CORE_PYPROJECT.read_text(encoding="utf-8"))["project"]["dependencies"]
    pins = [match[1] for entry in dependencies if (match := re.fullmatch(r"cel-expr-python==(\S+)", entry))]
    assert len(pins) == 1, dependencies
    return pins[0]


def _manifest_checkers(folder: Path) -> list[dict[str, str]]:
    manifest = json.loads((folder / f"{GATE}{PROFILE_SUFFIX}").read_text(encoding="utf-8"))
    return manifest["checkers_of_record"]


def test_profiles_ship_more_than_one_scope() -> None:
    assert len(SHIPPED_SCOPES) > 1, SHIPPED_SCOPES


@pytest.mark.parametrize("scope", SHIPPED_SCOPES)
def test_identity_of_each_shipped_scope_names_the_pinned_engine_and_its_profile_digest(scope: str) -> None:
    host = CelHost({})
    identity = host.identity(scope)
    assert identity == ScopeIdentity(
        scope=scope,
        engine=CheckerEngine.cel_expr_python,
        version=_pinned_engine_version(),
        profile_digest=host.load(scope).profile_digest,
    )
    assert identity.version == importlib.metadata.version("cel-expr-python")
    assert re.fullmatch(r"[0-9a-f]{64}", identity.profile_digest)


def test_identity_reads_the_version_from_the_manifest_not_the_installed_engine(profiles: Path) -> None:
    checkers = [
        {**checker, "version": "9.9.9"} if checker["engine"] == "cel-expr-python" else checker
        for checker in _manifest_checkers(profiles)
    ]
    shipped = CelHost({}).identity(GATE)
    rewrite_manifest(profiles, GATE, {"checkers_of_record": checkers})
    identity = CelHost({}).identity(GATE)
    assert identity.version == "9.9.9"
    assert identity.profile_digest != shipped.profile_digest


def test_identity_of_a_scope_whose_profile_fails_verification_is_refused(profiles: Path) -> None:
    descriptor_set = profiles / f"{GATE}.binpb"
    descriptor_set.write_bytes(descriptor_set.read_bytes() + b"\x00")
    with pytest.raises(ScopeRefused) as refused:
        CelHost({}).identity(GATE)
    assert [finding.code for finding in refused.value.findings] == [DESCRIPTOR_SET_MISMATCH]


@pytest.mark.parametrize(
    "host_checkers",
    [
        pytest.param([], id="no-cel-expr-python-checker"),
        pytest.param(
            [
                {"engine": "cel-expr-python", "version": "0.1.4"},
                {"engine": "cel-expr-python", "version": "0.1.5"},
            ],
            id="two-cel-expr-python-versions",
        ),
    ],
)
def test_identity_refuses_a_manifest_without_one_pinned_engine_version(
    profiles: Path, host_checkers: list[dict[str, str]]
) -> None:
    others = [checker for checker in _manifest_checkers(profiles) if checker["engine"] != "cel-expr-python"]
    rewrite_manifest(profiles, GATE, {"checkers_of_record": others + host_checkers})
    host = CelHost({})
    host.load(GATE)
    with pytest.raises(ScopeRefused) as refused:
        host.identity(GATE)
    [finding] = refused.value.findings
    assert finding.code == PROFILE_INVALID
    assert f"benchhand_contracts/cel/{GATE}{PROFILE_SUFFIX}" in finding.message
    assert "0.1.4" not in finding.message
    assert "0.1.5" not in finding.message
