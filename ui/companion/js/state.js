// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// One store for the page. Every view reads it and asks for changes through `set`; subscribers get the patch.

const listeners = new Set();

export const state = {
  version: null,      // label of the shown version
  base: null,         // label of the version it is compared with
  mode: "single",     // single | overlay | side
  tab: "changes",     // changes | checks | parts | files
  selected: null,     // a part number
  pending: null,      // {version, percent, step} while the agent builds
  ready: null,        // a released version the owner has not moved to yet
  follow: true,       // move to each new version as it is released
  connection: "connecting",
};

export function set(patch) {
  Object.assign(state, patch);
  for (const fn of listeners) fn(state, patch);
}
export function subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); }
