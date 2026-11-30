# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0
"""Write the mock GET /api/files?version= responses, api/files/<v>.json, from the built API.

The record copy carries no STEP, STL or 3MF, so model entries are mock: same names and kinds as the
record's exports, invented sizes. Drawings, renders and GLBs point at the files the prototype has.

python3 ui/prototype/tools/build_files.py
"""

from __future__ import annotations

import json
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = ROOT / "api"


def size(name: str, base: int) -> int:
    """A stable invented size in bytes, so the mock does not change between runs."""
    return base + zlib.crc32(name.encode()) % base


def entry(
    name: str, what: tuple[str, str], version: dict, stage: str, *, base: int = 40_000, **extra: object
) -> dict:
    """One file entry. `what` is its kind and format, such as ("model", "STEP")."""
    kind, fmt = what
    return {
        "id": f"{version['label']}/{name}",
        "name": name,
        "kind": kind,
        "format": fmt,
        "version": version["label"],
        "sealed": bool(version["sealed"]),
        "stage": stage,
        "size": size(name, base),
        **extra,
    }


def part_files(version: dict, made: dict[str, str]) -> list[dict]:
    out = []
    for pn in version["parts"]:
        if pn not in made:
            continue
        for fmt, base in (("STEP", 180_000), ("STL", 400_000), ("3MF", 120_000)):
            out.append(
                entry(f"{pn}.{fmt.lower()}", ("model", fmt), version, "parts", part=pn, base=base, mock=True)
            )
        png = ROOT / "data" / "drawings" / version["label"] / f"{pn}-1.png"
        if version["number"] >= 21:
            preview = f"data/drawings/{version['label']}/{pn}-1.png" if png.exists() else None
            for fmt in ("PDF", "SVG"):
                out.append(
                    entry(
                        f"{pn}-drawing.{fmt.lower()}",
                        ("drawing", fmt),
                        version,
                        "detail",
                        part=pn,
                        base=90_000,
                        image=preview,
                    )
                )
    return out


def assembly_files(version: dict) -> list[dict]:
    label = version["label"]
    out = [entry("assembly.step", ("model", "STEP"), version, "layout", base=900_000, mock=True)]
    if version["glb"]:
        out.append(
            entry(
                "assembly.glb",
                ("model", "GLB"),
                version,
                "layout",
                base=1_100_000,
                url=version["glb"].lstrip("/"),
            )
        )
    out += [
        entry("bom.csv", ("bom", "CSV"), version, "bom", base=3_000, url="api/bom.json"),
        entry("assembly-guide.md", ("guide", "MD"), version, "release", base=12_000),
        entry("print-layout.3mf", ("print", "3MF"), version, "parts", base=600_000, mock=True),
        entry("parameters.json", ("script", "JSON"), version, "layout", base=6_000),
        entry("gem_harness_anchor.py", ("script", "PY"), version, "layout", base=24_000, mock=True),
    ]
    out += [
        entry(
            f"checks/{c['family']}.json",
            ("report", "JSON"),
            version,
            "detail",
            base=20_000,
            check=c["family"],
            result=c["result"],
        )
        for c in version["checks"]
    ]
    if version["number"] >= 21:
        out.append(
            entry("analysis-report.pdf", ("report", "PDF"), version, "analysis", base=200_000, mock=True)
        )
    renders = ROOT / "data" / "renders" / label
    if renders.is_dir():
        for png in sorted(renders.glob("*.png")):
            out.append(
                entry(
                    f"renders/{png.name}",
                    ("render", "PNG"),
                    version,
                    "layout",
                    base=150_000,
                    image=f"data/renders/{label}/{png.name}",
                )
            )
    return out


def main() -> None:
    versions = json.loads((API / "versions.json").read_text())["versions"]
    index = json.loads((API / "parts" / "index.json").read_text())["parts"]
    made = {p["PN"]: p["title"] for p in index if p["make_buy"] == "make"}
    (API / "files").mkdir(exist_ok=True)
    for v in versions:
        files = assembly_files(v) + part_files(v, made)
        body = {"version": v["label"], "sealed": bool(v["sealed"]), "files": files}
        (API / "files" / f"{v['label']}.json").write_text(json.dumps(body, indent=1) + "\n")


if __name__ == "__main__":
    main()
