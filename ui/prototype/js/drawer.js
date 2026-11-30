// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The detail drawer: one overlay for any object a reference ID names. A part, interface, joint, decision,
// requirement, assumption, question, check family, gate step or file opens here on a compact summary,
// with the rest in sub-tabs. Opening a part or an interface also selects it in the viewer.

import { get } from "./api.js";
import { state, select } from "./state.js";
import { h, fill, badge, props, table, tabs, empty, errorState, loading, diffRow, fold, ref, refNamed, linkify, knownValue, plainValue, lightbox } from "./ui.js";

const root = () => document.getElementById("drawer");
let stack = [];
let returnFocus = null;

// From 1024 up the drawer is a non-modal dialog in its own grid column: it pushes the main panel and never
// covers a control. Below 1024 it covers the page, so it is modal there: the rest is inert and Tab stays inside.
const modalWidth = window.matchMedia("(max-width: 63.99rem)");
const behind = () => [...document.querySelectorAll(".skip, .topbar, .rail, .work, .toast-region")];
function applyModal() {
  const open = !root().hidden;
  const modal = open && modalWidth.matches;
  if (modal) root().setAttribute("aria-modal", "true"); else root().removeAttribute("aria-modal");
  for (const el of behind()) el.inert = modal;
}

/** Tab and Shift+Tab wrap inside the modal drawer. */
function trapTab(e) {
  if (e.key !== "Tab" || root().getAttribute("aria-modal") !== "true") return;
  const items = [...root().querySelectorAll("a[href], button, select, textarea, input, summary, [tabindex='0']")].filter((el) => !el.disabled && el.checkVisibility({ contentVisibilityAuto: true }) && !el.closest("details:not([open]) > :not(summary)"));
  if (!items.length) return;
  const [first, last] = [items[0], items.at(-1)];
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
}

export function initDrawer() {
  window.addEventListener("bh:open", (e) => openDetail(e.detail.id));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !root().hidden && !document.querySelector("dialog[open]")) closeDetail(); });
  document.addEventListener("keydown", trapTab);
  modalWidth.addEventListener("change", applyModal);
}

export function openDetail(id, { replace = false } = {}) {
  if (root().hidden) { returnFocus = document.activeElement; stack = []; }
  if (replace) stack.pop();
  if (stack.at(-1) !== id) stack.push(id);
  render(id);
}

/** Close the drawer. `restore: false` leaves focus alone, for a route change that moves it to the page. */
export function closeDetail({ restore = true } = {}) {
  if (root().hidden) return;
  root().hidden = true;
  document.body.classList.remove("drawer-open");
  applyModal();
  stack = [];
  if (restore) returnFocus?.focus?.({ preventScroll: true });
}

async function render(id) {
  const el = root();
  el.hidden = false;
  document.body.classList.add("drawer-open");
  applyModal();
  const body = h("div.drawer-body", {}, loading(`Loading ${id}`));
  const back = stack.length > 1 ? h("button.btn", { type: "button", onClick: () => { stack.pop(); render(stack.at(-1)); } }, `◀ ${stack.at(-2)}`) : null;
  fill(el, h("header.drawer-head", {}, back, h("span.spacer"),
    h("button.btn", { type: "button", id: "drawer-close", onClick: () => closeDetail() }, "Close")), body);
  el.querySelector("#drawer-close").focus({ preventScroll: true });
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
  if (id.startsWith("file:")) return fileView(id.slice(5));
  if (id.startsWith("gate:")) return gateView(id.slice(5));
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

export async function findingsFor(pn, version) {
  const [versions, ifs, asm] = await Promise.all([get("versions"), get("interfaces"), get("assembly")]);
  const v = versions.versions.find((x) => x.label === version);
  const ownIfs = new Set(ifs.interfaces.filter((i) => i.from === pn || i.to === pn).map((i) => i.id));
  const ownOps = new Set(asm.operations.filter((o) => o.part === pn).map((o) => o.id));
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
  const [body, findings, files, ifs] = await Promise.all([get(`parts/${pn}`), findingsFor(pn, state.version), get(`files/${state.version}`), get("interfaces")]);
  select("part", pn);
  const p = body.part;
  const params = Object.entries(body.params || {});
  const own = ifs.interfaces.filter((i) => i.from === pn || i.to === pn || i.description?.includes(pn));
  const assumed = own.filter((i) => /ASSUMED/.test(i.description ?? ""));
  const mine = files.files.filter((f) => f.part === pn);
  return h("div.stack", {},
    head("Part", `${pn} · ${p.title}`, badge(p.make_buy === "make" ? "changed" : "unknown", p.make_buy === "make" ? "Made" : "Bought"),
      findings.length ? badge("fail", `${findings.length} open finding${findings.length === 1 ? "" : "s"}`) : badge("pass", `No finding on ${state.version}`)),
    tabs([
      { id: "p-summary", label: "Summary", render: () => h("div.stack", {},
        props([["Material", p.material], ["Process", p.process], ["Finish", p.finish], ["Revision", p.rev],
          ["BOM quantity", body.bom?.qty], ["Supplier", body.bom?.supplier || null], ["Parameters", String(params.length)]]),
        findings.length ? section(`Findings on ${state.version}`, table(["Finding", "Severity", "Remedy"], findings.map((f) => [f.code, badge(f.severity === "major" || f.severity === "critical" ? "fail" : "unknown", f.severity), linkify(f.remedy)]))) : null,
        assumed.length ? section("Assumptions", h("ul.facts", {}, assumed.map((i) => h("li", {}, badge("provisional", "ASSUMED"), " ", ref(i.id), " ", linkify(assumedSentences(i.description)[0]?.text ?? ""))))) : null) },
      { id: "p-params", label: `Parameters (${params.length})`, render: () => params.length ? table(["Name", "Value"], params.map(([k, v]) => [h("code", {}, k), plainValue(v)])) : empty("No parameters", "This part has no parametric inputs.") },
      { id: "p-fits", label: `Interfaces (${own.length})`, render: () => own.length ? table(["Interface", "With", "Type"], own.map((i) => [ref(i.id), ref(i.from === pn ? i.to : i.from), i.type])) : empty("No interface", "No interface names this part.") },
      { id: "p-dec", label: `Decisions (${body.decisions.length})`, render: () => settle(decisionList(body.decisions)) },
      { id: "p-hist", label: `History (${body.history?.length ?? 0})`, render: () => history(body.history) },
      { id: "p-files", label: `Files (${mine.length})`, render: () => fileList(mine) },
    ]));
}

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
    h("p", {}, linkify(d.summary)),
    d.refs.filter((r) => r !== d.id).length ? section("Cites", h("div.btn-row", {}, d.refs.filter((r) => r !== d.id).map((r) => refNamed(r)))) : null);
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
  return h("div.stack", {}, head("Check", `${family} on ${v.label}`, badge(c.result)),
    props([["Outcomes", String(c.outcomes)], ["Findings", String(c.findings.length)], ["Run by", c.producer]]),
    c.findings.length ? table(["Finding", "Severity", "Subject", "What to do"], c.findings.map((f) => [f.code, badge(f.severity === "minor" ? "unknown" : "fail", f.severity), subjectText(f.subject), linkify(f.remedy)])) : null);
}

async function gateView(key) {
  const [gid, n] = key.split(":");
  const flow = await get("flow");
  const g = flow.gates.find((x) => x.id === gid);
  const step = g?.history[Number(n)];
  if (!step) return empty("No such gate step", `The ${gid} gate has no step ${n}.`);
  return h("div.stack", {}, head("Gate step", `${gid.replace("_", " ")} gate`, badge(step.state), step.version ? h("span.mono", {}, step.version) : null),
    props([["Decision", ref(step.decision)], ["Date", step.date], ["Title", step.title]]),
    h("a.btn", { href: `#/stage/${g.stage}` }, "Open the stage"));
}

// Files.

export const KIND_WORDS = { model: "Models", drawing: "Drawings", bom: "BOM", guide: "Assembly guide", print: "Print layout", report: "Reports", script: "Parametric script", render: "Renders" };
export const bytes = (n) => (n > 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.round(n / 1e3)} kB`);

export const fileHref = (f) => f.url ?? f.image ?? `api/files/${f.version}.json`;
/** A download link per file. Mock entries have no bytes; their link fetches the version's file list. */
export const downloadLink = (f) => h("a", { href: fileHref(f), download: f.name, "aria-label": `Download ${f.name}` }, "Download");

/** A file table. The version's state is in the page header; a row carries a badge only for a check result. */
export function fileList(files) {
  if (!files.length) return empty("No files", "Nothing on this version names this object.");
  return table(["File", "Format", "Size", ""], files.map((f) => [ref(`file:${f.id}`, f.name), f.format, bytes(f.size), downloadLink(f)]));
}

async function fileView(fid) {
  const [v] = fid.split("/");
  const f = (await get(`files/${v}`)).files.find((x) => x.id === fid);
  if (!f) return empty("No such file", `${v} has no file ${fid.slice(v.length + 1)}.`);
  return h("div.stack", {},
    head(KIND_WORDS[f.kind] ?? f.kind, f.name, f.sealed ? badge("sealed") : null, h("a.btn.primary", { href: fileHref(f), download: f.name }, `Download ${f.format}`)),
    props([["Part", f.part ? ref(f.part) : "Assembly"], ["Version", f.version], ["Size", bytes(f.size)], ["Made in", h("a", { href: `#/stage/${f.stage}` }, f.stage.replace("_", " "))]]),
    section("Preview", settle(preview(f))));
}

async function preview(f) {
  if (f.image) return h("button.thumb", { type: "button", onClick: () => lightbox(f.image, f.name) }, h("img", { src: f.image, alt: `${f.name} on ${f.version}` }));
  if (f.kind === "bom") {
    const bom = await get("bom");
    return h("div.stack", {}, table(["PN", "Qty", "Title", "Make or buy"], bom.rows.map((r) => [ref(r.PN), r.qty, r.title, r.make_buy])),
      h("a.btn", { href: csvHref(bom.rows), download: "bom.csv" }, "Download CSV"));
  }
  if (f.kind === "guide") return guide();
  if (f.kind === "script") return params();
  if (f.kind === "report" && f.check) return h("button.btn", { type: "button", onClick: () => openDetail(`check:${f.check}`) }, `Open the ${f.check} findings`);
  if (f.format === "GLB" || f.kind === "model") {
    return h("button.btn", { type: "button", onClick: () => { if (f.part) select("part", f.part); closeDetail(); } }, f.part ? `Show ${f.part} in the viewer` : "Show in the viewer");
  }
  return empty("No preview", `${f.format} files open in their own application.`);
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
