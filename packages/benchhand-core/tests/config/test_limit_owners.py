# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The registry loads its owners before any read (ADR-0024; spec 009, FR-071 and FR-077): a fresh process
that imports only the config API sees spec 009's limits, an owner that won't import fails the read, and an
owner's ``register()`` during its own import doesn't deadlock."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import types
from pathlib import Path

import pytest
from benchhand_core.config import REGISTRY, LimitRegistry, limit_owners, resolve_limits

SPEC_009_NAMES = [
    "doctor.probe_max_output_bytes",
    "doctor.probe_timeout_s",
    "rules.max_lists",
    "rules.max_walk_depth",
    "rules.max_walk_entries",
    "setup.download_max_bytes",
    "setup.download_timeout_s",
    "setup.extract_max_bytes",
    "setup.extract_max_entries",
]

FRESH = """\
import json, sys
from benchhand_core.config import resolve_limits
before = "benchhand_core.env" in sys.modules
resolved = resolve_limits(())
print(json.dumps({"env_before": before, "names": sorted(resolved.values)}))
"""


def test_a_fresh_process_resolves_the_owners_limits_without_importing_them(tmp_path: Path) -> None:
    env = {
        **os.environ,
        "HOME": str(tmp_path / "home"),
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
        "PYTHONPYCACHEPREFIX": str(tmp_path / "pycache"),
    }
    done = subprocess.run(
        [sys.executable, "-c", FRESH], env=env, cwd=tmp_path, capture_output=True, text=True, check=True
    )

    out = json.loads(done.stdout)
    assert out["env_before"] is False, "the config API alone must not import the owner"
    assert [
        name for name in out["names"] if name.split(".")[0] in {"doctor", "setup", "rules"}
    ] == SPEC_009_NAMES


def test_the_module_registry_loads_the_listed_owners() -> None:
    assert limit_owners.LIMIT_OWNERS == ("benchhand_core.env.limits",)
    assert {entry.name for entry in REGISTRY.entries()} >= set(SPEC_009_NAMES)


def test_an_owner_that_fails_to_import_fails_every_read() -> None:
    registry = LimitRegistry(("benchhand_core.no_such_limit_owner",))

    for read in (registry.entries, registry.key_paths, lambda: resolve_limits((), registry=registry)):
        with pytest.raises(ModuleNotFoundError, match="no_such_limit_owner"):
            read()


OWNER_SOURCE = """\
from benchhand_contracts.models.provider.settings_schema import BenchhandProviderSettingsProvisional
from benchhand_core.config import LimitEntry, LimitUnit

from {holder} import REGISTRY

REGISTRY.register(
    LimitEntry("providers.hook_timeout_s", "010", BenchhandProviderSettingsProvisional, LimitUnit.seconds)
)
SEEN_DURING_IMPORT = [entry.name for entry in REGISTRY.entries()]
"""


def test_an_owner_registering_and_reading_during_its_own_import_does_not_deadlock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    holder, owner = f"limit_holder_{tmp_path.name}", f"limit_owner_{tmp_path.name}"
    registry = LimitRegistry((owner,))
    monkeypatch.setitem(sys.modules, holder, types.SimpleNamespace(REGISTRY=registry))
    (tmp_path / f"{owner}.py").write_text(OWNER_SOURCE.format(holder=holder), encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    names: list[str] = []

    reader = threading.Thread(
        target=lambda: names.extend(entry.name for entry in registry.entries()), daemon=True
    )
    reader.start()
    reader.join(timeout=30)

    assert not reader.is_alive(), "the read deadlocked on the owner's import"
    assert names == ["providers.hook_timeout_s"]
    assert sys.modules[owner].SEEN_DURING_IMPORT == ["providers.hook_timeout_s"]
    monkeypatch.delitem(sys.modules, owner)
