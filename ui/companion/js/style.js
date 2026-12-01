// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// A visual style sample, chosen with `?style=kit|contact|cad`. Each style is an alternative token file plus a
// small style sheet under css/styles/, laid over tokens.css and app.css. Layout, data and copy stay the same.
// Boot waits for the sheets so the model's paint reads the style's colours from the first frame.

const STYLES = new Set(["kit", "contact", "cad"]);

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
  const name = new URLSearchParams(location.search).get("style");
  if (!STYLES.has(name)) return Promise.resolve();
  document.documentElement.dataset.style = name;
  return Promise.all([sheet(`css/styles/${name}.tokens.css`), sheet(`css/styles/${name}.css`)]);
}
