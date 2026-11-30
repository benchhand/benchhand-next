// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The reading pane for one stage, in reading order: where the design stands, the stage's gate as facts (what
// holds, what blocks it, who can unblock each item), the stage's own content, its files, and the design records.
// The page is a read-only companion to the agent conversation: it asks nothing and submits nothing.

import { get } from "../api.js";
import { state, select } from "../state.js";
import { h, fill, status, table, tabs, empty, ref, refNamed, linkify, knownValue, lightbox, plainValue, partCell, term, NAMES } from "../ui.js";
import { KIND_WORDS, fileList, subjectText } from "../drawer.js";
import { gateReview, steps, failureGroups, at } from "../gates.js";
import { statusStrip } from "./phase.js";
import { bomBody } from "./bom.js";

export async function stagePage(main, id) {
  const [flow, guide, versions] = await Promise.all([get("flow"), get("mock/stages"), get("versions")]);
  const s = flow.stages.find((x) => x.id === (id || flow.stage));
  if (!s) {
    const near = flow.stages.find((x) => x.id.includes(id));
    fill(main, empty("Stage not found", `No stage named “${id}”.`, near ? h("a.btn", { href: `#/stage/${near.id}` }, `Open ${near.title}`) : null));
    return;
  }
  const gate = flow.gates.find((x) => x.stage === s.id);
  const g = guide.stages[s.id];
  const version = versions.versions.find((x) => x.label === state.version);
  const phase = flow.phases?.find((p) => p.stages.includes(s.id));
  fill(main,
    statusStrip(flow, version),
    h("header.page-head", {}, h("p.meta", {}, `Stage ${s.index + 1} of ${flow.stages.length}${phase ? ` · ${phase.title}` : ""}`), h("h1", {}, s.title)),
    h("p.lead", {}, s.purpose),
    gate ? gatePanel(gate, flow, version) : h("p", {}, g.completes),
    g.notice ? h("p.notice", {}, g.notice) : null,
    h("div.stage-body", {}, await STAGES[s.id]?.(s, g) ?? null),
    await outputs(s.id),
    await records(version));
}

// The gate, as facts.

const HEADLINE = { approved: "met", met: "waiting", not_reached: "not_reached", reopened: "reopened" };
const cap = (t) => `${t[0].toUpperCase()}${t.slice(1)}`;

function gatePanel(gate, flow, version) {
  const r = gateReview(gate, flow, version);
  const headStatus = HEADLINE[r.state] ?? (r.failed.length ? "failing" : "blocked");
  const live = r.state === "blocked" || r.state === "met";
  return h("section.gate", { "aria-labelledby": "gate-h" },
    h("div.gate-head", {}, h("h2", { id: "gate-h" }, `${r.stage} gate${live ? ` · ${r.version}` : ""}`), status(headStatus, r.headline)),
    h("ol.steps", {}, steps(r).map((st) => h("li", {}, h("span.step-label", {}, st.label), status(st.status, st.text)))),
    live ? h("dl.facts", {},
      h("dt", {}, "Last approval"), h("dd", {}, r.approved ? [at(r.approved).replace(/ · DR-\d+$/, ""), " · ", ref(r.approved.decision)] : `No earlier ${r.stage} approval`),
      r.lastQuick ? [h("dt", {}, "Last quick-check decision"), h("dd", {}, `${r.lastQuick.version} · `, ref(r.lastQuick.decision))] : null) : null,
    r.failed.map((c) => whyFailed(c, r.version)),
    r.state === "approved" || r.state === "reopened" ? recordedSteps(gate) : requirementTable(r));
}

function requirementTable(r) {
  return h("section.sub", {}, h("h3", {}, r.state === "not_reached" ? "What it will need" : "What it needs"),
    table(["Requirement", "Status", "Who can unblock it"], r.requirements.map((q) => [
      h("span.req", {}, h("span", {}, q.label), q.full ? h("span.muted.small", {}, q.full) : null),
      status(q.status, q.text), q.who])));
}

function recordedSteps(gate) {
  const STEP = { provisional: "Quick checks passed", full_passed: "Full check passed", approved: "Approved", void: "Withdrawn" };
  return h("details.sub", {}, h("summary", {}, `Recorded steps (${gate.history.length})`),
    table(["Step", "Version", "Decision"], gate.history.map((x) => [STEP[x.state] ?? x.state, x.version ?? "Not recorded", ref(x.decision)])));
}

function whyFailed(check, v) {
  const groups = failureGroups(check);
  return h("section.sub.why", {}, h("h3", {}, "Why the full check failed"),
    h("p", {}, `${cap(groups.map((g) => g.text).join(", "))}.`),
    h("ul.groups", {}, groups.map((g) => h("li", {}, h("span.group-name", {}, cap(g.text)),
      h("span.btn-row", {}, g.findings.map((f) => ref(`finding:${v}/${check.family}/${f.id}`, f.subject?.assembly_operation ?? f.id)))))),
    h("p.muted", {}, "Not verified means the record does not establish access; it is not a collision. A decision cannot waive a failed check; it passes only when the check reruns clean."));
}

// Each stage's own content.

const sub = (label, body) => h("section.sub", {}, h("h2", {}, label), body);
const kv = (rows) => h("dl.props", {}, rows.map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));
const words = (k) => cap(k.replaceAll("_", " "));
const pickPart = (pn) => { select("part", pn); };

const STAGES = {
  ground: async () => {
    const [p, req] = await Promise.all([get("project"), get("requirements")]);
    const uc = p.use_case || {};
    const LABELS = { service_class: "Use category", purpose: "Purpose", users: "Users", release_scope: "Release scope", evidence_policy: "Evidence needed" };
    const rows = Object.keys(LABELS).filter((k) => uc[k]).map((k) => [LABELS[k], knownValue(uc[k])]);
    const env = Object.entries(uc.environment || {}).map(([k, v]) => [words(k), knownValue(v)]);
    const open = req.open_questions.filter((q) => q.status !== "resolved");
    return [
      sub("Use case", h("div.stack", {}, h("p", {}, status(uc.status === "confirmed" ? "met" : "waiting", uc.status === "confirmed" ? "Confirmed" : "Awaiting confirmation"), " ", uc.decision ? ref(uc.decision) : null), kv(rows))),
      sub("Environment", kv(env)),
      sub("Loads", table(["Load", "Type", "Amount"], (uc.loads || []).map((l) => [words(l.id), l.kind, knownValue(l.magnitude)]))),
      sub(open.length ? `Unanswered questions (${open.length})` : "Unanswered questions", open.length
        ? table(["Question", "Assigned to"], open.map((q) => [h("span.req", {}, h("span", {}, linkify(q.question)), ref(q.id)), q.owner]))
        : h("p", {}, "No open questions.")),
    ];
  },
  intent: async () => decisionsFor("intent"),
  specify: async () => {
    const [req, ifs] = await Promise.all([get("requirements"), get("interfaces")]);
    return [
      sub(`Part connections (${ifs.interfaces.length})`, table(["Connection", "Parts", "Type"], ifs.interfaces.map((i) => [ref(i.id), h("span.btn-row", {}, refNamed(i.from), refNamed(i.to)), words(i.type)]))),
      sub(`Assumptions (${req.assumptions.length})`, table(["Assumption", "Status"], req.assumptions.map((a) => [h("span.req", {}, h("span", {}, linkify(a.text)), ref(a.id)),
        status(a.status === "open" ? "waiting" : "met", a.status === "open" ? "Open" : cap(a.status))]))),
    ];
  },
  concept: async () => {
    const c = await conceptFacts();
    return [
      sub("Concept handed to layout", h("div.stack", {}, h("p", {}, h("strong", {}, c.chosen), c.decision ? [" · ", ref(c.decision.id)] : null),
        c.decision ? h("p", {}, linkify(c.decision.summary)) : null)),
      sub("Concepts", h("div.stack", {}, conceptTable(c), h("div.variants", {}, c.concepts.map((x) => h("figure.variant", {},
        h("button.thumb", { type: "button", onClick: () => lightbox(x.image, `Concept ${x.name}`) }, h("img", { src: x.image, alt: `Concept ${x.name}` })),
        h("figcaption", {}, h("span", {}, `Concept ${x.name}`), h("span.muted", {}, `Weighted score: ${x.total.toFixed(1)}`))))))),
    ];
  },
  layout: async () => {
    const [asm, c] = await Promise.all([get("assembly"), conceptFacts()]);
    return [
      sub("Concept and layout", h("div.stack", {}, h("p", {}, "The layout develops the concept ", h("strong", {}, c.chosen),
        c.decision ? [" · ", ref(c.decision.id)] : null, ". The alternatives it was scored against:"),
      conceptTable(c))),
      sub("Subassemblies", table(["Subassembly", "Parts"], asm.subassemblies.map((s) => [s.title, h("span.btn-row", {}, s.parts.map((p) => ref(p)))]))),
      sub(`Joints (${asm.joints.length})`, table(["Joint", "Type", "Parts", "Travel"], asm.joints.map((j) => [ref(j.id), term("assembly.joint", j.type, words(j.type)),
        h("span.btn-row", {}, refNamed(j.parent), refNamed(j.child)), `${j.min} to ${j.max}°`]))),
    ];
  },
  parts: async () => {
    const bom = await get("bom");
    return sub(`Parts (${bom.rows.length})`, table(["Part", "Material", "Make or buy"], bom.rows.map((r) => [partCell(r.PN, r.title), r.material || "Not recorded", r.make_buy === "make" ? "Make" : "Buy"]),
      { onRow: (i) => pickPart(bom.rows[i].PN), rowKey: (i) => bom.rows[i].PN, selected: (i) => state.selection?.id === bom.rows[i].PN }));
  },
  detail: async () => {
    const all = (await get(`files/${state.version}`)).files.filter((f) => f.kind === "drawing" && f.format === "PDF");
    const ifs = await get("interfaces");
    const fits = ifs.interfaces.flatMap((i) => Object.entries(i.limits || {}).filter(([, l]) => l.limits_mm).map(([n, l]) => [i, n, l.limits_mm]));
    const span = (pair) => (Array.isArray(pair) ? `${pair[0]}–${pair[1]}` : "Not recorded");
    return [
      sub(`Drawings · ${state.version}`, all.length ? h("div.stack", {}, drawingThumbs(all.filter((f) => f.image)),
        h("a", { href: "#/files?kind=drawing" }, `All drawings (${all.length})`)) : h("p", {}, `No drawings recorded for ${state.version}.`)),
      sub("Fits", table(["Connection", "Hole (mm)", "Shaft (mm)"], fits.map(([i, n, lim]) => [h("span.req", {}, h("span", {}, words(n)), ref(i.id)), span(lim.hole), span(lim.shaft)]), { num: [1, 2] })),
    ];
  },
  bom: async (_s, g) => [examplePanel(g), sub("Parts list", await bomBody())],
  analysis: async () => {
    const a = await get("analysis");
    return sub(`Analysis cases (${a.cases.length})`, table(["Case", "Requirements"], a.cases.map((c) => [h("span.req", {}, h("span", {}, linkify(c.title ?? "")), h("span.mono.small", {}, c.id ?? "")),
      h("span.btn-row", {}, (c.requirements || []).map((r) => ref(r)))])));
  },
  critique: async (_s, g) => examplePanel(g),
  reconcile: async (_s, g) => examplePanel(g),
  design_freeze: async () => h("p", {}, h("a", { href: "#/files/release" }, `Release files · ${state.version}`)),
  release: async () => h("p", {}, h("a", { href: "#/files/release" }, `Release files · ${state.version}`)),
};

const examplePanel = (g) => (g.panel ? sub(g.panel.title, table(g.panel.columns, g.panel.rows.map(([a, b, c]) => [linkify(a), linkify(b), c]))) : null);

async function decisionsFor(gateId) {
  const dec = (await get("decisions")).decisions.filter((d) => d.gate?.gate === gateId);
  const STEP = { provisional: "Quick checks passed", approved: "Approved", void: "Withdrawn" };
  return sub("Review decisions", dec.length ? table(["Decision", "Step"], dec.map((d) => [h("span.req", {}, h("span", {}, d.title), ref(d.id)), STEP[d.gate.state] ?? d.gate.state]))
    : h("p", {}, "No decision recorded."));
}

function drawingThumbs(files) {
  if (!files.length) return null;
  return h("div.thumbs", {}, files.map((f) => h("figure", {},
    h("button.thumb", { type: "button", onClick: () => lightbox(f.image, `${f.part} drawing · ${f.version} · sheet 1`) }, h("img", { src: f.image, alt: `${f.part} drawing · ${f.version} · sheet 1`, loading: "lazy" })),
    h("figcaption", {}, ref(`file:${f.id}`, `${f.part} drawing · sheet 1`)))));
}

/** Concepts with their recorded weighted totals (the scoring's `total` row, not a sum that counts it again), and
 * the concept the record says was handed to layout. The choice comes from the handoff and its decision. */
export async function conceptFacts() {
  const [c, dec] = await Promise.all([get("concepts"), get("decisions")]);
  const totals = c.scoring.find((r) => r.criterion === "total");
  const columns = Object.keys(totals).filter((k) => k !== "criterion" && k !== "weight");
  const concepts = columns.map((k) => {
    const letter = k.split(" ")[0];
    return { key: k, letter, name: k, total: Number(totals[k]), image: c.images.find((src) => src.includes(`concept-${letter}-`))?.replace(/^\//, "") };
  }).sort((a, b) => b.total - a.total);
  return { concepts, chosen: c.handoff.variant.label, decision: dec.decisions.find((d) => d.gate?.gate === "variant") ?? null };
}
const conceptTable = (c) => table(["Concept", "Weighted score"], c.concepts.map((x) => [ref(`concept:${x.letter}`, x.name), x.total.toFixed(1)]), { num: [1] });

/** The files this stage produced, on the selected version. */
async function outputs(stageId) {
  const files = (await get(`files/${state.version}`)).files.filter((f) => f.stage === stageId);
  if (!files.length) return null;
  const kinds = [...new Set(files.map((f) => f.kind))];
  return sub(`Files from this stage · ${state.version}`, h("div.stack", {}, h("p.btn-row", {}, kinds.map((k) => h("a", { href: `#/files?kind=${k}` }, `${KIND_WORDS[k]} (${files.filter((f) => f.kind === k).length})`))),
    files.length <= 6 ? fileList(files) : null));
}

// Design records: decisions, requirements and checks, reachable from every stage.

const DECISION_STATUS = { accepted: "met", proposed: "waiting", rejected: "failing", deprecated: "not_reached" };
async function records(v) {
  const [dec, req] = await Promise.all([get("decisions"), get("requirements")]);
  return h("section.records", { "aria-labelledby": "records-h" }, h("h2", { id: "records-h" }, "Design records"), tabs([
    { id: "t-dec", label: `Decisions (${dec.decisions.length})`, render: () => table(["Decision", "Status", "Date"], dec.decisions.slice().reverse().map((d) => [
      h("span.req", {}, h("span", {}, d.title), ref(d.id)), status(DECISION_STATUS[d.status] ?? "waiting", cap(d.status)), d.date])) },
    { id: "t-req", label: `Requirements (${req.requirements.length})`, render: () => table(["Requirement", "Priority", "Verification method"], req.requirements.map((r) => [
      h("span.req", {}, h("span", {}, linkify(r.text)), ref(r.id)), cap(r.priority ?? "Not recorded"),
      r.verification?.method ? term("verification.method", r.verification.method, METHOD[r.verification.method] ?? r.verification.method) : "Not recorded"])) },
    { id: "t-chk", label: `Checks · ${v.label} (${v.checks.length})`, render: () => v.checks.length
      ? table(["Check", "Result", "Findings", "First affected item"], v.checks.map((c) => [ref(`check:${c.family}`, c.family), status(c.result === "pass" ? "met" : "failing", c.result === "pass" ? "Passed" : "Failed"),
        String(c.findings.length), c.findings[0] ? subjectText(c.findings[0].subject) : "—"]), { num: [2] })
      : h("p", {}, `No checks recorded for ${v.label}.`) },
  ], state.recordTab, (id) => { state.recordTab = id; }));
}
const METHOD = { T: "Test", A: "Analysis", I: "Inspection", D: "Demonstration" };
export { NAMES, plainValue };
