// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// Part labels on the model: each changed part carries a boxed part number with one recorded change per line,
// joined to the part by a leader. Labels sit in two columns at the pane's left and right edges, stacked by
// the height of their anchors, so they never overlap. A column that would run past the pane shows fewer lines
// per label (3, then 1, then the part number alone); "+N more" opens the rest in place. A part whose centre
// leaves the view keeps its label: the anchor clamps to the pane edge and an arrow there points the way.
// Side by side gives each pane its own labels with that version's values.
//
// The label elements are built once per compare and moved every frame, so focus on a "+N more" button holds
// while the camera moves.

import { copy } from "./copy.js";
import { h, fmt } from "./dom.js";
import { state, isSelected, isHidden } from "./state.js";

const LEVELS = [3, 1, 0];      // lines per label, from the most to the least
const EDGE = 16;               // px between a label column and the pane edge: the viewer bar's inset
const GAP = 8;                 // px between stacked labels (the 4/8 scale)
const INSET = 8;               // px the clamped anchor keeps from the pane edge
const NS = "http://www.w3.org/2000/svg";
/** A coordinate to 0.01 px: still a sub-pixel point for the anti-aliasing, without a long float in the DOM. */
const q = (n) => Math.round(n * 100) / 100;

let THREE = null;
let panes = [];                // [{view, entries:[...]}]
let layer = null;
let svg = null;
let rowH = 16;
let listPad = 4;               // px of padding the line list adds when it shows any line
const expanded = new Set();    // `${pane}:${pn}` opened with +N more
let lastKey = "";

/** The lines a label shows for one part, in one pane. Side by side shows that version's value alone. */
function linesFor(p, paneIndex, side) {
  if (!p.params?.length) return [{ name: copy.viewer.change[p.change] ?? copy.changes.change[p.change] }].filter((l) => l.name);
  if (!side) return p.params.map((x) => ({ name: x.name, value: copy.viewer.paramChange(fmt(x.from), fmt(x.to)) }));
  return p.params.map((x) => ({ name: x.name, value: fmt(paneIndex === 0 ? x.from : x.to) }));
}
/** One label line: the parameter name, then its values in tabular figures. */
const lineEl = (l) => h("li", {}, h("span.callout-name", {}, l.name), l.value === undefined ? null : [" ", h("span.callout-value", {}, l.value)]);

function entryEl(e, paneIndex) {
  const key = `${paneIndex}:${e.pn}`;
  const more = h("button.callout-more", { type: "button", "data-key": `label:${key}`, "aria-expanded": "false",
    onClick: () => { if (expanded.has(key)) expanded.delete(key); else expanded.add(key); e.level = -1; },
    onKeydown: (ev) => { if (ev.key === "Escape" && expanded.has(key)) { ev.stopPropagation(); expanded.delete(key); e.level = -1; } } });
  const items = e.lines.map(lineEl);
  const el = h(`div.callout.change-${e.change}`, { dataset: { pn: e.pn } },
    h("div.callout-head", {}, h("span.callout-pn", {}, e.pn), more), h("ul.callout-list", {}, items));
  Object.assign(e, { el, items, more, key, level: -1, w: 0, h: 0 });
  return el;
}

/** Show `n` lines of a label (all of them when it is expanded), and measure it. */
function applyLevel(e, n) {
  const open = expanded.has(e.key);
  const shown = open ? e.lines.length : Math.min(n, e.lines.length);
  if (e.level === shown && e.open === open) return;
  e.items.forEach((li, i) => { li.hidden = i >= shown; });
  e.el.classList.toggle("is-folded", shown === 0);
  const rest = e.lines.length - shown;
  e.more.hidden = !open && rest === 0;
  e.more.textContent = open ? copy.viewer.less : copy.viewer.more(rest);
  e.more.setAttribute("aria-expanded", String(open));
  e.more.setAttribute("aria-label", open ? copy.viewer.lessLabel(e.pn) : copy.viewer.moreLabel(e.pn, rest));
  e.level = shown;
  e.open = open;
  e.fitFor = null;
  if (!open) {
    const list = e.el.querySelector(".callout-list");
    list.style.removeProperty("grid-template-rows");
    list.style.removeProperty("grid-auto-flow");
  }
  e.w = e.el.offsetWidth;
  e.h = e.el.offsetHeight;
}

/** The height a label would take at `n` lines, from its measured height at its current level. "+N more" sits
 * beside the part number, so it adds no line of its own. */
function heightAt(e, n) {
  if (expanded.has(e.key)) return e.h;
  const shown = Math.min(n, e.lines.length);
  const pad = shown > 0 && e.level === 0 ? listPad : shown === 0 && e.level > 0 ? -listPad : 0;
  return e.h + (shown - e.level) * rowH + pad;
}

/**
 * Build the labels for the panes. `parts` is the compare's part list ({pn, change, params}); `views` the stage's
 * views, the compared version first in side by side. A part with no geometry in a pane, or hidden, gets no label there.
 */
export function setLabels(three, views, parts, side) {
  THREE = three.THREE;
  partOf = three.partOf;
  layer = document.getElementById("callouts");
  if (!layer) return;
  const key = `${state.version}|${state.base}|${state.mode}`;
  if (key !== lastKey) { expanded.clear(); memory.clear(); }
  lastKey = key;
  const focusKey = layer.contains(document.activeElement) ? document.activeElement.dataset.key : null;
  const shown = parts.filter((p) => !isHidden(p.pn));
  panes = views.map((view, i) => {
    const entries = [];
    for (const p of shown) {
      const meshes = view.parts.get(p.pn);
      if (!meshes?.length) continue;
      if (!side && p.change === "removed" && state.mode !== "overlay") continue;
      const box = new THREE.Box3();
      for (const m of meshes) box.expandByObject(m);
      const e = { pn: p.pn, change: p.change, lines: linesFor(p, i, side), centre: box.getCenter(new THREE.Vector3()), meshes };
      // A label that was on screen before this rebuild keeps its side, height and anchor point.
      Object.assign(e, memory.get(`${i}:${p.pn}`) ?? {});
      entries.push(e);
    }
    return { view, entries };
  });
  svg = document.createElementNS(NS, "svg");
  svg.setAttribute("class", "callout-lines");
  svg.setAttribute("aria-hidden", "true");
  layer.replaceChildren(svg, ...panes.flatMap((p, i) => p.entries.map((e) => entryEl(e, i))));
  const probe = panes.flatMap((p) => p.entries)[0];
  if (probe) {
    rowH = probe.items[0]?.getBoundingClientRect().height || rowH;
    const cs = getComputedStyle(probe.el.querySelector(".callout-list"));
    listPad = (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0);
  }
  for (const pane of panes) for (const e of pane.entries) if (!e.local) pickAnchor(e, pane.view);
  if (focusKey) layer.querySelector(`[data-key="${focusKey}"]`)?.focus();
}

export function clearLabels() {
  panes = [];
  document.getElementById("callouts")?.replaceChildren();
}

/* ---- Motion: the layout holds while the camera moves and settles once it stops ---- */

const SETTLE_MS = 250;          // after the camera stops, the one relayout that may swap sides and re-pick
const SPEED = 600;              // px/s a label box may move toward its place
const TAU = 0.08;               // s, the time constant of the exponential ease
const BAND = 0.15;              // of the pane width: how far past the centre line an anchor goes before its label swaps
const ANCHOR_EASE_MS = 200;
const reduced = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

let partOf = null;
let moving = false;             // OrbitControls between start and end
let lastChange = 0;             // when the camera last moved
let lastPose = "";
let lastFrame = 0;
let settledAt = 0;              // the settle pass that has run
const memory = new Map();       // `${pane}:${pn}` -> {right, y, local, mesh}, across rebuilds

/** viewer.js reports OrbitControls start and end. */
export function cameraMoving(on) {
  moving = on;
  lastChange = performance.now();
}

function motionState(camera, now) {
  const pose = camera.matrixWorld.elements.map((v) => v.toFixed(5)).join();
  if (pose !== lastPose) { lastPose = pose; lastChange = now; }
  const still = !moving && now - lastChange >= SETTLE_MS;
  const settle = still && settledAt < lastChange;
  if (settle) settledAt = now;
  return { inMotion: !still, settle };
}

/* ---- Anchors: a point on the part's surface, fixed in that mesh's own frame ---- */

const ray = () => new THREE.Raycaster();

/** The first visible, opaque thing a ray from the camera to `world` hits before it, other than the part itself. */
function occluded(view, e, world) {
  const r = ray();
  const from = view.camera.position;
  const dir = world.clone().sub(from);
  const far = dir.length();
  r.set(from, dir.normalize());
  r.far = far - far * 1e-3;
  for (const hit of r.intersectObject(view.root, true)) {
    const m = hit.object;
    if (!m.visible || (m.material?.transparent && m.material.opacity < 0.5)) continue;
    if (partOf(m) !== e.pn) return true;
  }
  return false;
}

/** Pick the anchor: the first hit on the part along the ray to its centre; failing that, the mesh vertex nearest
 * the centre that nothing covers; failing that, that vertex anyway. Stored in the mesh's local frame. */
function pickAnchor(e, view, ease = false) {
  if (!view.root) return;
  const r = ray();
  const from = view.camera.position;
  r.set(from, e.centre.clone().sub(from).normalize());
  const hit = r.intersectObjects(e.meshes, false).find((x) => x.object.visible);
  let mesh = hit?.object;
  let world = hit?.point;
  if (!world) {
    const v = new THREE.Vector3();
    const cands = [];
    for (const m of e.meshes) {
      const pos = m.geometry?.attributes?.position;
      if (!pos) continue;
      const stride = Math.max(1, Math.floor(pos.count / 200));
      for (let i = 0; i < pos.count; i += stride) {
        const w = m.localToWorld(v.fromBufferAttribute(pos, i).clone());
        cands.push({ m, w, d: w.distanceTo(e.centre) });
      }
    }
    cands.sort((x, y) => x.d - y.d);
    const pick = cands.slice(0, 24).find((c) => !occluded(view, e, c.w)) ?? cands[0];
    mesh = pick?.m;
    world = pick?.w;
  }
  if (!world) return;
  if (ease && e.local) e.fromWorld = e.mesh.localToWorld(e.local.clone());
  e.easeStart = ease ? performance.now() : 0;
  e.mesh = mesh;
  e.local = mesh.worldToLocal(world.clone());
  e.hiddenSince = 0;
  if (layer && moving) layer.dataset.repicks = String(Number(layer.dataset.repicks || 0) + 1);
}

function anchorWorld(e, now) {
  const w = e.mesh.localToWorld(e.local.clone());
  if (!e.easeStart) return w;
  const t = Math.min(1, (now - e.easeStart) / ANCHOR_EASE_MS);
  if (t >= 1 || reduced()) { e.easeStart = 0; return w; }
  return e.fromWorld.clone().lerp(w, 1 - (1 - t) ** 3);
}

/** Where the anchor lands in its pane. Off screen, it clamps to the inset edge along the direction from the pane
 * centre; behind the camera it keeps the last on-screen direction, so the arrow never flips. */
function anchor(e, world, camera, w, h) {
  const p = world.clone().project(camera);
  const behind = p.z > 1;
  let px = (p.x + 1) / 2 * w;
  let py = (1 - p.y) / 2 * h;
  const out = behind || Math.abs(p.x) > 1 || Math.abs(p.y) > 1;
  const cx = w / 2;
  const cy = h / 2;
  if (!out) { e.dir = [px - cx, py - cy]; return { x: px, y: py, out }; }
  const [dx, dy] = behind ? e.dir ?? [0, 1] : [px - cx || 0.001, py - cy || 0.001];
  if (!behind) e.dir = [dx, dy];
  const t = Math.min(Math.abs((cx - INSET) / (dx || 0.001)), Math.abs((cy - INSET) / (dy || 0.001)));
  px = cx + dx * t;
  py = cy + dy * t;
  return { x: px, y: py, out, angle: Math.atan2(dy, dx) };
}

/** Move `from` toward `to`: an exponential ease, capped at SPEED. */
function ease(from, to, dt) {
  if (from === undefined || reduced()) return to;
  const step = (to - from) * (1 - Math.exp(-dt / TAU));
  const cap = SPEED * dt;
  return from + Math.max(-cap, Math.min(cap, step));
}

/** An expanded label taller than `room`: flow its lines into up to three columns so it fits. */
function fitOpen(e, room) {
  const list = e.el.querySelector(".callout-list");
  list.style.removeProperty("grid-template-rows");
  list.style.removeProperty("grid-auto-flow");
  e.h = e.el.offsetHeight;
  if (e.h <= room || e.lines.length < 2) { e.w = e.el.offsetWidth; return; }
  const cols = Math.min(3, Math.ceil(e.h / Math.max(room, rowH * 2)));
  list.style.setProperty("grid-template-rows", `repeat(${Math.ceil(e.lines.length / cols)}, auto)`);
  list.style.setProperty("grid-auto-flow", "column");
  e.w = e.el.offsetWidth;
  e.h = e.el.offsetHeight;
}

/** Keep a column in its last order; two neighbours trade places only when one anchor passes the other by more
 * than a label row. A label new to the column takes its place by anchor height. */
function order(column, prev) {
  const rank = new Map(prev.map((pn, i) => [pn, i]));
  column.sort((a, b) => (rank.has(a.pn) && rank.has(b.pn) ? rank.get(a.pn) - rank.get(b.pn) : a.a.y - b.a.y));
  for (let pass = 0; pass < column.length; pass++) {
    let swapped = false;
    for (let i = 0; i + 1 < column.length; i++) {
      if (column[i].a.y - column[i + 1].a.y > rowH) { [column[i], column[i + 1]] = [column[i + 1], column[i]]; swapped = true; }
    }
    if (!swapped) break;
  }
  return column.map((e) => e.pn);
}

/**
 * The place each label in a column wants inside [top, bottom], with the most lines that fit: by its anchor height,
 * never onto the one above it. When even the folded column is taller than the pane, it runs past the bottom.
 */
function targets(column, top, bottom) {
  for (const e of column) if (e.level < 0) applyLevel(e, LEVELS[0]);
  const room = bottom - top;
  const level = LEVELS.find((n) => column.reduce((s, e) => s + heightAt(e, n) + GAP, -GAP) <= room) ?? 0;
  for (const e of column) applyLevel(e, level);
  const open = column.filter((e) => e.open);
  const closed = column.filter((e) => !e.open).reduce((s, e) => s + e.h + GAP, 0);
  const fitKey = `${Math.round(room)}|${Math.round(closed)}`;
  if (open.some((e) => e.fitFor !== fitKey)) {
    for (const e of open) { fitOpen(e, (room - closed) / open.length - GAP); e.fitFor = fitKey; }
  }
  let y = top;
  for (const e of column) { e.want = Math.max(e.a.y - e.h / 2, y); y = e.want + e.h + GAP; }
  let limit = bottom;
  for (const e of [...column].reverse()) {
    if (e.want + e.h > limit) e.want = Math.max(top, limit - e.h);
    limit = e.want - GAP;
  }
  y = top;
  for (const e of column) { e.want = Math.max(e.want, y); y = e.want + e.h + GAP; }
}

/** Ease each label toward its place, then push down any that would overlap the one above: no overlap wins. */
function settleColumn(column, top, dt, hold) {
  let y = top;
  for (const e of column) {
    e.top = hold && e.top !== undefined ? e.top : ease(e.top, e.want, dt);
    e.top = Math.max(e.top, y);
    y = e.top + e.h + GAP;
  }
}

function arrow(x, y, angle, kind) {
  const s = 7;
  const pts = [[s, 0], [-s * 0.6, s * 0.7], [-s * 0.6, -s * 0.7]]
    .map(([px, py]) => `${q(x + px * Math.cos(angle) - py * Math.sin(angle))},${q(y + px * Math.sin(angle) + py * Math.cos(angle))}`).join(" ");
  const el = document.createElementNS(NS, "polygon");
  el.setAttribute("points", pts);
  el.setAttribute("class", `callout-arrow change-${kind}`);
  return el;
}

/** One leader: a halo in the surface colour under the line, both at sub-pixel points. */
function leader(points, kind, dim, e) {
  const make = (cls) => {
    const el = document.createElementNS(NS, "polyline");
    el.setAttribute("points", points);
    el.setAttribute("class", cls);
    return el;
  };
  const line = make(`callout-line change-${kind}${dim ? " is-occluded" : ""}`);
  // For tools/orbit.py: the part, whether the anchor is clamped to the edge, and where the stored point projects.
  line.dataset.pn = e.pn;
  line.dataset.out = String(!!e.a.out);
  line.dataset.rigid = `${q(e.rigid.x)},${q(e.rigid.y)}`;
  return [make("callout-halo"), line];
}

/** Choose each label's side. It keeps its side until its anchor passes the centre line by BAND of the pane
 * width, and swaps only on the settle pass, never while the camera moves. */
function side(e, w, settle) {
  if (e.right === undefined) { e.right = e.a.x > w / 2; return; }
  if (!settle) return;
  const off = (e.a.x - w / 2) / w;
  if (e.right && off < -BAND) e.right = false;
  else if (!e.right && off > BAND) e.right = true;
}

/** Move every label to its place for this frame. */
export function placeLabels(camera) {
  if (!panes.length || !layer?.isConnected) return;
  const now = performance.now();
  const dt = Math.min(0.1, lastFrame ? (now - lastFrame) / 1000 : 0.016);
  lastFrame = now;
  const { inMotion, settle } = motionState(camera, now);
  const hold = inMotion && reduced();
  const base = layer.getBoundingClientRect();
  const marks = [];
  for (const [pi, pane] of panes.entries()) {
    const r = pane.view.container.getBoundingClientRect();
    const ox = r.left - base.left;
    const oy = r.top - base.top;
    const maxW = Math.max(120, r.width / 2 - EDGE * 2);
    // A new pane size or root font size changes every label's measure: measure again.
    const size = `${Math.round(r.width)}|${Math.round(r.height)}|${getComputedStyle(document.documentElement).fontSize}`;
    if (pane.size !== size) {
      pane.size = size;
      for (const e of pane.entries) { e.el.style.maxWidth = `${maxW}px`; e.level = -1; }
      const probe = pane.entries[0]?.items[0];
      if (probe) rowH = probe.getBoundingClientRect().height || rowH;
    }
    for (const e of pane.entries) {
      if (!e.local) continue;
      const world = anchorWorld(e, now);
      // Occlusion is read at 10 Hz; a covered anchor is drawn hollow and kept until the camera settles.
      if (!e.occAt || now - e.occAt > 100 || settle) {
        e.occAt = now;
        e.covered = occluded(pane.view, e, world);
        if (e.covered && !e.hiddenSince) e.hiddenSince = now;
        if (!e.covered) e.hiddenSince = 0;
      }
      const raw = anchor(e, world, camera, r.width, r.height);
      const at = e.mesh.localToWorld(e.local.clone()).project(camera);
      e.rigid = { x: ox + (at.x + 1) / 2 * r.width, y: oy + (1 - at.y) / 2 * r.height };
      // The clamped edge point eases like a label, so the arrow slides along the edge.
      e.a = raw.out ? { ...raw, x: ease(e.a?.out ? e.a.x : undefined, raw.x, dt), y: ease(e.a?.out ? e.a.y : undefined, raw.y, dt) } : raw;
      if (settle && (e.covered || raw.out) && e.hiddenSince && now - e.hiddenSince >= SETTLE_MS) pickAnchor(e, pane.view, true);
      side(e, r.width, settle);
      e.el.style.maxWidth = `${maxW}px`;
      e.el.classList.toggle("is-selected", isSelected(e.pn));
    }
    const live = pane.entries.filter((e) => e.a);
    const left = live.filter((e) => !e.right);
    const right = live.filter((e) => e.right);
    pane.order = pane.order ?? { left: [], right: [] };
    pane.order.left = order(left, pane.order.left);
    pane.order.right = order(right, pane.order.right);
    // Keep the bottom-left legend and bottom-right tools clear.
    const bottom = r.height - 56;
    targets(left, EDGE, bottom);
    targets(right, EDGE, bottom);
    for (const e of [...left, ...right]) if (e.right !== e.wasRight) { e.top = e.top ?? e.want; e.wasRight = e.right; }
    settleColumn(left, EDGE, dt, hold);
    settleColumn(right, EDGE, dt, hold);
    for (const e of live) {
      const x = e.right ? ox + r.width - EDGE - e.w : ox + EDGE;
      e.el.style.transform = `translate(${Math.round(x)}px, ${Math.round(oy + e.top)}px)`;
      e.el.classList.toggle("right", e.right);
      const ex = e.right ? x : x + e.w;
      const ey = oy + e.top + Math.min(e.h / 2, rowH);
      const elbow = e.right ? ex - 24 : ex + 24;
      const ax = ox + e.a.x;
      const ay = oy + e.a.y;
      marks.push(...leader(`${q(ax)},${q(ay)} ${q(elbow)},${q(ey)} ${q(ex)},${q(ey)}`, e.change, e.covered && !e.a.out, e));
      if (e.a.out) marks.push(arrow(ax, ay, e.a.angle, e.change));
      else {
        const dot = document.createElementNS(NS, "circle");
        dot.setAttribute("cx", q(ax)); dot.setAttribute("cy", q(ay)); dot.setAttribute("r", "3");
        dot.setAttribute("class", `callout-dot change-${e.change}${e.covered ? " is-occluded" : ""}`);
        marks.push(dot);
      }
      memory.set(`${pi}:${e.pn}`, { right: e.right, wasRight: e.wasRight, top: e.top, local: e.local, mesh: e.mesh, dir: e.dir });
    }
  }
  svg.replaceChildren(...marks);
}
