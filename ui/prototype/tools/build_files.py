# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0
"""Write the mock GET /api/files?version= responses, api/files/<v>.json, from the built API.

Without a record path, model entries are mock: the record's export names and kinds, with invented sizes.
With one, every file the record holds gets its real size, its sha256 and a `record/...` URL, which
tools/serve.py serves from the same record (`--record`). Drawings, renders and GLBs point at the files the
prototype has when the record lacks them.

python3 ui/prototype/tools/build_files.py [<copy-of-benchhand-test-project>]
"""

from __future__ import annotations

import hashlib
import json
import sys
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


def real(hw: Path | None, rel: str) -> dict:
    """Size, sha256 and URL of a file the record holds at hw/<rel>; empty when there is no such file."""
    if hw is None or not (hw / rel).is_file():
        return {}
    data = (hw / rel).read_bytes()
    return {
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "url": f"record/{rel}",
        "mock": False,
    }


def with_record(entry_: dict, hw: Path | None, rel: str) -> dict:
    found = real(hw, rel)
    if found:
        entry_.update(found)
        entry_.pop("mock", None)
    return entry_


def sheets(hw: Path | None, label: str, pn: str, ext: str) -> list[str]:
    base = hw / "drawings" / label / pn if hw else None
    if base is None or not base.is_dir():
        return []
    return [f"record/drawings/{label}/{pn}/{f.name}" for f in sorted(base.glob(f"sheet-*.{ext}"))]


def part_files(version: dict, made: dict[str, str], hw: Path | None = None) -> list[dict]:
    out = []
    for pn in version["parts"]:
        if pn not in made:
            continue
        for fmt, base in (("STEP", 180_000), ("STL", 400_000), ("3MF", 120_000)):
            rel = f"versions/{version['label']}/manufacturing/{pn}/part.{fmt.lower()}"
            item = entry(
                f"{pn}.{fmt.lower()}", ("model", fmt), version, "parts", part=pn, base=base, mock=True
            )
            out.append(with_record(item, hw, rel))
        png = ROOT / "data" / "drawings" / version["label"] / f"{pn}-1.png"
        if version["number"] >= 21:
            preview = f"data/drawings/{version['label']}/{pn}-1.png" if png.exists() else None
            for fmt in ("PDF", "SVG"):
                item = entry(
                    f"{pn}-drawing.{fmt.lower()}",
                    ("drawing", fmt),
                    version,
                    "detail",
                    part=pn,
                    base=90_000,
                    image=preview,
                )
                found = sheets(hw, version["label"], pn, fmt.lower())
                if found:
                    item["sheets"] = found
                    with_record(item, hw, found[0].removeprefix("record/"))
                out.append(item)
    return out


def assembly_files(version: dict, hw: Path | None = None) -> list[dict]:
    label = version["label"]
    step = entry("assembly.step", ("model", "STEP"), version, "layout", base=900_000, mock=True)
    out = [with_record(step, hw, f"versions/{label}/assembly.step")]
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


def main(hw: Path | None) -> None:
    versions = json.loads((API / "versions.json").read_text())["versions"]
    index = json.loads((API / "parts" / "index.json").read_text())["parts"]
    made = {p["PN"]: p["title"] for p in index if p["make_buy"] == "make"}
    (API / "files").mkdir(exist_ok=True)
    for v in versions:
        files = assembly_files(v, hw) + part_files(v, made, hw)
        body = {"version": v["label"], "sealed": bool(v["sealed"]), "files": files}
        (API / "files" / f"{v['label']}.json").write_text(json.dumps(body, indent=1) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]) / "hw" if len(sys.argv) > 1 else None)
