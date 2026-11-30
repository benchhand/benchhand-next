// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The main panel for one stage, in reading order: Next for you (the open gate, or the stage's ask), the
// stage's own content and outputs, then the Decisions, Requirements and Checks tabs.

import { get, diff, dispatch } from "../api.js";
import { state } from "../state.js";
import { h, fill, badge, button, table, tabs, empty, toast, diffRow, ref, refNamed, linkify, knownValue, lightbox, plainValue } from "../ui.js";
import { KIND_WORDS, fileList, subjectText } from "../drawer.js";

/** Gate state as the page shows it: the recorded state, overridden by decisions in this session. */
export const liveGates = {};
export const gateState = (g) => liveGates[g.id]?.state ?? g.state;
export const OPEN = ["provisional", "full_passed", "void"];

export async function stagePage(main, id) {
  const [flow, guide] = await Promise.all([get("flow"), get("mock/stages")]);
  const s = flow.stages.find((x) => x.id === (id || flow.stage));
  if (!s) {
    const near = flow.stages.find((x) => x.id.includes(id));
    fill(main, empty("No such stage", `The flow has no stage called ${id}.`, near ? h("a.btn.primary", { href: `#/stage/${near.id}` }, `Open ${near.title}`) : null));
    return;
  }
  const gate = flow.gates.find((x) => x.stage === s.id);
  const g = guide.stages[s.id];
  const current = flow.stages.findIndex((x) => x.id === flow.stage);
  const where = s.index < current ? "done" : s.index === current ? "now" : "later";
  fill(main,
    h("div.stage-head", {}, h("span.label", {}, `Stage ${s.index + 1} of 13${where === "now" ? " · now" : where === "later" ? " · not reached" : ""}`), h("h1", {}, s.title)),
    await nextForYou(s, gate, g, where),
    h("section.stage-body", { "aria-label": s.title }, await STAGES[s.id]?.(s, g) ?? null),
    await outputs(s.id),
    await recordTabs());
}

// Next for you: this stage's own state. The decision block when its gate is open; otherwise what the stage
// asks (the current stage), how its gate was decided, or that the flow has not reached it.

async function nextForYou(s, gate, g, where) {
  const section = (cls, ...body) => h(`section.${cls}`, { "aria-labelledby": "next-h" },
    h("h2.label", { id: "next-h" }, where === "now" ? "Next for you" : "This stage"), ...body);
  const st = gate ? gateState(gate) : null;
  if (gate && OPEN.includes(st)) return section("next", await decisionBlock(gate));
  const last = gate ? lastStep(gate) : null;
  if (st === "approved" && last) return section("next.quiet", h("p", {}, badge("approved"), ` ${gateWord(gate)} on ${last.version ?? "the record"}, `, ref(last.decision), "."));
  if (where === "later") return section("next.quiet", h("p", {}, badge("open", "Not reached"), ` When the flow gets here: ${lower(g.decide[0])}.`));
  if (where === "done") return section("next.quiet", h("p", {}, badge("approved", "Done"), " Nothing here needs you."));
  return section("next.quiet", h("p", {}, g.decide[0], "."));
}
const lower = (t) => t.replace(/^./, (c) => c.toLowerCase());
const lastStep = (g) => g.history.at(-1);
const gateWord = (g) => `${g.id.replace("_", " ")} gate`.replace(/^./, (c) => c.toUpperCase());

const APPROVE_WHAT = {
  intent: "what the product must do, and the approach",
  variant: "the concept variant that goes to layout",
  layout_freeze: "the layout: parts, joints and placements stop moving",
  parts: "every part's model, after the light mechanical review",
  detail: "the fits, the tolerances and a drawing for every made part",
  analysis: "each analysis case against its requirement",
  design_freeze: "one version as the design of record",
  release: "the frozen version, for manufacture",
};

/** A gate rule in words. The raw CEL sits behind a disclosure. */
const RULE_WORDS = [
  [/full_check\.sweep\.unproved/, "Every sweep interval is proved, or a decision accepts it"],
  [/full_check\.status/, "The full check passes"],
  [/fast_checks/, "The fast checks pass"],
  [/drawings\.all/, "Every drawing is published"],
  [/prev_human_gate/, "The previous gate is approved"],
  [/provisional\.id in answer\.cites/, "Your approval cites the provisional step"],
  [/answer\.approved/, "You approve"],
  [/decision\.present/, "A decision is recorded"],
];
const ruleWords = (rule) => RULE_WORDS.find(([re]) => re.test(rule))?.[1] ?? "A record condition holds";

/** The gate's rules, one per distinct rule, with a result. Only the full check is evaluated against the record. */
function evaluate(gate, version) {
  const failing = (version?.checks ?? []).filter((c) => c.result === "fail");
  const rules = [...new Set(Object.values(gate.requires || {}).flat())];
  return rules.map((rule) => {
    let result = "pass";
    if (/full_check\.status/.test(rule) && !/sweep/.test(rule)) result = failing.length ? "fail" : "pass";
    else if (/answer\.approved|answer\.cites/.test(rule)) result = "pending";
    return { rule, result };
  });
}

async function decisionBlock(gate) {
  const versions = await get("versions");
  const v = versions.versions.find((x) => x.label === state.version);
  const rules = evaluate(gate, v);
  const blocking = rules.filter((r) => r.result === "fail");
  const failing = v.checks.filter((c) => c.result === "fail");
  return h("div.decide", { id: "decide" },
    h("p.decide-what", {}, h("strong", {}, `Approve ${APPROVE_WHAT[gate.id] ?? gate.id}`), ` on ${v.label}.`, " ", badge(gateState(gate))),
    await sinceLast(gate),
    h("h3.label", {}, blocking.length ? "Blocking" : "What it needs"),
    h("ul.requires", {}, rules.map((r) => h("li", {}, badge(r.result), " ", ruleWords(r.rule),
      r.result === "fail" ? [": ", failing.map((c) => ref(`check:${c.family}`, `${c.family}, ${c.findings.length} findings`))] : null,
      h("details.cel", {}, h("summary", {}, "CEL", h("span.visually-hidden", {}, ` for: ${ruleWords(r.rule)}`)), h("code", {}, r.rule))))),
    decideBar(gate, v, blocking));
}

/** What changed since the gate's last step: the part diff, each part opening to its field changes. */
async function sinceLast(gate) {
  const last = gate.history.filter((x) => x.version).at(-1);
  if (!last) return null;
  const ref0 = ["v26", "v29", "v33"].includes(last.version) ? last.version : "v26";
  const d = await diff(ref0, "v36");
  return h("details.since", {}, h("summary", {}, `Changed since ${last.state.replace("_", " ")} on ${last.version} (`, ref(last.decision), `): ${d.parts.length} parts`),
    h("ul.changes", {}, d.parts.map((p) => h("li", {}, p.params.length
      ? h("details", {}, h("summary", {}, refNamed(p.PN), " ", badge(p.change), ` ${p.params.length} fields`), table(["Field", "Before", "After"], p.params.map((x) => diffRow(x.name, x.from, x.to))))
      : h("div.btn-row", {}, refNamed(p.PN), badge(p.change))))),
    h("a", { href: `#/history?from=${ref0}&to=v36` }, `Compare ${ref0} and v36 in History`));
}

function decideBar(gate, v, blocking) {
  const noteId = "gate-note";
  const why = blocking.length ? h("p.muted", { id: "gate-why" }, `Approve is off while the full check fails on ${v.label}. Send it back, or fix and rebuild.`) : null;
  const act = (decision) => async (e) => {
    const btn = e.currentTarget;
    if (btn.getAttribute("aria-busy") === "true") return;
    btn.setAttribute("aria-busy", "true");
    btn.setAttribute("aria-disabled", "true");
    await new Promise((r) => setTimeout(r, 600));
    liveGates[gate.id] = { state: decision === "approved" ? "approved" : "open" };
    dispatch("gate.decided", { gate: gate.id, version: v.label, decision, channel: "app", note: document.getElementById(noteId).value || null });
    toast(decision === "approved" ? `${gateWord(gate)} approved on ${v.label}.` : `${gateWord(gate)} sent back.`);
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  };
  return h("div.stack", {},
    h("label.label", { for: noteId }, "Note for the agent (optional)"),
    h("textarea", { id: noteId }),
    h("div.btn-row", {},
      button("Approve", { kind: "primary", disabled: blocking.length > 0, onClick: act("approved"), describedBy: blocking.length ? "gate-why" : null }),
      button("Send back", { onClick: act("changes_requested") })),
    why);
}

// Each stage's own content.

const sub = (label, body) => h("section.sub", {}, h("h2.label", {}, label), body);

const STAGES = {
  ground: async () => {
    const [p, req] = await Promise.all([get("project"), get("requirements")]);
    const uc = p.use_case || {};
    const rows = ["service_class", "purpose", "users", "release_scope", "evidence_policy"].filter((k) => uc[k]).map((k) => [k.replaceAll("_", " "), knownValue(uc[k])]);
    const env = Object.entries(uc.environment || {}).map(([k, v]) => [k.replaceAll("_", " "), knownValue(v)]);
    const open = req.open_questions.filter((q) => q.status !== "resolved");
    return [
      sub("Use case", h("div.stack", {}, h("p", {}, badge(uc.status === "confirmed" ? "approved" : "provisional", uc.status), " ", ref(uc.decision)), kv(rows))),
      sub("Environment", kv(env)),
      sub("Loads", table(["Load", "Kind", "Magnitude"], (uc.loads || []).map((l) => [l.id.replaceAll("_", " "), l.kind, knownValue(l.magnitude)]))),
      sub(`Open questions (${open.length})`, open.length ? table(["Question", "Owner", ""], open.map((q) => [ref(q.id), linkify(q.question), q.owner])) : empty("No open question", "Every ground question has an answer.")),
    ];
  },
  intent: async () => decisionsFor("intent"),
  specify: async () => {
    const [req, ifs] = await Promise.all([get("requirements"), get("interfaces")]);
    return [
      sub(`Interfaces (${ifs.interfaces.length})`, table(["Interface", "Between", "Type"], ifs.interfaces.map((i) => [ref(i.id), h("span.btn-row", {}, refNamed(i.from), refNamed(i.to)), i.type]))),
      sub(`Assumptions (${req.assumptions.length})`, table(["Assumption", "Text", "State"], req.assumptions.map((a) => [ref(a.id), linkify(a.text), badge(a.status === "open" ? "provisional" : "approved", a.status)]))),
    ];
  },
  concept: conceptStage,
  layout: async () => {
    const asm = await get("assembly");
    return [sub("Subassemblies", table(["Subassembly", "Parts"], asm.subassemblies.map((s) => [s.title, h("span.btn-row", {}, s.parts.map((p) => ref(p)))]))),
      sub(`Joints (${asm.joints.length})`, table(["Joint", "Type", "Between", "Range"], asm.joints.map((j) => [ref(j.id), j.type, h("span.btn-row", {}, refNamed(j.parent), refNamed(j.child)), `${j.min} to ${j.max}`])))];
  },
  parts: async () => {
    const bom = await get("bom");
    return sub("Parts", table(["Part", "Title", "Material", "Process", "Make or buy"], bom.rows.map((r) => [ref(r.PN), r.title, r.material, r.process, r.make_buy])));
  },
  detail: async () => {
    const all = (await get(`files/${state.version}`)).files.filter((f) => f.kind === "drawing" && f.format === "PDF");
    const files = all.filter((f) => f.image);
    const ifs = await get("interfaces");
    return [sub(`Drawings on ${state.version}`, all.length ? h("div.stack", {}, files.length ? drawingThumbs(files) : null,
        h("a", { href: "#/files?kind=drawing" }, `All ${all.length} drawings in Files`)) : empty(`No drawings on ${state.version}`, "Drawings start at v21. Pick a later version in the top bar.")),
      sub("Fits", table(["Interface", "Fit", "Limits (mm)"], ifs.interfaces.filter((i) => i.limits).flatMap((i) => Object.entries(i.limits).map(([n, l]) =>
        [ref(i.id), n.replaceAll("_", " "), limitsText(l.limits_mm)]))))];
  },
  bom: async (_s, g) => {
    const bom = await get("bom");
    return [mockPanel(g), sub(`BOM (${bom.rows.length} rows)`, table(["Part", "Qty", "Title", "Make or buy", "Supplier"], bom.rows.map((r) => [ref(r.PN), r.qty, r.title, r.make_buy, r.supplier || "—"])))];
  },
  analysis: async () => {
    const a = await get("analysis");
    return sub(`Cases (${a.cases.length})`, table(["Case", "Title", "Requirements"], a.cases.map((c) => [h("span.mono", {}, c.id ?? "—"), linkify(c.title ?? ""), h("span.btn-row", {}, (c.requirements || []).map((r) => ref(r)))])));
  },
  critique: async (_s, g) => mockPanel(g),
  reconcile: async (_s, g) => mockPanel(g),
  design_freeze: async () => h("p", {}, h("a", { href: "#/files/release" }, "Release package"), ": what ships and what is missing on ", state.version, "."),
  release: async () => h("p", {}, h("a", { href: "#/files/release" }, "Release package"), ": what ships and what is missing on ", state.version, "."),
};

const kv = (rows) => h("dl.props", {}, rows.map(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));
/** Fit limits as one line each for the hole and the shaft. */
export const limitsText = (lim) => (lim?.hole || lim?.shaft
  ? h("span.mono.limits", {}, lim.hole ? h("span", {}, `hole ${lim.hole.join(" to ")}`) : null, lim.shaft ? h("span", {}, `shaft ${lim.shaft.join(" to ")}`) : null)
  : "—");
const SEVERITY = { critical: "fail", major: "fail", minor: "provisional", fixed: "approved", accepted: "approved", deferred: "open", pass: "pass" };
const mockPanel = (g) => (g.panel ? sub(g.panel.title, table(["Item", "Detail", "Result"], g.panel.rows.map(([a, b, c]) => [linkify(a), linkify(b), badge(SEVERITY[c] ?? c, c)]))) : null);

async function decisionsFor(gateId) {
  const dec = (await get("decisions")).decisions.filter((d) => d.gate?.gate === gateId);
  return sub("Decisions at this gate", dec.length ? table(["Decision", "Title", "Step"], dec.map((d) => [ref(d.id), d.title, badge(d.gate.state)])) : empty("No decision yet", "The gate has no recorded step."));
}

function drawingThumbs(files) {
  return h("div.thumbs", {}, files.map((f) => h("figure", {},
    f.image ? h("button.thumb", { type: "button", onClick: () => lightbox(f.image, `${f.part} drawing, ${f.version}`) }, h("img", { src: f.image, alt: `${f.part} drawing sheet 1, ${f.version}`, loading: "lazy" }))
      : h("div.thumb.none", {}, h("span.muted", {}, "No preview")),
    h("figcaption", {}, ref(`file:${f.id}`, f.part)))));
}

async function conceptStage() {
  const [c, dec] = await Promise.all([get("concepts"), get("decisions")]);
  const chosen = "concept-D";
  const gateDecision = dec.decisions.find((d) => d.gate?.gate === "variant");
  const crit = c.scoring.map((r) => Object.values(r)[0]);
  const columns = Object.keys(c.scoring[0]).slice(2);
  return [
    sub("Variants", h("div.variants", {}, c.images.map((src) => {
      const name = src.split("/").pop().replace(".png", "");
      const letter = name.split("-")[1];
      const col = columns.find((k) => k.startsWith(letter));
      const total = c.scoring.reduce((n, r) => n + Number(r[col] || 0) * Number(r.weight || 0), 0);
      const label = name.replace("concept-", "").replaceAll("-", " ");
      return h(`figure.variant${name.startsWith(chosen) ? ".chosen" : ""}`, {},
        h("button.thumb", { type: "button", onClick: () => lightbox(src.replace(/^\//, ""), `Concept ${label}`) }, h("img", { src: src.replace(/^\//, ""), alt: `Concept ${label}` })),
        h("figcaption", {}, h("strong", {}, col ?? label), h("span.muted", {}, `weighted score ${total}`),
          name.startsWith(chosen) ? h("span.btn-row", {}, badge("approved", "Chosen"), gateDecision ? refNamed(gateDecision.id) : null) : null));
    }))),
    sub("Scoring", table(["Criterion", "Weight", ...columns.map((k) => k.split(" ")[0])], c.scoring.map((r, i) => [linkify(crit[i]), r.weight, ...columns.map((k) => r[k])]), { fit: "stack" })),
    sub("Handed to layout", kv(Object.entries(c.handoff.variant.params).map(([k, v]) => [k.replaceAll("_", " "), plainValue(v)]))),
  ];
}

/** The files this stage produced, on the selected version. */
async function outputs(stageId) {
  const files = (await get(`files/${state.version}`)).files.filter((f) => f.stage === stageId);
  if (!files.length) return null;
  const kinds = [...new Set(files.map((f) => f.kind))];
  return sub(`Outputs on ${state.version}`, h("div.stack", {}, h("p.btn-row", {}, kinds.map((k) => h("a", { href: `#/files?kind=${k}` }, `${KIND_WORDS[k]} (${files.filter((f) => f.kind === k).length})`))),
    files.length <= 6 ? fileList(files) : null));
}

// Decisions, Requirements and Checks: reachable from every stage.

async function recordTabs() {
  const [dec, req, versions] = await Promise.all([get("decisions"), get("requirements"), get("versions")]);
  const v = versions.versions.find((x) => x.label === state.version);
  return h("section.record-tabs", { "aria-label": "Decisions, requirements and checks" }, tabs([
    { id: "t-dec", label: `Decisions (${dec.decisions.length})`, render: () => table(["Decision", "Title", "Status", "Date"], dec.decisions.slice().reverse().map((d) => [ref(d.id), d.title, badge(d.status), d.date])) },
    { id: "t-req", label: `Requirements (${req.requirements.length})`, render: () => table(["Requirement", "Text", "Priority", "Verified by"], req.requirements.map((r) => [ref(r.id), linkify(r.text), r.priority, r.verification?.method ?? "—"])) },
    { id: "t-chk", label: `Checks on ${v.label} (${v.checks.length})`, render: () => v.checks.length
      ? table(["Check", "Result", "Findings", "First finding"], v.checks.map((c) => [ref(`check:${c.family}`, c.family), badge(c.result), String(c.findings.length), c.findings[0] ? subjectText(c.findings[0].subject) : "—"]))
      : empty(`No check on ${v.label}`, "Checks run after each build.") },
  ], state.recordTab, (id) => { state.recordTab = id; }));
}
