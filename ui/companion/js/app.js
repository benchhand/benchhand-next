// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// Boot: read the record, draw the band, the model, the timeline and the record column, then follow the live
// stream. A released version moves the view when the owner is watching the newest model; otherwise the band
// offers it and the view stays where the owner put it.

import { copy } from "./copy.js";
import { connect, onConnection, onEvent, replayTarget } from "./api.js";
import { h, fill, errorState, announce } from "./dom.js";
import { state, set, subscribe, readCompare } from "./state.js";
import { loadRecord, withModel, byLabel, previousModel } from "./record.js";
import { initBand } from "./band.js";
import { initViewer, drawViewer } from "./viewer.js";
import { initTimeline, show } from "./timeline.js";
import { initPanel } from "./panel.js";
import { initPage } from "./page.js";
import { initLayout } from "./layout.js";
import { loadStyle } from "./style.js";

let held = [];
const DEBUG = new URLSearchParams(location.search).has("debug");

function follow(rec) {
  onEvent((e) => {
    if (DEBUG) {
      window.__bhEvents = window.__bhEvents ?? [];
      window.__bhEvents.push([Math.round(performance.now()), e.type, e.data.version ?? "", state.version]);
    }
    const d = e.data;
    if (e.type === "build.started") { set({ pending: { version: d.version, percent: 0 } }); announce(copy.live.announceBuild(d.version)); }
    else if (e.type === "build.progress" && state.pending) set({ pending: { ...state.pending, percent: d.percent, step: d.step } });
    else if (e.type === "glb.released") release(rec, d.version);
    else if (e.type === "job.finished" && d.kind === "check") {
      announce(copy.live.checkDone(copy.checks.families[d.family] ?? d.family, d.version, copy.checks.outcome[d.result === "unknown" ? "unknown" : d.result] ?? d.result));
    }
  });
}

function release(rec, label) {
  const v = held.find((x) => x.label === label);
  if (v) { rec.versions.push(v); held = held.filter((x) => x !== v); }
  rec.latest = label;
  set({ pending: null, versions: true });
  if (state.follow) {
    show(label);
    announce(copy.live.announceRelease(label));
  } else set({ ready: label });
}

async function boot() {
  await loadStyle();
  const rec = await loadRecord();
  document.getElementById("skip").textContent = copy.skip;
  document.querySelector(".panel").setAttribute("aria-label", copy.tabs.label);
  // The replay builds a version the record already holds: start from the record as it stood before it.
  const target = await replayTarget();
  if (target) {
    const n = byLabel(rec, target).number;
    held = rec.versions.filter((v) => v.number >= n);
    rec.versions = rec.versions.filter((v) => v.number < n);
    rec.latest = rec.versions.at(-1).label;
  }
  const start = withModel(rec).at(-1) ?? rec.versions.at(-1);
  // `?compare=none` or `?compare=v33` from the URL; otherwise the closest earlier version with a model.
  const asked = readCompare();
  const askedBase = asked.base && byLabel(rec, asked.base) && byLabel(rec, asked.base).number < start.number ? asked.base : null;
  Object.assign(state, {
    version: start.label,
    noCompare: !!asked.noCompare,
    base: asked.noCompare ? null : askedBase ?? previousModel(rec, start)?.label ?? null,
  });
  initBand(rec);
  initViewer(rec);
  initTimeline(rec);
  initPanel(rec);
  initPage(rec);
  initLayout();
  drawViewer(true);
  onConnection((c) => set({ connection: c }));
  follow(rec);
  subscribe((_s, patch) => {
    if (patch.follow && state.ready) { const r = state.ready; set({ ready: null }); show(r); }
  });
  connect();
}

boot().catch((err) => {
  fill(document.getElementById("main"), h("div.boot-error", {}, errorState(copy.load.record, err.message, () => location.reload())));
});
