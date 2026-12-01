// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// A small element builder. `h("button.btn", {onClick}, child...)`: the tag may carry classes after dots and
// an id after a hash. A null, false or undefined attribute or child is skipped.

import { copy } from "./copy.js";

/** Record text without its input hashes. A digest is for the agents that check the record; the page can't verify
 * it, so it never shows one. The data keeps it, and the downloaded report or JSON carries it in full. */
const DIGEST = /\s*\b(?:input_)?(?:sha-?256|sha1|md5|digest|hash)\b[\s:=]*\b[0-9a-f]{12,}\b/gi;
const HEX = /\b(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{12,}\b/gi;
export function withoutDigests(text) {
  if (!/[0-9a-f]{12}/i.test(text)) return text;
  return text.replace(DIGEST, "").replace(HEX, "").replace(/,\s*([,)])/g, "$1").replace(/\(\s*\)/g, "")
    .replace(/ {2,}/g, " ").replace(/ ([,.)])/g, "$1");
}

export function h(spec, attrs = {}, ...children) {
  const [, tag = "div", rest = ""] = spec.match(/^([a-z0-9-]*)(.*)$/i);
  const el = document.createElement(tag || "div");
  for (const part of rest.match(/[.#][^.#]+/g) ?? []) {
    if (part[0] === ".") el.classList.add(part.slice(1));
    else el.id = part.slice(1);
  }
  for (const [key, value] of Object.entries(attrs ?? {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith("on") && typeof value === "function") el.addEventListener(key.slice(2).toLowerCase(), value);
    else if (key === "dataset") Object.assign(el.dataset, value);
    else if (key === "style") for (const [p, v] of Object.entries(value)) el.style.setProperty(p, v);
    else el.setAttribute(key, value === true ? "" : String(value));
  }
  append(el, children);
  return el;
}

function append(el, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false || child === "") continue;
    el.append(child instanceof Node ? child : document.createTextNode(withoutDigests(String(child))));
  }
}

/** Replace an element's children, skipping empty ones. */
export function fill(el, ...children) {
  el.replaceChildren();
  append(el, children);
  return el;
}

/** A vendored Lucide icon, drawn as a CSS mask so it takes the text colour. Decorative: the label carries meaning. */
export const icon = (name) => h(`span.icon.icon-${name}`, { "aria-hidden": "true" });

/** A record value as text: numbers to at most four decimals, a missing value as the fixed word. */
export const fmt = (v) => {
  if (v === null || v === undefined) return copy.changes.empty;
  return typeof v === "number" ? String(Number(v.toFixed(4))) : String(v);
};

/** An icon button whose accessible name and tooltip are the same words. */
export const iconButton = (name, label, attrs = {}) =>
  h("button.btn.btn-icon", { type: "button", "aria-label": label, title: label, ...attrs }, icon(name));

const STATUS_ICON = { fail: "circle-x", warn: "circle-help", pass: "circle-check", nodata: "circle-minus", stale: "triangle-alert", accepted: "circle-dot" };

/** A status: shape, word and colour from one value, so none of them stands alone (WCAG 1.4.1). */
export const status = (kind, words = copy.status[kind]) =>
  h(`span.status.status-${kind}`, {}, icon(STATUS_ICON[kind]), h("span", {}, words));

/** A short term with its definition on hover, focus and tap. `attrs` go on the term's button, so a control (a
 * disclosure, say) can carry its own definition. The definition stays while the pointer is on it,
 * closes on Escape, and is moved back inside the viewport when it would leave it (WCAG 1.4.13). */
export function term(text, definition, key = null, { className = "", ...attrs } = {}) {
  if (!definition) return text;
  const id = `tip-${Math.random().toString(36).slice(2, 8)}`;
  const tip = h("span.tip", { role: "tooltip", id }, definition);
  const button = h("button.term-text", { type: "button", "aria-describedby": id, "data-key": key ?? (typeof text === "string" ? `term:${text}` : null), ...attrs }, text);
  if (className) button.classList.add(...className.split(" "));
  const wrap = h("span.term", {}, button, tip);
  const open = () => {
    wrap.classList.add("open");
    tip.style.removeProperty("--tip-shift");
    const r = tip.getBoundingClientRect();
    const over = r.right - (document.documentElement.clientWidth - 8);
    const under = 8 - r.left;
    if (over > 0) tip.style.setProperty("--tip-shift", `${-over}px`);
    else if (under > 0) tip.style.setProperty("--tip-shift", `${under}px`);
    tip.style.removeProperty("--tip-lift");
    wrap.classList.remove("tip-side");
    // A disclosure's definition opens beside it, at the inline end, so it covers neither the card's own text above
    // nor what the disclosure opens below. Without room there, it opens above.
    const disclosure = button.hasAttribute("aria-expanded");
    if (disclosure) {
      wrap.classList.add("tip-side");
      if (tip.getBoundingClientRect().right <= document.documentElement.clientWidth - 8) return;
      wrap.classList.remove("tip-side");
    }
    if (disclosure ? r.top - r.height - wrap.offsetHeight > 8 : r.bottom > innerHeight - 8 && r.top - r.height - wrap.offsetHeight > 8) {
      // No room below: open above the term.
      tip.style.setProperty("--tip-lift", `${-(r.height + wrap.offsetHeight)}px`);
    }
  };
  const close = () => wrap.classList.remove("open");
  wrap.addEventListener("pointerenter", open);
  wrap.addEventListener("pointerleave", () => { if (!wrap.contains(document.activeElement)) close(); });
  wrap.addEventListener("focusin", open);
  wrap.addEventListener("focusout", close);
  wrap.addEventListener("click", () => { if (button.getAttribute("aria-expanded") === "true") close(); else open(); });
  wrap.addEventListener("keydown", (e) => { if (e.key === "Escape" && wrap.classList.contains("open")) { e.stopPropagation(); close(); } });
  return wrap;
}
const closeAllTips = (e) => {
  if (e.key !== "Escape") return;
  const open = document.querySelectorAll(".term.open");
  for (const t of open) t.classList.remove("open");
  // Escape closed a definition: it closes nothing larger on the same press.
  if (open.length) e.preventDefault();
};
document.addEventListener("keydown", closeAllTips);

/** Redraw a region and put focus back on the control that had it, found by its `data-key` or id. */
export function keepFocus(region, draw) {
  const active = document.activeElement;
  const key = region.contains(active) ? (active.dataset.key ?? (active.id || null)) : null;
  draw();
  if (!key) return;
  const again = region.querySelector(`[data-key="${key}"]`) ?? document.getElementById(key);
  again?.focus();
}

/** A loading row that holds the shape of what it waits for. */
export const skeleton = (lines = 3) => h("div.skeleton", { "aria-hidden": "true" }, Array.from({ length: lines }, () => h("span")));

/** An error with the thing that failed and one way to recover. */
export const errorState = (what, detail, retry) => h("div.state.state-error", { role: "alert" },
  status("fail", copy.load.error(what)), detail ? h("p.muted", {}, detail) : null,
  retry ? h("button.btn", { type: "button", onClick: retry }, copy.load.retry) : null);

/** An empty or no-data state: what is missing, and the next step when there is one. */
export const emptyState = (title, hint, action) => h("div.state", {},
  h("p.state-title", {}, title), hint ? h("p.muted", {}, hint) : null, action ?? null);

export function bytes(n) {
  if (!Number.isFinite(n)) return "";
  return n >= 1e6 ? copy.units.mb((n / 1e6).toFixed(1)) : copy.units.kb(Math.max(1, Math.round(n / 1e3)));
}

/** Speak a sentence through the page's polite live region. */
export function announce(text) {
  const region = document.getElementById("announce");
  if (!region) return;
  region.textContent = "";
  requestAnimationFrame(() => { region.textContent = text; });
}
