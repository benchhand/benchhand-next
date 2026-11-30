// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The viewer dock: the live 3D view, mounted once and kept across every route. It shows the version
// in the top bar's picker; History sets a compare version and the dock draws it overlaid or side by side.
// Live events hot-swap the GLB and keep the camera and the selection.

import { get, diff, DIFF_PAIRS, onEvent } from "./api.js";
import { state, select, subscribe, set } from "./state.js";
import { h, fill, badge, button, empty, errorState, toast } from "./ui.js";

let stage = null; // the three.js Stage
let changes = new Map(); // PN -> added | removed | changed, for the compare pair
let isolate = false;
let expanded = false;
let lastSide = false;
let loadedKey = "";
const host = () => document.getElementById("dock");

/** Grow the viewer strip (1279 and under): to 70vh from 768, to the full screen below 768, where the page
 * behind is inert until it shrinks. */
function setExpanded(on) {
  expanded = on;
  host().classList.toggle("expanded", on);
  const full = on && window.matchMedia("(max-width: 47.99rem)").matches;
  for (const el of document.querySelectorAll(".topbar, .rail, #main")) el.inert = full;
  const btn = document.getElementById("dock-expand");
  if (btn) { btn.setAttribute("aria-expanded", String(on)); btn.textContent = on ? "Shrink viewer" : "Expand viewer"; }
  requestAnimationFrame(() => stage?.fit(true));
}
// A breakpoint change collapses an expanded viewer, so a full-screen viewer never sits over a page that
// takes focus again (WCAG 2.4.11).
for (const q of ["(max-width: 47.99rem)", "(max-width: 79.99rem)"]) {
  window.matchMedia(q).addEventListener("change", () => { if (expanded) setExpanded(false); });
}

const FLIP = { added: "removed", removed: "added", changed: "changed" };

/** Part-level changes between two versions: the precomputed diff when the pair has one, else the part sets. */
export async function pairChanges(from, to) {
  const versions = (await get("versions")).versions;
  const pair = DIFF_PAIRS.find(([a, b]) => (a === from && b === to) || (a === to && b === from));
  const out = new Map();
  if (pair) {
    const d = await diff(pair[0], pair[1]);
    const flip = pair[0] !== from;
    for (const p of d.parts) out.set(p.PN, flip ? FLIP[p.change] : p.change);
    return out;
  }
  const a = new Set(versions.find((v) => v.label === from).parts);
  const b = new Set(versions.find((v) => v.label === to).parts);
  for (const pn of b) if (!a.has(pn)) out.set(pn, "added");
  for (const pn of a) if (!b.has(pn)) out.set(pn, "removed");
  return out;
}

const isPicked = (pn) => (state.selection?.kind === "part" && state.selection.id === pn)
  || (state.selection?.kind === "interface" && !!window.__bhIfParts?.includes(pn));

function look(viewIndex) {
  const mode = state.compare ? state.mode : "single";
  return (pn) => {
    const c = window.__bhColours;
    const sel = isPicked(pn);
    if (isolate && state.selection && !sel) return { visible: false };
    if (sel) return { color: c.select, emissive: c.select, glow: 0.3 };
    const ch = mode === "single" ? null : changes.get(pn);
    if (ch) {
      if (viewIndex === 0 && mode === "side" && ch === "added") return { opacity: 0.2, color: c.ghost };
      return { color: c[ch], opacity: ch === "removed" ? 0.55 : 1 };
    }
    if (mode !== "single") return { color: c.ghost, opacity: 0.45 };
    if (window.__bhRef?.has(pn)) return { color: c.ghost, opacity: 0.3 }; // customer-furnished reference geometry
    return state.selection ? { dim: c.ghost } : null;
  };
}
function repaint() {
  stage?.views.forEach((v, i) => { v.paint(look(i)); });
}

async function lib() { return import("./viewer3d.js"); }

async function loadViews(cur, cmp) {
  const three = await lib();
  window.__bhColours = three.colours();
  const views = document.getElementById("views");
  if (!stage) stage = new three.Stage(views, { onPick: (pn) => { if (pn) window.dispatchEvent(new CustomEvent("bh:open", { detail: { id: pn } })); else select(null); } });
  stage.host = views;
  const side = state.mode === "side" && cmp;
  views.classList.toggle("side", !!side);
  stage.setViews(side ? [cmp.label, cur.label] : [cur.label]);
  await Promise.all(stage.views.map((v, i) => v.load((side ? [cmp.glb, cur.glb] : [cur.glb])[i])));
  if (state.mode === "overlay" && cmp) await overlayRemoved(three, cmp);
  // A switch between one pane and two changes the pane's aspect, so frame the model again for it.
  stage.fit(!!side !== lastSide);
  lastSide = !!side;
  repaint();
}

/** Overlay: parts the compare version has and this one lacks, drawn from the compare GLB. */
async function overlayRemoved(three, cmp) {
  const view = stage.views[0];
  const root = await three.loadScene(cmp.glb);
  const keep = [];
  root.traverse((o) => { if (o.isMesh && changes.get(three.partOf(o)) === "removed") keep.push(o); });
  for (const m of keep) {
    m.material = m.material.clone();
    m.material.color.set(window.__bhColours.removed);
    m.material.transparent = true;
    m.material.opacity = 0.5;
    view.scene.add(m);
    view.parts.set(three.partOf(m), [...(view.parts.get(three.partOf(m)) || []), m]);
    m.userData.base = m.material;
  }
}

/** Draw the dock for the current version and compare. Rebuilds the GL views only when those change. */
export async function syncDock(force = false) {
  const [versions, asm] = await Promise.all([get("versions"), get("assembly")]);
  const list = versions.versions;
  window.__bhRef = new Set(asm.subassemblies.filter((s) => s.id === "customer-equipment").flatMap((s) => s.parts));
  const cur = list.find((v) => v.label === state.version);
  const cmp = state.compare ? list.find((v) => v.label === state.compare && v.glb) : null;
  const key = `${cur.label}|${cmp?.label ?? ""}|${cmp ? state.mode : ""}|${state.theme ?? ""}`;
  if (key === loadedKey && !force) { repaint(); return; }
  loadedKey = key;
  changes = cmp ? await pairChanges(cmp.label, cur.label) : new Map();
  const toggle = (text, on, fn) => button(text, { pressed: on, onClick: () => { fn(); syncDock(true); } });
  const nearest = list.filter((v) => v.glb).reduce((a, b) => (Math.abs(b.number - cur.number) < Math.abs(a.number - cur.number) ? b : a));
  fill(host(),
    h("header.dock-head", {},
      h("span.label", {}, cmp ? `${cur.label}, compared with ${cmp.label}` : cur.label),
      cmp ? toggle("Overlay", state.mode === "overlay", () => set({ mode: "overlay" })) : null,
      cmp ? toggle("Side by side", state.mode === "side", () => set({ mode: "side" })) : null,
      h("span.spacer"),
      h("span.btn-row.dock-extra", {},
        button("Isolate", { pressed: isolate, onClick: () => { isolate = !isolate; repaint(); syncDock(true); } }),
        button("Capture", { onClick: capture, title: "Save the view as a PNG" })),
      h("button.btn.dock-expand", { type: "button", id: "dock-expand", "aria-expanded": String(expanded), "aria-controls": "dock", onClick: () => setExpanded(!expanded) },
        expanded ? "Shrink viewer" : "Expand viewer")),
    h("div.progress", { id: "build-progress", role: "progressbar", "aria-label": "Build", "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": "0", hidden: true }, h("span")),
    cur.glb ? h("div.views", { id: "views" })
      : h("div.views.no-model", {}, empty(`No 3D model for ${cur.label}`, `${nearest.label} is the nearest version with a model.`,
        button(`View ${nearest.label}`, { onClick: () => set({ version: nearest.label }) }))),
    cur.glb ? cameraControls() : "",
    cmp ? h("div.legend", {}, badge("added"), badge("removed"), badge("changed")) : "");
  if (!cur.glb) return;
  if (stage) stage.views = []; // the old canvases left with the old host
  try { await loadViews(cur, cmp); } catch (err) {
    document.getElementById("views").replaceChildren(errorState("The 3D model didn't load", `${err.message}.`, button("Try again", { onClick: () => syncDock(true) })));
  }
}

function capture() {
  if (!stage?.views.length) return;
  const a = document.createElement("a");
  a.href = stage.capture();
  a.download = `capture-${state.version}.png`;
  a.click();
  toast(`Saved ${a.download}.`);
}

/** Camera buttons, so orbit, pan and zoom need no drag. The focused view takes the same moves from the keyboard. */
function cameraControls() {
  const cam = (text, label, move) => h("button.btn.cam", { type: "button", "aria-label": label, title: label, onClick: () => stage && move(stage) }, text);
  const arrows = (verb, fn) => [cam("←", `${verb} left`, (s) => fn(s, -1, 0)), cam("→", `${verb} right`, (s) => fn(s, 1, 0)),
    cam("↑", `${verb} up`, (s) => fn(s, 0, 1)), cam("↓", `${verb} down`, (s) => fn(s, 0, -1))];
  const cluster = (name, ...buttons) => h("span.cam-group", {}, h("span.label", { "aria-hidden": "true" }, name), buttons);
  return h("div.camera", { role: "group", "aria-label": "Camera" },
    cluster("Orbit", arrows("Orbit", (s, x, y) => s.orbit(x, y))),
    cluster("Pan", arrows("Pan", (s, x, y) => s.pan(x, y))),
    cluster("Zoom", cam("+", "Zoom in", (s) => s.zoom(1)), cam("−", "Zoom out", (s) => s.zoom(-1))),
    h("button.btn", { type: "button", onClick: () => stage?.fit(true) }, "Reset view"));
}

export function initDock() {
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || !expanded || document.querySelector("dialog[open]")) return;
    setExpanded(false);
    document.getElementById("dock-expand")?.focus();
  });
  subscribe((s, patch) => {
    if ("version" in patch || "compare" in patch || "mode" in patch) { syncDock(); return; }
    if ("selection" in patch) {
      if (s.selection?.kind === "part") stage?.focus(s.selection.id);
      if (s.selection?.kind !== "interface") window.__bhIfParts = null;
      repaint();
    }
  });
  onEvent((e) => {
    const bar = document.getElementById("build-progress");
    if (!bar) return;
    if (e.type === "build.started") { bar.hidden = false; bar.firstChild.style.setProperty("--p", "5%"); }
    if (e.type === "build.progress") { bar.firstChild.style.setProperty("--p", `${e.data.percent}%`); bar.setAttribute("aria-valuenow", String(e.data.percent)); }
    if (e.type === "build.finished") bar.hidden = true;
    if (e.type === "glb.released" && state.version !== e.data.version) {
      toast(`${e.data.version} is ready. The view moved to it; camera and selection kept.`);
      set({ version: e.data.version });
    }
  });
}
