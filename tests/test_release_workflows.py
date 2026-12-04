# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Properties of the release workflows that no unit test can run (docs/release/candidates.md).

Each test reads the workflow YAML, or runs one of its scripts, and checks one rule the release depends on:
- a stable tag creates no release (stable publication is bead bhn-bn3w.1);
- every asset goes on the draft once and is never replaced after publication;
- every job after validate works on the commit validate checked, which the tag must still point at when the
  release is created and published;
- the release is created, filled and published by its id, never looked up again by its tag;
- each token reaches only the steps that need it.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
SHA = "${{ needs.validate.outputs.sha }}"
RELEASE_ID = "${{ steps.draft.outputs.id }}"


def workflow(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def steps(job: dict) -> list[dict]:
    return job.get("steps", [])


def checkouts(job: dict) -> list[dict]:
    return [step for step in steps(job) if str(step.get("uses", "")).startswith("actions/checkout@")]


def script(job: dict) -> str:
    return "\n".join(str(step.get("run", "")) for step in steps(job))


def step(job: dict, step_id: str) -> dict:
    return next(s for s in steps(job) if s.get("id") == step_id)


def lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines()]


def run_step(run: str, env: dict[str, str], tmp_path: Path) -> subprocess.CompletedProcess[str]:
    """Run a step's script with bash, as the runner does, from the repository root."""
    output = tmp_path / "github-output"
    output.touch()
    return subprocess.run(
        ["bash", "-c", run],
        cwd=ROOT,
        env={**os.environ, **env, "GITHUB_OUTPUT": str(output)},
        capture_output=True,
        text=True,
        check=False,
    )


CANDIDATE = workflow("release-candidate.yml")
JOBS = CANDIDATE["jobs"]
RELEASE = JOBS["release"]
TAG_TARGET = 'python3 -m release_gate check-tag-target "${TAG}" --repo "${GH_REPO}" --sha "${SHA}"'
BY_ID = '"repos/${GH_REPO}/releases/${RELEASE_ID}"'


# --- a stable tag creates no release ---


def parse_tag(event: str, tag: str, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    parse = step(JOBS["validate"], "tag")
    env = {"EVENT": event, "PUSHED": tag, "GIVEN": tag, "PYTHONPATH": parse["env"]["PYTHONPATH"]}
    return run_step(parse["run"], env, tmp_path)


@pytest.mark.parametrize("event", ["push", "workflow_dispatch"])
def test_validate_refuses_a_stable_tag_and_names_the_bead_that_tracks_it(event: str, tmp_path: Path) -> None:
    done = parse_tag(event, "v0.3.0", tmp_path)
    assert done.returncode != 0
    assert "bhn-bn3w.1" in done.stdout + done.stderr
    # No output, so no later job sees a kind, a version or a publish flag.
    assert (tmp_path / "github-output").read_text(encoding="utf-8") == ""


def test_validate_passes_a_candidate_tag(tmp_path: Path) -> None:
    done = parse_tag("push", "rc/v0.3.0-rc.1", tmp_path)
    assert done.returncode == 0, done.stderr
    outputs = (tmp_path / "github-output").read_text(encoding="utf-8").split()
    assert {"kind=rc", "version=0.3.0rc1", "prerelease=true", "publish=true"} <= set(outputs)


def test_no_release_step_can_run_for_a_stable_tag() -> None:
    # Only the release job touches a release, and it needs validate's kind to be a candidate's.
    touching = {
        name for name, job in JOBS.items() if "gh release" in script(job) or "/releases" in script(job)
    }
    assert touching == {"release"}
    assert "validate" in RELEASE["needs"]
    assert RELEASE["if"] == "needs.validate.outputs.publish == 'true' && needs.validate.outputs.kind == 'rc'"
    # No job is left that runs for a stable tag.
    text = (WORKFLOWS / "release-candidate.yml").read_text(encoding="utf-8")
    assert "'stable'" not in text
    assert "provenance" not in JOBS


def test_the_release_job_checks_the_tag_is_a_candidates_before_its_first_lookup() -> None:
    draft = lines(step(RELEASE, "draft")["run"])
    kind = next(i for i, line in enumerate(draft) if "python3 -m release_gate tag" in line)
    first_lookup = next(i for i, line in enumerate(draft) if "check-tag-target" in line or "gh " in line)
    assert kind < first_lookup
    assert 'if [ "${kind}" != rc ]; then' in draft


def test_no_workflow_publishes_a_stable_draft() -> None:
    assert not (WORKFLOWS / "release-publish.yml").exists()
    publishing = {p.name for p in WORKFLOWS.glob("*.yml") if "draft=false" in p.read_text(encoding="utf-8")}
    assert publishing == {"release-candidate.yml"}
    # release-docs.yml runs on a release event and a tag push only; nothing calls it.
    assert "workflow_call" not in workflow("release-docs.yml")[True]


# --- every asset goes on the draft, once ---


def test_no_release_workflow_writes_a_release_by_its_tag_or_replaces_an_asset() -> None:
    for path in WORKFLOWS.glob("*.yml"):
        text = path.read_text(encoding="utf-8")
        assert "--clobber" not in text, path.name
        for command in ("gh release create", "gh release edit", "gh release upload", "gh release delete"):
            assert command not in text, f"{path.name}: {command}"


def test_the_release_docs_workflow_only_reads_the_release() -> None:
    docs = workflow("release-docs.yml")["jobs"]
    for name, job in docs.items():
        permissions = job.get("permissions", {})
        assert permissions.get("contents", "read") == "read", name
    assert "gh release download" in script(docs["schemas"])
    assert "sha256sum --check SCHEMAS-SHA256SUMS" in script(docs["schemas"])


def test_the_draft_carries_the_schemas_under_their_own_checksum_manifest() -> None:
    build, release = script(JOBS["build"]), script(RELEASE)
    assert "> SCHEMAS-SHA256SUMS" in build and "benchhand-schemas-v${VERSION}.tar.gz" in build
    # SHA256SUMS lists the wheels and sdists only; the schema manifest is written once, by the build.
    assert "(cd dist && sha256sum -- * > SHA256SUMS" in release
    assert "> SCHEMAS-SHA256SUMS" not in release
    assert "for file in dist/* release-schemas/*; do" in step(RELEASE, "assets")["run"]
    downloads = [s["with"]["name"] for s in steps(RELEASE) if "download-artifact" in s.get("uses", "")]
    assert downloads == ["release-dist", "release-schemas"]


def test_the_release_is_created_filled_checked_and_published_in_that_order() -> None:
    ids = [s.get("id") for s in steps(RELEASE) if s.get("id")]
    assert ids == ["draft", "assets", "rulesets", "publish"]
    # The publish step compares the release's assets with the files it uploaded.
    publish = step(RELEASE, "publish")["run"]
    assert '"repos/${GH_REPO}/releases/${RELEASE_ID}/assets"' in publish
    assert publish.index("/assets") < publish.index("-X PATCH")


# --- the validated commit ---


def test_validate_records_the_commit_it_checked() -> None:
    validate = JOBS["validate"]
    assert validate["outputs"]["sha"] == "${{ steps.sha.outputs.sha }}"
    assert [c["with"].get("ref") for c in checkouts(validate)] == ["${{ github.sha }}"]


@pytest.mark.parametrize("job", ["build", "smoke", "release"])
def test_every_later_job_checks_out_the_validated_commit(job: str) -> None:
    found = checkouts(JOBS[job])
    assert found and all(c["with"].get("ref") == SHA for c in found)


@pytest.mark.parametrize("job", ["ci", "release-gate"])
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
    assert RELEASE["env"]["SHA"] == SHA
    draft, publish = lines(step(RELEASE, "draft")["run"]), lines(step(RELEASE, "publish")["run"])
    create = next(i for i, line in enumerate(draft) if "-X POST" in line)
    # The tag is asked of the API on the line right before the create, and first thing before the publication.
    assert draft[create - 1] == TAG_TARGET
    assert 'target_commitish="${SHA}"' in draft[create]
    assert publish[1] == TAG_TARGET
    assert "GITHUB_SHA" not in script(RELEASE)


# --- the release is bound to its id ---


def test_the_draft_is_created_through_the_api_and_its_id_recorded() -> None:
    draft = step(RELEASE, "draft")["run"]
    create = next(line for line in lines(draft) if "-X POST" in line)
    assert create.startswith('id="$(gh api -X POST "repos/${GH_REPO}/releases"')
    for field in ('-f tag_name="${TAG}"', "-F draft=true", "-F prerelease=true", "--jq .id"):
        assert field in create
    assert 'echo "id=${id}" >> "${GITHUB_OUTPUT}"' in draft


@pytest.mark.parametrize("step_id", ["assets", "publish"])
def test_the_assets_and_the_publication_go_to_the_created_release_by_id(step_id: str) -> None:
    found = step(RELEASE, step_id)
    assert found["env"]["RELEASE_ID"] == RELEASE_ID
    assert "/releases/${RELEASE_ID}" in found["run"]


def test_the_publication_patches_the_release_by_id_after_checking_it_by_id() -> None:
    publish = lines(step(RELEASE, "publish")["run"])
    get = next(i for i, line in enumerate(publish) if line.startswith("read -r tag target draft"))
    patch = next(i for i, line in enumerate(publish) if "-X PATCH" in line)
    assert BY_ID in publish[get] and "-X" not in publish[get]
    assert get < patch
    assert f"gh api -X PATCH {BY_ID}" in publish[patch] and "-F draft=false" in publish[patch]
    check = 'if [ "${tag}" != "${TAG}" ] || [ "${target}" != "${SHA}" ] || [ "${draft}" != true ]; then'
    assert check in publish[get:patch]


# --- each token reaches only the steps that need it ---


def test_no_job_hands_a_token_to_every_step() -> None:
    for name, job in JOBS.items():
        env = " ".join(str(value) for value in job.get("env", {}).values())
        assert "secrets." not in env and "github.token" not in env, name


def test_the_ruleset_token_reaches_the_ruleset_check_only() -> None:
    text = (WORKFLOWS / "release-candidate.yml").read_text(encoding="utf-8")
    assert text.count("secrets.RELEASE_RULESETS_TOKEN") == 1
    rulesets = step(RELEASE, "rulesets")
    assert rulesets["env"] == {"GH_TOKEN": "${{ secrets.RELEASE_RULESETS_TOKEN }}"}
    assert lines(rulesets["run"])[-1] == 'python3 -m release_gate check-rulesets --repo "${GH_REPO}"'
    with_token = [s.get("id") for s in steps(RELEASE) if "GH_TOKEN" in s.get("env", {})]
    assert with_token == ["draft", "assets", "rulesets", "publish"]


def test_without_the_ruleset_token_nothing_publishes(tmp_path: Path) -> None:
    done = run_step(step(RELEASE, "rulesets")["run"], {"GH_TOKEN": "", "GH_REPO": "o/r"}, tmp_path)
    assert done.returncode == 1
    assert "RELEASE_RULESETS_TOKEN" in done.stdout
