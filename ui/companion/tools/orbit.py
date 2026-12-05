# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0
"""Measure the part labels while the model turns (R25-R27).

Runs against a served companion (tools/serve.py) at --base. It
- drags a 360-degree mouse orbit over about 4 s, recording every frame each label's box, side and anchor;
- presses the camera pad's turn-left and turn-right buttons in pairs, counting labels that flip back and forth;
- with --crops DIR, saves 2x crops of a diagonal leader in light and dark as leader-aa-<tag>-<scheme>.png.

It prints, per label: side swaps, the largest frame-to-frame jump of the label box and of its anchor end, and
the re-picks the page reports (`#callouts[data-repicks]`, counted only while the camera moves).

    uv run -q --with playwright==1.65.2 python ui/companion/tools/orbit.py --tag after --crops DIR
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from playwright.sync_api import Page, sync_playwright  # pyright: ignore[reportMissingImports]  # uv run --with

RECORD = """() => {
  const out = [];
  window.__orbit = out;
  const layer = document.getElementById('callouts');
  const frame = () => {
    if (!window.__orbit) return;
    const boxes = [...layer.querySelectorAll('.callout')];
    const lines = [...layer.querySelectorAll('polyline.callout-line')];
    out.push(boxes.map((b, i) => {
      const m = (b.style.transform.match(/translate\\(([-\\d.]+)px, ([-\\d.]+)px\\)/) || []).slice(1).map(Number);
      const a = (lines[i]?.getAttribute('points') || '').split(' ')[0].split(',').map(Number);
      const l = lines[i];
      const rg = (l?.dataset.rigid || '').split(',').map(Number);
      return { pn: b.dataset.pn, x: m[0], y: m[1], right: b.classList.contains('right'), ax: a[0], ay: a[1],
               out: l?.dataset.out === 'true', rx: rg[0], ry: rg[1] };
    }));
    requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
}"""


def ready(page: Page) -> None:
    page.wait_for_selector(".callout-pn", timeout=30000)
    page.wait_for_function("() => !document.querySelector('#views[aria-busy]')", timeout=30000)
    page.wait_for_timeout(1200)


def summarise(frames: list) -> dict:
    per: dict[str, dict] = {}
    for prev, cur in zip(frames, frames[1:], strict=False):
        before = {e["pn"]: e for e in prev}
        for e in cur:
            p = before.get(e["pn"])
            if not p:
                continue
            s = per.setdefault(e["pn"], {"swaps": 0, "box": 0.0, "anchor": 0.0, "excess": 0.0, "edge": 0.0})
            s["swaps"] += p["right"] != e["right"]
            s["box"] = max(s["box"], abs(e["y"] - p["y"]) if p["right"] == e["right"] else 0.0)
            d = ((e["ax"] - p["ax"]) ** 2 + (e["ay"] - p["ay"]) ** 2) ** 0.5
            s["anchor"] = max(s["anchor"], d)
            if e["out"] and p["out"]:
                s["edge"] = max(s["edge"], d)
            elif not e["out"] and not p["out"] and None not in (e.get("ry"), p.get("ry")):
                # The drawn anchor's move less the stored point's own projected move: 0 when it is rigid.
                ex = (e["ax"] - p["ax"]) - (e["rx"] - p["rx"])
                ey = (e["ay"] - p["ay"]) - (e["ry"] - p["ry"])
                s["excess"] = max(s["excess"], (ex**2 + ey**2) ** 0.5)
    keys = ("swaps", "box", "anchor", "excess", "edge")
    return {k: {f: round(v[f], 1) for f in keys} for k, v in per.items()}


def orbit(page: Page) -> dict:
    box = page.locator("#views canvas").first.bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.evaluate("() => { const l = document.getElementById('callouts'); l.dataset.repicks = '0'; }")
    page.evaluate(RECORD)
    x0 = cx - box["height"] / 2
    page.mouse.move(x0, cy)
    page.mouse.down()
    # OrbitControls turns 2*pi per pane height of horizontal drag: 240 steps over about 4 s.
    steps = 240
    for i in range(1, steps + 1):
        page.mouse.move(x0 + box["height"] * i / steps, cy)
        page.wait_for_timeout(16)
    page.mouse.up()
    page.wait_for_timeout(900)
    frames = page.evaluate("() => { const f = window.__orbit; window.__orbit = null; return f; }")
    repicks = page.evaluate("() => document.getElementById('callouts').dataset.repicks")
    return {"frames": len(frames), "labels": summarise(frames), "repicks_in_motion": repicks}


def buttons(page: Page) -> dict:
    page.click("details.camera > summary")
    page.evaluate(RECORD)
    for _ in range(6):
        page.click('[data-key="cam:chevron-left"]')
        page.wait_for_timeout(500)
        page.click('[data-key="cam:chevron-right"]')
        page.wait_for_timeout(500)
    page.wait_for_timeout(500)
    frames = page.evaluate("() => { const f = window.__orbit; window.__orbit = null; return f; }")
    page.click("details.camera > summary")
    return {"frames": len(frames), "labels": summarise(frames)}


def crops(browser, base: str, out: Path, tag: str) -> None:  # noqa: ANN001 - playwright's Browser
    for scheme in ("light", "dark"):
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2, color_scheme=scheme)
        page = ctx.new_page()
        page.goto(f"{base}/")
        ready(page)
        pts = page.evaluate("""() => { const l = document.querySelector('polyline.callout-line');
          const r = document.getElementById('callouts').getBoundingClientRect();
          const p = l.getAttribute('points').split(' ').map((s) => s.split(',').map(Number));
          return { x: r.left + Math.min(p[0][0], p[1][0]), y: r.top + Math.min(p[0][1], p[1][1]),
                   w: Math.abs(p[0][0] - p[1][0]), h: Math.abs(p[0][1] - p[1][1]) }; }""")
        clip = {"x": pts["x"] - 8, "y": pts["y"] - 8, "width": min(360, pts["w"] + 16), "height": min(200, pts["h"] + 16)}
        page.screenshot(path=str(out / f"leader-aa-{tag}-{scheme}.png"), clip=clip, scale="device")
        print(f"shot {out}/leader-aa-{tag}-{scheme}.png")
        ctx.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8766")
    ap.add_argument("--tag", default="now")
    ap.add_argument("--crops", type=Path)
    ap.add_argument("--video", type=Path, help="directory for a capture of the orbit")
    args = ap.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chromium")
        opts: dict[str, object] = {"viewport": {"width": 1440, "height": 900}}
        if args.video:
            opts["record_video_dir"] = str(args.video)
            opts["record_video_size"] = {"width": 1440, "height": 900}
        ctx = browser.new_context(**opts)
        page = ctx.new_page()
        page.goto(f"{args.base}/")
        ready(page)
        result = {"tag": args.tag, "orbit": orbit(page), "buttons": buttons(page)}
        print(json.dumps(result))
        ctx.close()
        if args.crops:
            args.crops.mkdir(parents=True, exist_ok=True)
            crops(browser, args.base, args.crops, args.tag)
        browser.close()


if __name__ == "__main__":
    main()
