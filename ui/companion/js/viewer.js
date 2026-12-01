// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The model: the shown version's GLB, drawn by the prototype's three.js Stage (ui/prototype/js/viewer3d.js),
// with the change from the compared version painted on it. Overlay adds the compared version's removed parts;
// side by side draws both on one camera. No comparison shows the version alone, untinted. The open tab decides
// the paint: Checks paints parts with findings, and otherwise the compare paints changed parts. Selected parts
// take the selection colour on every tab unless that is turned off, and the other parts keep their change
// tint. Hidden parts are left out of every pane and its labels. Part labels (labels.js) follow the compare on
// every tab but Checks.

import { copy } from "./copy.js";
import { h, fill, icon, iconButton, emptyState, errorState, keepFocus } from "./dom.js";
import { state, set, subscribe, isSelected, isHidden } from "./state.js";
import { bindPicking } from "./pick.js";
import { byLabel, nearestModel, changesBetween, findingMarks, referenceParts } from "./record.js";
import { setLabels, clearLabels, placeLabels, cameraMoving } from "./labels.js";

let three = null;
let stage = null;
let rec = null;
let changes = new Map();   // PN -> {change, params}
let marks = new Map();     // PN -> fail | warn
let reference = new Set();
let loadedKey = "";
let lastSide = false;
let labelled = false;
let prevSelected = [];
const host = () => document.getElementById("viewer");

const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const paintColours = () => ({
  changed: cssVar("--color-changed"), added: cssVar("--color-added"), removed: cssVar("--color-removed"),
  ghost: cssVar("--color-ghost"), select: cssVar("--color-select"), fail: cssVar("--color-fail"), warn: cssVar("--color-warn"),
});

/** The paint for one part, in one view (0 is the compared version in side by side). */
function look(viewIndex, side) {
  const c = paintColours();
  const own = ownPaint(viewIndex, side, c);
  const marking = state.selectColour && state.selected.length > 0;
  return (pn) => {
    if (isHidden(pn)) return { visible: false };
    if (preview === pn) return { color: c.select, emissive: c.select, glow: 0.45 };
    if (marking && isSelected(pn)) return { color: c.select, emissive: c.select, glow: 0.3 };
    const paint = own(pn);
    return marking && !paint ? { color: c.ghost, opacity: 0.35 } : paint;
  };
}

/** A part's paint from the open tab and the compare alone, whatever the selection. */
function ownPaint(viewIndex, side, c) {
  return (pn) => {
    if (reference.has(pn)) return { color: c.ghost, opacity: 0.25 };
    if (state.tab === "checks") return marks.has(pn) ? { color: c[marks.get(pn)] } : { dim: c.ghost };
    if (!state.base) return null;
    const ch = changes.get(pn)?.change;
    if (ch) {
      if (side && viewIndex === 0 && ch === "added") return { color: c.ghost, opacity: 0.2 };
      return { color: c[ch], opacity: ch === "removed" ? 0.5 : 1 };
    }
    return state.mode === "single" ? null : { color: c.ghost, opacity: 0.45 };
  };
}

const labelsWanted = () => state.labels && !!state.base && state.tab !== "checks" && changes.size > 0;

/** Build or drop the part labels for the current compare. */
function refreshLabels() {
  const ready = stage?.views.length && stage.views.every((v) => v.root);
  labelled = !!(ready && labelsWanted());
  if (labelled) setLabels(three, stage.views, [...changes.values()], state.mode === "side" && stage.views.length > 1);
  else clearLabels();
}

/** The lights for the theme: on the dark viewer the model gets a brighter key and fill and a rim light from
 * behind, so its mid-tone holds at least 3:1 against the background (tools/model_contrast.py measures it). */
const LIGHTS = { light: { hemi: 2.2, key: 1.6, rim: 0 }, dark: { hemi: 3.6, key: 3.0, rim: 1.4 } };
function applyLights(view) {
  const { THREE } = three;
  const dark = document.documentElement.dataset.theme === "dark"
    || (document.documentElement.dataset.theme !== "light" && matchMedia("(prefers-color-scheme: dark)").matches);
  const set_ = LIGHTS[dark ? "dark" : "light"];
  let rim = view.scene.getObjectByName("rim");
  if (!rim) {
    rim = new THREE.DirectionalLight(0xffffff, 0);
    rim.name = "rim";
    rim.position.set(-1.2, 0.8, -1.6);
    view.scene.add(rim);
  }
  for (const o of view.scene.children) {
    if (o.isHemisphereLight) o.intensity = set_.hemi;
    else if (o.isDirectionalLight && o !== rim) o.intensity = set_.key;
  }
  rim.intensity = set_.rim;
}

function repaint() {
  const side = state.mode === "side" && stage?.views.length > 1;
  if (three) for (const v of stage?.views ?? []) applyLights(v);
  for (const [i, v] of (stage?.views ?? []).entries()) v.paint(look(i, side));
  drawLegend();
  refreshLabels();
  drawViewControls();
}

function drawLegend() {
  const el = document.getElementById("legend");
  if (!el) return;
  const swatch = (kind, words) => h(`span.swatch.swatch-${kind}`, {}, h("span.chip", { "aria-hidden": "true" }), words);
  const p = copy.viewer.paint;
  let items = [];
  if (state.tab === "checks") items = marks.size ? [swatch("fail", p.fail), swatch("warn", p.warn)] : [];
  else if (state.base) {
    const kinds = new Set([...changes.entries()].filter(([pn]) => !isHidden(pn)).map(([, c]) => c.change));
    items = ["changed", "added", "removed"].filter((k) => kinds.has(k)).map((k) => swatch(k, p[k]));
  }
  if (state.selectColour && state.selected.length) items.unshift(swatch("select", p.select));
  fill(el, items);
}

function cameraPad() {
  const cam = (name, label, fn) => iconButton(name, label, { "data-key": `cam:${name}`, onClick: () => stage && fn(stage) });
  return h("details.camera", {},
    h("summary.btn.btn-icon", { "aria-label": copy.viewer.camera, title: copy.viewer.camera }, icon("move-3d")),
    h("div.camera-pad", { role: "group", "aria-label": copy.viewer.camera },
      h("span.pad-label", { "aria-hidden": "true" }, copy.viewer.padRows.turn),
      cam("chevron-left", copy.viewer.orbit.left, (s) => s.orbit(-1, 0)),
      cam("chevron-right", copy.viewer.orbit.right, (s) => s.orbit(1, 0)),
      cam("chevron-up", copy.viewer.orbit.up, (s) => s.orbit(0, 1)),
      cam("chevron-down", copy.viewer.orbit.down, (s) => s.orbit(0, -1)),
      h("span.pad-label", { "aria-hidden": "true" }, copy.viewer.padRows.pan),
      cam("move-left", copy.viewer.pan.left, (s) => s.pan(-1, 0)),
      cam("move-right", copy.viewer.pan.right, (s) => s.pan(1, 0)),
      cam("move-up", copy.viewer.pan.up, (s) => s.pan(0, 1)),
      cam("move-down", copy.viewer.pan.down, (s) => s.pan(0, -1)),
      h("span.pad-label", { "aria-hidden": "true" }, copy.viewer.padRows.zoom),
      cam("zoom-in", copy.viewer.zoomIn, (s) => s.zoom(1)),
      cam("zoom-out", copy.viewer.zoomOut, (s) => s.zoom(-1))));
}

function modeControl(hasBase) {
  const m = copy.viewer.modes;
  const opt = (value, name) => h("button.seg", {
    type: "button", "data-key": `mode:${value}`, "aria-pressed": String(state.mode === value || (!hasBase && value === "single")),
    disabled: !hasBase && value !== "single", onClick: () => set({ mode: value }) }, icon(name), h("span", {}, m[value]));
  return h("div.segmented", { role: "group", "aria-label": m.label },
    opt("single", "box"), opt("overlay", "layers-2"), opt("side", "columns-2"));
}

/** Part labels on or off: a labelled, pressed toggle with the L shortcut, remembered in localStorage. */
function labelsToggle() {
  const off = !state.base;
  return h("button.btn.view-toggle", { type: "button", id: "labels-toggle", "data-key": "labels",
    "aria-pressed": String(state.labels), "aria-keyshortcuts": "L", title: copy.viewer.labelsTip, disabled: off,
    onClick: () => set({ labels: !state.labels }) }, icon("tag"), h("span", {}, copy.viewer.labelsShort));
}
/** The selection colour on or off, remembered in localStorage. Off, a selection shows in the panel only. */
function selectToggle() {
  return h("button.btn.view-toggle", { type: "button", id: "select-toggle", "data-key": "select-colour",
    "aria-pressed": String(state.selectColour), title: copy.viewer.selectColourTip,
    onClick: () => set({ selectColour: !state.selectColour }) }, icon("highlighter"), h("span", {}, copy.viewer.selectShort));
}
/** The viewer full screen, with the F shortcut; Escape leaves it. Labels and view controls come along. */
function fullToggle() {
  const on = !!document.fullscreenElement;
  const words = on ? copy.viewer.fullOff : copy.viewer.fullOn;
  return h("button.btn.btn-icon", { type: "button", id: "full-toggle", "data-key": "full", "aria-pressed": String(on),
    "aria-keyshortcuts": "F", "aria-label": copy.viewer.full, title: words, onClick: toggleFull }, icon(on ? "minimize" : "maximize"));
}
function toggleFull() {
  const col = document.querySelector(".viewer-col");
  if (document.fullscreenElement) document.exitFullscreen();
  else col.requestFullscreen?.().catch(() => {});
}
function syncFull() {
  const b = document.getElementById("full-toggle");
  if (!b) return;
  const on = !!document.fullscreenElement;
  b.setAttribute("aria-pressed", String(on));
  b.title = on ? copy.viewer.fullOff : copy.viewer.fullOn;
  fill(b, icon(on ? "minimize" : "maximize"));
  for (const v of stage?.views ?? []) v.resize();
}
/** "N hidden" with Show all, while any part is hidden. */
function hiddenNote() {
  if (!state.hidden.length) return [];
  return [h("span.hidden-count", {}, icon("eye-off"), copy.viewer.hiddenCount(state.hidden.length)),
    h("button.btn", { type: "button", "data-key": "show-all", title: copy.viewer.showAllTip, onClick: () => set({ hidden: [] }) },
      copy.viewer.showAll)];
}
function drawViewControls() {
  const labels = document.getElementById("labels-toggle");
  if (labels) {
    labels.setAttribute("aria-pressed", String(state.labels));
    labels.disabled = !state.base;
  }
  document.getElementById("select-toggle")?.setAttribute("aria-pressed", String(state.selectColour));
  const note = document.getElementById("hidden-note");
  if (note) keepFocus(note, () => fill(note, hiddenNote()));
}

function baseSelect(cur) {
  const options = rec.versions.filter((v) => v.number < cur.number).reverse();
  if (!options.length) return null;
  return h("label.field", {}, h("span.field-label", {}, copy.viewer.base),
    h("select.select", { id: "base-select",
      onChange: (e) => (e.target.value === "none" ? set({ base: null, noCompare: true, mode: "single" }) : set({ base: e.target.value, noCompare: false })) },
    h("option", { value: "none", selected: state.base ? null : true }, copy.viewer.noCompare),
    options.map((v) => h("option", { value: v.label, selected: v.label === state.base ? true : null },
      v.label))));
}

/** The compared version, and the version whose model stands in for it when it has none. */
function compareTarget() {
  const want = state.base ? byLabel(rec, state.base) : null;
  if (!want) return { want: null, model: null };
  return { want, model: want.glb ? want : nearestModel(rec, want) };
}

function viewerTitle(cur, want, model) {
  let note = null;
  if (want) note = copy.viewer.comparedWith(want.label) + (model && model !== want ? ` (${copy.viewer.nearestModel(model.label)})` : "");
  return h("h2.viewer-title", { id: "viewer-title" }, h("span.v", {}, copy.viewer.title(cur.label)), note ? h("span.muted", {}, ` ${note}`) : null);
}

function noModel(cur) {
  const nearest = nearestModel(rec, cur);
  if (!nearest) return h("div.views.no-model", {}, emptyState(copy.viewer.noModel(cur.label)));
  return h("div.views.no-model", {}, emptyState(copy.viewer.noModel(cur.label), copy.viewer.noModelHint(nearest.label),
    h("button.btn", { type: "button", onClick: () => set({ version: nearest.label, base: null }) }, copy.viewer.noModelNext(nearest.label))));
}

function stageBody(cur) {
  const views = cur.glb ? h("div.views", { id: "views", "aria-busy": "true" }, h("p.loading", {}, copy.viewer.loading(cur.label))) : noModel(cur);
  const tools = cur.glb ? h("div.viewer-tools", {}, iconButton("scan-search", copy.viewer.fit, { "data-key": "fit", onClick: () => stage?.fit(true) }), cameraPad(), fullToggle()) : null;
  return h("div.stage", {}, views, h("div.callouts", { id: "callouts", role: "group", "aria-label": copy.viewer.labels }), tools,
    h("div.legend", { id: "legend", "aria-label": copy.viewer.legend }));
}

function dropViews() {
  for (const v of stage?.views ?? []) v.dispose();
  if (stage) stage.views = [];
}

/** Draw the viewer for the shown version and its compare. GL views rebuild only when one of those changes. */
export async function drawViewer(force = false) {
  const cur = byLabel(rec, state.version);
  const { want, model } = compareTarget();
  const mode = want ? state.mode : "single";
  const key = `${cur.label}|${want?.label}|${mode}`;
  if (key === loadedKey && !force) { repaint(); return; }
  loadedKey = key;
  const diffBody = want ? await changesBetween(want, cur) : { parts: [] };
  changes = new Map(diffBody.parts.map((p) => [p.pn, p]));
  marks = findingMarks(rec, cur);
  clearLabels();
  keepFocus(host(), () => fill(host(),
    h("div.viewer-bar", {}, viewerTitle(cur, want, model),
      h("div.viewer-controls", {}, baseSelect(cur), modeControl(!!model && !!cur.glb),
        cur.glb ? [labelsToggle(), selectToggle(), h("span.hidden-note", { id: "hidden-note" }, hiddenNote())] : null)),
    stageBody(cur)));
  if (!cur.glb) { dropViews(); return; }
  const usable = model && cur.glb ? model : null;
  try {
    await loadViews(cur, mode === "side" ? usable : null, mode === "overlay" ? usable : null);
    document.getElementById("views")?.removeAttribute("aria-busy");
  } catch (err) {
    fill(document.getElementById("views"), errorState(copy.viewer.error(cur.label), err.message, () => drawViewer(true)));
  }
}

async function loadViews(cur, sideBase, overlayBase) {
  three = three ?? { ...(await import("/proto/js/viewer3d.js")), THREE: await import("three") };
  const views = document.getElementById("views");
  if (!stage) {
    // The Stage's own pick sees only the nearest hit; pick.js reads the whole stack under the cursor instead.
    stage = new three.Stage(views, { onPick: () => {} });
    stage.fit = frame; // frame the product, not the customer equipment around it; the 0 key uses it too
    bindPicking(views, { stage, three, reference, titleOf: (pn) => rec.parts.find((p) => p.PN === pn)?.title,
      preview: (pn) => { if (preview !== pn) { preview = pn; repaint(); } },
      // A part picked on the model is already in view: the camera stays where the owner put it.
      select: (selected) => { fromViewer = true; set({ selected }); fromViewer = false; } });
  }
  stage.host = views;
  views.classList.toggle("side", !!sideBase);
  stage.setViews(sideBase ? [sideBase.label, cur.label] : [cur.label]);
  // The labels hold their sides while the camera moves, and settle once it stops.
  for (const c of stage.allControls ?? []) {
    c.addEventListener("start", () => cameraMoving(true));
    c.addEventListener("end", () => cameraMoving(false));
  }
  for (const [i, v] of stage.views.entries()) {
    v.renderer.domElement.setAttribute("aria-label", copy.viewer.canvas(sideBase && i === 0 ? sideBase.label : cur.label) + copy.viewer.keys);
  }
  await Promise.all(stage.views.map((v, i) => v.load(sideBase ? [sideBase.glb, cur.glb][i] : cur.glb)));
  if (overlayBase) await overlayRemoved(overlayBase);
  stage.fit(!!sideBase !== lastSide);
  lastSide = !!sideBase;
  repaint();
}

/** Frame the product's own parts once; a later load keeps the camera (the hot-swap rule). */
function frame(force = false) {
  const view = stage.views[0];
  if (!view?.root || (stage.fitted && !force)) return;
  for (const v of stage.views) v.resize();
  const { Box3, Vector3 } = three.THREE;
  const box = new Box3();
  for (const [pn, meshes] of view.parts) {
    if (reference.has(pn)) continue;
    for (const m of meshes) box.expandByObject(m);
  }
  if (box.isEmpty()) box.setFromObject(view.root);
  const size = box.getSize(new Vector3()).length();
  const centre = box.getCenter(new Vector3());
  const pane = view.container;
  const aspect = pane.clientWidth && pane.clientHeight ? pane.clientWidth / pane.clientHeight : 1;
  const back = Math.max(1, 1.2 / aspect);
  stage.camera.position.copy(centre).add(new Vector3(0.9, 0.6, 1.1).multiplyScalar(size * back));
  stage.camera.near = size / 200;
  stage.camera.far = size * 40 * back;
  stage.camera.updateProjectionMatrix();
  stage.target.copy(centre);
  stage.fitted = true;
}

async function overlayRemoved(base) {
  const view = stage.views[0];
  const root = await three.loadScene(base.glb);
  const keep = [];
  root.traverse((o) => { if (o.isMesh && changes.get(three.partOf(o))?.change === "removed") keep.push(o); });
  for (const m of keep) {
    const pn = three.partOf(m);
    m.userData.base = m.material;
    view.scene.add(m);
    view.parts.set(pn, [...(view.parts.get(pn) || []), m]);
  }
}

/** The part the pick menu previews, painted in the selection colour while it is hovered or focused. */
let preview = null;
let fromViewer = false;

/** L turns the labels on and off and F the full screen, unless focus is in a field that takes typing. */
function labelsKey(e) {
  const k = e.key.toLowerCase();
  if ((k !== "l" && k !== "f") || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.target.closest?.("input, select, textarea, [contenteditable], .pick-menu")) return;
  // Single-key shortcuts work only while focus is in the viewer column, so typing elsewhere never sets them off.
  if (state.page || !e.target.closest?.(".viewer-col")) return;
  if (k === "f") { e.preventDefault(); toggleFull(); return; }
  if (!state.base) return;
  e.preventDefault();
  set({ labels: !state.labels });
}

/** Escape clears the selection, unless it is closing something smaller first or a phase page is open. */
function clearKey(e) {
  if (e.key !== "Escape" || e.defaultPrevented || !state.selected.length) return;
  if (state.page) return;
  if (document.querySelector(".term.open")) return;
  if (e.target.closest?.("select, input:not([type=checkbox]), textarea, details[open]")) return;
  set({ selected: [] });
}

export function initViewer(record) {
  rec = record;
  reference = referenceParts(rec);
  const loop = () => { if (labelled && stage) placeLabels(stage.camera); requestAnimationFrame(loop); };
  requestAnimationFrame(loop);
  subscribe((_s, patch) => {
    if ("version" in patch || "base" in patch || "mode" in patch) drawViewer();
    else if (["tab", "selected", "labels", "hidden", "selectColour"].some((k) => k in patch)) {
      const added = patch.selected?.find((pn) => !prevSelected.includes(pn));
      if (added && !isHidden(added) && !fromViewer) stage?.focus(added);
      repaint();
    }
    prevSelected = state.selected;
  });
  document.addEventListener("keydown", labelsKey);
  document.addEventListener("fullscreenchange", syncFull);
  document.addEventListener("keydown", clearKey);
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", repaint);
  document.addEventListener("bh:theme", repaint);
}
