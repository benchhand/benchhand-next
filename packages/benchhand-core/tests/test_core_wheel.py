# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The built benchhand-core wheel runs a job, and loads a shipped rule-scope profile, when installed outside this
checkout."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PACKAGES = Path(__file__).resolve().parents[2]
UV = shutil.which("uv")

# Runs in the fresh venv, from a directory outside the checkout.
SMOKE_SCRIPT = """
import sys
import time
from pathlib import Path

import benchhand_core
from benchhand_core.jobs import JobService, JobSpec

assert not benchhand_core.__file__.startswith(sys.argv[1]), benchhand_core.__file__
with JobService(Path(sys.argv[2])) as service:
    job_id = service.start(JobSpec("smoke/run", [sys.executable, "-c", "pass"])).job_id
    deadline = time.monotonic() + 60
    while service.status(job_id).status.value in ("queued", "running"):
        assert time.monotonic() < deadline, "the job never ended"
        time.sleep(0.05)
    assert service.status(job_id).status.value == "succeeded", service.status(job_id)
"""

# Runs in the fresh venv: each shipped manifest validates against Cel.Profile, names the descriptor set beside it
# by the SHA-256 of its bytes, has a profile digest, and loads in the CEL host.
PROFILE_SCRIPT = """
import hashlib
import json
import sys
from importlib.resources import files

import benchhand_contracts
from benchhand_contracts.models.cel.profile_schema import BenchhandCelEnvironmentProfileManifestProvisional
from benchhand_core.cel.profile import profile_digest

assert not benchhand_contracts.__file__.startswith(sys.argv[1]), benchhand_contracts.__file__
cel = files("benchhand_contracts") / "cel"
manifests = sorted(entry for entry in cel.iterdir() if entry.name.endswith(".profile.json"))
assert manifests, "the wheel ships no profile manifest"
for entry in manifests:
    manifest = json.loads(entry.read_text(encoding="utf-8"))
    profile = BenchhandCelEnvironmentProfileManifestProvisional.model_validate(manifest)
    descriptor_set = (cel / profile.descriptor_set.file).read_bytes()
    assert hashlib.sha256(descriptor_set).hexdigest() == profile.descriptor_set.sha256, entry.name
    assert (cel / f"{profile.name}.env.yaml").is_file(), entry.name
    assert len(profile_digest(manifest, f"benchhand_contracts/cel/{entry.name}")) == 64

# The core wheel's own dependencies bring the host's engine: every shipped scope loads and checks.
from benchhand_core.cel import CelHost

host = CelHost({})
for entry in manifests:
    scope = entry.name.removesuffix(".profile.json")
    assert host.load(scope).env.compile("true").eval().value() is True, scope
"""


@pytest.fixture(scope="module")
def installed_python(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A fresh venv with the built benchhand-contracts, benchhand-provider and benchhand-core wheels."""
    assert UV is not None
    root = tmp_path_factory.mktemp("wheels")
    dist, venv = root / "dist", root / "venv"
    for package in ("benchhand-contracts", "benchhand-provider", "benchhand-core"):
        _run(root, UV, "build", "--wheel", "--quiet", "--out-dir", dist, PACKAGES / package)
    _run(root, UV, "venv", "--quiet", "--python", sys.executable, venv)
    python = venv / "bin" / "python"
    _run(root, UV, "pip", "install", "--quiet", "--python", python, *sorted(dist.glob("*.whl")))
    return python


def _run(cwd: Path, *command: str | Path) -> None:
    env = {key: value for key, value in os.environ.items() if key not in ("PYTHONPATH", "VIRTUAL_ENV")}
    result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, check=False)
    assert result.returncode == 0, f"{command}:\n{result.stdout}{result.stderr}"


@pytest.mark.wheel
@pytest.mark.skipif(UV is None, reason="needs uv")
def test_the_installed_wheel_runs_a_job_without_a_checkout(installed_python: Path, tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    _run(tmp_path, installed_python, "-c", SMOKE_SCRIPT, PACKAGES.parent, project)


@pytest.mark.wheel
@pytest.mark.skipif(UV is None, reason="needs uv")
def test_the_installed_wheels_load_a_shipped_profile_without_a_checkout(
    installed_python: Path, tmp_path: Path
) -> None:
    _run(tmp_path, installed_python, "-c", PROFILE_SCRIPT, PACKAGES.parent)
