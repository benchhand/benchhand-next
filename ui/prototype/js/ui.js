// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// Small components. Each returns a DOM node. stories.html renders every one in each state it has.

/** h("tag.class", {attrs}, ...children). Strings become text nodes; null and false are skipped. */
export function h(spec, attrs = {}, ...children) {
  const [tag, ...classes] = spec.split(".");
  const el = document.createElement(tag || "div");
  if (classes.length) el.className = classes.join(" ");
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith("on")) el.addEventListener(key.slice(2).toLowerCase(), value);
    else if (key === "style") el.style.cssText = value;
    else el.setAttribute(key, value === true ? "" : value);
  }
  append(el, children);
  return el;
}
function append(el, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
}

const STATE_WORDS = {
  approved: "Approved", provisional: "Provisional", full_passed: "Checks passed", void: "Void", open: "Open",
  pending: "Waiting for you", pass: "Pass", fail: "Fail", unknown: "Unknown", added: "Added",
  removed: "Removed", changed: "Changed", accepted: "Accepted", proposed: "Proposed", rejected: "Rejected",
  deprecated: "Deprecated", current: "Current stage", mock: "Mock data",
};
/** A state badge: a word and a shape, never colour alone. */
export const badge = (stateName, text) =>
  h(`span.badge.${stateName}`, {}, text ?? STATE_WORDS[stateName] ?? stateName);

export const mockBadge = (why) => h("span.badge.mock", { title: why }, "Mock data");

/** A button. `busy` shows the loading state; `pressed` makes it a toggle. */
export function button(text, { onClick, kind = "", disabled = false, busy = false, pressed, title, describedBy } = {}) {
  return h(`button.btn${kind ? `.${kind}` : ""}`, {
    type: "button", onClick, disabled: disabled || busy, "aria-busy": busy ? "true" : null,
    "aria-pressed": pressed === undefined ? null : String(pressed), title, "aria-describedby": describedBy,
  }, text);
}

export function panel(title, body, { actions = [], id } = {}) {
  const headingId = id ? `${id}-h` : null;
  return h("section.panel", { "aria-labelledby": headingId, id },
    h("header", {}, h("h2.label", { id: headingId }, title), actions.length ? h("div.btn-row", {}, actions) : null),
    h("div.content", {}, body));
}

export const loading = (label = "Loading") =>
  h("div.stack", { role: "status", "aria-live": "polite" },
    h("span.visually-hidden", {}, label), h("div.skeleton", { style: "width: 60%" }),
    h("div.skeleton", { style: "width: 80%" }), h("div.skeleton", { style: "width: 40%" }));

export const empty = (title, text, action) =>
  h("div.state", {}, h("span.label", {}, title), h("p", {}, text), action || null);

export const errorState = (title, text, action) =>
  h("div.state.error", { role: "alert" }, h("span.label", {}, title), h("p", {}, text), action || null);

/** A table. `rows` are arrays of cells; `onRow(index)` makes rows selectable by click and Enter. */
export function table(headers, rows, { onRow, selected, caption } = {}) {
  const body = rows.map((cells, i) => h(onRow ? "tr.selectable" : "tr", {
    tabindex: onRow ? "0" : null, "aria-selected": onRow ? String(selected?.(i) ?? false) : null,
    onClick: onRow ? () => onRow(i) : null,
    onKeydown: onRow ? (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onRow(i); } } : null,
  }, cells.map((c) => h("td", {}, c))));
  return h("div.table-wrap", {}, h("table", {}, caption ? h("caption.visually-hidden", {}, caption) : null,
    h("thead", {}, h("tr", {}, headers.map((x) => h("th", { scope: "col" }, x)))), h("tbody", {}, body)));
}

export const props = (pairs) =>
  h("dl.props", {}, pairs.filter(([, v]) => v !== undefined && v !== null && v !== "")
    .map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));

/** Tabs with arrow-key movement. `tabs` is [{id, label, render}]. */
export function tabs(list, initial, onChange) {
  const root = h("div");
  const bar = h("div", { role: "tablist" });
  const body = h("div", { role: "tabpanel", tabindex: "0" });
  let current = initial || list[0].id;
  const show = (id, focus) => {
    current = id;
    for (const btn of bar.children) {
      const on = btn.dataset.id === id;
      btn.setAttribute("aria-selected", String(on));
      btn.tabIndex = on ? 0 : -1;
      if (on && focus) btn.focus();
    }
    body.setAttribute("aria-labelledby", `tab-${id}`);
    body.replaceChildren(list.find((t) => t.id === id).render());
    onChange?.(id);
  };
  for (const t of list) {
    bar.append(h("button", { role: "tab", id: `tab-${t.id}`, "data-id": t.id, type: "button",
      onClick: () => show(t.id),
      onKeydown: (e) => {
        const i = list.findIndex((x) => x.id === current);
        const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
        if (step) show(list[(i + step + list.length) % list.length].id, true);
      } }, t.label));
  }
  root.append(bar, body);
  show(current);
  return root;
}

/** One field change: path, old value struck through, new value. */
export const diffRow = (path, from, to) => [
  h("span.diff-path", {}, path),
  from === undefined || from === null ? h("span.muted", {}, "(none)") : h("span.diff-from", {}, fmt(from)),
  to === undefined || to === null ? h("span.muted", {}, "(none)") : h("span.diff-to", {}, fmt(to)),
];
export const fmt = (v) => (typeof v === "number" ? String(Math.round(v * 1000) / 1000) : typeof v === "object" ? JSON.stringify(v) : String(v));

/** Before/after slider over two images, driven by a range input. */
export function beforeAfter(before, after, labels) {
  const wrap = h("div.slider", { style: "--split: 50%" },
    h("img", { src: before, alt: labels[0] }),
    h("div.after", {}, h("img", { src: after, alt: labels[1] })), h("div.handle"));
  const range = h("input.slider-control", { type: "range", min: "0", max: "100", value: "50",
    "aria-label": `Split between ${labels[0]} and ${labels[1]}`,
    onInput: (e) => wrap.style.setProperty("--split", `${e.target.value}%`) });
  return h("div.stack", {}, wrap, range,
    h("div.slider-caption", {}, h("span.label", {}, `◀ ${labels[0]}`), h("span.label", {}, `${labels[1]} ▶`)));
}

export function toast(text) {
  const region = document.getElementById("toasts");
  const el = h("div.toast", {}, text);
  region.append(el);
  setTimeout(() => el.remove(), 5000);
}
