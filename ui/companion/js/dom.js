// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// A small element builder. `h("button.btn", {onClick}, child...)`: the tag may carry classes after dots and
// an id after a hash. A null, false or undefined attribute or child is skipped.

import { copy } from "./copy.js";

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
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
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

/** An icon button whose accessible name and tooltip are the same words. */
export const iconButton = (name, label, attrs = {}) =>
  h("button.btn.btn-icon", { type: "button", "aria-label": label, title: label, ...attrs }, icon(name));

const STATUS_ICON = { fail: "circle-x", warn: "circle-help", pass: "circle-check", nodata: "circle-minus", stale: "triangle-alert", accepted: "circle-dot" };

/** A status: shape, word and colour from one value, so none of them stands alone (WCAG 1.4.1). */
export const status = (kind, words = copy.status[kind]) =>
  h(`span.status.status-${kind}`, {}, icon(STATUS_ICON[kind]), h("span", {}, words));

/** A short term with its definition on hover, focus and tap. */
export function term(text, definition) {
  if (!definition) return text;
  const id = `tip-${Math.random().toString(36).slice(2, 8)}`;
  return h("span.term", {},
    h("button.term-text", { type: "button", "aria-describedby": id }, text),
    h("span.tip", { role: "tooltip", id }, definition));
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
