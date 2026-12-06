// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The page's style. Kit (a model-kit instruction sheet) is the page's own style: its tokens are tokens.css and
// its signature is css/styles/kit.css. `?style=contact` and `?style=cad` keep the two earlier samples: each lays
// an alternative token file and a small style sheet over tokens.css and app.css. Layout, data and copy stay the
// same. Boot waits for the sheets so the model's paint reads the style's colours from the first frame.

const SAMPLES = new Set(["contact", "cad"]);

function sheet(href) {
  return new Promise((resolve) => {
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = href;
    link.addEventListener("load", resolve);
    link.addEventListener("error", resolve);
    document.head.append(link);
  });
}

export function loadStyle() {
  const params = new URLSearchParams(location.search);
  // `?theme=dark` or `?theme=light` opens the page in that theme, as the band's switch would.
  const theme = params.get("theme");
  if (theme === "dark" || theme === "light") document.documentElement.dataset.theme = theme;
  const asked = params.get("style");
  const name = SAMPLES.has(asked) ? asked : "kit";
  document.documentElement.dataset.style = name;
  if (name === "kit") return sheet("css/styles/kit.css");
  return Promise.all([sheet(`css/styles/${name}.tokens.css`), sheet(`css/styles/${name}.css`)]);
}
