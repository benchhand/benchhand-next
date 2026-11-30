# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0
"""Capture the handover screenshots from a running prototype (tools/serve.py).

uv run --with playwright==1.65.2 python ui/prototype/tools/shots.py [base-url]
"""

from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import Page, sync_playwright  # pyright: ignore[reportMissingImports]  # uv run --with

OUT = Path(__file__).resolve().parent.parent / "shots"
STAGES = [
    "ground",
    "intent",
    "specify",
    "concept",
    "layout",
    "parts",
    "detail",
    "bom",
    "analysis",
    "critique",
    "reconcile",
    "design_freeze",
    "release",
]
WIDE = [
    ("flow", "#/flow"),
    ("gate-detail", "#/gate/detail"),
    ("gate-intent", "#/gate/intent"),
    ("gate-design-freeze", "#/gate/design_freeze"),
    ("gate-app-card", "#/gate/detail?embed=1"),
    ("viewer", "#/viewer?v=v36"),
    ("viewer-overlay", "#/viewer?v=v33&cmp=v29"),
    ("diff", "#/diff?from=v29&to=v33"),
    ("versions", "#/versions"),
    ("record-requirements", "#/record/requirements"),
    ("record-decisions", "#/record/decisions"),
    ("concept", "#/concept"),
    ("gallery", "#/gallery"),
    ("events", "#/events"),
]
NARROW = [
    ("flow", "#/flow"),
    ("gate-detail", "#/gate/detail"),
    ("viewer", "#/viewer?v=v36"),
    ("diff", "#/diff?from=v29&to=v33"),
]


def shot(page: Page, base: str, name: str, route: str, width: int) -> None:
    page.goto(f"{base}/?shot={name}{route}")
    page.wait_for_timeout(1800)
    page.screenshot(path=str(OUT / f"{name}-{width}.png"))


def main(base: str) -> None:
    OUT.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for width, routes in ((1440, WIDE), (768, NARROW), (375, NARROW)):
            page = browser.new_page(viewport={"width": width, "height": 900 if width > 400 else 812})
            for name, route in routes:
                shot(page, base, name, route, width)
            if width == 1440:
                for stage in STAGES:
                    shot(page, base, f"stage-{stage}", f"#/stage/{stage}", width)
                page.goto(f"{base}/stories.html")
                page.wait_for_timeout(1500)
                page.screenshot(path=str(OUT / "components-1440.png"), full_page=True)
            page.close()
        browser.close()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765")
