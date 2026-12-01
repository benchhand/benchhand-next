import sys

from playwright.sync_api import sync_playwright  # pyright: ignore[reportMissingImports]

# The model's mid-tone against the viewer background: the median luminance of canvas pixels that differ from the
# background, inside the product's own parts (the ghosted customer equipment is translucent and excluded by hiding).
JS = """async () => {
  const { set } = await import('/js/state.js');
  set({ hidden: ['GHA-0902', 'GHA-0903', 'GHA-0901'] });
  await new Promise((r) => setTimeout(r, 600));
  const c = document.querySelector('#views canvas');
  const g = document.createElement('canvas'); g.width = c.width; g.height = c.height;
  const x = g.getContext('2d');
  const bg = getComputedStyle(document.querySelector('.viewer')).backgroundColor.match(/[\\d.]+/g).map(Number);
  x.fillStyle = `rgb(${bg[0]},${bg[1]},${bg[2]})`; x.fillRect(0, 0, g.width, g.height);
  x.drawImage(c, 0, 0);
  const d = x.getImageData(0, 0, g.width, g.height).data;
  const lin = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
  const L = (r, gg, b) => 0.2126 * lin(r) + 0.7152 * lin(gg) + 0.0722 * lin(b);
  const lb = L(...bg);
  const ls = [];
  for (let i = 0; i < d.length; i += 16) {
    if (Math.abs(d[i] - bg[0]) + Math.abs(d[i + 1] - bg[1]) + Math.abs(d[i + 2] - bg[2]) < 12) continue;
    if (d[i] > d[i + 1] + 40) continue; // the red change paint
    ls.push(L(d[i], d[i + 1], d[i + 2]));
  }
  ls.sort((a, b) => a - b);
  const mid = ls[Math.floor(ls.length / 2)];
  const ratio = (a, b) => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
  return { bg: bg.slice(0, 3), samples: ls.length, mid: +mid.toFixed(3), contrast: +ratio(mid, lb).toFixed(2),
           p25: +ratio(ls[Math.floor(ls.length / 4)], lb).toFixed(2) };
}"""

with sync_playwright() as pw:
    b = pw.chromium.launch(channel="chromium")
    for scheme in [a for a in sys.argv[1:] if a in ("dark", "light")] or ["dark", "light"]:
        p = b.new_page(viewport={"width": 1600, "height": 900}, color_scheme=scheme)
        p.goto("http://127.0.0.1:8766/?compare=none")
        p.wait_for_function("() => !document.querySelector('#views[aria-busy]')", timeout=30000)
        p.wait_for_timeout(1500)
        print(scheme, p.evaluate(JS))
        if len(sys.argv) > 2:
            p.screenshot(path=f"{sys.argv[-1]}/viewer-contrast-1600-{scheme}.png")
        p.close()
    b.close()
