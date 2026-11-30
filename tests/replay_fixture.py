# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Edits on a copy of the synthetic replay record (``tests/fixtures/replay/hw``), each resealed the way a producer
seals: a bundle's manifest lists the sha256 of each of its files and the version manifest it is bound to, and a
version's manifest lists the sha256 of each of its files. An edit that a test means to be an unsealed change
skips the reseal on purpose.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import yaml
from phase_replay.record import RUN_TOPS, sha256_file

FIXTURE = Path(__file__).parent / "fixtures" / "replay" / "hw"


def read_json(path: Path) -> dict:
    return json.loads(path.read_text())


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def _sealed_files(folder: Path) -> dict[str, str]:
    return {
        p.relative_to(folder).as_posix(): sha256_file(p)
        for p in sorted(folder.rglob("*"))
        if p.is_file() and p.name != "manifest.json"
    }


def reseal_bundle(bundle: Path, version_sha: str | None = None) -> None:
    manifest = read_json(bundle / "manifest.json")
    manifest["files"] = _sealed_files(bundle)
    if version_sha is not None:
        manifest["version_manifest_sha256"] = version_sha
    write_json(bundle / "manifest.json", manifest)


def bundles_of(root: Path, label: str) -> list[Path]:
    return [
        b for top in RUN_TOPS if (root / top / label).is_dir() for b in sorted((root / top / label).iterdir())
    ]


def seal_version(root: Path, label: str) -> str:
    """Seals a version's files into its manifest, then binds and reseals every bundle of it."""
    folder = root / "versions" / label
    manifest = read_json(folder / "manifest.json")
    manifest["files"] = _sealed_files(folder)
    write_json(folder / "manifest.json", manifest)
    sha = sha256_file(folder / "manifest.json")
    for bundle in bundles_of(root, label):
        reseal_bundle(bundle, sha)
    return sha


def make_candidate(root: Path, source: str, label: str) -> str:
    """Builds and seals version ``label`` as a copy of ``source`` with every bundle copied and rebound to it."""
    shutil.copytree(root / "versions" / source, root / "versions" / label)
    manifest_path = root / "versions" / label / "manifest.json"
    write_json(manifest_path, read_json(manifest_path) | {"label": label, "number": int(label[1:])})
    for bundle in bundles_of(root, source):
        target = root / bundle.parent.parent.name / label / bundle.name
        shutil.copytree(bundle, target)
        manifest = read_json(target / "manifest.json")
        write_json(target / "manifest.json", manifest | {"path": f"hw/{target.relative_to(root).as_posix()}"})
    write_json(root / "versions" / "latest.json", {"label": label})
    return seal_version(root, label)


def edit_result(root: Path, bundle_path: str, obligation: str, **changes: object) -> None:
    """Changes one outcome of a check bundle, and its declared stage with ``stage=``, then reseals the bundle."""
    bundle = root / bundle_path
    result = read_json(bundle / "result.json")
    stage = changes.pop("stage", None)
    for outcome in result["outcomes"]:
        if outcome["obligation"] == obligation:
            outcome |= changes
    for expected in result["expected"]:
        if expected["id"] == obligation and stage is not None:
            expected["stage"] = stage
    worst = {o["outcome"] for o in result["outcomes"]}
    result["result"] = next((r for r in ("fail", "unknown") if r in worst), "pass")
    write_json(bundle / "result.json", result)
    manifest = read_json(bundle / "manifest.json")
    write_json(bundle / "manifest.json", manifest | {"status": result["result"]})
    reseal_bundle(bundle)


def set_project_stage(root: Path, stage: str) -> None:
    path = root / "product.yaml"
    product = yaml.safe_load(path.read_text())
    product["flow"]["stage"] = stage
    path.write_text(yaml.safe_dump(product, sort_keys=False))


def write_decision(root: Path, number: int, title: str, front: dict) -> str:
    decision = f"DR-{number:03d}"
    text = "---\n" + yaml.safe_dump({"status": "accepted"} | front, sort_keys=False) + f"---\n\n# {title}\n"
    (root / "decisions" / f"{decision}-synthetic.md").write_text(text)
    return decision


def add_to_hybrid_record(root: Path, key: str, value: list[dict] | dict) -> None:
    path = root / "hybrid.yaml"
    data = (yaml.safe_load(path.read_text()) if path.is_file() else None) or {}
    if isinstance(value, dict):
        data[key] = value
    else:
        data.setdefault(key, []).extend(value)
    path.write_text(yaml.safe_dump(data, sort_keys=False))
