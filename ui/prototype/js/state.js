// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// One selection for the whole page: the 3D view, the assembly tree, the record tables and the inspector
// read and write the same {kind, id}. Also the version being viewed and the compare version.

const subs = new Set();
export const state = {
  selection: null, // {kind: "part" | "interface" | "requirement" | "decision", id}
  version: null, // the version the page shows, "v36"
  compare: null, // the version compared against, or null; History sets it
  mode: "overlay", // "overlay" | "side": how the viewer draws a compare
  theme: "light",
};

/** How the stage rail groups the 13 stages: "phases" shows the four working phases of GET /api/flow `phases`
 * (proposed) as headings with the stages under them; "stages" shows the flat list of 13. */
export const RAIL_GROUPING = "phases";

export function set(patch) {
  Object.assign(state, patch);
  for (const fn of subs) fn(state, patch);
}
export function subscribe(fn) {
  subs.add(fn);
  return () => subs.delete(fn);
}
export const select = (kind, id) => set({ selection: kind && id ? { kind, id } : null });
export const isSelected = (kind, id) => state.selection?.kind === kind && state.selection?.id === id;
