# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Release candidate 1 acceptance (docs/release/candidates.md): what Phases 0 and 1 built, run from installed
wheels outside this checkout. The release gate runs it as `pytest -m rc1`.

Migrate is deprecated (spec 003 FR-002): no benchhand code path writes under `hw/`. So the installed wheels' dry
run on the reference lamp-arm record succeeds and writes nothing, `apply` refuses with `migrate.deprecated` and
writes nothing, and `validate()` reads `design/` only. It never reads a prototype `hw/` record.

With BENCHHAND_RC_DIST set to a directory of release wheels, the tests install those: the candidate workflow
runs them against the wheels it is about to publish. Without it they build wheels from this checkout. Either
way every workspace wheel is installed by path, so no package of that name can come from an index.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LAMP_ARM_HW = ROOT / "reference" / "examples" / "lamp-arm" / "hw"
UV = shutil.which("uv")

pytestmark = [pytest.mark.wheel, pytest.mark.rc1, pytest.mark.skipif(UV is None, reason="needs uv")]

# Runs in the fresh venv on a copy of the prototype's lamp-arm record under hw/ (spec 003 FR-002): the dry run
# succeeds and writes nothing, apply refuses with migrate.deprecated and writes nothing, validate() reads design/
# only (a project with only hw/ is a record.missing refusal, never a clean pass), and an unreadable authored
# file under design/ is still record.unreadable.
MIGRATE_AND_VALIDATE = """
import sys
from pathlib import Path

import benchhand_core
from benchhand_core.record.migrate import MigrationStatus, migrate
from benchhand_core.record.validate import validate


def tree(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


assert not benchhand_core.__file__.startswith(sys.argv[1]), benchhand_core.__file__
project = Path(sys.argv[2])
before = tree(project)
dry = migrate(project)
assert dry.status == MigrationStatus.ready, (dry.findings, dry.remaining)
assert dry.remaining == (), dry.remaining
assert dry.changes, "the dry run lists no change"
assert tree(project) == before
assert not (project / "design").exists() and not (project / ".benchhand").exists()
refused = migrate(project, apply=True)
assert refused.status == MigrationStatus.refused, refused.status
assert [finding.code for finding in refused.refusals] == ["migrate.deprecated"], refused.refusals
assert refused.changes == ()
assert tree(project) == before
assert not (project / "design").exists() and not (project / ".benchhand").exists()
missing = {finding.code for finding in validate(project)}
assert missing == {"record.missing"}, missing
(project / "design").mkdir()
(project / "design" / "product.yaml").write_text("product: [unclosed\\n", encoding="utf-8")
codes = {finding.code for finding in validate(project)}
assert "record.unreadable" in codes, codes
print("ok")
"""


def _env() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if key not in ("PYTHONPATH", "VIRTUAL_ENV")}


def _run(cwd: Path, *command: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, env=_env(), capture_output=True, text=True, check=False)


def _ok(cwd: Path, *command: str | Path) -> str:
    done = _run(cwd, *command)
    assert done.returncode == 0, f"{command}:\n{done.stdout}{done.stderr}"
    return done.stdout


@pytest.fixture(scope="module")
def venv(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A fresh venv holding every workspace wheel: the release's, or ones built from this checkout."""
    assert UV is not None
    root = tmp_path_factory.mktemp("rc1")
    given = os.environ.get("BENCHHAND_RC_DIST")
    dist = Path(given) if given else root / "dist"
    if not given:
        _ok(root, UV, "build", "--all-packages", "--wheel", "--quiet", "--out-dir", dist, ROOT)
    wheels = sorted(dist.glob("*.whl"))
    assert {wheel.name.split("-")[0] for wheel in wheels} >= {
        "benchhand",
        "benchhand_core",
        "benchhand_contracts",
    }
    venv = root / "venv"
    _ok(root, UV, "venv", "--quiet", "--python", sys.executable, venv)
    _ok(root, UV, "pip", "install", "--quiet", "--python", venv / "bin" / "python", *wheels)
    return venv


def test_the_installed_cli_reports_the_wheel_version(venv: Path, tmp_path: Path) -> None:
    built = _ok(
        tmp_path,
        venv / "bin" / "python",
        "-c",
        "import importlib.metadata as m; print(m.version('benchhand'))",
    )
    assert _ok(tmp_path, venv / "bin" / "benchhand", "version").strip() == built.strip()


def test_the_installed_wheels_dry_run_the_reference_record_and_refuse_apply(
    venv: Path, tmp_path: Path
) -> None:
    project = tmp_path / "lamp-arm"
    shutil.copytree(LAMP_ARM_HW, project / "hw")
    assert _ok(tmp_path, venv / "bin" / "python", "-c", MIGRATE_AND_VALIDATE, ROOT, project).strip() == "ok"


def test_the_installed_cli_refuses_migrate_while_its_flag_is_off(venv: Path, tmp_path: Path) -> None:
    project = tmp_path / "lamp-arm"
    shutil.copytree(LAMP_ARM_HW, project / "hw")
    done = _run(project, venv / "bin" / "benchhand", "record", "migrate", "hw")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "feature.disabled" in done.stdout + done.stderr
    assert not (project / ".benchhand").exists()
