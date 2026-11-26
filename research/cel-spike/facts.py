#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Collect candidate facts from PyPI, pypistats.org and OSV into facts.json.

Stand-in for the challenge_lib_facts tool, which the spike's worker could not call.
Run: uv run facts.py
"""

import json
import sys
import urllib.request

CANDIDATES = [
    "cel-expr-python",
    "common-expression-language",
    "cel-python",
    "python-cel",
    "mimicel",
    "gresb-cel-python",
    "cel-bind",
    "celq",
    "harnessweaver-cel",
]


def get(url: str, data: bytes | None = None):
    req = urllib.request.Request(
        url, data=data, headers={"User-Agent": "cel-spike", "Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


PLATFORMS = {
    "macos-arm64": lambda t: "macosx" in t and "arm64" in t or "universal2" in t,
    "linux-x86_64": lambda t: "manylinux" in t and "x86_64" in t,
    "linux-aarch64": lambda t: "manylinux" in t and "aarch64" in t,
    "windows-amd64": lambda t: "win_amd64" in t,
}


def coverage(wheels: list[str]) -> dict[str, list[str]]:
    """For each platform, the CPython 3.11-3.14 versions with a wheel (abi3 wheels count for all)."""
    out: dict[str, list[str]] = {}
    for plat, test in PLATFORMS.items():
        have = set()
        if any(w.endswith("-none-any.whl") for w in wheels):
            out[plat] = ["311", "312", "313", "314"]  # pure Python: one wheel for every platform
            continue
        for w in wheels:
            py, abi, tag = w[:-4].split("-")[-3:]
            if not test(tag):
                continue
            for v in ("311", "312", "313", "314"):
                if (
                    py == f"cp{v}"
                    and abi in (f"cp{v}", "abi3")
                    or abi == "abi3"
                    and py.startswith("cp3")
                    and int(py[2:]) <= int(v)
                    or py == "py3"
                ):
                    have.add(v)
        out[plat] = sorted(have)
    return out


def downloads(name: str) -> dict:
    import time

    err = "no attempt made"
    for _ in range(4):
        try:
            return get(f"https://pypistats.org/api/packages/{name}/recent")["data"]
        except Exception as exc:  # noqa: BLE001 - rate limit: wait and retry
            err = str(exc)
            time.sleep(5)
    return {"error": err}


def facts(name: str) -> dict:
    pypi = get(f"https://pypi.org/pypi/{name}/json")
    info = pypi["info"]
    releases = {
        v: min(u["upload_time"] for u in files)[:10] for v, files in pypi["releases"].items() if files
    }
    latest = info["version"]
    files = pypi["releases"][latest]
    wheels = sorted(u["filename"] for u in files if u["filename"].endswith(".whl"))
    sdist = any(u["filename"].endswith((".tar.gz", ".zip")) for u in files)
    dl = downloads(name)
    try:
        osv = get(
            "https://api.osv.dev/v1/query",
            json.dumps({"package": {"name": name, "ecosystem": "PyPI"}}).encode(),
        )
        advisories = [v["id"] for v in osv.get("vulns", [])]
    except Exception as exc:  # noqa: BLE001
        advisories = [f"error: {exc}"]
    return {
        "name": name,
        "latest": latest,
        "license": info.get("license_expression") or info.get("license") or "",
        "classifiers": [c for c in info["classifiers"] if c.startswith("License")],
        "requires_python": info.get("requires_python"),
        "requires_dist": info.get("requires_dist"),
        "releases": dict(sorted(releases.items(), key=lambda kv: kv[1])),
        "wheels": wheels,
        "coverage": coverage(wheels),
        "sdist": sdist,
        "downloads_recent": dl,
        "osv_advisories": advisories,
        "project_urls": info.get("project_urls"),
    }


if __name__ == "__main__":
    out = [facts(n) for n in CANDIDATES]
    json.dump(out, open("facts.json", "w"), indent=1)
    print("wrote facts.json", file=sys.stderr)
