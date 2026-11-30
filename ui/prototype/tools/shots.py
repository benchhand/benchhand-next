# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0
"""Capture the handover screenshots from a running prototype (tools/serve.py).

Each shot also fails the run when the page text shows raw JSON (`{"`) or `[object Object]`, when the page is
wider than the viewport, or when any table wrapper, the reading pane or the viewer scrolls sideways. At 375 and
320 every stage and phase route is checked for width; at 375 also with Sources open.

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
PHASES = [
    ("phase-develop", "#/phase/develop"),
    ("phase-brief", "#/phase/brief"),
    ("phase-choose", "#/phase/choose"),
    ("phase-issue", "#/phase/issue"),
    ("phase-make", "&make=on#/phase/make"),
]
WIDE = [
    *PHASES,
    ("checks", "#/checks"),
    ("bom", "#/bom"),
    ("history", "#/history?from=v29&to=v36"),
    ("history-object", "#/history?from=v26&to=v36&obj=GHA-0005"),
    ("files", "#/files"),
    ("release-package", "#/files/release"),
]
NARROW = [
    *PHASES,
    ("stage-detail", "#/stage/detail"),
    ("stage-concept", "#/stage/concept"),
    ("checks", "#/checks"),
    ("bom", "#/bom"),
    ("history", "#/history?from=v29&to=v36"),
    ("files", "#/files"),
]
DRAWERS = [
    ("drawer-if-027", "#/stage/detail", "IF-027"),
    ("drawer-part", "#/stage/parts", "GHA-0005"),
    ("drawer-part-terms", "#/bom", "GHA-0114"),
    ("drawer-finding", "#/stage/detail", "finding:v36/assembly-access/s_tie_1_part_path_1"),
    ("drawer-concept", "#/stage/concept", "concept:A"),
    ("drawer-file-pdf", "#/files", "file:v36/GHA-0001-drawing.pdf"),
    ("drawer-bom", "#/files", "file:v36/bom.csv"),
]
RAW = ('{"', "[object Object]")


def check_text(page: Page, name: str) -> None:
    """Stop the run when the page shows raw JSON or an unrendered object, or scrolls sideways."""
    text = page.inner_text("body")
    bad = [r for r in RAW if r in text]
    if bad:
        raise SystemExit(f"{name}: the page text contains {bad}")
    check_width(page, name)


SIDEWAYS = """() => [...document.querySelectorAll('.table-wrap, .pane, main, .drawer, .dock, .topbar, .rail')]
  .filter((e) => e.offsetParent !== null && e.scrollWidth > e.clientWidth + 1)
  .map((e) => `${e.className || e.tagName}: ${e.scrollWidth} > ${e.clientWidth}`)"""


def check_width(page: Page, name: str) -> None:
    """Stop the run when the document is wider than the viewport, or any region or table wrapper scrolls
    sideways inside it (WCAG 1.4.10)."""
    wide, view = page.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
    if wide > view:
        raise SystemExit(f"{name}: scrollWidth {wide} is wider than the {view} px viewport")
    inner = page.evaluate(SIDEWAYS)
    if inner:
        raise SystemExit(f"{name}: scrolls sideways inside {inner}")


def reflow(page: Page, base: str, width: int) -> None:
    """Every stage and phase route at a narrow width, and at 375 the Ground stage with a Sources popover open."""
    for s in STAGES:
        page.goto(f"{base}/?w={width}#/stage/{s}")
        page.wait_for_timeout(700)
        check_text(page, f"stage-{s}@{width}")
    for name, route in PHASES:
        page.goto(f"{base}/?w={width}{route}")
        page.wait_for_timeout(700)
        check_text(page, f"{name}@{width}")
    if width == 375:
        page.goto(f"{base}/?sources#/stage/ground")
        page.wait_for_timeout(900)
        page.locator("details.prov > summary").first.click()
        check_width(page, "ground-sources@375")


def shot(page: Page, base: str, name: str, route: str, width: int) -> None:
    page.goto(f"{base}/?shot={name}{route}")
    page.wait_for_timeout(1800)
    check_text(page, name)
    page.screenshot(path=str(OUT / f"{name}-{width}.png"))


def drawer(page: Page, base: str, name: str, route: str, ref: str) -> None:
    width = page.viewport_size["width"] if page.viewport_size else 1440
    page.goto(f"{base}/{route}")
    page.reload()
    page.wait_for_timeout(1500)
    page.evaluate("(id) => window.dispatchEvent(new CustomEvent('bh:open', {detail: {id}}))", ref)
    page.wait_for_timeout(1000)
    check_text(page, name)
    page.screenshot(path=str(OUT / f"{name}-{width}.png"))


def drawer_tab(page: Page, base: str, spec: tuple[str, str, str, str]) -> None:
    """A detail opened from a phase, on one of its tabs: the part's parameters or its files. `spec` is the shot
    name, the route, the reference to open and the tab id."""
    name, route, ref, tab = spec
    width = page.viewport_size["width"] if page.viewport_size else 1440
    page.goto(f"{base}/{route}")
    page.reload()
    page.wait_for_timeout(1500)
    page.evaluate("(id) => window.dispatchEvent(new CustomEvent('bh:open', {detail: {id}}))", ref)
    page.wait_for_timeout(1000)
    page.click(f"#tab-{tab}")
    page.wait_for_timeout(600)
    check_text(page, name)
    page.screenshot(path=str(OUT / f"{name}-{width}.png"))


def compare_develop(page: Page, base: str, width: int) -> None:
    """Develop's candidate chips compare a version with the selected one in the viewer, without History."""
    page.goto(f"{base}/#/phase/develop")
    page.reload()
    page.wait_for_timeout(1500)
    page.locator("ol.chips .chip-link:not([disabled])").nth(6).click()
    page.wait_for_timeout(2500)
    title = page.inner_text(".dock-title")
    if "compared with" not in title:
        raise SystemExit(f"compare-develop@{width}: the viewer shows no compare ({title!r})")
    check_text(page, f"compare-develop@{width}")
    page.locator("#iter-h").scroll_into_view_if_needed()
    page.screenshot(path=str(OUT / f"compare-develop-{width}.png"))


def live(page: Page, base: str, width: int) -> None:
    """The viewer stays docked on a phase and reloads when the stream releases a new version's model: the
    replay moves the view to v33, builds, then releases v36."""
    page.goto(f"{base}/#/phase/develop")
    page.reload()
    page.wait_for_timeout(1500)
    page.evaluate("window.__bhReplay()")
    page.wait_for_timeout(900)
    before = page.inner_text(".dock-title")
    page.screenshot(path=str(OUT / f"live-building-{width}.png"))
    page.wait_for_timeout(4500)
    after = page.inner_text(".dock-title")
    if "v33" not in before or "v36" not in after or page.query_selector("#views canvas") is None:
        raise SystemExit(f"live@{width}: the viewer did not reload ({before!r} -> {after!r})")
    page.screenshot(path=str(OUT / f"live-released-{width}.png"))


def dark(
    page: Page, base: str, width: int, name: str = "stage-detail", route: str = "#/stage/detail"
) -> None:
    page.goto(f"{base}/?dark{route}")
    page.reload()
    page.wait_for_timeout(1500)
    if page.get_attribute("#theme", "aria-checked") != "true":
        page.click("#theme")
    page.wait_for_timeout(1500)
    check_text(page, f"dark-{name}")
    page.screenshot(path=str(OUT / f"dark-{name}-{width}.png"))


def side_by_side(page: Page, base: str) -> None:
    page.goto(f"{base}/#/history?from=v33&to=v36")
    page.reload()
    page.wait_for_timeout(1800)
    page.get_by_role("button", name="Side by side").click()
    page.wait_for_timeout(1800)
    page.screenshot(path=str(OUT / "history-side-1440.png"))


def workbench(page: Page, base: str, width: int) -> None:
    """At 1440 and 375: dark views, the part drawer's parameters and files from a phase, compare from Develop,
    and the live reload."""
    dark(page, base, width)
    dark(page, base, width, "phase-develop", "#/phase/develop")
    dark(page, base, width, "phase-issue", "#/phase/issue")
    drawer_tab(page, base, ("drawer-part-params", "#/phase/issue", "GHA-0001", "p-params"))
    drawer_tab(page, base, ("drawer-part-files", "#/phase/develop", "GHA-0001", "p-files"))
    compare_develop(page, base, width)
    live(page, base, width)


def main(base: str) -> None:
    OUT.mkdir(exist_ok=True)
    for old in OUT.glob("*.png"):
        old.unlink()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for width in (1440, 1024, 768, 375, 320):
            page = browser.new_page(viewport={"width": width, "height": 900 if width > 400 else 812})
            if width < 400:
                reflow(page, base, width)
            if width == 320:
                page.close()
                continue
            routes = [*WIDE, *((f"stage-{s}", f"#/stage/{s}") for s in STAGES)] if width == 1440 else NARROW
            for name, route in routes:
                shot(page, base, name, route, width)
            if width in (1440, 375):
                workbench(page, base, width)
            if width in (1024, 768, 375):
                drawer(page, base, "drawer-if-027", "#/stage/detail", "IF-027")
                drawer(
                    page,
                    base,
                    "drawer-finding",
                    "#/stage/detail",
                    "finding:v36/assembly-access/s_tie_1_part_path_1",
                )
            if width == 1440:
                for name, route, ref in DRAWERS:
                    drawer(page, base, name, route, ref)
                side_by_side(page, base)
                page.goto(f"{base}/stories.html")
                page.wait_for_timeout(1500)
                page.screenshot(path=str(OUT / "components-1440.png"), full_page=True)
            page.close()
        browser.close()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765")
