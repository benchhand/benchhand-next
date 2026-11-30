// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The detail view: one panel for any object a reference ID names. A part, interface, joint, decision,
// requirement, assumption, question, check, finding, concept or file opens here. It takes the reading pane's
// place, with a way back, and never covers the viewer. Opening a part also selects it in the viewer.

import { get } from "./api.js";
import { state, select } from "./state.js";
import { h, fill, badge, status, props, table, tabs, empty, errorState, loading, diffRow, fold, ref, refNamed, linkify, knownValue, plainValue, lightbox, term, termKnown } from "./ui.js";

const root = () => document.getElementById("drawer");
const main = () => document.getElementById("main");
let stack = [];
let returnFocus = null;
let scrollBack = 0;

export function initDrawer() {
  window.addEventListener("bh:open", (e) => openDetail(e.detail.id));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !root().hidden && !document.querySelector("dialog[open]")) closeDetail(); });
}

export function openDetail(id, { replace = false } = {}) {
  if (root().hidden) { returnFocus = document.activeElement; stack = []; scrollBack = document.getElementById("pane").scrollTop; }
  if (replace) stack.pop();
  if (stack.at(-1) !== id) stack.push(id);
  render(id);
}

/** Close the detail and show the page again. `restore: false` leaves focus alone, for a route change. */
export function closeDetail({ restore = true } = {}) {
  if (root().hidden) return;
  root().hidden = true;
  main().hidden = false;
  stack = [];
  if (restore) {
    document.getElementById("pane").scrollTop = scrollBack;
    (returnFocus?.isConnected ? returnFocus : main()).focus?.({ preventScroll: true });
  }
}

async function render(id) {
  const el = root();
  el.hidden = false;
  main().hidden = true;
  document.getElementById("pane").scrollTop = 0;
  const body = h("div.drawer-body", {}, loading(`Loading ${id}`));
  const back = stack.length > 1
    ? h("button.btn", { type: "button", onClick: () => { stack.pop(); render(stack.at(-1)); } }, `◀ ${stack.at(-2).replace(/^\w+:/, "")}`)
    : h("button.btn", { type: "button", id: "drawer-close", onClick: () => closeDetail() }, "◀ Back");
  fill(el, h("header.drawer-head", {}, back, stack.length > 1 ? h("button.btn", { type: "button", onClick: () => closeDetail() }, "Close") : null), body);
  el.focus({ preventScroll: true });
  try {
    const node = await view(id);
    if (stack.at(-1) === id) fill(body, node);
  } catch (err) {
    fill(body, errorState(`${id} didn't load`, `${err.message}.`, h("button.btn", { type: "button", onClick: () => render(id) }, "Try again")));
  }
}

async function view(id) {
  if (id.startsWith("@")) return occurrenceView(id);
  if (id.startsWith("GHA-")) return partView(id);
  if (id.startsWith("IF-")) return interfaceView(id);
  if (id.startsWith("J-")) return jointView(id);
  if (id.startsWith("DR-")) return decisionView(id);
  if (/^(REQ|ASM|Q|PRF)-/.test(id)) return requirementView(id);
  if (id.startsWith("check:")) return checkView(id.slice(6));
  if (id.startsWith("finding:")) return findingView(id.slice(8));
  if (id.startsWith("concept:")) return conceptView(id.slice(8));
  if (id.startsWith("file:")) return fileView(id.slice(5));
  return empty("Not in this record", `Nothing in the record is called ${id}.`);
}

const head = (kind, title, ...extra) => h("div.drawer-title", {}, h("span.label", {}, kind), h("h2", { id: "drawer-h" }, title), extra.length ? h("div.btn-row", {}, extra) : null);
const section = (title, body) => h("section.drawer-section", {}, h("h3.label", {}, title), body);

async function occurrenceView(occ) {
  const asm = await get("assembly");
  const o = asm.occurrences.find((x) => `@${x.id}` === occ);
  if (!o) return empty("Not in this record", `The assembly has no occurrence ${occ}.`);
  openDetail(o.PN, { replace: true });
  return loading();
}

// Parts.

/** Assembly operation id -> the PN it installs. An operation names its part by PN or by occurrence (`@bush-s`). */
export function operationParts(asm) {
  const occ = new Map(asm.occurrences.map((o) => [o.id, o.PN]));
  return new Map(asm.operations.map((o) => [o.id, o.part?.startsWith("@") ? occ.get(o.part.slice(1)) ?? o.part : o.part]));
}

export async function findingsFor(pn, version) {
  const [versions, ifs, asm] = await Promise.all([get("versions"), get("interfaces"), get("assembly")]);
  const v = versions.versions.find((x) => x.label === version);
  const ownIfs = new Set(ifs.interfaces.filter((i) => i.from === pn || i.to === pn).map((i) => i.id));
  const ownOps = new Set([...operationParts(asm)].filter(([, part]) => part === pn).map(([id]) => id));
  const out = [];
  for (const family of v?.checks || []) {
    for (const f of family.findings) {
      const s = f.subject || {};
      if (ownIfs.has(s.interface) || ownOps.has(s.assembly_operation) || s.part === pn) out.push({ family: family.family, ...f });
    }
  }
  return out;
}

async function partView(pn) {
  const [body, findings, files, ifs, metrics] = await Promise.all([get(`parts/${pn}`), findingsFor(pn, state.version), get(`files/${state.version}`), get("interfaces"),
    get(`metrics/${state.version}`).catch(() => ({ parts: {} }))]);
  select("part", pn);
  const p = body.part;
  const m = metrics.parts[pn];
  const params = Object.entries(body.params || {});
  const own = ifs.interfaces.filter((i) => i.from === pn || i.to === pn || i.description?.includes(pn));
  const assumed = own.filter((i) => /ASSUMED/.test(i.description ?? ""));
  const mine = files.files.filter((f) => f.part === pn);
  return h("div.stack", {},
    head("Part", `${p.title}`, h("span.mono", {}, pn), h("span", {}, p.make_buy === "make" ? "Made" : "Bought"),
      findings.length ? status("failing", `${findings.length} finding${findings.length === 1 ? "" : "s"} · ${state.version}`) : status("met", `No findings · ${state.version}`)),
    tabs([
      { id: "p-summary", label: "Summary", render: () => h("div.stack", {},
        props([["Material", p.material], ["Process", p.process], ["Finish", p.finish], ["Revision", p.rev],
          ["Quantity", body.bom?.qty ? `${body.bom.qty} ${body.bom.unit || "pcs"}` : null],
          ["Supplier", p.make_buy === "make" ? null : body.bom?.supplier || "Not recorded"],
          ["Designation", body.bom?.designation || null], ["Manufacturer", body.bom?.manufacturer || null],
          ["Manufacturer part number", body.bom?.manufacturer_part_number || null], ["Supplier part number", body.bom?.supplier_part_number || null]]),
        section(`Metrics · ${state.version}`, partMetrics(m)),
        findings.length ? section(`Findings · ${state.version}`, table(["Finding", "Severity"], findings.map((f) => [
          ref(`finding:${state.version}/${f.family}/${f.id}`, findingTitle(f)), term("finding.severity", f.severity, cap(f.severity))]))) : null,
        assumed.length ? section("Assumptions", h("ul.facts", {}, assumed.map((i) => h("li", {}, badge("provisional", "ASSUMED"), " ", ref(i.id), " ", linkify(assumedSentences(i.description)[0]?.text ?? ""))))) : null) },
      { id: "p-params", label: `Parameters (${params.length})`, render: () => params.length ? table(["Name", "Value", "Unit"], params.map(([k, v]) => [paramName(k), plainValue(v), paramUnit(k, v)])) : empty("No parameters", "This part has no parametric inputs.") },
      { id: "p-fits", label: `Interfaces (${own.length})`, render: () => own.length ? table(["Interface", "With", "Type"], own.map((i) => [ref(i.id), ref(i.from === pn ? i.to : i.from), i.type])) : empty("No interface", "No interface names this part.") },
      { id: "p-dec", label: `Decisions (${body.decisions.length})`, render: () => settle(decisionList(body.decisions)) },
      { id: "p-hist", label: `History (${body.history?.length ?? 0})`, render: () => history(body.history) },
      { id: "p-files", label: `Files · ${state.version} (${mine.length})`, render: () => fileList(mine) },
    ]));
}

/** A part's measured geometry and print route on the version (GET /api/metrics, proposed). */
function partMetrics(m) {
  if (!m) return h("p", {}, "No result");
  const n = (x, digits = 1) => (x === null || x === undefined ? "No result" : Number(x).toLocaleString("en", { maximumFractionDigits: digits }));
  return props([["Mass (g)", m.mass_g === null ? `No result · density ${m.mass_status ?? "not recorded"}` : n(m.mass_g)],
    ["Volume (mm³)", n(m.volume_mm3, 0)], ["Surface area (mm²)", n(m.area_mm2, 0)],
    ["Bounding box (mm)", m.bbox_mm?.size ? m.bbox_mm.size.map((x) => n(x)).join(" × ") : "No result"],
    ["Solids", m.solids === undefined ? null : String(m.solids)], ["Material", m.material],
    ["Print", m.print ? [m.print.process, ...m.print.route.map((r) => r.capability)].filter(Boolean).join(" · ") : null],
    ["Kernel valid", m.print ? (m.print.kernel_valid ? "Yes" : "No") : null],
    ["Manufacturing outputs", m.print ? `${m.print.complete ? "Complete" : "Incomplete"} · ${m.print.status ?? "no status"}` : null]]);
}

/** A parameter's unit. The record gives the model's length unit (mm) but no unit per parameter (proposed): a name
 * ending in _deg is in degrees, one ending in _n is a count, any other number is a length. */
const paramUnit = (k, v) => {
  const isNumber = typeof v === "number" || (Array.isArray(v) && v.every((x) => typeof x === "number"));
  if (!isNumber || /_n$/.test(k)) return "—";
  const unit = /_deg$/.test(k) ? "deg" : "mm";
  return termKnown("unit", unit) ? term("unit", unit) : unit;
};

/** A parameter name; a short engineering symbol gets its definition for this field. */
const PARAM_CONTEXT = { E: "part.param.material", l: "part.param.fastener", l1: "part.param.fastener", d1: "part.param.fastener" };
const paramName = (k) => (PARAM_CONTEXT[k] && termKnown(PARAM_CONTEXT[k], k) ? term(PARAM_CONTEXT[k], k) : h("code", {}, k));
const cap = (t) => `${String(t)[0].toUpperCase()}${String(t).slice(1)}`;
const OUTCOME = { assembly_part_path_blocked: "Insertion path blocked", assembly_access_unknown: "Access not verified" };
/** A finding in words: the operation and what is wrong with it. */
const findingTitle = (f) => `${f.subject?.assembly_operation ?? f.subject?.part ?? f.subject?.interface ?? f.id}: ${(OUTCOME[f.code.replace(".", "_")] ?? f.code).toLowerCase()}`;

async function decisionList(ids) {
  const host = h("div", {}, loading());
  const all = (await get("decisions")).decisions;
  const rows = ids.map((id) => all.find((d) => d.id === id)).filter(Boolean);
  host.replaceChildren(rows.length ? table(["Decision", "Title", "Date"], rows.map((d) => [ref(d.id), d.title, d.date])) : empty("No decision", "No decision names this object."));
  return host;
}
// tabs() renders synchronously; a promise child becomes a placeholder that fills in.
const settle = (p) => { const slot = h("div", {}, loading()); Promise.resolve(p).then((n) => fill(slot, n)); return slot; };

/** Per-object history: each version where the object changed, with its field changes. */
export function history(rows) {
  if (!rows?.length) return empty("No recorded change", "This object is the same in every version.");
  return h("ol.history", {}, rows.slice().reverse().map((r) =>
    h("li", {}, h("div.btn-row", {}, h("a", { href: `#/history?to=${r.version}&obj=${stack.at(-1) ?? ""}` }, r.version), badge(r.change)),
      (r.params || r.fields || []).length
        ? table(["Field", "Before", "After"], (r.params || r.fields).slice(0, 8).map((c) => diffRow(c.name || c.path, c.from, c.to)))
        : null)));
}

// Interfaces: structured facts from the description and the limits, the prose behind "Original text".

const sentences = (text) => String(text ?? "").split(/(?<=[.;])\s+(?=[A-Z(])/);
function assumedSentences(text) {
  return sentences(text).filter((s) => /ASSUMED/.test(s)).map((s) => {
    const reason = s.match(/ASSUMED[^,;.]*[,;]\s*([^;.]+)/)?.[1] ?? s.match(/\(([^)]*ASSUMED[^)]*)\)/)?.[1] ?? "";
    return { text: s, reason };
  });
}
const refsIn = (text, re) => [...new Set(String(text ?? "").match(re) ?? [])];
const range = (pair) => (Array.isArray(pair) ? `${pair[0]} to ${pair[1]}` : "—");

function fitRows(i) {
  return Object.entries(i.limits || {}).map(([name, l]) => {
    const lim = l.limits_mm || {};
    const limits = lim.hole || lim.shaft
      ? h("span.mono.limits", {}, lim.hole ? h("span", {}, `hole ${range(lim.hole)}`) : null, lim.shaft ? h("span", {}, `shaft ${range(lim.shaft)}`) : null)
      : h("span", {}, plainValue(l.fit ?? ""));
    const source = [lim.decision ? ref(lim.decision) : null, /ASSUMED|assumed/.test(l.fit ?? "") ? badge("provisional", "ASSUMED") : null];
    return [h("span", {}, name.replaceAll("_", " "), (l.pair || []).length ? h("span.muted", {}, " · ", linkify(l.pair.join(" on "))) : null),
      limits, h("span.btn-row", {}, source, l.note ? h("details.prov", {}, h("summary", {}, "Note"), h("div.prov-body", {}, linkify(l.note))) : null)];
  });
}

async function interfaceView(id) {
  const [ifs, asm] = await Promise.all([get("interfaces"), get("assembly")]);
  const i = ifs.interfaces.find((x) => x.id === id);
  if (!i) return empty("Not in this record", `${id} is not in the interfaces file.`);
  let hist;
  try { hist = await get(`history/${id}`); } catch { hist = { history: [] }; }
  window.__bhIfParts = [i.from, i.to];
  select("interface", id);
  const text = i.description ?? "";
  const parts = [...new Set([i.from, i.to, ...refsIn(text, /GHA-\d{4}|@[a-z][a-z0-9-]*-[sm]\b/g)])];
  const joints = refsIn(text, /J-\d{3}/g).map((j) => asm.joints.find((x) => x.id === j) ?? { id: j });
  const decisions = [...refsIn(text, /DR-\d{3}/g), ...Object.values(i.limits || {}).map((l) => l.limits_mm?.decision).filter(Boolean)];
  const userCalls = refsIn(text, /user(?: decision)? \d{4}-\d{2}-\d{2}/g);
  const assumptions = assumedSentences(text);
  const fits = fitRows(i);
  return h("div.stack", {},
    head("Interface", `${id} · ${i.type}`, assumptions.length ? badge("provisional", `${assumptions.length} assumed`) : null),
    tabs([
      { id: "i-summary", label: "Summary", render: () => h("div.stack", {},
        section("Parts", h("div.btn-row", {}, parts.map((p) => refNamed(p)))),
        joints.length ? section("Joint", h("ul.facts", {}, joints.map((j) => h("li", {}, ref(j.id), j.type ? ` ${j.type}, ${j.min} to ${j.max} deg` : "")))) : null,
        fits.length ? section("Fits", table(["Feature", "Limits (mm)", "Source"], fits, { fit: "prose" })) : null,
        assumptions.length ? section("Assumptions", h("ul.facts", {}, assumptions.map((a) => h("li", {}, badge("provisional", "ASSUMED"), " ", linkify(a.reason || a.text))))) : null,
        decisions.length || userCalls.length ? section("Decided by", h("div.btn-row", {}, [...new Set(decisions)].map((d) => refNamed(d)), userCalls.map((u) => h("span.chip", {}, u)))) : null,
        i.functional ? section("Function", props(Object.entries(i.functional).filter(([k]) => k !== "functions").map(([k, v]) => [k.replaceAll("_", " "), knownValue(v)]))) : null,
        h("details.original", {}, h("summary", {}, "Original text"), h("p", {}, linkify(text)))) },
      { id: "i-hist", label: `History (${hist.history.length})`, render: () => history(hist.history) },
    ]));
}

async function jointView(id) {
  const asm = await get("assembly");
  const j = asm.joints.find((x) => x.id === id);
  if (!j) return empty("Not in this record", `The assembly has no joint ${id}.`);
  return h("div.stack", {}, head("Joint", `${id} · ${j.type}`),
    props([["Parent", ref(j.parent)], ["Child", ref(j.child)], ["Range", `${j.min} to ${j.max} deg`], ["Nominal", String(j.nominal)], ["Axis", j.axis?.join(", ")]]));
}

// Decisions, requirements, checks, gate steps.

async function decisionView(id) {
  const d = (await get("decisions")).decisions.find((x) => x.id === id);
  if (!d) return empty("Not in this record", `${id} has no decision file.`);
  return h("div.stack", {},
    head("Decision", `${d.id} · ${d.title}`, badge(d.status), d.gate ? badge(d.gate.state, `${d.gate.gate} gate${d.gate.version ? ` · ${d.gate.version}` : ""}`) : null),
    props([["Date", d.date], ["Decided by", (d.makers || []).join(", ")]]),
    h("p", {}, linkify(d.summary)));
}

async function requirementView(id) {
  const req = await get("requirements");
  const pools = { REQ: req.requirements, ASM: req.assumptions, Q: req.open_questions, PRF: req.preferences };
  const r = (pools[id.split("-")[0]] || []).find((x) => x.id === id);
  if (!r) return empty("Not in this record", `${id} is not in the requirements file.`);
  if (id.startsWith("Q-")) {
    return h("div.stack", {}, head("Open question", id, badge(r.status === "resolved" ? "approved" : "open", r.status)), h("p", {}, linkify(r.question)),
      props([["Owner", r.owner], ["Changes the choice", r.material_to_choice ? "yes" : "no"], ["Answer", r.resolution?.answer ? linkify(r.resolution.answer) : null]]));
  }
  if (id.startsWith("ASM-")) {
    return h("div.stack", {}, head("Assumption", id, badge(r.status === "open" ? "provisional" : "approved", r.status)), h("p", {}, linkify(r.text)),
      props([["Why it matters", linkify(r.reason)], ["Bounds", r.bounds ? plainValue(r.bounds) : null], ["Validate by", linkify(r.validation)], ["Owner", r.owner], ["Requirements", r.requirements ? h("div.btn-row", {}, r.requirements.map((x) => ref(x))) : null]]));
  }
  const ver = id.startsWith("REQ-") ? (await get("verification")).rows.filter((x) => x.requirement_id === id) : [];
  return h("div.stack", {}, head(id.startsWith("PRF") ? "Preference" : "Requirement", id, r.priority ? badge(r.priority === "must" ? "fail" : "unknown", r.priority) : null),
    h("p", {}, linkify(r.text)),
    props([["Rationale", r.rationale ? linkify(r.rationale) : null], ["Source", typeof r.source === "string" ? linkify(r.source) : plainValue(r.source?.reference)],
      ["Verified by", r.verification?.method ? `${METHOD[r.verification.method] ?? r.verification.method}: ${r.verification.criteria ?? ""}` : null],
      ["Risk", r.risk ? `${r.risk.severity ?? ""} ${r.risk.consequence ? `· ${r.risk.consequence}` : ""}` : null]]),
    ver.length ? section("Verification", table(["Method", "Criteria", "Result"], ver.map((x) => [METHOD[x.method] ?? x.method, x.criteria, badge(x.result === "pass" ? "pass" : "open", x.result)]))) : null);
}
const METHOD = { T: "Test", A: "Analysis", I: "Inspection", D: "Demonstration" };

/** A finding's subject in words, with its reference IDs as links. */
export const subjectText = (s) => Object.entries(s || {}).map(([k, v]) => [k.replaceAll("_", " "), " ", typeof v === "string" ? linkify(v) : String(v)]).flatMap((x, n) => (n ? [", ", x] : [x]));

async function checkView(family) {
  const versions = await get("versions");
  const v = versions.versions.find((x) => x.label === state.version);
  const c = v?.checks.find((x) => x.family === family);
  if (!c) return empty("No such check", `No ${family} check ran on ${state.version}.`);
  return h("div.stack", {}, head("Check", `${family} · ${v.label}`, status(c.result === "pass" ? "met" : "failing", c.result === "pass" ? "Passed" : `Failed · ${c.findings.length} findings`)),
    c.findings.length ? table(["Finding", "Severity"], c.findings.map((f) => [ref(`finding:${v.label}/${family}/${f.id}`, findingTitle(f)),
      term("finding.severity", f.severity, cap(f.severity))])) : h("p", {}, "No findings."));
}

async function findingView(key) {
  const [vl, family, fid] = key.split("/");
  const v = (await get("versions")).versions.find((x) => x.label === vl);
  const f = v?.checks.find((c) => c.family === family)?.findings.find((x) => x.id === fid);
  if (!f) return empty("No such finding", `${family} on ${vl} has no finding ${fid}.`);
  const asm = await get("assembly");
  const op = asm.operations.find((o) => o.id === f.subject?.assembly_operation);
  return h("div.stack", {}, head("Finding", findingTitle(f), term("finding.severity", f.severity, cap(f.severity)),
    term("finding.outcome", f.outcome, f.outcome === "unknown" ? "Not verified" : "Failed")),
  props([["Check", ref(`check:${family}`, `${family} · ${vl}`)], ["Operation", op ? h("span", {}, op.id, op.part ? [" · ", refNamed(op.part)] : null) : subjectText(f.subject)],
    ["Consequence", linkify(f.consequence)], ["Remedy", linkify(f.remedy)]]),
  op?.instructions?.length ? section("Operation steps", h("ol", {}, op.instructions.map((x) => h("li", {}, linkify(x))))) : null);
}

async function conceptView(letter) {
  const c = await get("concepts");
  const key = Object.keys(c.scoring[0]).find((k) => k.startsWith(`${letter} `));
  if (!key) return empty("No such concept", `The concept study has no concept ${letter}.`);
  const rows = c.scoring.filter((r) => r.criterion !== "total");
  const total = c.scoring.find((r) => r.criterion === "total")?.[key];
  const image = c.images.find((src) => src.includes(`concept-${letter}-`))?.replace(/^\//, "");
  return h("div.stack", {}, head("Concept", key, h("span", {}, `Weighted score: ${Number(total).toFixed(1)}`)),
    image ? h("button.thumb", { type: "button", onClick: () => lightbox(image, `Concept ${key}`) }, h("img", { src: image, alt: `Concept ${key}` })) : null,
    section("Score breakdown", table(["Criterion", "Weight (%)", "Score"], rows.map((r) => [linkify(r.criterion), r.weight, r[key]]), { num: [1, 2] })));
}

// Files.

export const KIND_WORDS = { model: "Models", drawing: "Drawings", bom: "BOM", guide: "Assembly guide", print: "Print layout", report: "Reports", script: "Parametric script", render: "Renders" };
export const bytes = (n) => (n > 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.round(n / 1e3)} kB`);

export const fileHref = (f) => f.url ?? f.image ?? `api/files/${f.version}.json`;
/** A download link per file. Mock entries have no bytes; their link fetches the version's file list. */
export const downloadLink = (f) => h("a", { href: fileHref(f), download: f.name, "aria-label": `Download ${f.name}` }, "Download");

/** A file table: name, format, size, sha256 and the download. The name opens the file's detail and preview. */
export function fileList(files) {
  if (!files.length) return h("p", {}, "No files on this version name this object.");
  return table(["File", "Format", "Size", "SHA-256", "Download"], files.map((f) => [h("span.file-name", {}, ref(`file:${f.id}`, f.name)), f.format,
    f.size ? bytes(f.size) : "Not recorded", f.sha256 ? h("code", { title: f.sha256 }, f.sha256.slice(0, 12)) : "Not recorded", download(f, { compact: true })]));
}

async function fileView(fid) {
  const [v] = fid.split("/");
  const f = (await get(`files/${v}`)).files.find((x) => x.id === fid);
  if (!f) return empty("No such file", `${v} has no file ${fid.slice(v.length + 1)}.`);
  return h("div.stack", {},
    head(KIND_WORDS[f.kind] ?? f.kind, f.name, f.sealed ? badge("sealed") : null),
    props([["Part", f.part ? ref(f.part) : "Assembly"], ["Version", f.version], ["Size", f.size ? `${bytes(f.size)} (${f.size} bytes)` : "Not recorded"],
      ["SHA-256", f.sha256 ? h("code.hash", {}, f.sha256) : "Not recorded"], ["Sheets", f.sheets?.length ? String(f.sheets.length) : null],
      ["From stage", h("a", { href: `#/stage/${f.stage}` }, f.stage.replace("_", " "))]]),
    section("Preview", settle(preview(f))));
}
/** Download a file, with its size. A mock entry has no bytes behind it, so it says so instead. */
const download = (f, { compact = false } = {}) => {
  if (f.mock && !f.url && !f.image) return compact ? "Not served" : h("p", {}, "File not served: the mock lists it without its bytes.");
  const label = compact ? "Download" : `Download ${f.name} · ${f.size ? bytes(f.size) : "Size not recorded"}`;
  return h(compact ? "a" : "a.btn", { href: fileHref(f), download: f.name, "aria-label": compact ? `Download ${f.name}` : null }, label);
};

/** One preview rule. PDF and SVG show inline; GLB, STEP, STL and 3MF show in the viewer (the mock has only GLB,
 * so a part's other model formats show that part in the version's GLB); anything else downloads, with its size. */
const VIEWER_FORMATS = ["GLB", "STEP", "STL", "3MF"];
const served = async (url) => { try { return (await fetch(url, { method: "HEAD" })).ok; } catch { return false; } };
async function drawing(f) {
  if (f.url && (await served(f.url))) {
    const sheets = f.sheets ?? [f.url];
    return h("div.stack", {},
      f.format === "SVG" ? h("img.sheet", { src: f.url, alt: `${f.name} · ${f.version} · sheet 1` }) : h("iframe.doc", { src: f.url, title: `${f.name} · ${f.version}` }),
      sheets.length > 1 ? h("p.btn-row", {}, sheets.map((s, i) => h("a", { href: s, target: "_blank", rel: "noopener" }, `Sheet ${i + 1}`))) : null, download(f));
  }
  if (f.image) return h("div.stack", {}, h("button.thumb", { type: "button", onClick: () => lightbox(f.image, f.name) }, h("img", { src: f.image, alt: `${f.name} · ${f.version} · sheet 1` })), download(f));
  return h("div.stack", {}, h("p", {}, "Preview: not served"), download(f));
}
async function preview(f) {
  if (f.format === "PDF" || f.format === "SVG") return drawing(f);
  if (f.kind === "render" && f.image) return h("button.thumb", { type: "button", onClick: () => lightbox(f.image, f.name) }, h("img", { src: f.image, alt: `${f.name} · ${f.version}` }));
  if (f.kind === "bom") {
    const bom = await get("bom");
    return h("div.stack", {}, h("a", { href: "#/bom" }, `Parts list (${bom.rows.length} lines)`),
      h("a.btn", { href: csvHref(bom.rows), download: "bom.csv" }, "Download CSV"));
  }
  if (f.kind === "guide") return guide();
  if (f.kind === "script") return params();
  if (f.kind === "report" && f.check) return h("div.stack", {}, h("button.btn", { type: "button", onClick: () => openDetail(`check:${f.check}`) }, `Open the ${f.check} findings`), download(f));
  if (VIEWER_FORMATS.includes(f.format)) {
    return h("div.stack", {}, h("button.btn", { type: "button", onClick: () => { if (f.part) select("part", f.part); closeDetail(); } }, f.part ? `Show ${f.part} in the viewer` : "Show the assembly in the viewer"),
      f.format === "GLB" ? null : h("p.muted", {}, `Shown in the viewer: the ${f.version} GLB`), download(f));
  }
  return download(f);
}

export function csvHref(rows) {
  const cols = ["level", "PN", "rev", "qty", "title", "material", "process", "make_buy", "supplier"];
  const esc = (s) => `"${String(s ?? "").replaceAll('"', '""')}"`;
  const csv = [cols.join(","), ...rows.map((r) => cols.map((c) => esc(r[c])).join(","))].join("\n");
  return URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
}

/** The assembly guide: each operation's steps, the part it moves and the tools it needs. */
export async function guide() {
  const asm = await get("assembly");
  return h("ol.guide", {}, asm.operations.map((o) => h("li", {},
    h("div.btn-row", {}, h("strong", {}, o.id), o.part ? ref(o.part) : null, h("span.muted", {}, o.kind)),
    (o.tools || []).length ? h("p.muted", {}, `Tools: ${o.tools.map((t) => (typeof t === "string" ? t : t.id ?? t.name)).join(", ")}`) : null,
    h("ol", {}, (o.instructions || []).map((s) => h("li", {}, linkify(s)))))));
}

async function params() {
  const index = (await get("parts/index")).parts.filter((p) => p.make_buy === "make");
  const bodies = await Promise.all(index.map((p) => get(`parts/${p.PN}`)));
  return h("div.stack", {}, bodies.map((b) => h("details", {}, h("summary", {}, ref(b.part.PN), ` ${b.part.title} · ${Object.keys(b.params || {}).length} parameters`),
    table(["Name", "Value"], Object.entries(b.params || {}).map(([k, v]) => [h("code", {}, k), plainValue(v)])))));
}

export { fold };
