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
- the design-freeze blocker doesn't open and close again;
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
    toggle = page.locator('[data-key="blocker-toggle"]')
    expect(toggle).to_have_attribute("aria-expanded", "false")
    toggle.click()
    expect(page.locator('[data-key="blocker-toggle"]')).to_have_attribute("aria-expanded", "true")
    rows = page.locator("#blocker-table tbody tr").count()
    page.locator('[data-key="blocker-toggle"]').click()
    expect(page.locator('[data-key="blocker-toggle"]')).to_have_attribute("aria-expanded", "false")
    expect(page.locator("#blocker-table")).to_be_hidden()
    print(f"ok blocker: opens to {rows} rows and closes again")


def check_pages(page: Page) -> None:
    for key, route, title in (
        ("phase:brief", "#/brief", "Brief"),
        ("phase:choose", "#/design", "Choose a design"),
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
    print("ok pages: Brief and Choose a design open from the band; Escape returns and focus goes back")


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
    # Blocker: Enter opens and closes it.
    page.focus('[data-key="blocker-toggle"]')
    page.keyboard.press("Enter")
    expect(page.locator('[data-key="blocker-toggle"]')).to_have_attribute("aria-expanded", "true")
    page.keyboard.press("Enter")
    expect(page.locator('[data-key="blocker-toggle"]')).to_have_attribute("aria-expanded", "false")
    # Labels: L turns them off and on.
    page.focus("#tab-changes")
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
    # Parts: Space hides a part, Shift+ArrowDown extends the selection, Escape clears it.
    page.focus("#tab-parts")
    page.keyboard.press("Enter")
    ready(page)
    box = page.locator("input.vis-box").first
    box.focus()
    page.keyboard.press("Space")
    expect(box).not_to_be_checked()
    if "hide=" not in page.url:
        fail(f"keyboard: hiding a part didn't reach the URL ({page.url})")
    page.keyboard.press("Space")
    expect(box).to_be_checked()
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
        page.click('[data-key="blocker-toggle"]')
        shoot(page, out, f"blocker-open-{tag}")
        page.click('[data-key="blocker-toggle"]')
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
        for tab in ("checks", "parts", "files"):
            page.click(f"#tab-{tab}")
            ready(page)
            check_fonts(page)
        page.goto(f"{base}/#/design")
        page.wait_for_selector(".page-body:not([aria-busy])")
        check_fonts(page)
        if out:
            shots(browser, base, out)
        browser.close()


if __name__ == "__main__":
    main()
