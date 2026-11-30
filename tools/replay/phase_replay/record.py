# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Reads a copy of a test-project record (``hw/``) into the facts the phase replay judges.

A run is any bundle whose ``manifest.json`` has a ``bundle.*`` layout under ``checks/<version>/<kind>/``,
``motion/<version>/<name>/`` or ``drawings/<version>/<name>/``. Its kind is the check folder name, or
``motion`` or ``drawings``. A gate decision's version comes from its title ("Provisional PARTS gate on v9",
"... voided"), and its gate from the title word or the front matter's ``from``/``to`` edge.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

RUN_TOPS = ("checks", "motion", "drawings")

# Bytes the replay never reads: geometry, rasters, PDFs and the raw motion sweeps, whose result.json carries no
# outcomes (up to 35 MB each; the replay reads a sweep's status from its manifest). Skipping them keeps the copy
# to about a tenth of the 1.6 GB record. Manufacturing outputs (.3mf, .stl) are kept: freeze hashes them.
_IGNORE_ANYWHERE = shutil.ignore_patterns("*.step", "*.glb", "*.png", "*.pdf", "renders", "concept")


def _copy_ignore(folder: str, names: list[str]) -> set[str]:
    ignored = set(_IGNORE_ANYWHERE(folder, names))
    if Path(folder).parent.parent.name == "motion":
        ignored |= {"result.json"} & set(names)
    return ignored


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


def version_number(label: str) -> int:
    return int(label.removeprefix("v"))


def copy_record(source: Path, dest: Path) -> Path:
    """Copies the record folder ``source`` to ``dest`` without the bytes the replay never reads."""
    if dest.resolve().is_relative_to(source.resolve()):
        raise ValueError(f"the copy {dest} must lie outside the record {source}")
    shutil.copytree(source, dest, ignore=_copy_ignore, symlinks=True)
    return dest


@dataclass(frozen=True)
class Outcome:
    obligation: str
    outcome: str


@dataclass(frozen=True)
class Finding:
    code: str
    subject: str
    obligation: str
    outcome: str


@dataclass(frozen=True)
class Run:
    kind: str
    path: str
    status: str
    bound_sha: str
    identity: str
    complete: bool
    expected: tuple[str, ...]
    outcomes: tuple[Outcome, ...]
    findings: tuple[Finding, ...]

    @property
    def worst(self) -> str:
        """The run's worst result: fail before unknown before pass. A run's own status counts too."""
        seen = {o.outcome for o in self.outcomes} | {self.status}
        for result in ("fail", "unknown", "warn"):
            if result in seen:
                return "unknown" if result == "warn" else result
        return "pass"


@dataclass(frozen=True)
class Version:
    label: str
    stage: str
    manifest_sha: str
    made_parts: tuple[str, ...]

    @property
    def number(self) -> int:
        return version_number(self.label)


@dataclass(frozen=True)
class Decision:
    id: str
    title: str
    status: str
    gate: str | None
    step: str | None
    version: str | None
    accepts_unproven: str | None


def _subject_text(subject: object) -> str:
    if isinstance(subject, dict):
        return ",".join(f"{k}={v}" for k, v in sorted(subject.items()))
    return str(subject)


def _read_result(bundle: Path) -> dict:
    result = bundle / "result.json"
    if not result.is_file():
        return {}
    data = json.loads(result.read_text())
    return data if isinstance(data, dict) and "outcomes" in data else {}


def read_run(root: Path, kind: str, bundle: Path) -> Run:
    manifest_path = bundle / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    result = _read_result(bundle)
    findings = tuple(
        Finding(f["code"], _subject_text(f.get("subject")), f.get("obligation", ""), f.get("outcome", ""))
        for f in result.get("findings", [])
    )
    return Run(
        kind=kind,
        path=bundle.relative_to(root).as_posix(),
        status=manifest["status"],
        bound_sha=manifest["version_manifest_sha256"],
        identity=sha256_file(manifest_path),
        complete=bool(result.get("complete", True)),
        expected=tuple(e["id"] for e in result.get("expected", [])),
        outcomes=tuple(Outcome(o["obligation"], o["outcome"]) for o in result.get("outcomes", [])),
        findings=findings,
    )


def _bundles(root: Path, label: str):
    for top in RUN_TOPS:
        folder = root / top / label
        if not folder.is_dir():
            continue
        for bundle in sorted(folder.iterdir()):
            if (bundle / "manifest.json").is_file():
                yield (bundle.name if top == "checks" else top), bundle


def read_runs(root: Path, label: str) -> tuple[Run, ...]:
    return tuple(read_run(root, kind, bundle) for kind, bundle in _bundles(root, label))


def _made_parts(manifest: dict) -> tuple[str, ...]:
    made = manifest.get("manufacturing", {})
    return tuple(sorted(pn for pn, m in made.items() if m.get("eligibility", {}).get("make_buy") == "make"))


def read_version(root: Path, label: str) -> Version:
    folder = root / "versions" / label
    manifest_path = folder / "manifest.json"
    product = load_yaml((folder / "record" / "product.yaml").read_text())
    return Version(
        label=label,
        stage=product["flow"]["stage"],
        manifest_sha=sha256_file(manifest_path),
        made_parts=_made_parts(json.loads(manifest_path.read_text())),
    )


def read_versions(root: Path) -> list[Version]:
    labels = [p.name for p in (root / "versions").iterdir() if re.fullmatch(r"v\d+", p.name)]
    return [read_version(root, label) for label in sorted(labels, key=version_number)]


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
    return Decision(
        id=path.name[:6],
        title=title,
        status=str(front.get("status", "")),
        gate=gate,
        step=_gate_step(str(front.get("status", "")), titled) if gate else None,
        version=titled["version"] if titled else (unproven["version"] if unproven else None),
        accepts_unproven=unproven["what"] if unproven else None,
    )


def read_decisions(root: Path, edge_gates: dict[tuple[str, str], str]) -> list[Decision]:
    files = sorted((root / "decisions").glob("DR-*.md"))
    return [read_decision(path, edge_gates) for path in files]


def read_requirements(root: Path) -> list[dict]:
    return load_yaml((root / "requirements.yaml").read_text())["requirements"]
