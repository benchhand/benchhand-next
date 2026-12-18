// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// Picking parts on the model. A click selects the part under the cursor; Shift, Cmd or Ctrl adds it to the
// selection or takes it out; a click on empty space clears a plain selection. Clicking again on the same spot
// (within 4 px) steps into the stack of parts under the cursor, outermost first, with a "2 of 4 · GHA-0118" hint
// by the cursor. Alt-click or a right-click opens a pick menu listing that stack, which previews each part as it
// is hovered or focused. Hidden parts are never picked. Customer equipment comes after the product's own parts,
// since it is drawn translucent around them.

import { copy } from "./copy.js";
import { h } from "./dom.js";
import { state, picked, isHidden } from "./state.js";

const SAME_SPOT = 4; // px between two clicks that count as the same spot
const DRAG = 4;      // px a pointer may move before the press is a drag that orbits
const HINT_MS = 1600;

let ctx = null;      // { stage, three, reference, titleOf, preview }
let last = null;     // { x, y, stack, at }
let hintTimer = 0;

/** The parts under a client point in one view, outermost first; hidden parts are skipped. */
export function stackAt(view, clientX, clientY) {
  const { THREE } = ctx.three;
  const el = view.renderer.domElement;
  const r = el.getBoundingClientRect();
  const ray = new THREE.Raycaster();
  ray.setFromCamera(new THREE.Vector2(((clientX - r.left) / r.width) * 2 - 1, -((clientY - r.top) / r.height) * 2 + 1), view.camera);
  const hits = ray.intersectObjects(view.root ? [view.root, ...view.scene.children.filter((o) => o.isMesh)] : [], true);
  const own = [];
  const equipment = [];
  for (const hit of hits) {
    if (!hit.object.visible) continue;
    const pn = ctx.three.partOf(hit.object);
    if (!pn || isHidden(pn) || own.includes(pn) || equipment.includes(pn)) continue;
    (ctx.reference.has(pn) ? equipment : own).push(pn);
  }
  return [...own, ...equipment];
}

const viewOf = (target) => ctx.stage.views.find((v) => v.renderer.domElement === target);
const adds = (e) => e.shiftKey || e.metaKey || e.ctrlKey;

function choose(pn, add) {
  ctx.select(picked(pn, add));
}

function onClick(e, view) {
  const stack = stackAt(view, e.clientX, e.clientY);
  if (!stack.length) {
    last = null;
    hideHint();
    if (!adds(e) && state.selected.length) ctx.select([]);
    return;
  }
  const again = last && Math.hypot(e.clientX - last.x, e.clientY - last.y) <= SAME_SPOT && last.stack.join() === stack.join();
  const at = again ? (last.at + 1) % stack.length : 0;
  last = { x: e.clientX, y: e.clientY, stack, at };
  const pn = stack[at];
  // Stepping into the stack replaces the part the last click picked, so the selection holds the deeper one.
  if (again && !adds(e)) ctx.select([pn]);
  else if (again) ctx.select([...state.selected.filter((x) => x !== last.stack[(at - 1 + stack.length) % stack.length]), pn]);
  else choose(pn, adds(e));
  if (stack.length > 1) showHint(e, copy.pick.hint(at + 1, stack.length, pn));
  else hideHint();
}

/* ---- The hint by the cursor ---- */

function hintEl() {
  return document.getElementById("pick-hint") ?? document.getElementById("viewer").appendChild(h("div.pick-hint#pick-hint", { "aria-live": "polite", hidden: true }));
}
function placeAt(el, e) {
  const box = document.getElementById("viewer").getBoundingClientRect();
  el.style.left = `${Math.min(e.clientX - box.left + 12, box.width - el.offsetWidth - 8)}px`;
  el.style.top = `${Math.min(e.clientY - box.top + 12, box.height - el.offsetHeight - 8)}px`;
}
function showHint(e, words) {
  const el = hintEl();
  el.textContent = words;
  el.hidden = false;
  placeAt(el, e);
  clearTimeout(hintTimer);
  hintTimer = setTimeout(hideHint, HINT_MS);
}
function hideHint() {
  const el = document.getElementById("pick-hint");
  if (el) el.hidden = true;
}

/* ---- The pick menu ---- */

function closeMenu(refocus = true) {
  const menu = document.getElementById("pick-menu");
  if (!menu) return;
  const back = menu.returnTo;
  menu.remove();
  ctx.preview(null);
  if (refocus) back?.focus();
}

function openMenu(e, view) {
  closeMenu(false);
  const stack = stackAt(view, e.clientX, e.clientY);
  if (!stack.length) return;
  const item = (pn) => h("button.pick-item", { type: "button", role: "menuitemcheckbox", "data-key": `pick:${pn}`,
    "aria-checked": String(state.selected.includes(pn)),
    onMouseenter: () => ctx.preview(pn), onFocus: () => ctx.preview(pn),
    onClick: (ev) => { closeMenu(); choose(pn, adds(ev) || adds(e)); } },
  h("span.ref-box", {}, pn), h("span.pick-title", {}, ctx.titleOf(pn) ?? ""), ctx.reference.has(pn) ? h("span.muted", {}, copy.pick.equipment) : null);
  const menu = h("div.pick-menu#pick-menu", { role: "menu", "aria-label": copy.pick.menu(stack.length),
    onMouseleave: () => ctx.preview(null), onKeydown: menuKey },
  h("p.pick-head", { "aria-hidden": "true" }, copy.pick.menu(stack.length)), stack.map(item));
  menu.returnTo = view.renderer.domElement;
  document.getElementById("viewer").append(menu);
  placeAt(menu, e);
  menu.querySelector(".pick-item")?.focus();
}

function menuKey(e) {
  const items = [...e.currentTarget.querySelectorAll(".pick-item")];
  const at = items.indexOf(document.activeElement);
  const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: items.length - 1 }[e.key];
  if (to !== undefined) { e.preventDefault(); items[(to + items.length) % items.length].focus(); }
  else if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); e.stopPropagation(); closeMenu(); }
}

/** Bind picking to the views container. `context` carries the stage, three, the customer equipment, a part's
 * title, the preview painter and `select`, which sets the selection without moving the camera. */
export function bindPicking(views, context) {
  ctx = context;
  let down = null;
  views.addEventListener("pointerdown", (e) => { down = viewOf(e.target) ? { x: e.clientX, y: e.clientY, button: e.button } : null; });
  views.addEventListener("pointerup", (e) => {
    const view = viewOf(e.target);
    if (!down || !view || Math.hypot(e.clientX - down.x, e.clientY - down.y) > DRAG) { down = null; return; }
    const { button } = down;
    down = null;
    if (button === 2) return; // the contextmenu event opens the menu
    if (button !== 0) return;
    if (e.altKey) openMenu(e, view);
    else onClick(e, view);
  });
  views.addEventListener("contextmenu", (e) => {
    const view = viewOf(e.target);
    if (!view) return;
    e.preventDefault();
    openMenu(e, view);
  });
  document.addEventListener("pointerdown", (e) => { if (!e.target.closest?.("#pick-menu")) closeMenu(false); }, true);
}
