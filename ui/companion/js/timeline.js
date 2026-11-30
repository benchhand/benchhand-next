// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The version timeline under the model: one step per version, v1 to the latest. A step shows the version
// number, whether it has a 3D model, its worst check result and any approval recorded on it. Choosing a step
// shows that version and compares it with the version before it that has a model. The steps are one radio
// group: Tab enters at the shown version, the arrow keys move, Home and End jump. Narrow screens get a slider.

import { copy } from "./copy.js";
import { h, fill, iconButton, keepFocus } from "./dom.js";
import { state, set, subscribe } from "./state.js";
import { byLabel, previousModel, worstResult } from "./record.js";

let rec = null;
const host = () => document.getElementById("timeline");

const RESULT_WORD = { fail: copy.status.fail, warn: copy.status.warn, pass: copy.status.pass, nodata: copy.status.nodata };

/** Show a version, compared with the version before it that has a model. */
export function show(label) {
  const v = byLabel(rec, label);
  if (!v) return;
  set({ version: label, base: previousModel(rec, v)?.label ?? null, selected: null });
}

function stepName(v) {
  const bits = [v.glb ? copy.timeline.model : copy.timeline.noModel, RESULT_WORD[worstResult(v)]];
  for (const g of v.gate_events.filter((e) => e.state === "approved")) bits.push(copy.timeline.gate(g.gate, g.state, g.decision));
  if (v.label === state.base) bits.push(copy.timeline.base);
  return copy.timeline.stepName(v.label, bits);
}

function step(v) {
  const shown = v.label === state.version;
  const approved = v.gate_events.some((e) => e.state === "approved");
  return h(`button.step.result-${worstResult(v)}${v.glb ? ".has-model" : ""}${v.label === state.base ? ".is-base" : ""}${approved ? ".has-gate" : ""}`, {
    type: "button", role: "radio", "aria-checked": String(shown), tabindex: shown ? "0" : "-1",
    "aria-label": stepName(v), title: stepName(v), dataset: { v: v.label },
    onClick: () => show(v.label),
  }, h("span.step-model", { "aria-hidden": "true" }), h("span.step-n", { "aria-hidden": "true" }, String(v.number)),
  h("span.step-result", { "aria-hidden": "true" }));
}

function pendingStep() {
  if (!state.pending) return null;
  return h("span.step.is-pending", { role: "img", "aria-label": copy.timeline.building(state.pending.version), title: copy.timeline.building(state.pending.version),
    style: { "--progress": `${state.pending.percent ?? 0}%` } },
  h("span.step-model", { "aria-hidden": "true" }), h("span.step-n", { "aria-hidden": "true" }, state.pending.version.replace(/^v/, "")),
  h("span.step-result", { "aria-hidden": "true" }));
}

function onKey(e) {
  const list = rec.versions;
  const i = list.findIndex((v) => v.label === state.version);
  const to = { ArrowLeft: i - 1, ArrowUp: i - 1, ArrowRight: i + 1, ArrowDown: i + 1, Home: 0, End: list.length - 1 }[e.key];
  if (to === undefined) return;
  e.preventDefault();
  const next = list[Math.max(0, Math.min(list.length - 1, to))];
  show(next.label);
  requestAnimationFrame(() => host().querySelector(`[data-v="${next.label}"]`)?.focus());
}

export function drawTimeline() {
  const list = rec.versions;
  const i = list.findIndex((v) => v.label === state.version);
  const latest = list.at(-1);
  // Ends use aria-disabled, so a focused button keeps focus when it reaches the first or last version.
  const go = (j) => () => { if (list[j]) show(list[j].label); };
  keepFocus(host(), () => fill(host(),
    h("h2.visually-hidden", { id: "timeline-label" }, copy.timeline.label),
    h("div.timeline-nav", {},
      iconButton("chevron-left", copy.timeline.prev, { "data-key": "prev", "aria-disabled": i <= 0 ? "true" : null, onClick: go(i - 1) }),
      h("label.scrub", {}, h("span.visually-hidden", {}, copy.timeline.scrub),
        h("input", { type: "range", "data-key": "scrub", min: "0", max: String(list.length - 1), value: String(i), "aria-valuetext": list[i].label,
          onInput: (e) => show(list[Number(e.target.value)].label) })),
      h("span.scrub-value", { "aria-hidden": "true" }, list[i].label),
      iconButton("chevron-right", copy.timeline.next, { "data-key": "next", "aria-disabled": i >= list.length - 1 ? "true" : null, onClick: go(i + 1) }),
      h("button.btn.btn-quiet", { type: "button", "data-key": "latest", "aria-disabled": state.version === latest.label ? "true" : null, onClick: go(list.length - 1) }, copy.timeline.latest)),
    h("div.steps", { role: "radiogroup", "aria-labelledby": "timeline-label", onKeydown: onKey }, list.map(step), pendingStep())));
}

export function initTimeline(record) {
  rec = record;
  subscribe((_s, patch) => {
    if ("version" in patch || "base" in patch || "pending" in patch || "versions" in patch) drawTimeline();
  });
  drawTimeline();
}
