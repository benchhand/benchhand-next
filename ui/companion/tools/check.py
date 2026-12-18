# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0
"""Check the companion page in a browser of its own, and capture its review shots.

Run it against a running page (tools/serve.py):

    uv run --with playwright==1.65.2 python ui/companion/tools/check.py [base-url] [--shots <dir>]

It fails when:
- choosing an option in Compare with doesn't change the viewer title, the URL and the Changes tab;
- any text uses a condensed face, or the mono face outside a value cell (`.val`, `.data .num`) or a file path (`.path`);
- a tooltip is set in capitals;
- the title bar's blocker item doesn't open its popover, close on Escape or open Checks;
- a phase link doesn't open its page, or Escape doesn't return to the workbench;
- the page is wider than the viewport;
- a keyboard stop shows no focus ring, or the blocker, the L shortcut, the timeline arrows, Space on a part's
  visibility, Shift+ArrowDown in Parts or Escape doesn't do its job.

With `--shots <dir>` it also saves the review shots at 1440 and 1280 in light and 1440 in dark.
"""

from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright  # pyright: ignore[reportMissingImports]  # uv run --with

FONT_PROBE = """() => {
  const out = { families: {}, mono: [], condensed: [], capsTips: [] };
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const seen = new Set();
  while (walker.nextNode()) {
    const el = walker.currentNode.parentElement;
    if (!el || seen.has(el) || !walker.currentNode.textContent.trim()) continue;
    seen.add(el);
    if (el.closest('[hidden], .visually-hidden, script, style')) continue;
    const cs = getComputedStyle(el);
    const fam = cs.fontFamily.split(',')[0].replace(/"/g, '').trim();
    out.families[fam] = (out.families[fam] ?? 0) + 1;
    if (cs.fontStretch !== '100%' && cs.fontStretch !== 'normal') out.condensed.push(el.className || el.tagName);
    if (/mono/i.test(fam) && !el.closest('.val, .path, .data .num')) out.mono.push(`${el.tagName}.${el.className}: ${el.textContent.trim().slice(0, 30)}`);
    if (el.closest('.tip, [role=tooltip]') && cs.textTransform === 'uppercase') out.capsTips.push(el.textContent.trim().slice(0, 30));
  }
  return out;
}"""

LABEL_PROBE = """() => [...document.querySelectorAll('.callout, .callout *')].filter((el) => [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()))
  .map((el) => { const cs = getComputedStyle(el); return [el.className, cs.fontFamily.split(',')[0].replace(/"/g, ''), cs.fontSize, cs.fontWeight, cs.fontVariantNumeric]; })"""


def fail(msg: str) -> None:
    print(f"FAIL {msg}")
    raise SystemExit(1)


def ready(page: Page) -> None:
    page.wait_for_selector("#base-select")
    page.wait_for_function(
        "() => !document.querySelector('#views[aria-busy]') && !document.querySelector('#panel-body[aria-busy]')",
        timeout=30000,
    )
    page.wait_for_timeout(300)


def check_compare(page: Page) -> None:
    """Every option in Compare with changes the title, the URL and the Changes tab."""
    options = page.eval_on_selector_all("#base-select option", "os => os.map(o => o.value)")
    shown = page.eval_on_selector("#viewer-title .v", "e => e.textContent")
    for value in [*options[1:], "none", options[1]]:
        page.select_option("#base-select", value)
        ready(page)
        url = page.url
        title = page.inner_text("#viewer-title")
        heading = page.inner_text("#panel-body")
        if value == "none":
            ok = "compare=none" in url and "compared" not in title and shown in heading
        else:
            ok = (
                f"compare={value}" in url
                and f"compared with {value}" in title
                and f"{value} → {shown}" in heading
            )
        if not ok:
            fail(f"compare {value}: url={url} title={title!r} panel={heading[:60]!r}")
        if page.eval_on_selector("#base-select", "e => e.value") != value:
            fail(f"compare {value}: the select shows another value after redraw")
    print(f"ok compare: {len(options)} options each change the view, the URL and Changes")


def check_fonts(page: Page) -> None:
    r = page.evaluate(FONT_PROBE)
    if r["condensed"] or r["mono"] or r["capsTips"]:
        fail(f"fonts: condensed={r['condensed'][:5]} mono={r['mono'][:8]} caps tooltips={r['capsTips'][:5]}")
    print(f"ok fonts: {r['families']}")


def check_blocker(page: Page) -> None:
    """R28: the title bar's blocker item opens a popover of record-field lines; Escape closes it and focus returns."""
    toggle = page.locator("#blocker-status")
    if page.locator(".blocker.is-blocked, #blocker-table").count():
        fail("blocker: the old blocker strip is still on the page")
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "true")
    pop = page.locator("#blocker-pop")
    expect(pop).to_be_visible()
    name = page.evaluate(
        "() => document.getElementById(document.getElementById('blocker-pop').getAttribute('aria-labelledby')).textContent"
    )
    rows = pop.locator(".blocker-line").count()
    badge = toggle.locator(".badge").inner_text()
    focused = page.evaluate("() => document.activeElement.classList.contains('blocker-line')")
    page.keyboard.press("Escape")
    expect(pop).to_be_hidden()
    back = page.evaluate("() => document.activeElement.id === 'blocker-status'")
    if not (rows and badge == str(rows) and focused and back and name):
        fail(f"blocker: rows {rows}, badge {badge}, focus in {focused}, focus back {back}, name {name!r}")
    toggle.click()
    pop.locator(".blocker-line").first.click()
    ready(page)
    page.wait_for_timeout(300)
    landed = page.evaluate(
        "() => [document.activeElement.id, document.activeElement.classList.contains('is-target')]"
    )
    if (
        page.evaluate("() => document.querySelector('#tab-checks').getAttribute('aria-selected')") != "true"
        or not landed[1]
    ):
        fail(f"blocker: a line should open, mark and focus its finding group in Checks (focus {landed})")
    # 2.4.11: Tab out of the popover closes it, so focus never lands on a control it covers; Escape on the toggle closes.
    toggle.click()
    lines = pop.locator(".blocker-line").count()
    for _ in range(lines):
        page.keyboard.press("Tab")
    page.wait_for_timeout(100)
    tabbed = pop.is_hidden()
    toggle.focus()
    page.keyboard.press("Enter")
    toggle.focus()
    page.keyboard.press("Escape")
    if not (tabbed and pop.is_hidden()):
        fail(f"blocker: Tab out closes {tabbed}, Escape on the toggle closes {pop.is_hidden()}")
    sev = page.evaluate(
        "() => [...document.querySelectorAll('#blocker-pop .blocker-line')].every((b) => /Critical|Major|Minor/.test(b.textContent) && /Critical|Major|Minor/.test(b.getAttribute('aria-label')))"
    )
    if not sev:
        fail("blocker: each line should carry its severity word, in text and name")
    page.click("#tab-changes")
    ready(page)
    print(
        f"ok blocker: title-bar item '{badge}' opens {rows} lines named {name!r} with severity words; Escape returns focus;"
        f" Tab out and Escape on the toggle close it; a line focuses {landed[0]} in Checks"
    )


def check_iterations(page: Page, base: str, shots: Path | None = None) -> None:
    """R34: Develop and verify lists every version the API serves, one row each, and a row opens it in the workbench;
    Back returns to the page."""
    page.goto(f"{base}/#/develop")
    page.wait_for_selector(".iterations-table")
    api = page.evaluate("async () => (await (await fetch('/api/versions.json')).json()).versions.length")
    rows = page.locator(".iterations-table tbody tr").count()
    if rows != api:
        fail(f"iterations: {rows} rows for {api} versions")
    page.focus('[data-key="iteration:v29"]')
    page.keyboard.press("Enter")
    page.wait_for_timeout(600)
    got = page.evaluate("""() => ({ page: !document.getElementById('page').hidden, shown: document.querySelector('.step[aria-checked=true]')?.textContent,
      focus: document.activeElement.classList.contains('step') })""")
    if got["page"] or got["shown"] != "29" or not got["focus"]:
        fail(f"iterations: Enter on v29 gave {got}")
    page.go_back()
    page.wait_for_selector(".iterations-table")
    if shots:
        for w, hgt in ((1280, 800), (1920, 1080)):
            page.set_viewport_size({"width": w, "height": hgt})
            for theme in ("light", "dark"):
                page.evaluate(f"() => {{ document.documentElement.dataset.theme = '{theme}'; }}")
                page.wait_for_timeout(200)
                page.screenshot(path=str(shots / f"iterations-{w}-{theme}.png"))
        page.evaluate("() => { delete document.documentElement.dataset.theme; }")
        page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{base}/")
    ready(page)
    print(f"ok iterations: {rows} rows for {api} versions; Enter on v29 shows it and focuses its step; Back returns")


def check_blocker_from_pages(page: Page, base: str) -> None:
    """A blocker line clicked on a phase page leaves the page, opens Checks and focuses the line's finding group."""
    seen = []
    for route in ("/#/brief", "/#/design"):
        page.goto(f"{base}{route}")
        page.wait_for_selector(".page-body:not([aria-busy])")
        page.click("#blocker-status")
        line = page.locator("#blocker-pop .blocker-line").first
        key = line.get_attribute("data-key")
        family, kind = key.split(":")[1:3]
        line.click()
        page.wait_for_selector(f"#check-{family}-{kind}.is-target", timeout=5000)
        page.wait_for_timeout(200)
        got = page.evaluate("""() => ({ focus: document.activeElement.id, page: !document.getElementById('page').hidden,
          main: !document.getElementById('main').hidden, tab: document.querySelector('#tab-checks').getAttribute('aria-selected'),
          hash: location.hash })""")
        if got["focus"] != f"check-{family}-{kind}" or got["page"] or not got["main"] or got["tab"] != "true":
            fail(f"blocker from {route}: {got}")
        seen.append(f"{route} -> {got['focus']}")
    page.goto(f"{base}/")
    ready(page)
    print("ok blocker from pages:", "; ".join(seen))


def check_pages(page: Page) -> None:
    for key, route, title in (
        ("phase:brief", "#/brief", "Brief"),
        ("phase:choose", "#/design", "Design"),
    ):
        page.click(f'[data-key="{key}"]')
        expect(page.locator("#page-title")).to_have_text(title)
        if not page.url.endswith(route):
            fail(f"page {title}: url {page.url}")
        expect(page.locator("#main")).to_be_hidden()
        page.keyboard.press("Escape")
        expect(page.locator("#page")).to_be_hidden()
        expect(page.locator("#main")).to_be_visible()
        if "#/" in page.url:
            fail(f"page {title}: Escape left the url at {page.url}")
        if page.evaluate("() => document.activeElement?.dataset?.key") != key:
            fail(f"page {title}: focus did not return to the phase link")
    print("ok pages: Brief and Design open from the band; Escape returns and focus goes back")


def check_keyboard(page: Page) -> None:
    """Tab through the workbench, then drive each new control from the keyboard alone."""
    page.evaluate("() => document.activeElement?.blur()")
    walk = []
    for _ in range(40):
        page.keyboard.press("Tab")
        walk.append(
            page.evaluate("""() => { const e = document.activeElement; const cs = getComputedStyle(e);
          const ring = cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) > 0;
          const inner = e.matches('.step') ? getComputedStyle(e.querySelector('.step-n')).outlineStyle !== 'none' : false;
          if (e === document.body) return 'page';
          const name = e.dataset.key || e.dataset.v || e.id || `${e.tagName.toLowerCase()}.${e.className}`;
          return `${name}${ring || inner ? '' : ' (NO RING)'}`; }""")
        )
    print("tab order:", " > ".join(walk))
    if any("NO RING" in w for w in walk):
        fail("keyboard: a focused control shows no focus ring")
    # Blocker: Enter opens the popover, Escape closes it.
    page.focus("#blocker-status")
    page.keyboard.press("Enter")
    expect(page.locator("#blocker-status")).to_have_attribute("aria-expanded", "true")
    page.keyboard.press("Escape")
    expect(page.locator("#blocker-status")).to_have_attribute("aria-expanded", "false")
    # Labels: L turns them off and on, and only while focus is in the viewer column (WCAG 2.1.4).
    page.focus("#tab-changes")
    page.keyboard.press("l")
    expect(page.locator("#labels-toggle")).to_have_attribute("aria-pressed", "true")
    page.focus("#labels-toggle")
    page.keyboard.press("l")
    expect(page.locator("#labels-toggle")).to_have_attribute("aria-pressed", "false")
    page.keyboard.press("l")
    expect(page.locator("#labels-toggle")).to_have_attribute("aria-pressed", "true")
    # Timeline: arrows move the shown version.
    page.focus('.step[aria-checked="true"]')
    before = page.eval_on_selector('.step[aria-checked="true"]', "e => e.dataset.v")
    page.keyboard.press("ArrowLeft")
    page.wait_for_function(
        f"() => document.querySelector('.step[aria-checked=\"true\"]').dataset.v !== '{before}'"
    )
    page.keyboard.press("End")
    ready(page)
    # Parts: Space on an eye hides a part, Shift+ArrowDown extends the selection, Escape clears it.
    page.focus("#tab-parts")
    page.keyboard.press("Enter")
    ready(page)
    eye = page.locator("button.vis-eye[data-vis]").first
    eye.focus()
    page.keyboard.press("Space")
    expect(eye).to_have_attribute("aria-pressed", "false")
    if "hide=" not in page.url:
        fail(f"keyboard: hiding a part didn't reach the URL ({page.url})")
    expect(page.locator("#vis-all")).to_have_attribute("aria-pressed", "mixed")
    page.keyboard.press("Space")
    expect(eye).to_have_attribute("aria-pressed", "true")
    first = page.locator("button.ref[data-key^='ref:']").first
    first.focus()
    page.keyboard.press("Enter")
    ready(page)
    page.locator("button.ref[data-key^='ref:']").first.focus()
    page.keyboard.press("Shift+ArrowDown")
    page.wait_for_function("() => document.querySelectorAll('li.row.is-selected').length === 2")
    page.keyboard.press("Escape")
    page.wait_for_function("() => !document.querySelector('li.row.is-selected')")
    print(
        "ok keyboard: focus ring on every stop; Enter, L, arrows, Space, Shift+ArrowDown and Escape each work"
    )


SELECTED = "async () => (await import('/js/state.js')).state.selected.join()"


def check_visibility_keeps_selection(page: Page, base: str) -> None:
    """Round 5: hiding or showing parts, by any control, changes visibility only, never the selection."""
    page.goto(f"{base}/#/")
    ready(page)
    page.click("#tab-parts")
    ready(page)
    a, b, c = (page.locator("li.part-row").nth(i).get_attribute("data-pn") for i in range(3))
    hidden = "async () => (await import('/js/state.js')).state.hidden.join()"

    def row(pn: str):  # noqa: ANN202 - playwright's Locator
        return page.locator(f'li.part-row[data-pn="{pn}"]')

    def assert_selection(want: set, what: str) -> None:
        got = set(filter(None, page.evaluate(SELECTED).split(",")))
        if got != want:
            fail(f"visibility: {what} changed the selection to {sorted(got)}, expected {sorted(want)}")

    for mode in ("single", "multi"):
        page.evaluate("async () => (await import('/js/state.js')).set({ selected: [], hidden: [] })")
        row(a).locator(".row-title").click()
        want = {a}
        if mode == "multi":
            row(b).locator(".row-title").click(modifiers=["Shift"])
            want = {a, b}
        assert_selection(want, "selecting")
        row(c).locator(".vis-eye").click()
        if page.evaluate(hidden) != c:
            fail(f"visibility: the eye should hide {c}")
        assert_selection(want, f"{mode}: hiding {c}")
        row(c).locator(".vis-eye").click()
        assert_selection(want, f"{mode}: showing {c}")
        row(a).locator(".vis-eye").click()  # a selected part's own eye leaves it selected
        assert_selection(want, f"{mode}: hiding selected {a}")
        page.locator("#vis-all").click()  # some hidden: shows all
        if page.evaluate(hidden):
            fail("visibility: the all-parts control should show every part")
        assert_selection(want, f"{mode}: show all parts")
        page.locator("#vis-all").click()  # none hidden: hides all
        assert_selection(want, f"{mode}: hide all parts")
        page.locator('[data-key="show-all"]').click()
        if page.evaluate(hidden):
            fail("visibility: the viewer's Show all should show every part")
        assert_selection(want, f"{mode}: the viewer's Show all")
    print(f"ok visibility: eye, all-parts and viewer Show all keep the selection ({a}, {b}) and never select {c}")


def part_points(page: Page) -> list:
    """Points on the canvas over two different parts, found by clicking a grid and reading the selection."""
    box = page.locator("#views canvas").first.bounding_box()
    seen: dict[str, tuple] = {}
    for gy in range(20, 85, 7):
        for gx in range(20, 85, 5):
            x, y = box["x"] + box["width"] * gx / 100, box["y"] + box["height"] * gy / 100
            page.mouse.click(x, y)
            page.wait_for_timeout(30)
            sel = page.evaluate(SELECTED)
            if sel and "," not in sel and sel not in seen:
                seen[sel] = (x, y)
            page.mouse.click(box["x"] + 4, box["y"] + 4)
            if len(seen) >= 2:
                return list(seen.items())
    fail(f"viewer: found fewer than two parts to click ({seen})")
    return []


def stack_point(page: Page) -> tuple:
    """A canvas point with at least two parts under it, found with the pick menu."""
    box = page.locator("#views canvas").first.bounding_box()
    for gy in range(30, 80, 4):
        for gx in range(30, 70, 4):
            x, y = box["x"] + box["width"] * gx / 100, box["y"] + box["height"] * gy / 100
            page.keyboard.down("Alt")
            page.mouse.click(x, y)
            page.keyboard.up("Alt")
            n = page.locator("#pick-menu .pick-item").count()
            page.keyboard.press("Escape")
            if n >= 2:
                return x, y, n
    fail("viewer: no point with two parts under it")
    return 0, 0, 0


def check_viewer(page: Page) -> None:
    """R23 and R24: click, Shift-click, click on empty space, the stack hint and the pick menu."""
    page.goto(page.url.split("#")[0].split("?")[0])
    ready(page)
    (a, pa), (b, pb) = part_points(page)
    page.mouse.click(*pa)
    page.keyboard.down("Shift")
    page.mouse.click(*pb)
    page.keyboard.up("Shift")
    got = set(page.evaluate(SELECTED).split(","))
    if got != {a, b}:
        fail(f"viewer: Shift-click should select {a} and {b}, got {got}")
    box = page.locator("#views canvas").first.bounding_box()
    page.mouse.click(box["x"] + 4, box["y"] + 4)
    if page.evaluate(SELECTED):
        fail("viewer: a click on empty space should clear the selection")
    sx, sy, n = stack_point(page)
    if page.locator("#pick-menu").count():
        fail("viewer: Escape should close the pick menu")
    page.mouse.click(box["x"] + 4, box["y"] + 4)
    page.mouse.click(sx, sy)
    first = page.evaluate(SELECTED)
    page.mouse.click(sx + 2, sy + 1)
    hint = page.evaluate(
        "() => { const h = document.getElementById('pick-hint'); return h && !h.hidden ? h.textContent : ''; }"
    )
    second = page.evaluate(SELECTED)
    if first == second or not hint.startswith(f"2 of {n}"):
        fail(f"viewer: a second click should step into the stack ({first} -> {second}, hint {hint!r})")
    print(
        f"ok viewer: click {a}, Shift-click {b} selects both; empty space clears; again on {first} gives "
        f"{second} ({hint!r}); Alt-click lists {n} parts"
    )


def check_designs(page: Page) -> int:
    """R29: every candidate the API holds is a card, with at most 3 key figures and no parameter dump."""
    api = page.evaluate("""async () => { const c = await (await fetch('/api/concepts.json')).json();
      const t = c.scoring.find((r) => r.criterion === 'total');
      return (c.handoff.variant ? 1 : 0) + (c.handoff.alternatives ?? []).length + Object.keys(t).length - 2; }""")
    cards = page.locator(".designs li.concept").count()
    most = page.evaluate(
        "() => Math.max(0, ...[...document.querySelectorAll('.designs .key-figures')].map((d) => d.querySelectorAll('dt').length))"
    )
    dump = page.locator(".option-params, .designs td.val").count()
    if cards != api or most > 3 or dump:
        fail(f"design: {cards} cards for {api} candidates, {most} key figures, {dump} parameter cells")
    return cards


DIGEST_JS = """() => { const out = []; const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) { const m = n.textContent.match(/[0-9a-f]{12,}/gi); if (m) out.push(`${n.parentElement.tagName}: ${m[0]}`); }
  for (const e of document.querySelectorAll('*')) for (const a of e.attributes) {
    if (['href', 'src', 'style', 'download'].includes(a.name)) continue;
    const m = a.value.match(/[0-9a-f]{12,}/gi); if (m) out.push(`${e.tagName}@${a.name}: ${m[0]}`); }
  for (const m of document.body.innerText.match(/\\b(sha-?256|digest|hash|input_sha256)\\b/gi) ?? []) out.push(`word: ${m}`);
  return out; }"""


def check_no_digests(page: Page, base: str) -> None:
    """R30: no hash, digest or basis id on any page or tab, in text or attributes: no run of 12 or more hex digits."""
    seen = []
    for route, tab in (
        ("/", "changes"),
        ("/", "checks"),
        ("/", "parts"),
        ("/", "files"),
        ("/#/brief", None),
        ("/#/design", None),
    ):
        page.goto(f"{base}{route}")
        if tab:
            ready(page)
            page.click(f"#tab-{tab}")
            ready(page)
        else:
            page.wait_for_selector(".page-body:not([aria-busy])")
            page.wait_for_timeout(300)
        hits = page.evaluate(DIGEST_JS)
        if hits:
            fail(f"digests on {route} {tab or ''}: {hits[:5]}")
        seen.append(tab or route)
    print(f"ok digests: no run of 12+ hex digits, and no sha256, digest or hash, on {', '.join(seen)}")


def check_invalidation(browser, base: str) -> None:  # noqa: ANN001 - playwright's Browser
    """R33: "Out of date" renders from a recorded flow.commitments[].invalidations and names the changed basis items.
    The record is the test project's with one commitment added in the browser, as product 1.2.0 records it."""
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    page = ctx.new_page()

    def flow(route):  # noqa: ANN001, ANN202 - playwright's Route
        body = route.fetch().json()
        body["commitments"] = [
            {
                "kind": "approach",
                "version": "v4",
                "decision": "DR-004",
                "basis": [{"item": "variant:chosen", "sha256": "0" * 64}],
                "invalidations": [{"observed_on": "v36", "changed": ["variant:chosen", "interface:IF-027"]}],
            }
        ]
        route.fulfill(json=body)

    page.route("**/api/flow.json", flow)
    page.goto(f"{base}/#/design")
    page.wait_for_selector(".page-body:not([aria-busy])")
    chip = page.locator(".chip-stale")
    band = page.locator(".stale-mark").count()
    if chip.count() != 1 or band != 1:
        fail(f"invalidation: {chip.count()} chips and {band} band marks for one invalidated commitment")
    chip.click()
    items = page.locator(".stale-list:not([hidden]) li").all_inner_texts()
    if items != ["The chosen variant", "Interface IF-027"]:
        fail(f"invalidation: the chip lists {items}")
    ctx.close()
    print(
        f"ok invalidation: one recorded invalidation gives one chip naming {', '.join(items)}; none without it"
    )


def check_r3(page: Page, base: str) -> None:
    """R11 handle, R12 eyes, R13 folds, R17 lightbox, R18 score, R19 chip, R22 full screen."""
    page.goto(f"{base}/")
    ready(page)
    handle = page.locator("#panel-handle")
    w0 = float(handle.get_attribute("aria-valuenow"))
    handle.focus()
    for _ in range(4):
        page.keyboard.press("ArrowLeft")
    w1 = float(handle.get_attribute("aria-valuenow"))
    kept = page.evaluate("() => localStorage.getItem('bh.panelShare')")
    if not (w1 > w0 and kept):
        fail(f"handle: ArrowLeft should widen the column and keep it ({w0} -> {w1}, kept {kept})")
    page.dblclick("#panel-handle")
    page.click("#tab-parts")
    ready(page)
    before = page.evaluate(SELECTED)
    page.click('[data-key^="fold:"] >> nth=0')
    page.click('[data-key^="fold:"] >> nth=1')
    page.wait_for_function("() => document.querySelectorAll('.part-detail').length === 2")
    if page.evaluate(SELECTED) != before:
        fail("parts: opening details changed the selection")
    page.click("li.part-row .row-title >> nth=2")
    if not page.evaluate(SELECTED) or page.locator(".part-detail").count() != 2:
        fail("parts: a row click should select without opening details")
    page.focus("#full-toggle")
    page.keyboard.press("f")
    page.wait_for_timeout(400)
    full = page.evaluate(
        "() => !!document.fullscreenElement && document.fullscreenElement.matches('.viewer-col')"
    )
    page.keyboard.press("f")
    page.wait_for_timeout(300)
    page.goto(f"{base}/#/design")
    page.wait_for_selector(".page-body:not([aria-busy])")
    # R33: the test project's record is legacy, with no commitments, so nothing is out of date.
    rows = page.locator(".chip-stale, .stale-mark").count()
    page.locator(".score-toggle").first.click()
    score_rows = page.locator(".score-table:not([hidden]) tbody tr").count()
    page.locator(".lightbox-open").first.click()
    expect(page.locator("#lightbox")).to_have_attribute("open", "")
    cap0 = page.locator("#lightbox-caption").inner_text()
    page.keyboard.press("ArrowRight")
    cap1 = page.locator("#lightbox-caption").inner_text()
    page.keyboard.press("Escape")
    back = page.evaluate("() => document.activeElement.classList.contains('lightbox-open')")
    if not (rows == 0 and score_rows >= 1 and cap0 != cap1 and back):
        fail(
            f"design: chip rows {rows}, score rows {score_rows}, captions {cap0!r}/{cap1!r}, focus back {back}"
        )
    cards = check_designs(page)
    print(
        f"ok r3: handle {w0}->{w1}px kept; two folds open, row click selects; full screen {full}; "
        f"no out-of-date chip; score {score_rows} criteria; lightbox steps and returns focus; {cards} design cards"
    )


def check_scaling(browser, base: str, shots: Path | None = None) -> None:  # noqa: ANN001 - playwright's Browser
    """R10, R31: the frame fills every window from 1280 to 2560 wide and 720 to 1080 tall; the canvas matches its
    pane and grows with the window, and the type grows with it."""
    ctx = browser.new_context(viewport={"width": 1280, "height": 720})
    page = ctx.new_page()
    page.goto(f"{base}/")
    ready(page)
    out = []
    prev = None
    for w, hgt in ((1280, 720), (1280, 1080), (1600, 1080), (1920, 1080), (2560, 1080), (1600, 900)):
        page.set_viewport_size({"width": w, "height": hgt})
        page.wait_for_timeout(500)
        m = page.evaluate("""() => { const c = document.querySelector('#views canvas'); const v = c.parentElement;
          const p = document.querySelector('.panel').getBoundingClientRect().width;
          return { app: Math.round(document.body.getBoundingClientRect().width), root: parseFloat(getComputedStyle(document.documentElement).fontSize),
            panel: Math.round(p), canvas: [c.width / devicePixelRatio, c.height / devicePixelRatio].map(Math.round),
            pane: [v.clientWidth, v.clientHeight], over: document.documentElement.scrollWidth - innerWidth,
            tall: (scrollTo(0, 1e5), scrollY), bottom: Math.round(document.querySelector(".timeline, #timeline")?.getBoundingClientRect().bottom ?? 0) - innerHeight }; }""")
        if (
            m["over"] > 0
            or m["tall"] > 0
            or m["bottom"] > 0
            or abs(m["canvas"][0] - m["pane"][0]) > 1
            or abs(m["canvas"][1] - m["pane"][1]) > 1
        ):
            fail(f"scaling {w}x{hgt}: {m}")
        if m["app"] != w:
            fail(f"scaling {w}x{hgt}: the app is {m['app']} px wide in a {w} px window")
        if hgt == 1080 and prev and (m["canvas"][0] <= prev["canvas"][0] or m["root"] < prev["root"]):
            fail(f"scaling {w}x{hgt}: canvas or type didn't grow ({prev} -> {m})")
        if hgt == 1080:
            prev = m
        if shots and (w, hgt) in ((1280, 1080), (1600, 1080), (1920, 1080), (2560, 1080)):
            page.screenshot(path=str(shots / f"scale-{w}.png"))
        out.append(
            f"{w}x{hgt} app {m['app']} root {m['root']:.1f}px panel {m['panel']} canvas {m['canvas'][0]}x{m['canvas'][1]}"
        )
    ctx.close()
    print("ok scaling:", "; ".join(out))


def shots_r3(browser, base: str, out: Path) -> None:  # noqa: ANN001 - playwright's Browser
    out.mkdir(parents=True, exist_ok=True)
    for w, hgt, scheme in ((1600, 900, "light"), (2560, 1440, "light"), (1600, 900, "dark")):
        ctx = browser.new_context(viewport={"width": w, "height": hgt}, color_scheme=scheme)
        page = ctx.new_page()
        page.goto(f"{base}/")
        ready(page)
        shoot(page, out, f"core-{w}-{scheme}")
        page.click("#tab-checks")
        ready(page)
        shoot(page, out, f"checks-{w}-{scheme}")
        ctx.close()
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    page = ctx.new_page()
    shots_workbench(page, base, out)
    shots_design(page, base, out)
    ctx.close()


def shots_workbench(page: Page, base: str, out: Path) -> None:
    page.goto(f"{base}/")
    ready(page)
    page.click("#tab-checks")
    ready(page)
    shoot(page, out, "checks-1280-light")
    page.locator("#panel-handle").focus()
    for _ in range(8):
        page.keyboard.press("ArrowLeft")
    page.wait_for_timeout(400)
    shoot(page, out, "panel-resized-1280")
    page.dblclick("#panel-handle")
    page.click("#tab-parts")
    ready(page)
    page.click('[data-key^="fold:"] >> nth=3')
    page.click('[data-key^="fold:"] >> nth=4')
    page.wait_for_timeout(400)
    page.locator('[data-key^="fold:"] >> nth=3').scroll_into_view_if_needed()
    shoot(page, out, "parts-folded-1280")
    page.locator(".panel").screenshot(path=str(out / "parts-folded-panel-1280.png"))
    page.click("#tab-changes")
    ready(page)
    sx, sy, _ = stack_point(page)
    pa = (sx, sy)
    page.keyboard.down("Alt")
    page.mouse.click(*pa)
    page.keyboard.up("Alt")
    page.locator("#pick-menu .pick-item >> nth=1").hover()
    page.wait_for_timeout(300)
    shoot(page, out, "pick-menu-1280")
    page.keyboard.press("Escape")
    page.mouse.click(*pa)
    page.mouse.click(pa[0] + 1, pa[1] + 1)
    page.wait_for_timeout(100)
    shoot(page, out, "pick-hint-1280")
    page.evaluate("() => document.querySelector('.viewer-col').requestFullscreen()")
    page.wait_for_timeout(800)
    shoot(page, out, "fullscreen-1280")
    page.evaluate("() => document.exitFullscreen()")


def shots_design(page: Page, base: str, out: Path) -> None:
    page.goto(f"{base}/#/design")
    page.wait_for_selector(".page-body:not([aria-busy])")
    page.wait_for_timeout(300)
    page.locator(".score-toggle").first.click()
    page.wait_for_timeout(200)
    page.locator(".concept").first.screenshot(path=str(out / "score-breakdown-1280.png"))
    shoot(page, out, "design-1280-light")
    page.locator(".lightbox-open").first.click()
    page.wait_for_timeout(500)
    shoot(page, out, "lightbox-fit-1280")
    page.keyboard.press("z")
    page.wait_for_timeout(300)
    shoot(page, out, "lightbox-actual-1280")


def check_width(page: Page, where: str) -> None:
    over = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
    if over > 0:
        fail(f"{where}: page is {over}px wider than the viewport")


def shoot(page: Page, out: Path, name: str) -> None:
    page.screenshot(path=str(out / f"{name}.png"))
    print(f"shot {out / name}.png")


def shots(browser, base: str, out: Path) -> None:  # noqa: ANN001 - playwright's Browser
    out.mkdir(parents=True, exist_ok=True)
    for width, scheme in ((1440, "light"), (1280, "light"), (1440, "dark")):
        ctx = browser.new_context(viewport={"width": width, "height": 900}, color_scheme=scheme)
        page = ctx.new_page()
        tag = f"{width}-{scheme}"
        page.goto(f"{base}/")
        ready(page)
        check_width(page, tag)
        shoot(page, out, f"core-{tag}")
        page.click("#blocker-status")
        shoot(page, out, f"blocker-open-{tag}")
        page.keyboard.press("Escape")
        page.locator(".band").screenshot(path=str(out / f"blocker-closed-{tag}.png"))
        page.locator("#callouts").screenshot(path=str(out / f"labels-{tag}.png"))
        page.locator(".panel").screenshot(path=str(out / f"changes-{tag}.png"))
        page.locator("#timeline").screenshot(path=str(out / f"versions-{tag}.png"))
        page.click("#tab-checks")
        ready(page)
        shoot(page, out, f"checks-{tag}")
        page.click("#tab-parts")
        ready(page)
        shoot(page, out, f"parts-{tag}")
        page.select_option("#base-select", "none")
        ready(page)
        page.click("#tab-changes")
        ready(page)
        shoot(page, out, f"no-comparison-{tag}")
        for route in ("brief", "design"):
            page.goto(f"{base}/#/{route}")
            page.wait_for_selector(".page-body:not([aria-busy])")
            page.wait_for_timeout(300)
            check_width(page, f"{route} {tag}")
            shoot(page, out, f"{route}-{tag}")
            page.evaluate(
                "() => { const p = document.getElementById('page'); p.scrollTop = p.scrollHeight; }"
            )
            shoot(page, out, f"{route}-end-{tag}")
        ctx.close()


def main() -> None:
    args = sys.argv[1:]
    out = None
    r3 = None
    if "--r3" in args:
        i = args.index("--r3")
        r3 = Path(args[i + 1]).expanduser()
        del args[i : i + 2]
    if "--shots" in args:
        i = args.index("--shots")
        out = Path(args[i + 1]).expanduser()
        del args[i : i + 2]
    base = (args[0] if args else "http://127.0.0.1:8766").rstrip("/")
    with sync_playwright() as pw:
        # The full Chromium build (not the headless shell) draws WebGL fast enough to screenshot the model.
        browser = pw.chromium.launch(channel="chromium")
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.goto(f"{base}/")
        ready(page)
        check_width(page, "1440")
        check_fonts(page)
        print("labels:", page.evaluate(LABEL_PROBE))
        check_blocker(page)
        check_pages(page)
        check_compare(page)
        check_keyboard(page)
        check_viewer(page)
        check_visibility_keeps_selection(page, base)
        check_r3(page, base)
        check_no_digests(page, base)
        check_blocker_from_pages(page, base)
        check_iterations(page, base, r3)
        check_invalidation(browser, base)
        check_scaling(browser, base, r3)
        page.goto(f"{base}/")
        ready(page)
        for tab in ("checks", "parts", "files"):
            page.click(f"#tab-{tab}")
            ready(page)
            check_fonts(page)
        page.goto(f"{base}/#/design")
        page.wait_for_selector(".page-body:not([aria-busy])")
        check_fonts(page)
        if out:
            shots(browser, base, out)
        if r3:
            shots_r3(browser, base, r3)
        browser.close()


if __name__ == "__main__":
    main()
