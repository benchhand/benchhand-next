// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The viewer dock: the live 3D view, mounted once and kept across every route. It shows the version
// in the top bar's picker; History sets a compare version and the dock draws it overlaid or side by side.
// Live events hot-swap the GLB and keep the camera and the selection.

import { get, diff, DIFF_PAIRS, onEvent } from "./api.js";
import { state, select, subscribe, set } from "./state.js";
import { h, fill, badge, button, empty, errorState, toast, status, ref } from "./ui.js";
import { operationParts } from "./drawer.js";

let stage = null; // the three.js Stage
let changes = new Map(); // PN -> added | removed | changed, for the compare pair
let marks = new Map(); // PN -> {status: failing | waiting, findings}, the shown version's findings drawn on the model
let isolate = false;
let expanded = false;
let lastSide = false;
let loadedKey = "";
const host = () => document.getElementById("dock");

/** Give the viewer more room. The reading pane keeps at least a third of the space, so nothing is covered. */
function setExpanded(on) {
  expanded = on;
  document.querySelector(".shell").classList.toggle("viewer-expanded", on);
  const btn = document.getElementById("dock-expand");
  if (btn) {
    const label = on ? "Shrink viewer" : "Expand viewer";
    btn.setAttribute("aria-label", label);
    btn.title = label;
    btn.firstChild.className = `icon icon-${on ? "minimize-2" : "maximize-2"}`;
  }
  requestAnimationFrame(() => stage?.fit(true));
}

/** An icon button: a vendored Lucide icon, with the accessible name in aria-label and the same words as tooltip. */
const iconButton = (icon, label, { id, pressed, disabled, onClick } = {}) => h("button.btn.icon-btn", {
  type: "button", id, "aria-label": label, title: label, disabled, onClick,
  "aria-pressed": pressed === undefined ? null : String(pressed),
}, h(`span.icon.icon-${icon}`, { "aria-hidden": "true" }));

/** The parts of the shown version, by name, for the viewer's part picker. */
async function partOptions(cur) {
  const index = (await get("parts/index")).parts;
  return index.filter((p) => cur.parts.includes(p.PN)).sort((a, b) => a.title.localeCompare(b.title));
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
    return singleLook(pn, c);
  };
}
/** One version, no compare: reference geometry ghosted, findings coloured until a part is selected. */
function singleLook(pn, c) {
  if (window.__bhRef?.has(pn)) return { color: c.ghost, opacity: 0.3 }; // customer-furnished reference geometry
  if (state.selection) return { dim: c.ghost };
  return marks.has(pn) ? { color: c[marks.get(pn).status] } : null;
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

/** The shown version's check findings by part: an assembly operation's part, an interface's two parts, or the
 * finding's own part. A part with any failed finding is failing; one with only unproven results is waiting. */
function findingMarks(cur, asm, ifs) {
  const opPart = operationParts(asm);
  const out = new Map();
  for (const c of cur.checks) {
    for (const f of c.findings) {
      const s = f.subject ?? {};
      const i = s.interface ? ifs.interfaces.find((x) => x.id === s.interface) : null;
      for (const pn of [opPart.get(s.assembly_operation), s.part, i?.from, i?.to].filter(Boolean)) {
        const m = out.get(pn) ?? { status: "waiting", findings: [] };
        if (f.outcome === "fail") m.status = "failing";
        m.findings.push({ family: c.family, ...f });
        out.set(pn, m);
      }
    }
  }
  return out;
}

/** The findings drawn on the model, as text: one row per marked part, with its findings linked. The selected
 * part's row is marked, so a screen reader reaches the same facts the colours show. */
function findingList(cur, names) {
  if (!marks.size) return h("p.dock-findings.muted", {}, `No findings on the ${cur.label} model.`);
  const picked = state.selection?.kind === "part" ? state.selection.id : "";
  return h("details.dock-findings", { id: "dock-findings" },
    h("summary", {}, `Findings on the model · ${cur.label} (${marks.size} ${marks.size === 1 ? "part" : "parts"})`),
    h("ul", {}, [...marks].map(([pn, m]) => h("li", { "data-finding-pn": pn, "aria-current": pn === picked ? "true" : null },
      ref(pn, `${names.get(pn) ?? pn}`), status(m.status, m.status === "failing" ? "Failed" : "Not verified"),
      h("span.btn-row", {}, m.findings.map((f) => ref(`finding:${cur.label}/${f.family}/${f.id}`, f.subject?.assembly_operation ?? f.id)))))));
}

/** Under the model: the compare legend, or the findings drawn on the model as text. */
function dockFoot(cur, cmp, parts) {
  if (cmp) return h("div.legend", {}, badge("added"), badge("removed"), badge("changed"));
  return cur.glb ? findingList(cur, new Map(parts.map((p) => [p.PN, p.title]))) : "";
}

/** Draw the dock for the current version and compare. Rebuilds the GL views only when those change. */
export async function syncDock(force = false) {
  const [versions, asm, ifs] = await Promise.all([get("versions"), get("assembly"), get("interfaces")]);
  const list = versions.versions;
  window.__bhRef = new Set(asm.subassemblies.filter((s) => s.id === "customer-equipment").flatMap((s) => s.parts));
  const cur = list.find((v) => v.label === state.version);
  const nearestTo = (v) => list.filter((x) => x.glb).reduce((a, b) => (Math.abs(b.number - v.number) < Math.abs(a.number - v.number) ? b : a));
  // The compare version's model, or the nearest version's when it has none; the title names both.
  const want = state.compare ? list.find((v) => v.label === state.compare) : null;
  const cmp = want ? nearestTo(want) : null;
  const key = `${cur.label}|${want?.label ?? ""}|${cmp?.label ?? ""}|${cmp ? state.mode : ""}|${state.theme ?? ""}`;
  if (key === loadedKey && !force) { repaint(); return; }
  loadedKey = key;
  changes = cmp ? await pairChanges(cmp.label, cur.label) : new Map();
  marks = findingMarks(cur, asm, ifs);
  const toggle = (text, on, fn) => button(text, { pressed: on, onClick: () => { fn(); syncDock(true); } });
  const parts = await partOptions(cur);
  const picked = state.selection?.kind === "part" ? state.selection.id : "";
  if (isolate && !picked) isolate = false;
  const nearest = nearestTo(cur);
  fill(host(),
    h(`header.dock-head${cmp ? ".comparing" : ""}`, {},
      h("span.dock-title", {}, cmp ? `Model · ${cur.label}, compared with ${want.label}${cmp !== want ? ` (model ${cmp.label})` : ""}` : `Model · ${cur.label}`),
      cmp ? toggle("Overlay", state.mode === "overlay", () => set({ mode: "overlay" })) : null,
      cmp ? toggle("Side by side", state.mode === "side", () => set({ mode: "side" })) : null),
    h("div.dock-tools", { role: "toolbar", "aria-label": "Viewer" },
      h("label.visually-hidden", { for: "dock-part" }, "Part"),
      h("select.dock-part", { id: "dock-part", onChange: (e) => (e.target.value ? window.dispatchEvent(new CustomEvent("bh:open", { detail: { id: e.target.value } })) : select(null)) },
        h("option", { value: "" }, "All parts"), parts.map((p) => h("option", { value: p.PN, selected: p.PN === picked ? true : null }, `${p.title} · ${p.PN}`))),
      h("span.spacer"),
      iconButton("scan", "Fit model to view", { onClick: () => stage?.fit(true) }),
      iconButton("focus", isolate ? "Show all parts" : "Isolate selected part", { id: "dock-isolate", pressed: isolate, disabled: !picked,
        onClick: () => { isolate = !isolate; repaint(); syncDock(true); } }),
      iconButton("camera", "Save viewer image", { onClick: capture }),
      iconButton(expanded ? "minimize-2" : "maximize-2", expanded ? "Shrink viewer" : "Expand viewer", { id: "dock-expand", onClick: () => setExpanded(!expanded) })),
    h("div.progress", { id: "build-progress", role: "progressbar", "aria-label": "Build", "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": "0", hidden: true }, h("span")),
    cur.glb ? h("div.views", { id: "views" })
      : h("div.views.no-model", {}, empty(`No 3D model for ${cur.label}`, `${nearest.label} is the nearest version with a model.`,
        button(`View ${nearest.label}`, { onClick: () => set({ version: nearest.label }) }))),
    cur.glb ? cameraControls() : "",
    dockFoot(cur, cmp, parts));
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
  toast(`Saved ${a.download}`);
}

/** Camera buttons, so orbit, pan and zoom need no drag. The focused view takes the same moves from the keyboard. */
function cameraControls() {
  const cam = (text, label, move) => h("button.btn.cam", { type: "button", "aria-label": label, title: label, onClick: () => stage && move(stage) }, text);
  const arrows = (verb, fn) => [cam("←", `${verb} left`, (s) => fn(s, -1, 0)), cam("→", `${verb} right`, (s) => fn(s, 1, 0)),
    cam("↑", `${verb} up`, (s) => fn(s, 0, 1)), cam("↓", `${verb} down`, (s) => fn(s, 0, -1))];
  const cluster = (name, ...buttons) => h("span.cam-group", {}, h("span.label", { "aria-hidden": "true" }, name), buttons);
  return h("details.camera", {}, h("summary", {}, "Move camera"),
    h("div.camera-pad", { role: "group", "aria-label": "Camera" },
      cluster("Orbit", arrows("Orbit", (s, x, y) => s.orbit(x, y))),
      cluster("Pan", arrows("Pan", (s, x, y) => s.pan(x, y))),
      cluster("Zoom", cam("+", "Zoom in", (s) => s.zoom(1)), cam("−", "Zoom out", (s) => s.zoom(-1)))));
}

/** One selection everywhere: the viewer's part picker, and every list row that shows the part. */
function markSelected(s) {
  const pn = s.selection?.kind === "part" ? s.selection.id : "";
  const pick = document.getElementById("dock-part");
  if (pick && [...pick.options].some((o) => o.value === pn)) pick.value = pn;
  const iso = document.getElementById("dock-isolate");
  if (iso) iso.disabled = !pn;
  if (!pn && isolate) { isolate = false; iso?.setAttribute("aria-pressed", "false"); }
  for (const row of document.querySelectorAll("[data-pn]")) row.setAttribute("aria-selected", String(row.dataset.pn === pn));
  for (const row of document.querySelectorAll("[data-finding-pn]")) {
    if (row.dataset.findingPn === pn) row.setAttribute("aria-current", "true"); else row.removeAttribute("aria-current");
  }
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
      markSelected(s);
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
