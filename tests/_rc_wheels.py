# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""What the candidates' acceptance tests share (docs/release/candidates.md): a fresh venv that holds every workspace
wheel, and the subprocess helpers that drive it from outside this checkout.

With BENCHHAND_RC_DIST set to a directory of release wheels, `install_wheels` installs those: the candidate workflow
runs the acceptance tests against the wheels it is about to publish. Without it the wheels are built from this
checkout. Either way every workspace wheel is installed by path, so no package of that name can come from an index.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UV = shutil.which("uv")


def _env() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if key not in ("PYTHONPATH", "VIRTUAL_ENV")}


def run(cwd: Path, *command: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, env=_env(), capture_output=True, text=True, check=False)


def ok(cwd: Path, *command: str | Path) -> str:
    done = run(cwd, *command)
    assert done.returncode == 0, f"{command}:\n{done.stdout}{done.stderr}"
    return done.stdout


def install_wheels(root: Path) -> Path:
    """A fresh venv under `root` that holds every workspace wheel: the release's, or ones built from this checkout."""
    assert UV is not None
    given = os.environ.get("BENCHHAND_RC_DIST")
    dist = Path(given) if given else root / "dist"
    if not given:
        ok(root, UV, "build", "--all-packages", "--wheel", "--quiet", "--out-dir", dist, ROOT)
    wheels = sorted(dist.glob("*.whl"))
    assert {wheel.name.split("-")[0] for wheel in wheels} >= {
        "benchhand",
        "benchhand_core",
        "benchhand_contracts",
    }
    venv = root / "venv"
    ok(root, UV, "venv", "--quiet", "--python", sys.executable, venv)
    ok(root, UV, "pip", "install", "--quiet", "--python", venv / "bin" / "python", *wheels)
    return venv
