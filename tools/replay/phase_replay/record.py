# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Reads a copy of a test-project record (``hw/``) into the facts the phase replay judges.

A bundle is a folder with a ``manifest.json`` of a ``bundle.*`` layout under ``checks/<version>/<kind>/``,
``motion/<version>/<name>/`` or ``drawings/<version>/<name>/``. Reading one verifies its seal: every file the
manifest lists exists and has the listed sha256. A check bundle without its result is ``missing``. An outcome or
a status this reader doesn't know, ``not_assessed`` included, reads ``unknown``, never pass.

A gate decision's version comes from its title ("Provisional PARTS gate on v9", "... voided"), and its gate from
the title word or the front matter's ``from``/``to`` edge. A decision's ``accepts`` front matter is the scope
of an owner's acceptance of an unverified result, and its ``commits`` front matter the scope of an owner's
commitment: its kind, its version and the sha256 of its basis. Its ``approval`` front matter is who approved it
and through which channel, as ``contracts/record/decision.tsp`` defines it: ``channel``, ``by`` and ``quote``.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

RUN_TOPS = ("checks", "motion", "drawings")
OUTPUT_FILES = ("manufacturing.json", "part.3mf", "part.stl", "part.step")
KNOWN_OUTCOMES = {"pass": "pass", "fail": "fail", "not_applicable": "not_applicable"}
KNOWN_STATUSES = {"pass": "pass", "fail": "fail"}

GATE_WORDS = {"INTENT": "intent", "VARIANT": "variant", "LAYOUT": "layout_freeze", "PARTS": "parts"}
GATE_WORDS |= {"DETAIL": "detail", "ANALYSIS": "analysis", "DESIGN": "design_freeze", "RELEASE": "release"}
GATE_TITLE = re.compile(
    r"^(?P<prov>Provisional )?(?P<word>[A-Z]+) (gate|freeze) on (?P<version>v\d+)(?P<void> voided)?"
)
ACCEPTS_UNPROVEN = re.compile(r"^Unproved .* of the (?P<version>v\d+) (?P<what>\w+) accepted")


def load_yaml(text: str) -> Any:
    return yaml.safe_load(text)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha256_data(data: object) -> str:
    """The sha256 of a record item, independent of key order and formatting."""
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def version_number(label: str) -> int:
    return int(label.removeprefix("v"))


def copy_record(source: Path, dest: Path) -> Path:
    """Copies the record folder ``source`` to ``dest``. On macOS it clones (APFS copy-on-write), so a write to the
    copy never reaches the source."""
    if dest.resolve().is_relative_to(source.resolve()):
        raise ValueError(f"the copy {dest} must lie outside the record {source}")
    if sys.platform == "darwin":
        subprocess.run(["cp", "-cR", str(source), str(dest)], check=True)
    else:
        shutil.copytree(source, dest, symlinks=True)
    return dest


def seal_errors(folder: Path, files: dict[str, str]) -> tuple[str, ...]:
    """The files of a seal that are absent or whose bytes differ from the sealed sha256."""
    errors = []
    for name, sha in sorted(files.items()):
        path = folder / name
        if not path.is_file():
            errors.append(f"{name} absent")
        elif sha256_file(path) != sha:
            errors.append(f"{name} changed")
    return tuple(errors)


@dataclass(frozen=True)
class Outcome:
    obligation: str
    outcome: str
    stage: str | None


@dataclass(frozen=True)
class Finding:
    code: str
    subject: dict
    obligation: str
    outcome: str

    @property
    def subject_text(self) -> str:
        return ",".join(f"{k}={v}" for k, v in sorted(self.subject.items()))


@dataclass(frozen=True)
class Bundle:
    top: str
    kind: str
    path: str
    producer: str
    status: str
    bound_sha: str
    identity: str
    replaces: str | None
    recipe: dict
    seal: tuple[str, ...]
    result: str
    complete: bool
    missing_outcomes: int
    outcomes: tuple[Outcome, ...]
    findings: tuple[Finding, ...]
    dependencies: dict = field(default_factory=dict)

    @property
    def worst(self) -> str:
        """The bundle's worst result: missing, then fail, then unknown, then pass."""
        if self.result == "missing":
            return "missing"
        seen = {o.outcome for o in self.outcomes} | {self.status}
        return next((r for r in ("fail", "unknown") if r in seen), "pass")


def _read_result(bundle: Path) -> dict | None:
    path = bundle / "result.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text())
    return data if isinstance(data, dict) and "outcomes" in data else None


def _outcomes(result: dict) -> tuple[Outcome, ...]:
    stages = {e["id"]: e.get("stage") for e in result.get("expected", [])}
    return tuple(
        Outcome(o["obligation"], KNOWN_OUTCOMES.get(o.get("outcome"), "unknown"), stages.get(o["obligation"]))
        for o in result.get("outcomes", [])
    )


def _findings(result: dict) -> tuple[Finding, ...]:
    return tuple(
        Finding(
            f["code"],
            f.get("subject") or {},
            f.get("obligation", ""),
            KNOWN_OUTCOMES.get(f.get("outcome"), "unknown"),
        )
        for f in result.get("findings", [])
    )


def read_bundle(root: Path, top: str, bundle: Path) -> Bundle:
    manifest_path = bundle / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    result = _read_result(bundle) if top == "checks" else None
    missing = top == "checks" and result is None
    result = result or {}
    expected = {e["id"] for e in result.get("expected", [])}
    outcomes = _outcomes(result)
    return Bundle(
        top=top,
        kind=bundle.name if top == "checks" else top,
        path=bundle.relative_to(root).as_posix(),
        producer=str(manifest.get("producer", "")),
        status=KNOWN_STATUSES.get(manifest.get("status"), "unknown"),
        bound_sha=str(manifest.get("version_manifest_sha256", "")),
        identity=sha256_file(manifest_path),
        replaces=manifest.get("replaces"),
        recipe=manifest.get("recipe") or {},
        seal=seal_errors(bundle, manifest.get("files") or {}),
        result="missing" if missing else "present",
        complete=bool(result.get("complete", not missing)),
        missing_outcomes=len(expected - {o.obligation for o in outcomes}),
        outcomes=outcomes,
        findings=_findings(result),
        dependencies=result.get("dependencies") or {},
    )


def _bundle_folders(root: Path, label: str):
    for top in RUN_TOPS:
        folder = root / top / label
        if folder.is_dir():
            for bundle in sorted(folder.iterdir()):
                if (bundle / "manifest.json").is_file():
                    yield top, bundle


def read_bundles(root: Path, label: str) -> tuple[Bundle, ...]:
    """Every bundle published for a version, a replaced one included: a rerun publishes beside it."""
    return tuple(read_bundle(root, top, bundle) for top, bundle in _bundle_folders(root, label))


@dataclass(frozen=True)
class Version:
    label: str
    stage: str
    manifest_sha: str
    made_parts: tuple[str, ...]
    files: dict[str, str]
    seal: tuple[str, ...]
    has_independent_joint: bool
    part_sha: dict[str, str]

    @property
    def number(self) -> int:
        return version_number(self.label)


def _made_parts(manifest: dict) -> tuple[str, ...]:
    made = manifest.get("manufacturing", {})
    return tuple(sorted(pn for pn, m in made.items() if m.get("eligibility", {}).get("make_buy") == "make"))


def read_version(root: Path, label: str) -> Version:
    folder = root / "versions" / label
    manifest_path = folder / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    product = load_yaml((folder / "record" / "product.yaml").read_text())
    files = manifest.get("files") or {}
    return Version(
        label=label,
        stage=product["flow"]["stage"],
        manifest_sha=sha256_file(manifest_path),
        made_parts=_made_parts(manifest),
        files=files,
        seal=seal_errors(folder, files),
        has_independent_joint=any(j.get("type") != "fixed" for j in manifest.get("joints", [])),
        part_sha={pn: str(p.get("source_sha256", "")) for pn, p in (manifest.get("parts") or {}).items()},
    )


def version_labels(root: Path) -> list[str]:
    labels = [p.name for p in (root / "versions").iterdir() if re.fullmatch(r"v\d+", p.name)]
    return sorted(labels, key=version_number)


def read_record_file(root: Path, label: str, name: str) -> Any:
    path = root / "versions" / label / "record" / name
    return load_yaml(path.read_text()) if path.is_file() else None


@dataclass(frozen=True)
class Decision:
    id: str
    title: str
    status: str
    gate: str | None
    step: str | None
    version: str | None
    accepts_unproven: str | None
    accepts: dict | None
    commits: dict | None
    approval: dict | None
    sha: str


def _front_matter(text: str) -> dict:
    match = re.match(r"---\n(.*?)\n---\n", text, re.S)
    return (load_yaml(match.group(1)) or {}) if match else {}


def _gate_step(status: str, title_match: re.Match[str] | None) -> str | None:
    if title_match is not None and title_match["void"]:
        return "void"
    if title_match is not None and title_match["prov"]:
        return "provisional"
    return {"accepted": "approved", "proposed": "provisional", "rejected": "void"}.get(status)


def read_decision(path: Path, edge_gates: dict[tuple[str, str], str]) -> Decision:
    text = path.read_text()
    front = _front_matter(text)
    title_line = re.search(r"^# (.+)$", text, re.M)
    title = title_line.group(1).strip() if title_line else path.stem
    titled = GATE_TITLE.match(title)
    edge = front.get("gate") or {}
    gate = edge_gates.get((str(edge.get("from")), str(edge.get("to")))) if edge else None
    if titled is not None:
        gate = GATE_WORDS.get(titled["word"], gate)
    unproven = ACCEPTS_UNPROVEN.match(title)
    status = str(front.get("status", ""))
    return Decision(
        id=path.name[:6],
        title=title,
        status=status,
        gate=gate,
        step=_gate_step(status, titled) if gate else None,
        version=titled["version"] if titled else (unproven["version"] if unproven else None),
        accepts_unproven=unproven["what"] if unproven else None,
        accepts=front.get("accepts"),
        commits=front.get("commits"),
        approval=front.get("approval"),
        sha=sha256_file(path),
    )


def read_decisions(root: Path, edge_gates: dict[tuple[str, str], str]) -> list[Decision]:
    files = sorted((root / "decisions").glob("DR-*.md"))
    return [read_decision(path, edge_gates) for path in files]
