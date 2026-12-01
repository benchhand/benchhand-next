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
  layer = document.getElementById("callouts");
  if (!layer) return;
  const key = `${state.version}|${state.base}|${state.mode}`;
  if (key !== lastKey) expanded.clear();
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
      entries.push({ pn: p.pn, change: p.change, lines: linesFor(p, i, side), centre: box.getCenter(new THREE.Vector3()) });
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
  if (focusKey) layer.querySelector(`[data-key="${focusKey}"]`)?.focus();
}

export function clearLabels() {
  panes = [];
  document.getElementById("callouts")?.replaceChildren();
}

/** Where a part's centre lands in its pane, clamped to the pane edge when it leaves the view. */
function anchor(centre, camera, w, h) {
  const p = centre.clone().project(camera);
  let x = p.x;
  let y = p.y;
  const behind = p.z > 1;
  if (behind) { x = -x; y = -y; }
  const out = behind || Math.abs(x) > 1 || Math.abs(y) > 1;
  let px = (x + 1) / 2 * w;
  let py = (1 - y) / 2 * h;
  if (out) {
    // Walk from the pane centre toward the point until the inset edge.
    const cx = w / 2;
    const cy = h / 2;
    const dx = px - cx || 0.001;
    const dy = py - cy || 0.001;
    const t = Math.min(Math.abs((cx - INSET) / dx), Math.abs((cy - INSET) / dy));
    px = cx + dx * t;
    py = cy + dy * t;
  }
  return { x: px, y: py, out, angle: Math.atan2(py - h / 2, px - w / 2) };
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

/**
 * Stack one column's labels by anchor height inside [top, bottom], with the most lines that fit. A label is
 * never moved onto another: when even the folded column is taller than the pane, it runs past the bottom.
 */
function stack(column, top, bottom) {
  column.sort((a, b) => a.a.y - b.a.y);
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
  for (const e of column) { e.top = Math.max(e.a.y - e.h / 2, y); y = e.top + e.h + GAP; }
  // Pushed past the bottom: walk back up so the last label ends at the bottom edge, then forward again so
  // none overlaps the one above it.
  let limit = bottom;
  for (const e of [...column].reverse()) {
    if (e.top + e.h > limit) e.top = Math.max(top, limit - e.h);
    limit = e.top - GAP;
  }
  y = top;
  for (const e of column) { e.top = Math.max(e.top, y); y = e.top + e.h + GAP; }
}

function arrow(x, y, angle, kind) {
  const s = 7;
  const pts = [[s, 0], [-s * 0.6, s * 0.7], [-s * 0.6, -s * 0.7]]
    .map(([px, py]) => `${x + px * Math.cos(angle) - py * Math.sin(angle)},${y + px * Math.sin(angle) + py * Math.cos(angle)}`).join(" ");
  const el = document.createElementNS(NS, "polygon");
  el.setAttribute("points", pts);
  el.setAttribute("class", `callout-arrow change-${kind}`);
  return el;
}

/** Move every label to its place for this frame. */
export function placeLabels(camera) {
  if (!panes.length || !layer?.isConnected) return;
  const base = layer.getBoundingClientRect();
  const marks = [];
  for (const pane of panes) {
    const r = pane.view.container.getBoundingClientRect();
    const ox = r.left - base.left;
    const oy = r.top - base.top;
    const maxW = Math.max(120, r.width / 2 - EDGE * 2);
    const left = [];
    const right = [];
    for (const e of pane.entries) {
      e.a = anchor(e.centre, camera, r.width, r.height);
      e.right = e.a.x > r.width / 2;
      (e.right ? right : left).push(e);
      e.el.style.maxWidth = `${maxW}px`;
      e.el.classList.toggle("is-selected", isSelected(e.pn));
    }
    // Keep the bottom-left legend and bottom-right tools clear.
    const bottom = r.height - 56;
    stack(left, EDGE, bottom);
    stack(right, EDGE, bottom);
    for (const e of pane.entries) {
      const x = e.right ? ox + r.width - EDGE - e.w : ox + EDGE;
      e.el.style.transform = `translate(${Math.round(x)}px, ${Math.round(oy + e.top)}px)`;
      e.el.classList.toggle("right", e.right);
      const ex = e.right ? x : x + e.w;
      const ey = oy + e.top + Math.min(e.h / 2, rowH);
      const elbow = e.right ? ex - 24 : ex + 24;
      const ax = ox + e.a.x;
      const ay = oy + e.a.y;
      const line = document.createElementNS(NS, "polyline");
      line.setAttribute("points", `${ax},${ay} ${elbow},${ey} ${ex},${ey}`);
      line.setAttribute("class", `callout-line change-${e.change}`);
      marks.push(line);
      if (e.a.out) marks.push(arrow(ax, ay, e.a.angle, e.change));
      else {
        const dot = document.createElementNS(NS, "circle");
        dot.setAttribute("cx", ax); dot.setAttribute("cy", ay); dot.setAttribute("r", "3");
        dot.setAttribute("class", `callout-dot change-${e.change}`);
        marks.push(dot);
      }
    }
  }
  svg.replaceChildren(...marks);
}
