// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The column beside the model: one tab per kind of record, each about the shown version. Changes holds the
// recorded diff from the compared version, Checks the check results with what each failure holds, Parts the
// parts and their parameters (both versions' values while a compare is on), Files what can be viewed or
// downloaded. The phases Brief and Choose a design open their own record here too; Escape or Close returns to
// Changes. The open tab also decides what the model paints.

import { copy } from "./copy.js";
import { get } from "./api.js";
import { h, fill, status, term, skeleton, errorState, emptyState, bytes, icon, fmt, announce } from "./dom.js";
import { state, set, subscribe, isSelected, isHidden, picked, withVisibility } from "./state.js";
import { byLabel, changesBetween, findingGroups, operationParts, referenceParts } from "./record.js";
import { packAll, save } from "./zip.js";

let rec = null;
let drawn = "";
const TABS = ["changes", "checks", "parts", "files"];
const PHASE_PANELS = ["brief", "choose"];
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
const recordRow = (r) => h("li.row.record-field", {},
  h("p.field-path", {}, copy.changes.field(r.file, r.path)),
  isLong(r.from) || isLong(r.to) ? textDelta(r.from, r.to) : h("p", {}, changedValue(r.from, r.to, fieldName(r.path))));

async function changesTab(cur) {
  const base = state.base ? byLabel(rec, state.base) : null;
  if (!base) return [emptyState(state.noCompare ? copy.changes.off(cur.label) : copy.changes.noBase(cur.label))];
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
    h("div.finding-head", {}, f.subject?.assembly_operation ? h("span.op", {}, f.subject.assembly_operation) : null, pn ? partRef(pn) : null,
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
    h("button.link", { type: "button", "data-key": `evidence:${c.family}`, onClick: () => openFile(f) }, icon("file-text"), h("code", {}, copy.checks.evidenceOpen(f.name))));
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
  return h("div.part-detail", {},
    p.part?.make_buy === "make" && p.part.material ? h("p.muted", {}, `${copy.parts.material}: ${p.part.material}`) : null,
    params.length ? [h("h5.finding-heading", {}, `${copy.parts.params} · ${copy.parts.paramsOf(latest)}`),
      h("dl.params", {}, params.map(([k, v]) => [h("dt", {}, k), h("dd", {}, withUnit(k, v))]))] : h("p.muted", {}, copy.parts.noParams));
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

/** Both versions' values side by side: parameter, then the compared version, then the shown one. */
function compareTable(base, cur, params, metrics) {
  if (!params.length && !metrics.length) return null;
  return h("table.data.compare", {},
    h("caption.visually-hidden", {}, copy.parts.compared(base.label, cur.label)),
    h("thead", {}, h("tr", {}, h("td", {}), h("th", { scope: "col" }, base.label), h("th", { scope: "col" }, cur.label))),
    h("tbody", {},
      params.map((x) => h("tr", {}, h("th", { scope: "row" }, h("code", {}, x.name)), h("td.was", {}, withUnit(x.name, x.from)), h("td.now", {}, withUnit(x.name, x.to)))),
      metrics.map((m) => h("tr.metric", {}, h("th", { scope: "row" }, m.name), h("td.was", {}, m.from), h("td.now", {}, m.to)))));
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
  const details = new Map(await Promise.all(state.selected.filter((pn) => cur.parts.includes(pn))
    .map(async (pn) => [pn, await partDetail(pn, rec.latest)])));
  const row = (p) => {
    const params = diffs.get(p.PN)?.params ?? [];
    const metrics = base ? metricRows(p.PN, ma, mb) : [];
    const changed = params.length || metrics.length;
    const ref = partRef(p.PN);
    ref.dataset.key = `ref:${p.PN}`;
    ref.title = copy.parts.selectTip(p.title);
    return h(`li.row${isSelected(p.PN) ? ".is-selected" : ""}${isHidden(p.PN) ? ".is-hidden" : ""}${changed ? ".change-changed" : ""}`, { dataset: { pn: p.PN } },
      h("div.row-head", {}, visibilityBox(p.PN), changed ? h("span.change-mark", { "aria-hidden": "true" }) : null, ref, h("span.row-title", {}, p.title)),
      base ? compareTable(base, cur, params, metrics) : null,
      details.get(p.PN) ?? null);
  };
  return [h("div.panel-head", {}, h("h3.panel-heading", {}, copy.parts.heading(cur.label, inVersion.length)),
    state.selected.length ? h("span.muted.selected-count", {}, copy.parts.selectedCount(state.selected.length)) : null),
  visibilityAll(inVersion.map((p) => p.PN)),
  h("div.parts-list", { onKeydown: listKey }, groups.filter(([, list]) => list.length).map(([g, list]) => [
    h("h4.group-heading", {}, g === "reference" ? term(copy.parts.reference, copy.parts.referenceTip) : copy.parts[g]),
    h("ul.rows", {}, list.map(row))]))];
}

/** One part's show-on-the-model checkbox; Space toggles it. It changes visibility only, never the selection. */
function visibilityBox(pn) {
  const shown = !isHidden(pn);
  return h("label.vis", { title: copy.parts.show(pn) },
    h("input", { type: "checkbox", "data-key": `vis:${pn}`, "data-vis": pn, checked: shown ? true : null, "aria-label": copy.parts.show(pn),
      onChange: (e) => set({ hidden: withVisibility([pn], e.target.checked) }) }),
    icon(shown ? "eye" : "eye-off"));
}

/** Show all parts: checked when every part shows, mixed when some are hidden, clear when all are. */
function visibilityAll(pns) {
  const box = h("input", { type: "checkbox", id: "vis-all", "data-key": "vis-all",
    onChange: (e) => set({ hidden: e.target.checked ? withVisibility(pns, true) : withVisibility(pns, false) }) });
  syncAll(box, pns);
  return h("div.vis-all", {}, h("label.vis", {}, box, h("span", {}, copy.parts.showAll)));
}
function syncAll(box, pns) {
  const hidden = pns.filter(isHidden).length;
  box.checked = hidden === 0;
  box.indeterminate = hidden > 0 && hidden < pns.length;
  box.dataset.pns = pns.join(",");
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
  const withSrc = await Promise.all(list.map(async (f) => ({ f, src: await source(f, cur) })));
  const ready = withSrc.filter((x) => x.src.url);
  const row = ({ f, src }) => {
    const pdf = f.format === "PDF";
    const label = pdf ? copy.files.open(f.name) : copy.files.download(f.name, bytes(src.size));
    let end;
    if (src.url) {
      end = h("a.btn.btn-icon", { href: src.url, download: pdf ? null : f.name.split("/").at(-1), target: pdf ? "_blank" : null, "aria-label": label, title: label },
        icon(pdf ? "file-text" : "download"));
    } else if (src.later) end = h("span.muted", {}, term(copy.files.madeAt(src.later), copy.files.madeAtTip(src.later, src.now)));
    else end = h("span.muted", {}, term(copy.files.notInRecord(cur.label), copy.files.notInRecordTip));
    return h("li.row.file", { id: fileId(f), tabindex: "-1" },
      h("div.row-head", {}, icon(f.kind === "drawing" || f.kind === "report" || f.kind === "guide" ? "file-text" : "box"),
        h("span.file-name", {}, f.name), f.part && !f.name.includes(f.part) ? h("span.muted", {}, f.part) : null,
        h("span.row-end", {}, src.url ? h("span.muted", {}, `${f.format} · ${bytes(src.size)}`) : h("span.muted", {}, f.format), end)));
  };
  return [h("h3.panel-heading", {}, copy.files.heading(cur.label)), downloadAll(cur, ready),
    Object.keys(FILE_KINDS).map((kind) => {
      const own = withSrc.filter((x) => x.f.kind === kind);
      return own.length ? [h("h4.group-heading", {}, copy.files.groups[kind]), h("ul.rows", {}, own.map(row))] : null;
    })];
}

/* ---- Phase records: Brief, Choose a design ---- */

function panelHead(id) {
  const title = copy.phases.titles[id];
  return h("div.panel-head", {}, h("h3.panel-heading", { id: "phase-panel-title" }, title),
    h("button.btn.btn-quiet", { type: "button", "data-key": "panel-close", "aria-label": copy.brief.closeLabel(title), onClick: () => closePhase() },
      icon("x"), h("span", {}, copy.brief.close)));
}

const decisionOf = (decisions, gateId) => {
  const g = rec.flow.gates.find((x) => x.id === gateId);
  const a = [...(g?.history ?? [])].reverse().find((x) => x.state === "approved");
  return a ? decisions.find((d) => d.id === a.decision) : null;
};

function decisionBlock(d) {
  if (!d) return null;
  return h("section.decision", { "aria-labelledby": `dr-${d.id}` },
    h("h4.decision-title", { id: `dr-${d.id}` }, d.title),
    h("p.muted", {}, copy.brief.decided(d.id, d.date)),
    d.summary ? h("p.prose", {}, d.summary) : null,
    d.refs?.length ? h("p.refs", {}, h("span.muted", {}, `${copy.brief.refs} `), d.refs.map((r) => h("code.chip-ref", {}, r))) : null);
}

async function briefPanel() {
  const [{ decisions }, req] = await Promise.all([get("decisions"), get("requirements")]);
  const uc = rec.project.use_case ?? {};
  const field = (label, f) => (f?.value ? [h("dt", {}, label), h("dd.prose", {}, f.value)] : null);
  return [panelHead("brief"),
    h("h4.group-heading", {}, copy.brief.intent),
    decisionBlock(decisionOf(decisions, "intent")),
    h("dl.fields", {}, field(copy.brief.purpose, uc.purpose), field(copy.brief.users, uc.users)),
    h("h4.group-heading", {}, `${copy.brief.requirements} · ${req.requirements.length}`),
    h("ul.rows", {}, req.requirements.map((r) => h("li.row.requirement", {},
      h("div.row-head", {}, h("code", {}, r.id), h("span.muted", {}, copy.brief.priority[r.priority] ?? r.priority),
        r.verification?.method ? h("span.row-end.muted", {}, copy.brief.verifiedBy(copy.brief.method[r.verification.method] ?? r.verification.method)) : null),
      h("p.prose", {}, r.text))))];
}

/** The option letter a concept study names its options and images by: "A One large knob" -> "A". */
const optionLetter = (name) => name.match(/^([A-Z])\b/)?.[1] ?? null;

async function choosePanel() {
  const [{ decisions }, concepts] = await Promise.all([get("decisions"), get("concepts")]);
  const variant = decisionOf(decisions, "variant");
  const ho = concepts.handoff ?? {};
  const options = [
    ho.variant ? { label: ho.variant.label, chosen: true, summary: ho.variant.summary, params: ho.variant.params } : null,
    ...(ho.alternatives ?? []).map((a) => ({ label: a.label, chosen: a.disposition === "chosen" })),
  ].filter(Boolean);
  const option = (o) => h(`li.row.option${o.chosen ? ".is-chosen" : ""}`, {},
    h("div.row-head", {}, h("span.option-name", {}, o.label),
      h("span.row-end", {}, o.chosen ? status("pass", copy.choose.chosen) : status("nodata", copy.choose.notChosen))),
    o.summary ? h("p.prose", {}, o.summary) : null,
    o.params ? h("details.option-params", {}, h("summary", {}, `${copy.choose.params} · ${Object.keys(o.params).length}`),
      h("dl.params", {}, Object.entries(o.params).map(([k, v]) => [h("dt", {}, k), h("dd", {}, withUnit(k, v))]))) : null);
  const total = concepts.scoring?.find((s) => s.criterion === "total");
  const study = total ? Object.entries(total).filter(([k]) => k !== "criterion" && k !== "weight")
    .map(([name, score]) => ({ name, score: Number(score), image: concepts.images?.find((i) => i.includes(`concept-${optionLetter(name)}-`)) }))
    .sort((a, b) => b.score - a.score) : [];
  return [panelHead("choose"),
    decisionBlock(variant),
    variant ? h("h4.group-heading", {}, copy.choose.weighed(variant.id)) : null,
    h("ul.rows", {}, options.map(option)),
    study.length ? [h("h4.group-heading", {}, copy.choose.study(concepts.study)),
      h("ul.concepts", {}, study.map((s) => h("li.concept", {},
        s.image ? h("img", { src: s.image, alt: copy.choose.image(s.name), loading: "lazy", width: "320", height: "240" }) : null,
        h("span.concept-name", {}, s.name),
        h("span.concept-score", {}, h("span.muted", {}, `${copy.choose.total} `), fmt(s.score)))))] : null];
}

function closePhase() {
  const was = state.tab;
  set({ tab: "changes" });
  requestAnimationFrame(() => document.querySelector(`[data-key="phase:${was}"]`)?.focus());
}

const RENDER = { changes: changesTab, checks: checksTab, parts: partsTab, files: filesTab, brief: briefPanel, choose: choosePanel };

async function drawBody(force = false) {
  const cur = byLabel(rec, state.version);
  const key = `${state.tab}|${cur.label}|${state.base}|${state.tab === "parts" ? state.selected.join() : ""}`;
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
    fill(el, errorState(copy.tabs[state.tab] ?? copy.phases.titles[state.tab], err.message, () => drawBody(true)));
  } finally {
    clearTimeout(slow);
    el.removeAttribute("aria-busy");
  }
}

/** Bring the drawn tab up to the selection and visibility without redrawing it. */
function markSelected() {
  for (const b of body().querySelectorAll("button.ref[data-pn]")) b.setAttribute("aria-pressed", String(isSelected(b.dataset.pn)));
  for (const box of body().querySelectorAll("input[data-vis]")) {
    const shown = !isHidden(box.dataset.vis);
    box.checked = shown;
    box.closest("li.row")?.classList.toggle("is-hidden", !shown);
    box.nextElementSibling?.replaceWith(icon(shown ? "eye" : "eye-off"));
  }
  const all = document.getElementById("vis-all");
  if (all) syncAll(all, all.dataset.pns.split(","));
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
  const onTab = TABS.includes(state.tab);
  fill(document.getElementById("tabs"), TABS.map((t, i) => h("button.tab", {
    type: "button", role: "tab", id: `tab-${t}`, "aria-selected": String(state.tab === t), "aria-controls": "panel-body",
    tabindex: state.tab === t || (!onTab && i === 0) ? "0" : "-1", onClick: () => set({ tab: t }), onKeydown: tabKey }, copy.tabs[t])));
  const el = body();
  if (onTab) { el.setAttribute("aria-labelledby", `tab-${state.tab}`); el.removeAttribute("aria-label"); }
  else { el.removeAttribute("aria-labelledby"); el.setAttribute("aria-label", copy.phases.titles[state.tab]); }
  el.setAttribute("role", onTab ? "tabpanel" : "region");
}

/** Escape closes a phase record and returns to Changes, unless it is closing something smaller first. */
function escapePhase(e) {
  if (e.key !== "Escape" || !PHASE_PANELS.includes(state.tab) || e.defaultPrevented) return;
  if (document.querySelector(".term.open, .commit-stale.open")) return;
  if (e.target.closest?.("select, input, textarea, details[open]")) return;
  closePhase();
}

export function initPanel(record) {
  rec = record;
  document.getElementById("tabs").setAttribute("aria-label", copy.tabs.label);
  subscribe((_s, patch) => {
    if ("tab" in patch) drawTabs();
    if ("tab" in patch || "version" in patch || "base" in patch || "selected" in patch || "hidden" in patch) drawBody();
  });
  document.addEventListener("keydown", escapePhase);
  drawTabs();
  drawBody();
}
