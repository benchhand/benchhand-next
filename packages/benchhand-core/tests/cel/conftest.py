# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Copies of the packaged profiles that a test may alter, and a guard that no environment gets built."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from benchhand_core.cel import host
from benchhand_core.cel.host import PACKAGED_PROFILES

GATE = "synthetic.gate"


@pytest.fixture
def profiles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A copy of the packaged profile folder, which every ``CelHost`` built after this fixture reads, through the
    host's private ``_profiles_root``. A host built before it, such as a module-scoped one, keeps the package's."""
    folder = tmp_path / "cel"
    shutil.copytree(Path(str(PACKAGED_PROFILES)), folder)
    monkeypatch.setattr(host, "_profiles_root", folder)
    return folder


def rewrite_manifest(folder: Path, scope: str, change: dict[str, Any]) -> None:
    """Replace top-level members of ``scope``'s manifest in ``folder``."""
    path = folder / f"{scope}.profile.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**manifest, **change}, indent=2), encoding="utf-8")


@pytest.fixture
def no_environment(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Fail the test if the host builds a cel-expr-python environment; the list records each attempt."""
    attempts: list[object] = []

    def refuse(*args: object, **kwargs: object) -> None:
        attempts.append((args, kwargs))
        raise AssertionError("an environment was built")

    monkeypatch.setattr(host.cel, "NewEnv", refuse)
    return attempts
