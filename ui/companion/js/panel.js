// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The column beside the model: one tab per kind of record, each about the shown version. Changes holds the
// recorded diff from the compared version, Checks the check results with what each failure holds, Parts the
// parts and their parameters (both versions' values while a compare is on), Files what can be viewed or
// downloaded. The open tab also decides what the model paints.

import { copy } from "./copy.js";
import { get } from "./api.js";
import { h, fill, status, term, skeleton, errorState, emptyState, bytes, icon, fmt, announce } from "./dom.js";
import { state, set, subscribe, isSelected, isHidden, picked, withVisibility } from "./state.js";
import { byLabel, changesBetween, findingGroups, operationParts, referenceParts } from "./record.js";
import { packAll, save } from "./zip.js";

let rec = null;
let drawn = "";
const TABS = ["changes", "checks", "parts", "files"];
const body = () => document.getElementById("panel-body");
const partTitle = (pn) => rec.parts.find((p) => p.PN === pn)?.title ?? pn;
const checkName = (family) => copy.checks.families[family] ?? family;

/** A part reference: selects the part on the model and in Parts. Shift, Cmd or Ctrl adds it to the selection. */
const partRef = (pn, words = pn) => h("button.ref", { type: "button", title: partTitle(pn), "aria-pressed": String(isSelected(pn)),
  "data-pn": pn, onClick: (e) => set({ selected: picked(pn, e.shiftKey || e.metaKey || e.ctrlKey) }) }, words);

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
/** One changed value as a line of text: the name, the old value struck, the new one. */
const changeLine = (name, from, to, key = name) => h("p.change-line", {}, h("span.change-name", {}, name), " ", changedValue(from, to, key));
/** A changed record field: the file and field it sits in, then the change as running text. */
const recordRow = (r) => h("li.row.record-field", {},
  h("p.field-path", {}, h("span.path", {}, r.file), ` ${copy.changes.fieldSep} `, h("span", {}, r.path)),
  isLong(r.from) || isLong(r.to) ? textDelta(r.from, r.to) : changeLine(fieldName(r.path), r.from, r.to));

/** A changed part: its number and title on one line, each changed parameter on its own line under it. */
const partChange = (p) => h(`li.row.change-${p.change}`, { dataset: { pn: p.pn } },
  h("p.row-head", {}, partRef(p.pn), h("span.row-title", {}, partTitle(p.pn)),
    p.change === "changed" ? null : h("span.muted", {}, copy.changes.change[p.change])),
  p.params.map((x) => changeLine(x.name, x.from, x.to)));

async function changesTab(cur) {
  const base = state.base ? byLabel(rec, state.base) : null;
  if (!base) return [emptyState(state.noCompare ? copy.changes.off(cur.label) : copy.changes.noBase(cur.label))];
  const d = await changesBetween(base, cur);
  const out = [h("h3.panel-heading", {}, copy.changes.heading(base.label, cur.label))];
  if (!d.recorded) out.push(h("p.note", {}, status("nodata", copy.changes.noDiff(base.label, cur.label))));
  if (!d.parts.length) { out.push(emptyState(d.recorded ? copy.changes.noChange(base.label, cur.label) : copy.changes.samePartList(base.label, cur.label))); return out; }
  out.push(h("h4.group-heading", {}, d.recorded ? copy.changes.parts : copy.changes.partSet), h("ul.rows", {}, d.parts.map(partChange)));
  if (d.records.length) {
    out.push(h("h4.group-heading", {}, copy.changes.records), h("ul.rows", {}, d.records.map(recordRow)));
  }
  return out;
}

/* ---- Checks ---- */

const RESULT_KIND = { pass: "pass", fail: "fail", unknown: "warn" };

function countLine(c) {
  const counts = c.outcome_counts ?? {};
  const bits = [];
  if (c.expected && counts.pass !== undefined) bits.push(copy.checks.passedOf(counts.pass, c.expected));
  else if (counts.pass) bits.push(`${counts.pass} ${copy.checks.outcome.pass}`);
  for (const k of ["fail", "unknown", "not_applicable"]) if (counts[k]) bits.push(`${counts[k]} ${copy.checks.outcome[k]}`);
  return bits.length ? h("p.counts", {}, bits.join(" · ")) : null;
}

/** What the record holds for one finding: its subject, code, and the why, consequence and remedy it states. */
function findingDetail(x, opPart) {
  const f = x.finding;
  const d = copy.checks.detail;
  const pn = opPart.get(f.subject?.assembly_operation) ?? f.subject?.part ?? null;
  const row = (label, value) => (value ? [h("dt", {}, label), h("dd", {}, value)] : null);
  return h("li.finding", {},
    h("span.op", {}, f.subject?.assembly_operation ?? ""),
    h("span.finding-subject", {}, pn ? partRef(pn) : null,
      f.severity ? h("span.muted", {}, copy.checks.severity[f.severity] ?? f.severity) : null,
      x.segments ? h("span.muted", {}, copy.checks.segments(x.segments)) : null),
    h("dl.finding-fields", {},
      row(d.code, f.code ? h("code", {}, f.code) : null),
      row(d.message, f.uncertainty ?? f.message),
      row(d.consequence, f.consequence),
      row(d.remedy, f.remedy)));
}

function findingList(c) {
  const groups = findingGroups(c);
  const opPart = operationParts(rec.assembly);
  const kinds = Object.entries(groups).filter(([, list]) => list.length);
  if (!kinds.length) return null;
  return h("div.findings", {}, kinds.map(([kind, list]) => [
    h("h5.finding-heading", { id: `check-${c.family}-${kind}`, tabindex: "-1" },
      status(kind === "blocked" ? "fail" : "warn", `${copy.checks.groups[kind]} · ${list.length}`)),
    h("ul.finding-list", {}, list.map((x) => findingDetail(x, opPart)))]));
}

/** The check's evidence file, as a link to its row in Files. */
function evidence(c, files) {
  const f = files.find((x) => x.check === c.family);
  if (!f) return null;
  return h("p.evidence", {}, h("span.muted", {}, `${copy.checks.detail.evidence} `),
    h("button.link", { type: "button", "data-key": `evidence:${c.family}`, title: copy.checks.evidenceOpen(f.name), onClick: () => openFile(f) }, icon("file-text"), h("span.path", {}, f.name)));
}

function openFile(f) {
  set({ tab: "files" });
  const id = fileId(f);
  const tryFocus = (n) => {
    const el = document.getElementById(id);
    if (el) { el.scrollIntoView({ block: "center" }); el.focus(); } else if (n > 0) setTimeout(() => tryFocus(n - 1), 60);
  };
  tryFocus(20);
}

function checkRow(family, c, cur, files) {
  const name = checkName(family);
  const kind = c ? RESULT_KIND[c.result] ?? "nodata" : "nodata";
  const failed = c && (c.result === "fail" || c.result === "unknown");
  return h(`li.check.check-${kind}`, { id: `check-${family}`, tabindex: "-1" },
    h("div.row-head", {}, h("span.check-name", {}, term(name, copy.checks.familyTip[family])),
      h("span.row-end", {}, c ? status(kind) : status("nodata", copy.checks.noResult(cur.label)))),
    c ? countLine(c) : null,
    failed && c.producer ? h("p.counts", {}, copy.checks.producer(c.producer)) : null,
    failed ? findingList(c) : null,
    failed ? evidence(c, files) : null);
}

async function checksTab(cur) {
  const families = [...cur.checks.map((c) => c.family)];
  // Load simulation and motion sweep gate the analysis milestone, so their absence is shown, not hidden.
  for (const required of ["fea", "sweep"]) if (!families.includes(required)) families.push(required);
  const files = (await get(`files/${cur.label}`).catch(() => ({ files: [] }))).files;
  return [h("h3.panel-heading", {}, copy.checks.heading(cur.label)),
    h("ul.rows", {}, families.map((f) => checkRow(f, cur.checks.find((c) => c.family === f), cur, files)))];
}

/* ---- Parts ---- */

async function partDetail(pn, latest) {
  const p = await get(`parts/${pn}`);
  const params = Object.entries(p.params ?? {}).filter(([, v]) => typeof v === "number" || typeof v === "string");
  return h("div.part-detail", { id: `detail-${pn}` },
    p.part?.make_buy === "make" && p.part.material ? h("p.muted", {}, `${copy.parts.material}: ${p.part.material}`) : null,
    params.length ? [h("h5.finding-heading", {}, `${copy.parts.params} · ${copy.parts.paramsOf(latest)}`),
      h("dl.params", {}, params.map(([k, v]) => [h("dt", {}, k), h(typeof v === "number" ? "dd.val" : "dd", {}, withUnit(k, v))]))] : h("p.muted", {}, copy.parts.noParams));
}

const round1 = (v) => (typeof v === "number" ? Number(v.toFixed(1)) : v);
/** Metric deltas the record holds for a part on both versions: volume, surface area, bounding box. */
function metricRows(pn, ma, mb) {
  const a = ma?.parts?.[pn];
  const b = mb?.parts?.[pn];
  if (!a || !b) return [];
  const rows = [];
  const u = copy.parts.units;
  for (const key of ["volume_mm3", "area_mm2"]) {
    if (typeof a[key] !== "number" || typeof b[key] !== "number" || round1(a[key]) === round1(b[key])) continue;
    const unit = u[key.split("_").at(-1)];
    rows.push({ name: copy.parts.metricNames[key], from: copy.parts.withUnit(round1(a[key]), unit), to: copy.parts.withUnit(round1(b[key]), unit) });
  }
  const sa = a.bbox_mm?.size?.map(round1);
  const sb = b.bbox_mm?.size?.map(round1);
  if (sa && sb && sa.join() !== sb.join()) {
    rows.push({ name: copy.parts.metricNames.size, from: copy.parts.withUnit(copy.parts.size(...sa), u.mm), to: copy.parts.withUnit(copy.parts.size(...sb), u.mm) });
  }
  return rows;
}

/** A value cell: mono for a raw number, the text face for words. */
const valueCell = (cls, key, v) => h(`td.${cls}${typeof v === "number" ? ".val" : ""}`, {}, withUnit(key, v));

/** Both versions' values side by side: parameter, then the compared version, then the shown one. */
function compareTable(base, cur, params, metrics) {
  if (!params.length && !metrics.length) return null;
  return h("table.data.compare", {},
    h("caption.visually-hidden", {}, copy.parts.compared(base.label, cur.label)),
    h("thead", {}, h("tr", {}, h("td", {}), h("th", { scope: "col" }, base.label), h("th", { scope: "col" }, cur.label))),
    h("tbody", {},
      params.map((x) => h("tr", {}, h("th", { scope: "row" }, x.name), valueCell("was", x.name, x.from), valueCell("now", x.name, x.to))),
      metrics.map((m) => h("tr.metric", {}, h("th", { scope: "row" }, m.name), h("td.was.val", {}, m.from), h("td.now.val", {}, m.to)))));
}

/** The compare's part diffs and both versions' metrics; empty with no comparison. */
async function compareData(cur) {
  const base = state.base ? byLabel(rec, state.base) : null;
  if (!base) return { base, diffs: new Map(), ma: null, mb: null };
  const d = await changesBetween(base, cur);
  const [ma, mb] = await Promise.all([get(`metrics/${base.label}`).catch(() => null), get(`metrics/${cur.label}`).catch(() => null)]);
  return { base, diffs: new Map(d.parts.map((p) => [p.pn, p])), ma, mb };
}

async function partsTab(cur) {
  const ref = referenceParts(rec);
  const inVersion = rec.parts.filter((p) => cur.parts.includes(p.PN));
  const groups = [["made", inVersion.filter((p) => p.make_buy === "make")],
    ["bought", inVersion.filter((p) => p.make_buy !== "make" && !ref.has(p.PN))],
    ["reference", inVersion.filter((p) => ref.has(p.PN))]];
  const { base, diffs, ma, mb } = await compareData(cur);
  const details = new Map(await Promise.all([...opened].filter((pn) => cur.parts.includes(pn))
    .map(async (pn) => [pn, await partDetail(pn, rec.latest)])));
  const row = (p) => {
    const params = diffs.get(p.PN)?.params ?? [];
    const metrics = base ? metricRows(p.PN, ma, mb) : [];
    const changed = params.length || metrics.length;
    const ref = partRef(p.PN);
    ref.dataset.key = `ref:${p.PN}`;
    ref.title = copy.parts.selectTip(p.title);
    return h(`li.row.part-row${isSelected(p.PN) ? ".is-selected" : ""}${isHidden(p.PN) ? ".is-hidden" : ""}${changed ? ".change-changed" : ""}`, { dataset: { pn: p.PN }, onClick: (e) => { if (!e.target.closest("button, a, input, summary")) set({ selected: picked(p.PN, e.shiftKey || e.metaKey || e.ctrlKey) }); } },
      h("div.row-head.part-head", {}, visibilityBox(p.PN), ref, h("span.row-title", {}, p.title), foldButton(p.PN)),
      base ? compareTable(base, cur, params, metrics) : null,
      details.get(p.PN) ?? null);
  };
  return [h("div.panel-head", {}, h("h3.panel-heading", {}, copy.parts.heading(cur.label, inVersion.length)),
    h("span.muted.selected-count", { "aria-live": "polite" }, state.selected.length ? copy.parts.selectedCount(state.selected.length) : "")),
  visibilityAll(inVersion.map((p) => p.PN)),
  h("div.parts-list", { onKeydown: listKey }, groups.filter(([, list]) => list.length).map(([g, list]) => [
    h("h4.group-heading", {}, g === "reference" ? term(copy.parts.reference, copy.parts.referenceTip) : copy.parts[g]),
    h("ul.rows", {}, list.map(row))]))];
}

/** One part's eye: a toggle button, pressed while the part shows on the model. Space or Enter toggles it. It
 * changes visibility only, never the selection. */
function visibilityBox(pn) {
  const shown = !isHidden(pn);
  return h("button.btn.btn-icon.btn-quiet.vis-eye", { type: "button", "data-key": `vis:${pn}`, "data-vis": pn,
    "aria-pressed": String(shown), "aria-label": copy.parts.show(pn), title: shown ? copy.parts.hideTip(pn) : copy.parts.showTip(pn),
    onClick: () => set({ hidden: withVisibility([pn], isHidden(pn)) }) }, icon(shown ? "eye" : "eye-off"));
}

/** Show all parts, as an eye too: pressed when every part shows, mixed when some are hidden, off when all are.
 * Pressing it shows every part, or hides them all when every one already shows. */
function visibilityAll(pns) {
  const btn = h("button.btn.btn-quiet.vis-eye.vis-eye-all", { type: "button", id: "vis-all", "data-key": "vis-all",
    onClick: () => set({ hidden: withVisibility(pns, pns.some(isHidden)) }) });
  syncAll(btn, pns);
  return h("div.vis-all", {}, btn);
}
function syncAll(btn, pns) {
  const hidden = pns.filter(isHidden).length;
  const pressed = hidden === 0 ? "true" : hidden === pns.length ? "false" : "mixed";
  btn.setAttribute("aria-pressed", pressed);
  btn.title = pressed === "true" ? copy.parts.hideAllTip : copy.parts.showAllTip;
  btn.dataset.pns = pns.join(",");
  fill(btn, icon({ true: "eye", false: "eye-off", mixed: "eye" }[pressed]), h("span", {}, copy.parts.showAll),
    pressed === "mixed" ? h("span.muted", {}, copy.parts.hiddenOf(hidden, pns.length)) : null);
}

/** A part's fold: opens its details in place, without selecting it. Several can be open at once. */
const opened = new Set();
function foldButton(pn) {
  const open = opened.has(pn);
  return h("button.btn.btn-icon.btn-quiet.fold", { type: "button", "data-key": `fold:${pn}`, "aria-expanded": String(open),
    "aria-controls": `detail-${pn}`, "aria-label": copy.parts.details(pn), title: copy.parts.details(pn),
    onClick: () => { if (opened.has(pn)) opened.delete(pn); else opened.add(pn); drawBody(true); } }, icon("chevron-down"));
}

/** Up and Down move between parts; with Shift they also add the part moved to to the selection. */
function listKey(e) {
  if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
  const refs = [...e.currentTarget.querySelectorAll("button.ref[data-key^='ref:']")];
  const at = refs.indexOf(e.target.closest("li.row")?.querySelector("button.ref[data-key^='ref:']"));
  if (at < 0) return;
  const next = refs[at + (e.key === "ArrowDown" ? 1 : -1)];
  if (!next) return;
  e.preventDefault();
  next.focus();
  next.scrollIntoView({ block: "nearest" });
  if (!e.shiftKey) return;
  const add = [refs[at].dataset.pn, next.dataset.pn].filter((pn) => !isSelected(pn));
  if (add.length) set({ selected: [...state.selected, ...add] });
}

/* ---- Files ---- */

const FILE_KINDS = { model: ["STEP", "STL", "3MF"], drawing: ["PDF"], print: ["3MF"], report: ["PDF", "JSON"], guide: ["MD"] };
const fileId = (f) => `file-${f.id.replace(/[^A-Za-z0-9_-]/g, "-")}`;
const heads = new Map();   // url -> {ok, size}

async function head(url) {
  if (!heads.has(url)) {
    heads.set(url, fetch(url, { method: "HEAD" }).then((r) => ({ ok: r.ok, size: Number(r.headers.get("content-length")) || null }))
      .catch(() => ({ ok: false, size: null })));
  }
  return heads.get(url);
}

/**
 * Where a file comes from. The file list gives a URL for what the record holds; a check report has none yet, so
 * the page asks the record server for the check's own result (record/checks/<v>/<family>/result.json).
 * A file the record doesn't hold says when the record writes it (its `stage`) or that the record has no copy.
 */
async function source(f, cur) {
  const url = f.url ?? (f.check ? `record/checks/${cur.label}/${f.check}/result.json` : null);
  if (url) {
    const r = url.startsWith("record/") ? await head(url) : { ok: true, size: null };
    if (r.ok) return { url, size: r.size ?? f.size };
  }
  const stages = rec.flow.stages;
  const at = stages.find((s) => s.id === f.stage);
  const now = stages.find((s) => s.id === rec.flow.stage);
  if (at && now && at.index > now.index) return { later: at.title, now: now.title };
  return { missing: true };
}

let packing = null;   // {done, total} | {error} | {saved}

function showProgress(done, all) {
  packing = { done, total: all };
  const p = document.getElementById("pack-status");
  if (p) p.textContent = done === all ? copy.files.packing : copy.files.fetching(done, all);
  const bar = document.getElementById("pack-bar");
  if (bar) bar.value = done;
}

/** Fetch and pack every ready file; each lands in the zip under its kind, or under its own path. */
async function runPack(ready, name) {
  packing = { done: 0, total: ready.length };
  drawBody(true);
  const files = ready.map((x) => ({ name: x.f.name, path: x.f.name.includes("/") ? x.f.name : `${x.f.kind}/${x.f.name}`, url: x.src.url }));
  try {
    const blob = await packAll(files, showProgress);
    packing = { saved: name };
    save(blob, name);
    announce(copy.files.saved(name));
  } catch (err) {
    packing = { error: err.file ?? err.message };
  }
  drawBody(true);
}

function packStatus() {
  const busy = packing && "done" in packing;
  return h("p.pack-status", { id: "pack-status", role: packing?.error ? "alert" : "status" },
    busy ? copy.files.fetching(packing.done, packing.total) : null,
    packing?.error ? status("fail", copy.files.failed(packing.error)) : null,
    packing?.saved ? status("pass", copy.files.saved(packing.saved)) : null);
}

function downloadAll(cur, ready) {
  const name = copy.files.allName(rec.project.id, cur.label);
  const total = ready.reduce((s, x) => s + (x.src.size ?? 0), 0);
  const busy = packing && "done" in packing;
  return h("div.download-all", {},
    h("button.btn.btn-accent", { type: "button", "data-key": "download-all", disabled: busy || !ready.length, "aria-describedby": "pack-status",
      title: copy.files.allTip(ready.length, cur.label, bytes(total)), onClick: () => runPack(ready, name) },
    icon(busy ? "loader-circle" : "file-archive"), h("span", {}, copy.files.all)),
    h("span.muted.pack-note", {}, `${ready.length} · ${bytes(total)}`),
    busy ? h("progress", { id: "pack-bar", max: String(packing.total), value: String(packing.done), "aria-label": copy.files.all }) : null,
    packStatus());
}

async function filesTab(cur) {
  const list = (await get(`files/${cur.label}`)).files.filter((f) => FILE_KINDS[f.kind]?.includes(f.format));
  if (!list.length) return [emptyState(copy.files.none(cur.label))];
  // A file the record has no copy of gets no row: Files lists what can be fetched or what a later stage writes.
  const withSrc = (await Promise.all(list.map(async (f) => ({ f, src: await source(f, cur) })))).filter((x) => !x.src.missing);
  const ready = withSrc.filter((x) => x.src.url);
  const row = ({ f, src }) => {
    const pdf = f.format === "PDF";
    const label = pdf ? copy.files.open(f.name) : copy.files.download(f.name, bytes(src.size));
    let end;
    if (src.url) {
      end = h("a.btn.btn-icon", { href: src.url, download: pdf ? null : f.name.split("/").at(-1), target: pdf ? "_blank" : null, "aria-label": label, title: label },
        icon(pdf ? "file-text" : "download"));
    } else end = h("span.muted", {}, term(copy.files.madeAt(src.later), copy.files.madeAtTip(src.later, src.now)));
    return h("li.row.file", { id: fileId(f), tabindex: "-1" },
      h("div.row-head", {}, icon(f.kind === "drawing" || f.kind === "report" || f.kind === "guide" ? "file-text" : "box"),
        h("span.file-name.path", {}, f.name), f.part && !f.name.includes(f.part) ? h("span.muted", {}, f.part) : null,
        h("span.row-end", {}, src.url ? h("span.muted", {}, `${f.format} · ${bytes(src.size)}`) : h("span.muted", {}, f.format), end)));
  };
  return [h("h3.panel-heading", {}, copy.files.heading(cur.label)), downloadAll(cur, ready),
    Object.keys(FILE_KINDS).map((kind) => {
      const own = withSrc.filter((x) => x.f.kind === kind);
      return own.length ? [h("h4.group-heading", {}, copy.files.groups[kind]), h("ul.rows", {}, own.map(row))] : null;
    })];
}

const RENDER = { changes: changesTab, checks: checksTab, parts: partsTab, files: filesTab };

async function drawBody(force = false) {
  const cur = byLabel(rec, state.version);
  const key = `${state.tab}|${cur.label}|${state.base}`;
  if (key === drawn && !force) { markSelected(); return; }
  if (key !== drawn) packing = null;
  drawn = key;
  const el = body();
  el.setAttribute("aria-busy", "true");
  const slow = setTimeout(() => fill(el, skeleton(4)), 120);
  const focusKey = el.contains(document.activeElement) ? document.activeElement.dataset?.key : null;
  try {
    const content = await RENDER[state.tab](cur);
    if (drawn !== key) return;
    fill(el, content);
    if (focusKey) el.querySelector(`[data-key="${focusKey}"]`)?.focus();
  } catch (err) {
    fill(el, errorState(copy.tabs[state.tab], err.message, () => drawBody(true)));
  } finally {
    clearTimeout(slow);
    el.removeAttribute("aria-busy");
  }
}

/** Bring the drawn tab up to the selection and visibility without redrawing it. */
function markSelected() {
  for (const b of body().querySelectorAll("button.ref[data-pn]")) b.setAttribute("aria-pressed", String(isSelected(b.dataset.pn)));
  for (const row of body().querySelectorAll("li.part-row")) row.classList.toggle("is-selected", isSelected(row.dataset.pn));
  for (const btn of body().querySelectorAll("button[data-vis]")) {
    const pn = btn.dataset.vis;
    const shown = !isHidden(pn);
    btn.setAttribute("aria-pressed", String(shown));
    btn.title = shown ? copy.parts.hideTip(pn) : copy.parts.showTip(pn);
    fill(btn, icon(shown ? "eye" : "eye-off"));
    btn.closest("li.row")?.classList.toggle("is-hidden", !shown);
  }
  const all = document.getElementById("vis-all");
  if (all) syncAll(all, all.dataset.pns.split(","));
  const count = body().querySelector(".selected-count");
  if (count) count.textContent = state.selected.length ? copy.parts.selectedCount(state.selected.length) : "";
}

function tabKey(e) {
  const i = Math.max(0, TABS.indexOf(state.tab));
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
    if ("tab" in patch || "version" in patch || "base" in patch || "selected" in patch || "hidden" in patch) drawBody();
  });
  drawTabs();
  drawBody();
}
