# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0
"""Build the prototype's mock preview-host API from a copy of a benchhand record.

The pages never read the record. They fetch the JSON this script writes under ``api/``, shaped as the
preview-host endpoints the prototype proposes (HANDOVER.md, "Proposed preview-host API").

    uv run --all-packages python ui/prototype/tools/build_api.py <copy-of-project-root>

Record shapes are checked against the generated contract schemas (``benchhand_contracts.validation``);
the results go to ``api/validation.json``. Nothing here hand-writes a record shape.
"""

from __future__ import annotations

import csv
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

import yaml
from benchhand_contracts.validation import violations  # needs `uv run --all-packages`

HERE = Path(__file__).resolve().parent.parent
API = HERE / "api"
DATA = HERE / "data"
SCHEMA = "https://benchhand.github.io/benchhand/contracts/record/{}.schema.json"
GLB_VERSIONS = ["v26", "v29", "v33", "v36"]
DIFF_PAIRS = [("v26", "v29"), ("v29", "v33"), ("v33", "v36"), ("v26", "v33"), ("v29", "v36"), ("v26", "v36")]
GATE_WORDS = {
    "intent": "intent",
    "variant": "variant",
    "layout": "layout_freeze",
    "layout-freeze": "layout_freeze",
    "parts": "parts",
    "detail": "detail",
}
STAGE_TEXT = {
    "ground": ("Ground", "Capture the use case: who uses it, where, under which loads and consequences."),
    "intent": ("Intent", "Agree what the product must do and the approach to take."),
    "specify": ("Specify", "Write requirements, assumptions, open questions and interfaces."),
    "concept": ("Concept", "Compare design alternatives and pick one variant."),
    "layout": ("Layout", "Place parts and joints; freeze the layout once checks pass."),
    "parts": ("Parts", "Model each part to its interfaces; light mechanical review."),
    "detail": ("Detail", "Fits, tolerances and drawings for every made part."),
    "bom": ("BOM", "Reconcile the bill of materials with the assembly."),
    "analysis": ("Analysis", "Stack-ups, joint sweeps and load cases against the requirements."),
    "critique": ("Critique", "Independent mechanical and DFM critique of the design."),
    "reconcile": ("Reconcile", "Give every critique finding a disposition."),
    "design_freeze": ("Design freeze", "Seal one version as the design of record."),
    "release": ("Release", "Approve the frozen version for manufacture."),
}
REPORT: dict[str, Any] = {"files": [], "proposed": []}


def load_yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text())


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def check(label: str, schema: str, instance: Any) -> None:
    found = violations(SCHEMA.format(schema), instance)
    REPORT["files"].append(
        {
            "file": label,
            "schema": f"record/{schema}",
            "ok": not found,
            "violations": [str(v)[:240] for v in found[:3]],
            "count": len(found),
        }
    )


def emit(name: str, body: Any, contract: str | None = None) -> None:
    target = API / f"{name}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(body, indent=1, default=str))
    if contract is None:
        REPORT["proposed"].append(f"/api/{name}")


def front_matter(text: str) -> tuple[dict[str, Any], str]:
    match = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not match:
        return {}, text
    return yaml.safe_load(match.group(1)) or {}, match.group(2)


def decision_gate(name: str) -> dict[str, Any] | None:
    match = re.search(
        r"(provisional-)?(intent|variant|layout-freeze|layout|parts|detail)(-gate)?-on-v(\d+)"
        r"(-class-s)?(-voided)?",
        name,
    )
    if match:
        state = "void" if match.group(6) else "provisional" if match.group(1) else "approved"
        return {"gate": GATE_WORDS[match.group(2)], "state": state, "version": f"v{match.group(4)}"}
    for word in ("intent", "variant"):
        if name.startswith(f"{word}-gate"):
            return {"gate": word, "state": "approved", "version": None}
    return None


def decision_entry(path: Path) -> dict[str, Any]:
    meta, body = front_matter(path.read_text())
    title = next((line[2:] for line in body.splitlines() if line.startswith("# ")), path.stem)
    summary = next((p.strip() for p in body.split("\n\n")[1:] if p.strip() and not p.startswith("#")), "")
    slug = path.stem.split("-", 2)[2] if path.stem.count("-") >= 2 else path.stem
    return {
        "id": path.stem[:6],
        "file": f"hw/decisions/{path.name}",
        "title": title,
        "status": meta.get("status"),
        "date": str(meta.get("date", "")),
        "makers": meta.get("decision-makers", []),
        "gate_edge": meta.get("gate"),
        "gate": decision_gate(slug),
        "summary": summary[:600],
        "refs": sorted(set(re.findall(r"\b(GHA-\d{4}|IF-\d{3}|REQ-\d{3}|DR-\d{3})\b", body))),
    }


def build_decisions(hw: Path) -> list[dict[str, Any]]:
    entries = []
    for path in sorted((hw / "decisions").glob("DR-*.md")):
        meta, _ = front_matter(path.read_text())
        check(f"hw/decisions/{path.name} (front matter)", "decision", meta)
        entries.append(decision_entry(path))
    emit("decisions", {"decisions": entries}, contract="record/decision (per entry front matter)")
    return entries


def manifest(hw: Path, version: str) -> dict[str, Any]:
    return json.loads((hw / "versions" / version / "manifest.json").read_text())


def version_labels(hw: Path) -> list[str]:
    found = [p.name for p in (hw / "versions").iterdir() if re.fullmatch(r"v\d+", p.name)]
    return sorted(found, key=lambda v: int(v[1:]))


def check_summary(hw: Path, version: str) -> list[dict[str, Any]]:
    rows = []
    for result in sorted((hw / "checks" / version).glob("*/result.json")):
        body = json.loads(result.read_text())
        rows.append(
            {
                "family": result.parent.name,
                "result": body.get("result"),
                "producer": body.get("producer"),
                "complete": body.get("complete"),
                "outcomes": len(body.get("outcomes", [])),
                "findings": [
                    {
                        k: f.get(k)
                        for k in ("id", "code", "severity", "outcome", "subject", "consequence", "remedy")
                    }
                    for f in body.get("findings", [])
                ],
            }
        )
    return rows


def build_versions(hw: Path, decisions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for label in version_labels(hw):
        mf = manifest(hw, label)
        gates = [d for d in decisions if d["gate"] and d["gate"]["version"] == label]
        out.append(
            {
                "label": label,
                "number": mf.get("number"),
                "parts": sorted(mf.get("parts", {})),
                "glb": f"/data/glb/{label}.glb" if label in GLB_VERSIONS else None,
                "gate_events": [{"decision": d["id"], **d["gate"]} for d in gates],
                "sealed": any(g["gate"]["state"] == "approved" for g in gates),
                "checks": check_summary(hw, label),
            }
        )
    emit("versions", {"latest": out[-1]["label"], "versions": out})
    return out


def build_flow(root: Path, hw: Path, decisions: list[dict[str, Any]]) -> None:
    flow = load_yaml(root / "flow.yaml")
    product = load_yaml(hw / "product.yaml")
    history: dict[str, list[dict[str, Any]]] = {g["id"]: [] for g in flow["gates"]}
    for d in decisions:
        if d["gate"]:
            history[d["gate"]["gate"]].append(
                {
                    "decision": d["id"],
                    "title": d["title"],
                    "date": d["date"],
                    "state": d["gate"]["state"],
                    "version": d["gate"]["version"],
                }
            )
    stages = [
        {"id": s, "index": i, "title": STAGE_TEXT[s][0], "purpose": STAGE_TEXT[s][1]}
        for i, s in enumerate(flow["stages"])
    ]
    gates = [
        {
            **g,
            "history": history[g["id"]],
            "state": history[g["id"]][-1]["state"] if history[g["id"]] else "open",
        }
        for g in flow["gates"]
    ]
    emit(
        "flow",
        {
            "stage": product["flow"]["stage"],
            "profile": product["flow"].get("profile", {}),
            "stages": stages,
            "gates": gates,
            "edges": flow["edges"],
            "void_scope": flow.get("void_scope"),
        },
        contract="flow/flow (definition part only)",
    )


def build_project(hw: Path) -> None:
    product = load_yaml(hw / "product.yaml")
    check("hw/product.yaml", "product", product)
    uc = product.get("use_case", {})
    emit(
        "project",
        {
            "id": product["id"],
            "units": product.get("units"),
            "regime": product.get("regime"),
            "stage": product["flow"]["stage"],
            "use_case": uc,
            "general_tolerance": product.get("general_tolerance"),
        },
    )


def build_record(hw: Path) -> None:
    req = load_yaml(hw / "requirements.yaml")
    check("hw/requirements.yaml", "requirements", req)
    emit("requirements", req, contract="record/requirements")
    ifs = load_yaml(hw / "interfaces.yaml")
    check("hw/interfaces.yaml", "interfaces", ifs)
    emit("interfaces", ifs, contract="record/interfaces")
    ver = load_csv(hw / "verification.csv")
    for i, row in enumerate(ver):
        check(f"hw/verification.csv row {i + 2}", "verification-row", row)
    emit("verification", {"rows": ver})
    bom = load_csv(hw / "bom.csv")
    for i, row in enumerate(bom):
        check(f"hw/bom.csv row {i + 2}", "bom-row", row)
    emit("bom", {"rows": bom})
    cases = [
        {"file": f"hw/analysis/{p.relative_to(hw / 'analysis')}", **load_yaml(p)}
        for p in sorted((hw / "analysis").rglob("*.yaml"))
    ]
    emit("analysis", {"cases": cases})


def build_assembly(hw: Path) -> dict[str, Any]:
    asm = load_yaml(hw / "assembly.yaml")
    check("hw/assembly.yaml", "assembly", asm)
    emit("assembly", asm, contract="record/assembly")
    return asm


def part_history(hw: Path, pn: str, versions: list[str]) -> list[dict[str, Any]]:
    rows, prev = [], None
    for label in versions:
        entry = manifest(hw, label).get("parts", {}).get(pn)
        state = None if entry is None else (entry.get("source_sha256"), entry.get("record_sha256"))
        if state != prev:
            change = "added" if prev is None else "removed" if state is None else "changed"
            params = param_diff(prev_params(hw, pn, versions, label), (entry or {}).get("params", {}))
            rows.append({"version": label, "change": change, "params": params})
        prev = state
    return rows


def prev_params(hw: Path, pn: str, versions: list[str], label: str) -> dict[str, Any]:
    idx = versions.index(label)
    if idx == 0:
        return {}
    return manifest(hw, versions[idx - 1]).get("parts", {}).get(pn, {}).get("params", {})


def param_diff(a: dict[str, Any], b: dict[str, Any]) -> list[dict[str, Any]]:
    keys = sorted(set(a) | set(b))
    return [{"name": k, "from": a.get(k), "to": b.get(k)} for k in keys if a.get(k) != b.get(k)][:40]


def build_parts(hw: Path, decisions: list[dict[str, Any]], versions: list[str]) -> None:
    ifs = load_yaml(hw / "interfaces.yaml")["interfaces"]
    bom = {r["PN"]: r for r in load_csv(hw / "bom.csv")}
    latest = manifest(hw, versions[-1]).get("parts", {})
    index = []
    for path in sorted((hw / "parts").glob("*/part.yaml")):
        part = load_yaml(path)
        pn = part["PN"]
        check(f"hw/parts/{pn}/part.yaml", "part", part)
        refs = [d["id"] for d in decisions if pn in d["refs"]]
        body = {
            "part": part,
            "bom": bom.get(pn),
            "params": latest.get(pn, {}).get("params", {}),
            "interfaces": [i for i in ifs if pn in (str(i.get("from")), str(i.get("to")))],
            "decisions": sorted(set(part.get("decisions", [])) | set(refs)),
            "history": part_history(hw, pn, versions),
        }
        emit(f"parts/{pn}", body)
        index.append({"PN": pn, "title": part.get("title"), "make_buy": part.get("make_buy")})
    emit("parts/index", {"parts": index})


def flatten(node: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for key, value in node.items():
            out.update(flatten(value, f"{prefix}.{key}" if prefix else str(key)))
        return out
    if isinstance(node, list):
        out = {}
        for i, value in enumerate(node):
            key = value.get("id") if isinstance(value, dict) and "id" in value else i
            out.update(flatten(value, f"{prefix}[{key}]"))
        return out
    return {prefix: node}


def record_diff(hw: Path, a: str, b: str) -> list[dict[str, Any]]:
    out = []
    for name in ("product.yaml", "requirements.yaml", "interfaces.yaml", "assembly.yaml"):
        fa = flatten(load_yaml(hw / "versions" / a / "record" / name) or {})
        fb = flatten(load_yaml(hw / "versions" / b / "record" / name) or {})
        changes = [
            {"path": k, "from": fa.get(k), "to": fb.get(k)}
            for k in sorted(set(fa) | set(fb))
            if fa.get(k) != fb.get(k)
        ]
        out.append({"file": f"hw/{name}", "count": len(changes), "changes": changes[:60]})
    return out


def build_diff(hw: Path, a: str, b: str) -> None:
    pa, pb = manifest(hw, a).get("parts", {}), manifest(hw, b).get("parts", {})
    parts = []
    for pn in sorted(set(pa) | set(pb)):
        if pn not in pa or pn not in pb:
            parts.append({"PN": pn, "change": "added" if pn in pb else "removed", "params": []})
        elif pa[pn].get("source_sha256") != pb[pn].get("source_sha256") or pa[pn].get("params") != pb[pn].get(
            "params"
        ):
            parts.append(
                {
                    "PN": pn,
                    "change": "changed",
                    "params": param_diff(pa[pn].get("params", {}), pb[pn].get("params", {})),
                }
            )
    checks = {"from": check_summary(hw, a), "to": check_summary(hw, b)}
    emit(
        f"diff/{a}-{b}",
        {"from": a, "to": b, "parts": parts, "record": record_diff(hw, a, b), "checks": checks},
    )


def build_interface_history(hw: Path, versions: list[str]) -> None:
    """GET /api/history/<IF-id>: each version where the interface's record entry changed."""
    rows: dict[str, list[dict[str, Any]]] = {}
    prev: dict[str, dict[str, Any]] = {}
    for label in versions:
        path = hw / "versions" / label / "record" / "interfaces.yaml"
        if not path.exists():
            continue
        now = {i["id"]: flatten(i) for i in (load_yaml(path) or {}).get("interfaces", [])}
        for key in sorted(set(now) | set(prev)):
            a, b = prev.get(key, {}), now.get(key, {})
            if a != b:
                changes = [
                    {"path": k, "from": a.get(k), "to": b.get(k)}
                    for k in sorted(set(a) | set(b))
                    if a.get(k) != b.get(k)
                ]
                change = "added" if not a else "removed" if not b else "changed"
                rows.setdefault(key, []).append({"version": label, "change": change, "fields": changes[:30]})
        prev = now
    for key, history in rows.items():
        emit(f"history/{key}", {"id": key, "history": history})


def copy_assets(root: Path, hw: Path) -> None:
    pairs = [(hw / "versions" / v / "assembly.glb", DATA / "glb" / f"{v}.glb") for v in GLB_VERSIONS]
    pairs += [
        (p, DATA / "concepts" / p.name)
        for p in sorted((root / ".cad-work" / "study-clamp-concepts").glob("concept-*.png"))
    ]
    for v in ("v4", "v10"):
        pairs += [
            (hw / "renders" / v / "assembly" / f"{n}.png", DATA / "renders" / v / f"{n}.png")
            for n in ("iso", "front", "exploded")
        ]
    for v in ("v29", "v36"):
        pairs += [
            (hw / "drawings" / v / "GHA-0001" / "sheet-1.png", DATA / "drawings" / v / "GHA-0001-1.png")
        ]
    for src, dst in pairs:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    for name in ("part-map.json",):
        for v in GLB_VERSIONS:
            emit(f"partmap/{v}", json.loads((hw / "versions" / v / name).read_text()))


def build_concepts(root: Path, hw: Path) -> None:
    study = root / ".cad-work" / "study-clamp-concepts"
    scoring = load_csv(study / "scoring.csv") if (study / "scoring.csv").exists() else []
    handoff = json.loads((hw / "concept" / "handoff.json").read_text())
    images = [f"/data/concepts/{p.name}" for p in sorted(study.glob("concept-*.png"))]
    emit(
        "concepts",
        {"study": "study-clamp-concepts", "images": images, "scoring": scoring, "handoff": handoff},
    )


def main(root: Path) -> None:
    hw = root / "hw"
    shutil.rmtree(API, ignore_errors=True)
    decisions = build_decisions(hw)
    labels = version_labels(hw)
    build_project(hw)
    build_record(hw)
    build_assembly(hw)
    build_flow(root, hw, decisions)
    build_versions(hw, decisions)
    build_parts(hw, decisions, labels)
    build_interface_history(hw, labels)
    for a, b in DIFF_PAIRS:
        build_diff(hw, a, b)
    copy_assets(root, hw)
    build_concepts(root, hw)
    for mock in sorted((HERE / "mock").glob("*.json")):
        (API / "mock").mkdir(exist_ok=True)
        shutil.copyfile(mock, API / "mock" / mock.name)
    (API / "validation.json").write_text(json.dumps(REPORT, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
