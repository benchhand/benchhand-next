// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// One store for the page. Every view reads it and asks for changes through `set`; subscribers get the patch.
// View choices that outlive the page: part labels and the selection colour (localStorage), the compare
// (the query) and the hidden parts (the hash, so a shared link opens the same view).
//
// A part has three separate states: selected (drives the panel, painted in the selection colour when that is
// on), hidden (left out of the model and its labels, whatever the selection), and its change tint.

const listeners = new Set();
const LABELS_KEY = "bh.labels";
const SELECT_KEY = "bh.selectColour";

function stored(key) {
  try { return localStorage.getItem(key) !== "off"; } catch { return true; }
}
function store(key, on) {
  try { localStorage.setItem(key, on ? "on" : "off"); } catch { /* private mode: the choice lasts the session */ }
}

/** `#hide=GHA-0001,GHA-0002`: the parts the view hides. */
export function readHidden() {
  const v = new URLSearchParams(location.hash.slice(1)).get("hide");
  return v ? v.split(",").filter(Boolean) : [];
}
function writeHidden() {
  const params = new URLSearchParams(location.hash.slice(1));
  if (state.hidden.length) params.set("hide", state.hidden.join(","));
  else params.delete("hide");
  const hash = params.toString().replaceAll("%2C", ",");
  const url = `${location.pathname}${location.search}${hash ? `#${hash}` : ""}`;
  if (url !== `${location.pathname}${location.search}${location.hash}`) history.replaceState(null, "", url);
}

export const state = {
  version: null,      // label of the shown version
  base: null,         // label of the version it is compared with; null with no comparison
  noCompare: false,   // the owner chose No comparison: moving between versions keeps it off
  mode: "single",     // single | overlay | side
  tab: "changes",     // changes | checks | parts | files, or a phase's content: brief | choose
  selected: [],       // part numbers, in the order they were selected
  hidden: readHidden(), // part numbers left out of the model
  selectColour: stored(SELECT_KEY), // paint selected parts in the selection colour
  labels: stored(LABELS_KEY), // part labels on the model
  pending: null,      // {version, percent, step} while the agent builds
  ready: null,        // a released version the owner has not moved to yet
  follow: true,       // move to each new version as it is released
  connection: "connecting",
};

export function set(patch) {
  Object.assign(state, patch);
  if ("labels" in patch) store(LABELS_KEY, patch.labels);
  if ("selectColour" in patch) store(SELECT_KEY, patch.selectColour);
  if ("hidden" in patch) writeHidden();
  if ("base" in patch || "noCompare" in patch) writeCompare();
  for (const fn of listeners) fn(state, patch);
}
export function subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); }

export const isSelected = (pn) => state.selected.includes(pn);
export const isHidden = (pn) => state.hidden.includes(pn);

/**
 * The selection after picking `pn`. A plain pick selects that part alone, or clears it when it was the only one
 * selected; an added pick (Shift, Cmd or Ctrl) adds the part or takes it out.
 */
export function picked(pn, add) {
  if (add) return isSelected(pn) ? state.selected.filter((x) => x !== pn) : [...state.selected, pn];
  return state.selected.length === 1 && state.selected[0] === pn ? [] : [pn];
}

/** The hidden list with `pns` shown (`show` true) or hidden. */
export function withVisibility(pns, show) {
  const set_ = new Set(state.hidden);
  for (const pn of pns) { if (show) set_.delete(pn); else set_.add(pn); }
  return [...set_];
}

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
