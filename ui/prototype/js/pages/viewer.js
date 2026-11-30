// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The viewer: assembly tree, 3D view and object inspector over one selection, a version timeline below,
// and compare in overlay or side by side. Live events hot-swap the GLB and keep the camera and selection.

import { get, diff, DIFF_PAIRS, onEvent } from "../api.js";
import { state, select, subscribe } from "../state.js";
import { renderInspector } from "../inspector.js";
import { h, badge, button, panel, empty, errorState, toast, props } from "../ui.js";
import { liveGates } from "./flow.js";

let stage = null; // the three.js Stage, created on first visit and kept
let changes = new Map(); // PN -> added | removed | changed, for the compare pair
let mode = "single"; // single | overlay | side
let isolate = false;
let ghostRest = false;
let unsub = [];

async function three() {
  return import("../viewer3d.js");
}
const FLIP = { added: "removed", removed: "added", changed: "changed" };
function nextMode(compare) {
  if (!compare) return "single";
  return mode === "single" ? "overlay" : mode;
}

/** Part-level changes between two versions: the precomputed diff when the pair has one. */
async function pairChanges(from, to, versions) {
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

function look(viewIndex) {
  return (pn) => {
    const c = window.__bhColours;
    const sel = isPicked(pn);
    if (isolate && state.selection && !sel) return { visible: false };
    if (sel) return { color: c.select, emissive: c.select, glow: 0.6 };
    const ch = mode === "single" ? null : changes.get(pn);
    if (ch) return changeLook(ch, viewIndex, c);
    if (mode !== "single") return { color: c.ghost, opacity: 0.25 };
    if (ghostRest && state.selection) return { color: c.ghost, opacity: 0.25 };
    if (window.__bhRef?.has(pn)) return { color: c.ghost, opacity: 0.3 }; // customer-furnished reference geometry
    return state.selection ? { dim: c.ghost } : null; // the rest steps back while a part is selected
  };
}
const isPicked = (pn) => (state.selection?.kind === "part" && state.selection.id === pn)
  || (state.selection?.kind === "interface" && !!window.__bhIfParts?.includes(pn));
function changeLook(ch, viewIndex, c) {
  if (viewIndex === 0 && mode === "side" && ch === "added") return { opacity: 0.15, color: c.ghost };
  return { color: c[ch], opacity: ch === "removed" ? 0.55 : 1 };
}
function repaint() {
  if (!stage) return;
  stage.views.forEach((v, i) => { v.paint(look(i)); });
}

async function loadViews(versions) {
  const lib = await three();
  window.__bhColours = lib.colours();
  const host = document.getElementById("views");
  if (!stage) stage = new lib.Stage(host, { onPick: (pn) => select(pn ? "part" : null, pn) });
  else if (stage.host !== host) { stage.host = host; }
  const cur = versions.find((v) => v.label === state.version);
  const cmp = state.compare && versions.find((v) => v.label === state.compare);
  host.classList.toggle("side", mode === "side" && !!cmp);
  const labels = mode === "side" && cmp ? [cmp.label, cur.label] : [cur.label];
  stage.setViews(labels);
  const urls = mode === "side" && cmp ? [cmp.glb, cur.glb] : [cur.glb];
  await Promise.all(stage.views.map((v, i) => v.load(urls[i])));
  if (mode === "overlay" && cmp) await overlayRemoved(lib, cmp);
  stage.fit();
  repaint();
}

/** Overlay: parts that the older version has and this one lacks, drawn from the older GLB. */
async function overlayRemoved(lib, cmp) {
  const view = stage.views[0];
  const root = await lib.loadScene(cmp.glb);
  const keep = [];
  root.traverse((o) => { if (o.isMesh && changes.get(lib.partOf(o)) === "removed") keep.push(o); });
  for (const m of keep) {
    m.material = m.material.clone();
    m.material.color.set(window.__bhColours.removed);
    m.material.transparent = true;
    m.material.opacity = 0.5;
    view.scene.add(m);
    view.parts.set(lib.partOf(m), [...(view.parts.get(lib.partOf(m)) || []), m]);
    m.userData.base = m.material;
  }
}

function treeFor(asm, present) {
  const occ = new Map(asm.occurrences.map((o) => [`@${o.id}`, o.PN]));
  const seen = new Set();
  const groups = asm.subassemblies.map((s) => {
    const pns = [...new Set([...s.parts, ...s.occurrences.map((o) => occ.get(o)).filter(Boolean)])].filter((p) => present.has(p));
    for (const p of pns) seen.add(p);
    return { id: s.id, title: s.title, pns };
  });
  const rest = [...present].filter((p) => !seen.has(p)).sort();
  if (rest.length) groups.push({ id: "other", title: "Placed at the top level", pns: rest });
  return groups;
}

function treeView(groups, titles) {
  const items = [];
  const tree = h("ul.tree", { role: "tree", "aria-label": "Assembly" }, groups.map((g) =>
    h("li", { role: "treeitem", "aria-expanded": "true", tabindex: "-1", "data-group": g.id },
      h("div.row", {}, h("span.label", {}, g.title)),
      h("ul", { role: "group" }, g.pns.map((pn) => {
        const ch = changes.get(pn);
        const li = h("li", { role: "treeitem", tabindex: "-1", "data-pn": pn, "aria-selected": String(state.selection?.id === pn) },
          h("div.row", { onClick: () => select("part", pn) },
            ch && mode !== "single" ? h(`span.dot.${ch}`, { "aria-hidden": "true" }) : null,
            h("span.pn", {}, pn), h("span.name", { title: titles.get(pn) ?? null }, titles.get(pn) ?? ""),
            ch && mode !== "single" ? h("span.visually-hidden", {}, `, ${ch}`) : null));
        items.push(li);
        return li;
      })))));
  if (items[0]) items[0].tabIndex = 0;
  tree.addEventListener("keydown", (e) => {
    const i = items.indexOf(document.activeElement);
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (step && i >= 0) { e.preventDefault(); const n = items[Math.max(0, Math.min(items.length - 1, i + step))]; items[i].tabIndex = -1; n.tabIndex = 0; n.focus(); }
    if ((e.key === "Enter" || e.key === " ") && i >= 0) { e.preventDefault(); select("part", items[i].dataset.pn); }
  });
  return tree;
}

function timeline(versions, flowGates) {
  const marks = new Map();
  for (const g of flowGates) for (const x of g.history) if (x.version) marks.set(x.version, x.state);
  return h("div", {}, h("div.timeline", { role: "group", "aria-label": "Versions" }, versions.map((v) => h(
    `button${v.glb ? ".has-glb" : ""}${state.compare === v.label ? ".compare" : ""}`,
    { type: "button", "aria-pressed": String(state.version === v.label),
      "aria-label": `${v.label}${v.glb ? "" : ", record only"}${marks.get(v.label) ? `, ${marks.get(v.label)} gate step` : ""}${v.sealed ? ", gate approved" : ""}`,
      onClick: () => goto({ v: v.label }) },
    marks.get(v.label) ? h(`span.mark.${marks.get(v.label)}`, { "aria-hidden": "true" }) : null, v.label))),
  h("div.legend", {}, h("span.label", {}, "Bold: has a 3D model in the prototype"), badge("approved", "Gate approved"), badge("provisional", "Provisional"), badge("void", "Void")));
}

export async function viewerPage(main, params) {
  for (const u of unsub) u();
  unsub = [];
  const [versions, asm, flow, partsIndex, ifs] = await Promise.all([get("versions"), get("assembly"), get("flow"), get("parts/index"), get("interfaces")]);
  const list = versions.versions;
  state.version = params.get("v") || state.version;
  state.compare = params.get("cmp") || null;
  if (!state.version || !list.some((v) => v.label === state.version)) state.version = versions.latest;
  const cur = list.find((v) => v.label === state.version);
  const glbVersions = list.filter((v) => v.glb).map((v) => v.label);
  if (state.compare === state.version || (state.compare && !glbVersions.includes(state.compare))) state.compare = null;
  if (!state.compare) mode = "single";
  else if (mode === "single") mode = "overlay";
  changes = state.compare ? await pairChanges(state.compare, state.version, list) : new Map();
  const titles = new Map(partsIndex.parts.map((p) => [p.PN, p.title]));
  window.__bhRef = new Set(asm.subassemblies.filter((s) => s.id === "customer-equipment").flatMap((s) => s.parts));
  const present = new Set([...cur.parts, ...[...changes].filter(([, c]) => c === "removed").map(([p]) => p)]);
  window.__bhIfParts = null;
  if (state.selection?.kind === "interface") {
    const i = ifs.interfaces.find((x) => x.id === state.selection.id);
    window.__bhIfParts = i ? [i.from, i.to] : null;
  }
  const inspector = h("div");
  const idle = () => assemblySummary(cur, list, asm, ifs, flow);
  const progress = h("div.progress", { role: "progressbar", "aria-label": "Build", "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": "0", hidden: true }, h("span"));
  const compareSel = h("select", { id: "cmp", onChange: (e) => { mode = nextMode(e.target.value); goto({ cmp: e.target.value }); } },
    h("option", { value: "" }, "No compare"), glbVersions.filter((l) => l !== state.version).map((l) => h("option", { value: l, selected: state.compare === l ? true : null }, `Compare with ${l}`)));
  const toggle = (text, on, fn) => button(text, { pressed: on, onClick: () => { fn(); rerender(); } });
  const tools = h("div.btn-row", {},
    toggle("Isolate", isolate, () => { isolate = !isolate; }),
    toggle("Ghost the rest", ghostRest, () => { ghostRest = !ghostRest; }),
    button("Show all", { onClick: () => { isolate = false; ghostRest = false; select(null); rerender(); } }),
    h("label.visually-hidden", { for: "cmp" }, "Compare with"), compareSel,
    state.compare ? toggle("Overlay", mode === "overlay", () => { mode = "overlay"; }) : null,
    state.compare ? toggle("Side by side", mode === "side", () => { mode = "side"; }) : null,
    button("Capture", { onClick: capture, title: "Save the 3D view as a PNG" }));
  main.replaceChildren(
    h("div.page-head", {}, h("h1", {}, "Viewer"), h("p", {}, `${cur.label} · ${cur.parts.length} parts`)),
    h("div.viewer", {},
      canvasPanel(cur, tools, progress, glbVersions, versions.latest),
      panel("Assembly", h("div.scroll", {}, treeView(treeFor(asm, present), titles),
        h("h3.label", { style: "margin-top: 1rem" }, "Interfaces"),
        h("div.btn-row", {}, ifs.interfaces.map((i) => button(i.id, { pressed: state.selection?.id === i.id, onClick: () => select("interface", i.id), title: i.description?.slice(0, 120) })))), { id: "tree" }),
      h("section.panel.inspector", { "aria-labelledby": "insp-h" }, h("header", {}, h("h2.label", { id: "insp-h" }, "Inspector")),
        h("div.content.scroll", { "aria-live": "polite" }, inspector))),
    panel("Versions", timeline(list, flow.gates)));
  renderInspector(inspector, { idle });
  const pressed = main.querySelector(".timeline [aria-pressed='true']");
  if (pressed) pressed.parentElement.scrollLeft = pressed.offsetLeft - pressed.parentElement.clientWidth / 2;
  if (cur.glb) {
    try { await loadViews(list); } catch (err) {
      document.getElementById("views").replaceChildren(errorState("The 3D model didn't load", `${err.message}.`, button("Try again", { onClick: rerender })));
    }
  }
  unsub.push(subscribe((s, patch) => {
    if ("version" in patch || "compare" in patch) return;
    if ("selection" in patch) {
      if (s.selection?.kind === "interface") {
        const i = ifs.interfaces.find((x) => x.id === s.selection.id);
        window.__bhIfParts = i ? [i.from, i.to] : null;
      }
      for (const li of main.querySelectorAll("[data-pn]")) li.setAttribute("aria-selected", String(s.selection?.id === li.dataset.pn));
      if (s.selection?.kind === "part") stage?.focus(s.selection.id);
      repaint();
      renderInspector(inspector, { idle });
    }
  }));
  unsub.push(onEvent((e) => live(e, progress)));
}

function live(e, progress) {
  if (e.type === "build.started") { progress.hidden = false; progress.firstChild.style.setProperty("--p", "5%"); }
  if (e.type === "build.progress") {
    progress.firstChild.style.setProperty("--p", `${e.data.percent}%`);
    progress.setAttribute("aria-valuenow", String(e.data.percent));
  }
  if (e.type === "build.finished") progress.hidden = true;
  if (e.type === "glb.released" && state.version !== e.data.version) {
    toast(`${e.data.version} is ready. The view moved to it; camera and selection kept.`);
    goto({ v: e.data.version });
  }
}

function capture() {
  if (!stage) return;
  const a = document.createElement("a");
  a.href = stage.capture();
  a.download = `capture-${state.version}.png`;
  a.click();
  toast(`Captured ${state.version} as ${a.download}.`);
}

function canvasPanel(cur, tools, progress, glbVersions, latest) {
  const body = cur.glb ? h("div.views", { id: "views" })
    : h("div.content", {}, empty(`No 3D model for ${cur.label} in the prototype`,
      `The record has ${cur.label}; the prototype carries GLBs for ${glbVersions.join(", ")} only. The tree, checks and inspector show ${cur.label}.`,
      button(`View ${latest}`, { onClick: () => goto({ v: latest }) })));
  const legend = mode === "single" ? null : h("div.legend", { style: "padding: 0 0.75rem" },
    badge("added"), badge("removed"), badge("changed"), h("span.muted", {}, `${state.compare} → ${state.version}`));
  return h("section.panel.canvas-wrap", { "aria-label": "3D view" }, h("header", {}, tools), progress, body,
    cur.glb ? cameraControls() : null, legend);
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
    h("button.btn", { type: "button", onClick: () => stage?.fit(true) }, "Reset view"),
    h("span.muted", {}, "Keyboard: focus the view, then arrows, Shift+arrows, + and −."));
}

/** The inspector with nothing selected: the assembly's totals, its last change, the current gate and checks. */
async function assemblySummary(cur, list, asm, ifs, flow) {
  const prev = list.slice(0, list.indexOf(cur)).filter((v) => v.glb).at(-1);
  const changed = prev ? await pairChanges(prev.label, cur.label, list) : new Map();
  const count = (c) => [...changed.values()].filter((x) => x === c).length;
  const gate = flow.gates.find((g) => g.stage === flow.stage);
  const stageTitle = flow.stages.find((s) => s.id === flow.stage)?.title ?? flow.stage;
  return h("div.stack", {},
    h("div", {}, h("span.label", {}, "Assembly · nothing selected"), h("h3", {}, `${cur.label} · ${cur.parts.length} parts`)),
    props([["Subassemblies", String(asm.subassemblies.length)], ["Interfaces", String(ifs.interfaces.length)],
      ["Operations", String(asm.operations.length)]]),
    h("h3.label", {}, "Last change"),
    prev ? h("div.stack", {}, h("p", {}, `Since ${prev.label}: ${count("changed")} parts changed, ${count("added")} added, ${count("removed")} removed.`),
      cur.glb ? button(`Compare with ${prev.label}`, { onClick: () => goto({ cmp: prev.label }) }) : null)
      : h("p.muted", {}, "No earlier model to compare with."),
    gate ? h("h3.label", {}, `Gate: ${stageTitle}`) : null,
    gate ? h("div.btn-row", {}, badge(liveGates[gate.id]?.state ?? gate.state), h("a", { href: `#/gate/${gate.id}` }, "Open the gate card")) : null,
    h("h3.label", {}, `Checks on ${cur.label}`),
    cur.checks.length ? h("div.btn-row", {}, cur.checks.map((c) => badge(c.result, c.family))) : h("p.muted", {}, "No check ran on this version."),
    h("p.muted", {}, "Pick a part in the 3D view or the tree to inspect it."));
}

function rerender() {
  window.dispatchEvent(new HashChangeEvent("hashchange"));
}

/** Version and compare live in the URL, so a link or a reload shows the same view. */
function goto({ v = state.version, cmp = state.compare }) {
  location.hash = `#/viewer?v=${v}${cmp ? `&cmp=${cmp}` : ""}`;
}
