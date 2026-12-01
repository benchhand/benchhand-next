// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The model: the shown version's GLB, drawn by the prototype's three.js Stage (ui/prototype/js/viewer3d.js),
// with the change from the compared version painted on it. Overlay adds the compared version's removed parts;
// side by side draws both on one camera. The open tab decides the paint: Changes paints changed parts and labels
// them on the model, Checks paints parts with findings, Parts paints the selected part.

import { copy } from "./copy.js";
import { h, fill, icon, iconButton, emptyState, errorState, keepFocus, fmt } from "./dom.js";
import { state, set, subscribe } from "./state.js";
import { byLabel, nearestModel, changesBetween, findingMarks, referenceParts } from "./record.js";

let three = null;
let stage = null;
let rec = null;
let changes = new Map();   // PN -> {change, params}
let marks = new Map();     // PN -> fail | warn
let reference = new Set();
let loadedKey = "";
let lastSide = false;
const host = () => document.getElementById("viewer");

const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const paintColours = () => ({
  changed: cssVar("--color-changed"), added: cssVar("--color-added"), removed: cssVar("--color-removed"),
  ghost: cssVar("--color-ghost"), select: cssVar("--color-select"), fail: cssVar("--color-fail"), warn: cssVar("--color-warn"),
});

/** The paint for one part, in one view (0 is the compared version in side by side). */
function look(viewIndex, side) {
  const c = paintColours();
  return (pn) => {
    if (state.selected) return pn === state.selected ? { color: c.select, emissive: c.select, glow: 0.3 } : { color: c.ghost, opacity: 0.35 };
    if (reference.has(pn)) return { color: c.ghost, opacity: 0.25 };
    if (state.tab === "checks") return marks.has(pn) ? { color: c[marks.get(pn)] } : { dim: c.ghost };
    const ch = changes.get(pn)?.change;
    if (ch) {
      if (side && viewIndex === 0 && ch === "added") return { color: c.ghost, opacity: 0.2 };
      return { color: c[ch], opacity: ch === "removed" ? 0.5 : 1 };
    }
    return state.mode === "single" ? null : { color: c.ghost, opacity: 0.45 };
  };
}

function repaint() {
  const side = state.mode === "side" && stage?.views.length > 1;
  for (const [i, v] of (stage?.views ?? []).entries()) v.paint(look(i, side));
  drawLegend();
}

/** Part tags on the model for changed parts: a boxed part number joined to the part by a leader line. */
function callouts() {
  const layer = document.getElementById("callouts");
  if (!layer) return;
  const show = stage && state.tab === "changes" && !state.selected && state.mode !== "side";
  const view = stage?.views.at(-1);
  if (!show || !view?.root) { layer.replaceChildren(); return; }
  const rect = view.container.getBoundingClientRect();
  const box = new three.THREE.Box3();
  const centre = new three.THREE.Vector3();
  const tags = [];
  for (const [pn, { change, params }] of changes) {
    const meshes = view.parts.get(pn);
    if (!meshes?.length || change === "removed") continue;
    box.makeEmpty();
    for (const m of meshes) box.expandByObject(m);
    box.getCenter(centre).project(stage.camera);
    if (centre.z > 1) continue;
    tags.push({ pn, change, params, x: (centre.x + 1) / 2 * rect.width, y: (1 - centre.y) / 2 * rect.height });
  }
  tags.sort((a, b) => a.y - b.y);
  const gap = 36;
  let lastY = -Infinity;
  for (const t of tags) { t.ty = Math.max(t.y - 40, lastY + gap, 12); lastY = t.ty; t.tx = t.x > rect.width / 2 ? rect.width - 16 : 16; t.right = t.x > rect.width / 2; }
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("class", "callout-lines");
  svg.setAttribute("aria-hidden", "true");
  for (const t of tags) {
    const line = document.createElementNS(ns, "polyline");
    const elbow = t.right ? t.tx - 120 : t.tx + 120;
    line.setAttribute("points", `${t.x},${t.y} ${elbow},${t.ty} ${t.tx},${t.ty}`);
    line.setAttribute("class", `callout-line change-${t.change}`);
    const dot = document.createElementNS(ns, "circle");
    dot.setAttribute("cx", t.x); dot.setAttribute("cy", t.y); dot.setAttribute("r", "3");
    dot.setAttribute("class", `callout-dot change-${t.change}`);
    svg.append(line, dot);
  }
  layer.replaceChildren(svg, ...tags.map((t) => h(`span.callout.change-${t.change}${t.right ? ".right" : ""}`, {
    "aria-hidden": "true", style: { top: `${t.ty}px`, [t.right ? "right" : "left"]: "var(--space-3)" } }, h("span.callout-pn", {}, t.pn),
    // The recorded parameter changes; a style that shows them on the tag turns them on (css/styles/).
    (t.params ?? []).map((x) => h("span.callout-param", {}, copy.viewer.paramTag(x.name, fmt(x.from), fmt(x.to)))))));
}

function drawLegend() {
  const el = document.getElementById("legend");
  if (!el) return;
  const swatch = (kind, words) => h(`span.swatch.swatch-${kind}`, {}, h("span.chip", { "aria-hidden": "true" }), words);
  const p = copy.viewer.paint;
  let items = [];
  if (state.selected) items = [swatch("select", p.select)];
  else if (state.tab === "checks") items = marks.size ? [swatch("fail", p.fail), swatch("warn", p.warn)] : [];
  else {
    const kinds = new Set([...changes.values()].map((c) => c.change));
    items = ["changed", "added", "removed"].filter((k) => kinds.has(k)).map((k) => swatch(k, p[k]));
  }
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
    type: "button", "data-key": `mode:${value}`, "aria-pressed": String(state.mode === value), disabled: !hasBase && value !== "single",
    onClick: () => set({ mode: value }) }, icon(name), h("span", {}, m[value]));
  return h("div.segmented", { role: "group", "aria-label": m.label },
    opt("single", "box"), opt("overlay", "layers-2"), opt("side", "columns-2"));
}

function baseSelect(cur) {
  const options = rec.versions.filter((v) => v.number < cur.number).reverse();
  return h("label.field", {}, h("span.field-label", {}, copy.viewer.base),
    h("select.select", { id: "base-select", onChange: (e) => set({ base: e.target.value || null }) },
      options.map((v) => h("option", { value: v.label, selected: v.label === state.base ? true : null },
        v.glb ? copy.viewer.baseOption(v.label) : copy.viewer.baseNoModel(v.label)))));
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
  const tools = cur.glb ? h("div.viewer-tools", {}, iconButton("scan", copy.viewer.fit, { "data-key": "fit", onClick: () => stage?.fit(true) }), cameraPad()) : null;
  return h("div.stage", {}, views, h("div.callouts", { id: "callouts" }), tools, h("div.legend", { id: "legend", "aria-label": copy.viewer.legend }));
}

function dropViews() {
  for (const v of stage?.views ?? []) v.dispose();
  if (stage) stage.views = [];
}

/** Draw the viewer for the shown version and its compare. GL views rebuild only when one of those changes. */
export async function drawViewer(force = false) {
  const cur = byLabel(rec, state.version);
  const { want, model } = compareTarget();
  const key = `${cur.label}|${want?.label}|${state.mode}`;
  if (key === loadedKey && !force) { repaint(); return; }
  loadedKey = key;
  const diffBody = want ? await changesBetween(want, cur) : { parts: [] };
  changes = new Map(diffBody.parts.map((p) => [p.pn, p]));
  marks = findingMarks(rec, cur);
  keepFocus(host(), () => fill(host(),
    h("div.viewer-bar", {}, viewerTitle(cur, want, model),
      h("div.viewer-controls", {}, want ? baseSelect(cur) : null, modeControl(!!model && !!cur.glb))),
    stageBody(cur)));
  if (!cur.glb) { dropViews(); return; }
  const usable = model && cur.glb ? model : null;
  try {
    await loadViews(cur, state.mode === "side" ? usable : null, state.mode === "overlay" ? usable : null);
    document.getElementById("views")?.removeAttribute("aria-busy");
  } catch (err) {
    fill(document.getElementById("views"), errorState(copy.viewer.error(cur.label), err.message, () => drawViewer(true)));
  }
}

async function loadViews(cur, sideBase, overlayBase) {
  three = three ?? { ...(await import("/proto/js/viewer3d.js")), THREE: await import("three") };
  const views = document.getElementById("views");
  if (!stage) {
    stage = new three.Stage(views, { onPick: (pn) => set({ selected: pn, tab: pn ? "parts" : state.tab }) });
    stage.fit = frame; // frame the product, not the customer equipment around it; the 0 key uses it too
  }
  stage.host = views;
  views.classList.toggle("side", !!sideBase);
  stage.setViews(sideBase ? [sideBase.label, cur.label] : [cur.label]);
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

export function initViewer(record) {
  rec = record;
  reference = referenceParts(rec);
  const loop = () => { callouts(); requestAnimationFrame(loop); };
  requestAnimationFrame(loop);
  subscribe((_s, patch) => {
    if ("version" in patch || "base" in patch || "mode" in patch) drawViewer();
    else if ("tab" in patch || "selected" in patch) {
      if (patch.selected) stage?.focus(patch.selected);
      repaint();
    }
  });
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", repaint);
  document.addEventListener("bh:theme", repaint);
}
