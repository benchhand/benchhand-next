# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Properties of the release workflows that no unit test can run (docs/release/candidates.md).

Each test reads the workflow YAML and checks one rule the release depends on: every asset goes on the draft once
and is never replaced after publication, and every job after validate works on the commit validate checked,
which the tag must still point at when the release is created and published.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
SHA = "${{ needs.validate.outputs.sha }}"


def workflow(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def steps(job: dict) -> list[dict]:
    return job.get("steps", [])


def checkouts(job: dict) -> list[dict]:
    return [step for step in steps(job) if str(step.get("uses", "")).startswith("actions/checkout@")]


def script(job: dict) -> str:
    return "\n".join(str(step.get("run", "")) for step in steps(job))


CANDIDATE = workflow("release-candidate.yml")
JOBS = CANDIDATE["jobs"]


# --- every asset goes on the draft, once ---


def test_no_release_workflow_changes_a_release_asset_after_publication() -> None:
    for path in WORKFLOWS.glob("release-*.yml"):
        text = path.read_text(encoding="utf-8")
        assert "--clobber" not in text, path.name
        assert "gh release upload" not in text, path.name


def test_the_release_docs_workflow_only_reads_the_release() -> None:
    docs = workflow("release-docs.yml")["jobs"]
    for name, job in docs.items():
        permissions = job.get("permissions", {})
        assert permissions.get("contents", "read") == "read", name
    assert "gh release download" in script(docs["schemas"])
    assert "sha256sum --check SCHEMAS-SHA256SUMS" in script(docs["schemas"])


def test_the_draft_carries_the_schemas_under_their_own_checksum_manifest() -> None:
    build, release = script(JOBS["build"]), script(JOBS["release"])
    assert "> SCHEMAS-SHA256SUMS" in build and "benchhand-schemas-v${VERSION}.tar.gz" in build
    # SHA256SUMS lists the wheels and sdists only; the schema manifest is written once, by the build.
    assert "(cd dist && sha256sum -- * > SHA256SUMS" in release
    assert "> SCHEMAS-SHA256SUMS" not in release
    create = next(line for line in release.splitlines() if "gh release create" in line)
    assert "--draft" in release.split("gh release create")[0] and "dist/* release-schemas/*" in create
    # The assets go on with the draft, before the publishing edit.
    assert release.index("gh release create") < release.index("--draft=false")
    downloads = [
        s["with"]["name"] for s in steps(JOBS["release"]) if "download-artifact" in s.get("uses", "")
    ]
    assert downloads == ["release-dist", "release-schemas"]


# --- the validated commit ---


def test_validate_records_the_commit_it_checked() -> None:
    validate = JOBS["validate"]
    assert validate["outputs"]["sha"] == "${{ steps.sha.outputs.sha }}"
    assert [c["with"].get("ref") for c in checkouts(validate)] == ["${{ github.sha }}"]


@pytest.mark.parametrize("job", ["build", "smoke", "release"])
def test_every_later_job_checks_out_the_validated_commit(job: str) -> None:
    found = checkouts(JOBS[job])
    assert found and all(c["with"].get("ref") == SHA for c in found)


@pytest.mark.parametrize("job", ["provenance", "ci", "release-gate"])
def test_every_called_workflow_gets_the_validated_commit(job: str) -> None:
    assert JOBS[job]["with"]["sha"] == SHA


@pytest.mark.parametrize("name", ["ci.yml", "release-gate.yml", "release-provenance.yml"])
def test_a_called_workflow_checks_out_the_commit_it_is_given(name: str) -> None:
    called = workflow(name)
    # PyYAML reads the `on:` key as True.
    assert "sha" in called[True]["workflow_call"]["inputs"]
    for job_name, job in called["jobs"].items():
        for checkout in checkouts(job):
            assert checkout["with"].get("ref") == "${{ inputs.sha }}", f"{name} {job_name}"


def test_the_release_is_created_on_and_published_from_the_validated_commit() -> None:
    release = JOBS["release"]
    assert release["env"]["SHA"] == SHA
    lines = [line.strip() for line in script(release).splitlines()]
    check = 'python3 -m release_gate check-tag-target "${TAG}" --repo "${GH_REPO}" --sha "${SHA}"'
    create = next(i for i, line in enumerate(lines) if line.startswith("gh release create"))
    publish = next(i for i, line in enumerate(lines) if "--draft=false" in line)
    # The tag is asked of the API on the line right before each of the two.
    assert lines[create - 1] == check and lines[publish - 1] == check
    assert re.search(r'--target "\$\{SHA\}"', script(release))
    assert "GITHUB_SHA" not in script(release)
