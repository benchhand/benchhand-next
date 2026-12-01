// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// One store for the page. Every view reads it and asks for changes through `set`; subscribers get the patch.
// Two view choices outlive the page: part labels on or off (localStorage) and the compare (the URL).

const listeners = new Set();
const LABELS_KEY = "bh.labels";

function storedLabels() {
  try { return localStorage.getItem(LABELS_KEY) !== "off"; } catch { return true; }
}

export const state = {
  version: null,      // label of the shown version
  base: null,         // label of the version it is compared with; null with no comparison
  noCompare: false,   // the owner chose No comparison: moving between versions keeps it off
  mode: "single",     // single | overlay | side
  tab: "changes",     // changes | checks | parts | files, or a phase's content: brief | choose
  selected: null,     // a part number
  labels: storedLabels(), // part labels on the model
  pending: null,      // {version, percent, step} while the agent builds
  ready: null,        // a released version the owner has not moved to yet
  follow: true,       // move to each new version as it is released
  connection: "connecting",
};

export function set(patch) {
  Object.assign(state, patch);
  if ("labels" in patch) {
    try { localStorage.setItem(LABELS_KEY, patch.labels ? "on" : "off"); } catch { /* private mode: the choice lasts the session */ }
  }
  if ("base" in patch || "noCompare" in patch) writeCompare();
  for (const fn of listeners) fn(state, patch);
}
export function subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); }

/** `?compare=none` or `?compare=v33`: the compare the page opens with. */
export function readCompare() {
  const v = new URLSearchParams(location.search).get("compare");
  if (v === "none") return { noCompare: true };
  return v ? { base: v } : {};
}

function writeCompare() {
  const url = new URL(location.href);
  if (state.noCompare) url.searchParams.set("compare", "none");
  else if (state.base) url.searchParams.set("compare", state.base);
  else url.searchParams.delete("compare");
  if (url.href !== location.href) history.replaceState(null, "", url);
}
