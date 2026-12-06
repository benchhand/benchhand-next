# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""A native provider launch on macOS is refused before anything starts (STUB bhn-arv0.1)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from benchhand_core.jobs.identity import Unsupported
from benchhand_core.providers import ProviderProcess
from benchhand_core.providers import process as provider_process


def test_a_provider_is_refused_on_macos_and_nothing_is_spawned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spawned: list[object] = []

    def record(*args: object, **kwargs: object) -> None:
        spawned.append(args)
        raise AssertionError("a process was started")

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(subprocess, "Popen", record)
    with pytest.raises(Unsupported) as refused:
        ProviderProcess([sys.executable, "-c", "pass"], project_root=tmp_path)
    assert str(refused.value) == provider_process.DARWIN_REFUSAL
    assert "container" in str(refused.value)
    assert not spawned
