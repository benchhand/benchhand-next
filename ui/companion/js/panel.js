// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The column beside the model: one tab per kind of record, each about the shown version. Changes holds the
// recorded diff from the compared version, Checks the check results, Parts the parts and their parameters,
// Files what can be viewed or downloaded. The open tab also decides what the model paints.

import { copy } from "./copy.js";
import { get } from "./api.js";
import { h, fill, status, term, skeleton, errorState, emptyState, bytes, icon } from "./dom.js";
import { state, set, subscribe } from "./state.js";
import { byLabel, changesBetween, findingGroups, operationParts, referenceParts } from "./record.js";

let rec = null;
let drawn = "";
const TABS = ["changes", "checks", "parts", "files"];
const body = () => document.getElementById("panel-body");
const partTitle = (pn) => rec.parts.find((p) => p.PN === pn)?.title ?? pn;

/** A part reference: selects the part on the model and in Parts. */
const partRef = (pn, words = pn) => h("button.ref", { type: "button", title: partTitle(pn), "aria-pressed": String(state.selected === pn),
  onClick: () => set({ selected: state.selected === pn ? null : pn }) }, words);

const fmt = (v) => {
  if (v === null || v === undefined) return copy.changes.empty;
  return typeof v === "number" ? String(Number(v.toFixed(4))) : String(v);
};
/** The unit a record key names itself (`engagement_length_mm`, `hinge_deg`). A key without one gets none. */
const unitOf = (key) => key.match(/_(mm|deg)$/)?.[1] ?? null;
const withUnit = (key, v) => (unitOf(key) && typeof v === "number" ? copy.parts.withUnit(fmt(v), unitOf(key)) : fmt(v));
/** A value that changed: the old one struck, the new one after it. */
const changedValue = (from, to, key = "") => h("span.delta", {},
  h("del", {}, h("span.visually-hidden", {}, `${copy.changes.was} `), withUnit(key, from)), " ",
  h("ins", {}, h("span.visually-hidden", {}, `${copy.changes.now} `), withUnit(key, to)));

/** Long text that changed: only the changed words, with a few words of context either side. */
function textDelta(from, to) {
  const a = String(from ?? "").split(/\s+/);
  const b = String(to ?? "").split(/\s+/);
  let p = 0;
  while (p < a.length && p < b.length && a[p] === b[p]) p += 1;
  let s = 0;
  while (s < a.length - p && s < b.length - p && a[a.length - 1 - s] === b[b.length - 1 - s]) s += 1;
  const CONTEXT = 4;
  const cut = (words) => (words.length > 12 ? [...words.slice(0, 12), "…"] : words).join(" ");
  const before = a.slice(Math.max(0, p - CONTEXT), p).join(" ");
  const after = a.slice(a.length - s, a.length - s + CONTEXT).join(" ");
  return h("p.text-delta", {},
    p > CONTEXT ? "… " : "", before, " ",
    a.length - s > p ? h("del", {}, h("span.visually-hidden", {}, `${copy.changes.was} `), cut(a.slice(p, a.length - s))) : null, " ",
    b.length - s > p ? h("ins", {}, h("span.visually-hidden", {}, `${copy.changes.now} `), cut(b.slice(p, b.length - s))) : null, " ",
    after, s > CONTEXT ? " …" : "");
}

const isLong = (v) => typeof v === "string" && v.length > 40;
const fieldName = (path) => path.match(/([A-Za-z0-9_]+)(\[\d+\])?$/)?.[1] ?? path;
const recordRow = (r) => h("li.row.record-field", {},
  h("p.field-path", {}, copy.changes.field(r.file, r.path)),
  isLong(r.from) || isLong(r.to) ? textDelta(r.from, r.to) : h("p", {}, changedValue(r.from, r.to, fieldName(r.path))));

async function changesTab(cur) {
  const base = state.base ? byLabel(rec, state.base) : null;
  if (!base) return [emptyState(copy.changes.noBase(cur.label))];
  const d = await changesBetween(base, cur);
  const out = [h("h3.panel-heading", {}, copy.changes.heading(base.label, cur.label))];
  if (!d.recorded) out.push(h("p.note", {}, status("nodata", copy.changes.noDiff(base.label, cur.label))));
  if (!d.parts.length) { out.push(emptyState(d.recorded ? copy.changes.noChange(base.label, cur.label) : copy.changes.samePartList(base.label, cur.label))); return out; }
  out.push(h("h4.group-heading", {}, d.recorded ? copy.changes.parts : copy.changes.partSet),
    h("ul.rows", {}, d.parts.map((p) => h(`li.row.change-${p.change}`, { dataset: { pn: p.pn } },
      h("div.row-head", {}, h("span.change-mark", { "aria-hidden": "true" }), partRef(p.pn), h("span.row-title", {}, partTitle(p.pn)),
        h("span.row-end", {}, copy.changes.change[p.change])),
      p.params.length ? h("dl.params", {}, p.params.map((x) => [h("dt", {}, x.name), h("dd", {}, changedValue(x.from, x.to, x.name))])) : null))));
  if (d.records.length) {
    out.push(h("h4.group-heading", {}, copy.changes.records), h("ul.rows", {}, d.records.map(recordRow)));
  }
  return out;
}

const RESULT_KIND = { pass: "pass", fail: "fail", unknown: "warn" };

function countLine(c) {
  const counts = c.outcome_counts ?? {};
  const bits = [];
  if (c.expected && counts.pass !== undefined) bits.push(copy.checks.passedOf(counts.pass, c.expected));
  else if (counts.pass) bits.push(`${counts.pass} ${copy.checks.outcome.pass}`);
  for (const k of ["fail", "unknown", "not_applicable"]) if (counts[k]) bits.push(`${counts[k]} ${copy.checks.outcome[k]}`);
  return bits.length ? h("p.counts", {}, bits.join(" · ")) : null;
}

function findingList(c) {
  const groups = findingGroups(c);
  const opPart = operationParts(rec.assembly);
  const kinds = Object.entries(groups).filter(([, list]) => list.length);
  if (!kinds.length) return null;
  return h("div.findings", {}, kinds.map(([kind, list]) => [
    h("h5.finding-heading", {}, status(kind === "blocked" ? "fail" : "warn", `${copy.checks.groups[kind]} · ${list.length}`)),
    h("ul.finding-list", {}, list.map((x) => {
      const pn = opPart.get(x.op);
      return h("li", {}, h("span.op", {}, x.op), pn ? partRef(pn) : null, x.segments ? h("span.muted", {}, copy.checks.segments(x.segments)) : null);
    }))]));
}

function checkRow(family, c, cur) {
  const name = copy.checks.families[family] ?? family;
  const kind = c ? RESULT_KIND[c.result] ?? "nodata" : "nodata";
  return h(`li.check.check-${kind}`, {},
    h("div.row-head", {}, h("span.check-name", {}, term(name, copy.checks.familyTip[family])),
      h("span.row-end", {}, c ? status(kind) : status("nodata", copy.checks.noResult(cur.label)))),
    c ? countLine(c) : null,
    c && family === "assembly-access" ? findingList(c) : null);
}

function checksTab(cur) {
  const families = [...cur.checks.map((c) => c.family)];
  // Load simulation and motion sweep gate the analysis milestone, so their absence is shown, not hidden.
  for (const required of ["fea", "sweep"]) if (!families.includes(required)) families.push(required);
  return [h("h3.panel-heading", {}, copy.checks.heading(cur.label)),
    h("ul.rows", {}, families.map((f) => checkRow(f, cur.checks.find((c) => c.family === f), cur)))];
}

async function partDetail(pn, latest) {
  const p = await get(`parts/${pn}`);
  const params = Object.entries(p.params ?? {}).filter(([, v]) => typeof v === "number" || typeof v === "string");
  return h("div.part-detail", {},
    p.part?.make_buy === "make" && p.part.material ? h("p.muted", {}, `${copy.parts.material}: ${p.part.material}`) : null,
    params.length ? [h("h5.finding-heading", {}, `${copy.parts.params} · ${copy.parts.paramsOf(latest)}`),
      h("dl.params", {}, params.map(([k, v]) => [h("dt", {}, k), h("dd", {}, withUnit(k, v))]))] : h("p.muted", {}, copy.parts.noParams));
}

async function partsTab(cur) {
  const ref = referenceParts(rec);
  const inVersion = rec.parts.filter((p) => cur.parts.includes(p.PN));
  const groups = [["made", inVersion.filter((p) => p.make_buy === "make")],
    ["bought", inVersion.filter((p) => p.make_buy !== "make" && !ref.has(p.PN))],
    ["reference", inVersion.filter((p) => ref.has(p.PN))]];
  const detail = state.selected ? await partDetail(state.selected, rec.latest) : null;
  return [h("h3.panel-heading", {}, copy.parts.heading(cur.label, inVersion.length)),
    groups.filter(([, list]) => list.length).map(([g, list]) => [
      h("h4.group-heading", {}, g === "reference" ? term(copy.parts.reference, copy.parts.referenceTip) : copy.parts[g]),
      h("ul.rows", {}, list.map((p) => h(`li.row${state.selected === p.PN ? ".is-selected" : ""}`, { dataset: { pn: p.PN } },
        h("div.row-head", {}, partRef(p.PN), h("span.row-title", {}, p.title)),
        state.selected === p.PN ? detail : null)))])];
}

const FILE_KINDS = { model: ["STEP", "STL", "3MF"], drawing: ["PDF"], print: ["3MF"], report: ["PDF"] };
let recordServed = null;

async function served(url) {
  if (recordServed !== null || !url?.startsWith("record/")) return recordServed ?? true;
  recordServed = await fetch(url, { method: "HEAD" }).then((r) => r.ok).catch(() => false);
  return recordServed;
}

async function filesTab(cur) {
  const list = (await get(`files/${cur.label}`)).files.filter((f) => FILE_KINDS[f.kind]?.includes(f.format));
  if (!list.length) return [emptyState(copy.files.none(cur.label))];
  const ok = await served(list.find((f) => f.url?.startsWith("record/"))?.url);
  const row = (f) => h("li.row.file", {},
    h("div.row-head", {}, icon(f.kind === "drawing" || f.kind === "report" ? "file-text" : "box"),
      h("span.file-name", {}, f.name), f.part && !f.name.includes(f.part) ? h("span.muted", {}, f.part) : null,
      h("span.row-end", {}, h("span.muted", {}, `${f.format} · ${bytes(f.size)}`),
        ok && f.url ? h("a.btn.btn-icon", { href: f.url, download: f.format === "PDF" ? null : f.name, target: f.format === "PDF" ? "_blank" : null,
          "aria-label": f.format === "PDF" ? copy.files.open(f.name) : copy.files.download(f.name, bytes(f.size)),
          title: f.format === "PDF" ? copy.files.open(f.name) : copy.files.download(f.name, bytes(f.size)) }, icon(f.format === "PDF" ? "file-text" : "download"))
          : h("span.muted", {}, copy.files.unavailable))));
  return [h("h3.panel-heading", {}, copy.files.heading(cur.label)),
    Object.keys(FILE_KINDS).map((kind) => {
      const own = list.filter((f) => f.kind === kind);
      return own.length ? [h("h4.group-heading", {}, copy.files.groups[kind]), h("ul.rows", {}, own.map(row))] : null;
    })];
}

const RENDER = { changes: changesTab, checks: checksTab, parts: partsTab, files: filesTab };

async function drawBody(force = false) {
  const cur = byLabel(rec, state.version);
  const key = `${state.tab}|${cur.label}|${state.base}|${state.tab === "parts" ? state.selected : ""}`;
  if (key === drawn && !force) { markSelected(); return; }
  drawn = key;
  const el = body();
  el.setAttribute("aria-busy", "true");
  const slow = setTimeout(() => fill(el, skeleton(4)), 120);
  try {
    const content = await RENDER[state.tab](cur);
    if (drawn !== key) return;
    fill(el, content);
  } catch (err) {
    fill(el, errorState(copy.tabs[state.tab], err.message, () => drawBody(true)));
  } finally {
    clearTimeout(slow);
    el.removeAttribute("aria-busy");
  }
}

function markSelected() {
  for (const b of body().querySelectorAll("button.ref")) b.setAttribute("aria-pressed", String(b.textContent === state.selected));
}

function tabKey(e) {
  const i = TABS.indexOf(state.tab);
  const to = { ArrowLeft: i - 1, ArrowRight: i + 1, Home: 0, End: TABS.length - 1 }[e.key];
  if (to === undefined) return;
  e.preventDefault();
  const next = TABS[(to + TABS.length) % TABS.length];
  set({ tab: next });
  const t = document.getElementById(`tab-${next}`);
  t?.focus();
  t?.scrollIntoView({ block: "nearest" });
}

function drawTabs() {
  fill(document.getElementById("tabs"), TABS.map((t) => h("button.tab", {
    type: "button", role: "tab", id: `tab-${t}`, "aria-selected": String(state.tab === t), "aria-controls": "panel-body",
    tabindex: state.tab === t ? "0" : "-1", onClick: () => set({ tab: t }), onKeydown: tabKey }, copy.tabs[t])));
  body().setAttribute("aria-labelledby", `tab-${state.tab}`);
}

export function initPanel(record) {
  rec = record;
  document.getElementById("tabs").setAttribute("aria-label", copy.tabs.label);
  subscribe((_s, patch) => {
    if ("tab" in patch) drawTabs();
    if ("tab" in patch || "version" in patch || "base" in patch || "selected" in patch) drawBody();
  });
  drawTabs();
  drawBody();
}
