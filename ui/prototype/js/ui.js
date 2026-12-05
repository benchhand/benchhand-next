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
/** Replace `el`'s children, skipping null, undefined and false (replaceChildren would print them as text). */
export function fill(el, ...children) {
  el.replaceChildren();
  append(el, children);
  return el;
}

const STATE_WORDS = {
  approved: "Approved", provisional: "Quick checks passed", full_passed: "Full check passed", void: "Reopened", open: "Open",
  pending: "Waiting", pass: "Passed", fail: "Failed", unknown: "Not verified", added: "Added",
  removed: "Removed", changed: "Changed", accepted: "Accepted", proposed: "Proposed", rejected: "Rejected",
  deprecated: "Deprecated", current: "Current stage", mock: "Example", draft: "Draft", sealed: "Sealed", missing: "Missing",
};
/** A state badge: a word and a shape, never colour alone. */
export const badge = (stateName, text) =>
  h(`span.badge.${stateName}`, {}, text ?? STATE_WORDS[stateName] ?? stateName);

/** A review status: icon, words and colour from one result (design panel, 3-layout-visual.md "status").
 * met ✓ · failing × · blocked ⊘ · waiting ? · not_reached / not_run – ·
 * reopened ↩ · conditional ◇ (due only if called for) · accepted ◐ (accepted, not verified, by an owner
 * decision) · stale △ (approved on an earlier version whose results have changed since). Each shape is
 * distinct, so no status relies on colour alone (WCAG 1.4.1). */
const STATUS_ICON = { met: "✓", failing: "×", blocked: "⊘", waiting: "?", not_reached: "–", not_run: "–", reopened: "↩", conditional: "◇", accepted: "◐", stale: "△" };
export const status = (name, text) => h(`span.status.${name}`, {}, h("span.status-icon", { "aria-hidden": "true" }, STATUS_ICON[name] ?? "?"), h("span", {}, text));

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

/** A table. `rows` are arrays of cells; `onRow(index)` makes rows selectable by click and Enter; `rowKey(index)`
 * tags a row with the part number it shows, so the page's one selection highlights it. Each cell after the
 * first carries its column name, shown only when the pane is too narrow for columns (labelled rows). `num`
 * lists the column indexes that hold quantities, right-aligned. */
export function table(headers, rows, { onRow, selected, caption, rowKey, num = [] } = {}) {
  const body = rows.map((cells, i) => h(onRow ? "tr.selectable" : "tr", {
    tabindex: onRow ? "0" : null, "aria-selected": onRow ? String(selected?.(i) ?? false) : null,
    "data-pn": rowKey?.(i) ?? null,
    onClick: onRow ? (e) => { if (!e.target.closest("button, a")) onRow(i); } : null,
    onKeydown: onRow ? (e) => { if ((e.key === "Enter" || e.key === " ") && e.target === e.currentTarget) { e.preventDefault(); onRow(i); } } : null,
  }, cells.map((c, n) => h(num.includes(n) ? "td.num" : "td", {},
    n && headers[n] ? h("span.cell-label", {}, headers[n]) : null, c))));
  return h("div.table-wrap", {}, h("table", {}, caption ? h("caption.visually-hidden", {}, caption) : null,
    h("thead", {}, h("tr", {}, headers.map((x, n) => h(num.includes(n) ? "th.num" : "th", { scope: "col" }, x)))), h("tbody", {}, body)));
}

/** A part named for recognition, its part number below for exact lookup. Opens the part. */
export const partCell = (pn, title) => h("span.part-cell", {}, h("span", {}, title ?? NAMES.get(pn) ?? pn), ref(pn));

// Terms: a definition looked up by field context (GET /api/glossary, proposed). The term is a focusable button;
// its definition shows on hover, focus and tap, stays while the pointer is on it, and Escape closes it.
const GLOSSARY = new Map();
export const termKnown = (context, token) => GLOSSARY.has(`${context}|${token}`);
let termSeq = 0;
export function term(context, token, label = token) {
  const def = GLOSSARY.get(`${context}|${token}`);
  if (!def) return label;
  termSeq += 1;
  const id = `term-${termSeq}`;
  const tip = h("span.term-tip", { id, role: "tooltip", hidden: true }, h("strong", {}, `${token} — ${def.name}. `), def.explanation);
  const wrap = h("span.term", {});
  const show = (on) => { tip.hidden = !on; };
  const btn = h("button.term-btn", { type: "button", "aria-describedby": id,
    onFocus: () => show(true), onBlur: () => show(false), onClick: () => show(tip.hidden),
    onKeydown: (e) => { if (e.key === "Escape" && !tip.hidden) { e.stopPropagation(); show(false); } } }, label);
  wrap.addEventListener("pointerenter", () => show(true));
  wrap.addEventListener("pointerleave", () => { if (document.activeElement !== btn) show(false); });
  wrap.append(btn, tip);
  return wrap;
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

/** One field change: path, then the old and new values. Two long strings get a word-level diff; long text
 * folds to an excerpt that starts just before the first change, so the changed words always show. */
export function diffRow(path, from, to) {
  const parts = typeof from === "string" && typeof to === "string" && Math.max(from.length, to.length) > 40 ? wordDiff(from, to) : null;
  if (parts) {
    const first = parts.findIndex((p) => p.op !== "same");
    const side = (op) => fold(wordSide(parts, op), first > 0 ? wordSide(excerpt(parts, first), op) : null);
    return [diffPath(path), side("del"), side("ins")];
  }
  return [diffPath(path), diffValue(from, "diff-from"), diffValue(to, "diff-to")];
}
/** The runs from the first change on, led by the last few shared words before it. */
function excerpt(parts, first) {
  const lead = parts.slice(0, first).map((p) => p.text).join("");
  if (lead.length <= 60) return parts;
  return [{ op: "same", text: `…${lead.slice(lead.length - 60).replace(/^\S*\s/, " ")}` }, ...parts.slice(first)];
}
/** A field path that may break after each `.` or `]`, so a narrow column wraps it at its parts. */
const diffPath = (path) => h("span.diff-path", {}, String(path).split(/(?<=[.\]])/).flatMap((seg, i) => (i ? [h("wbr"), seg] : [seg])));
const diffValue = (v, cls) => (v === undefined || v === null ? h("span.muted", {}, "(none)") : fold(h(`span.${cls}`, {}, fmt(v))));
/** One side of a word diff: the words both share, plus this side's removed (`del`) or added (`ins`) words. */
const wordSide = (parts, op) => h("span.diff-words", {}, parts.filter((p) => p.op === "same" || p.op === op)
  .map((p) => (p.op === "same" ? p.text : h(op === "del" ? "del.diff-from" : "ins.diff-to", {}, p.text))));

/** Word-level diff of two strings as runs of {op: same | del | ins, text}; null when too long to compare. */
export function wordDiff(a, b) {
  const x = a.split(/(\s+)/);
  const y = b.split(/(\s+)/);
  if (x.length * y.length > 2_500_000) return null;
  const t = lcsTable(x, y);
  const out = [];
  const push = (op, text) => { if (out.at(-1)?.op === op) out.at(-1).text += text; else out.push({ op, text }); };
  let i = 0;
  let j = 0;
  while (i < x.length && j < y.length) {
    if (x[i] === y[j]) { push("same", x[i]); i += 1; j += 1; }
    else if (t[i + 1][j] >= t[i][j + 1]) push("del", x[i++]);
    else push("ins", y[j++]);
  }
  for (; i < x.length; i += 1) push("del", x[i]);
  for (; j < y.length; j += 1) push("ins", y[j]);
  return out;
}
/** t[i][j]: the longest common subsequence of x[i..] and y[j..]. */
function lcsTable(x, y) {
  const t = Array.from({ length: x.length + 1 }, () => new Uint32Array(y.length + 1));
  for (let i = x.length - 1; i >= 0; i -= 1) {
    for (let j = y.length - 1; j >= 0; j -= 1) t[i][j] = x[i] === y[j] ? t[i + 1][j + 1] + 1 : Math.max(t[i + 1][j], t[i][j + 1]);
  }
  return t;
}

/** Long text shows its first lines behind "Show full text"; `short`, when given, is what the folded view shows.
 * Short text passes through. */
export function fold(node, short = null) {
  if (node.textContent.length <= 240) return node;
  const body = h("div.fold.folded", {}, short ?? node);
  const toggle = h("button.btn.fold-toggle", { type: "button", "aria-expanded": "false", onClick: () => {
    const open = !body.classList.toggle("folded");
    if (short) body.replaceChildren(open ? node : short);
    toggle.setAttribute("aria-expanded", String(open));
    toggle.textContent = open ? "Show less" : "Show full text";
  } }, "Show full text");
  return h("div", {}, body, toggle);
}
export const fmt = (v) => {
  if (typeof v === "number") return String(Math.round(v * 1000) / 1000);
  if (typeof v === "object" && v !== null) return plain(v);
  return String(v);
};

/** Before/after slider over two images, both letterboxed into one frame, driven by a range input. */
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

/** Speak `text` in the page's polite live region without showing it. */
export function announce(text) {
  const region = document.getElementById("announcer");
  if (!region) return;
  region.textContent = "";
  requestAnimationFrame(() => { region.textContent = text; });
}

// Reference IDs. Every ID in any text opens the detail drawer; js/drawer.js listens for `bh:open`.
export const REF_PATTERN = /\b(GHA-\d{4}|IF-\d{3}|J-\d{3}|DR-\d{3}|REQ-\d{3}|ASM-\d{3}|Q-\d{3}|PRF-\d{3})\b|(@[a-z][a-z0-9-]*-[sm])\b/g;
export const openRef = (id) => window.dispatchEvent(new CustomEvent("bh:open", { detail: { id } }));

/** A reference ID as a link-styled button that opens the drawer. The only thing styled as a link.
 * A known part or decision carries its name on hover and in its accessible name. */
export const ref = (id, text) => {
  const name = NAMES.get(id);
  return h("button.ref", { type: "button", onClick: () => openRef(id), title: name ? `${id} ${name}` : null,
    "aria-label": name && text === undefined ? `${id} ${name}` : null }, text ?? id);
};
/** A reference ID followed by its short name, for rows of chips with no title column. */
export const refNamed = (id) => (NAMES.has(id) ? ref(id, `${id} ${shortName(NAMES.get(id))}`) : ref(id));
const shortName = (title) => {
  const head = title.split(/[,:(]/)[0].trim();
  return head.length > 26 ? `${head.slice(0, 25).trimEnd()}…` : head;
};

/** Part and decision titles by ID, for `ref`. Loaded once before the first route. */
export const NAMES = new Map();
export async function loadNames() {
  const base = "api/";
  const [parts, dec, glossary] = await Promise.all([fetch(`${base}parts/index.json`).then((r) => r.json()), fetch(`${base}decisions.json`).then((r) => r.json()),
    fetch(`${base}glossary.json`).then((r) => (r.ok ? r.json() : { terms: [] }))]);
  for (const t of glossary.terms) GLOSSARY.set(`${t.context}|${t.token}`, t);
  for (const p of parts.parts) NAMES.set(p.PN, p.title);
  for (const d of dec.decisions) NAMES.set(d.id, d.title);
}

/** Text with every reference ID turned into a ref. */
export function linkify(text) {
  const s = String(text ?? "");
  const out = [];
  let last = 0;
  for (const m of s.matchAll(REF_PATTERN)) {
    out.push(s.slice(last, m.index), ref(m[0]));
    last = m.index + m[0].length;
  }
  out.push(s.slice(last));
  return out.filter((x) => x !== "");
}

/** A record value of the form {status, value, sources, basis, note}. */
export const isKnown = (v) => v && typeof v === "object" && !Array.isArray(v) && "status" in v && ("value" in v || "reason" in v);

const plain = (v) => {
  if (v === null || v === undefined) return "—";
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "number") return String(Math.round(v * 1000) / 1000);
  if (Array.isArray(v)) return v.map(plain).join(", ");
  if (typeof v === "object") {
    if ("lower" in v || "upper" in v) return `${plain(v.lower)} to ${plain(v.upper)}${v.units ? ` ${v.units}` : ""}`;
    if ("value" in v && "units" in v) return `${plain(v.value)} ${v.units}`;
    return Object.entries(v).map(([k, x]) => `${k.replaceAll("_", " ")}: ${plain(x)}`).join("; ");
  }
  return String(v).replaceAll("_", " ");
};
export { plain as plainValue };

/** A known value: the value, a status badge, a provenance popover with sources and basis, and the note. */
export function knownValue(v) {
  if (!isKnown(v)) return linkify(plain(v));
  const status = { known: "approved", unknown: "open", assumed: "provisional", estimated: "provisional" }[v.status] ?? "unknown";
  const sources = v.sources || [];
  const prov = sources.length || v.basis ? h("details.prov", {}, h("summary", {}, `${sources.length} source${sources.length === 1 ? "" : "s"}`),
    h("div.prov-body", {}, v.basis ? h("p", {}, h("span.label", {}, "Basis "), plain(v.basis)) : null,
      h("ul", {}, sources.map((s) => h("li", {}, s.decision ? ref(s.decision) : null, " ", linkify(s.reference ?? ""),
        s.date ? h("span.muted", {}, ` · ${s.date}`) : null))))) : null;
  return h("span.known", {}, h("span.known-value", {}, "value" in v ? linkify(plain(v.value)) : h("span.muted", {}, plain(v.reason))),
    " ", badge(status, v.status), prov, v.note ? h("span.known-note", {}, linkify(v.note)) : null);
}

/** A full-screen image viewer over the page. Escape, the close button or a click outside closes it. */
export function lightbox(src, alt) {
  const back = document.activeElement;
  const close = () => { dlg.close(); dlg.remove(); back?.focus?.(); };
  const dlg = h("dialog.lightbox", { "aria-label": alt, onClick: (e) => { if (e.target === dlg) close(); }, onClose: () => { dlg.remove(); back?.focus?.(); } },
    h("img", { src, alt }), h("button.btn.lightbox-close", { type: "button", onClick: close }, "Close"));
  document.body.append(dlg);
  dlg.showModal();
}
