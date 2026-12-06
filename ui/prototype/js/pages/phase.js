// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// A phase's overview, named by the phase's `view` field in GET /api/flow (proposed): obligations (Brief),
// risks (Choose a design), iterations+coverage (Develop and verify), packets (Issue a revision), trials (Make and
// test, optional). It is the Overview tab of the workbench; Parts, Checks, Files and History / Compare stay one
// click away, and the viewer stays docked. Every string is a record field or a fixed label or template. Data the
// record has no field for comes from GET /api/phases (proposed, mock/phases.json) and carries "Proposed data".

import { get } from "../api.js";
import { state, set } from "../state.js";
import { h, fill, status, table, ref, linkify, term, badge } from "../ui.js";
import { failureGroups, projectStatus, gateReview, stageTitle } from "../gates.js";
import { pairChanges } from "../dock.js";

const METHOD = { T: "Test", A: "Analysis", I: "Inspection", D: "Demonstration" };
const cap = (t) => `${t[0].toUpperCase()}${t.slice(1)}`;
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const proposed = () => h("span.badge.mock", { title: "Proposed field: not in the record" }, "Proposed data");
const STATUS_WORD = { failing: "Failed", waiting: "Not verified", met: "Verified" };

/** What the agent is doing now, from the live stream (js/app.js keeps it current). */
export const agentNow = { text: "No build or check running" };

const phaseOf = (flow) => flow.phases?.find((p) => p.stages.includes(flow.stage));

/** Where the design stands: current phase, last approval with its decision, what blocks the next milestone,
 * and what the agent is doing now. */
export function statusStrip(flow, version) {
  const st = projectStatus(flow, version);
  return h("dl.status-strip", { "aria-label": "Design status" },
    h("div", {}, h("dt", {}, "Current phase"), h("dd", {}, phaseOf(flow)?.title ?? st.current)),
    st.committed ? h("div", {}, h("dt", {}, "Last approved"), h("dd", {}, `${st.committed.stage}${st.committed.step.version ? ` · ${st.committed.step.version}` : ""} · `, ref(st.committed.step.decision))) : null,
    st.next ? h("div", {}, h("dt", {}, "Next milestone"), h("dd", {}, st.next.blocker ? status("blocked", `${st.next.stage} blocked: ${st.next.blocker}`) : st.next.stage)) : null,
    h("div", {}, h("dt", {}, "Agent"), h("dd", { id: "agent-now" }, agentNow.text)));
}

/** The overview of each phase, by the phase's `view` name. */
const VIEWS = {
  obligations: (ctx) => obligations(ctx),
  risks: async (ctx) => risks(ctx),
  "iterations+coverage": async (ctx) => [filesLink(ctx), blockerPanel(ctx), await yourDecisions(ctx), await iterations(ctx), coverage(ctx), await accepted(ctx)],
  packets: async (ctx) => [filesLink(ctx), blockerPanel(ctx), packet(ctx), await releasePackage(ctx)],
  trials: (ctx) => trials(ctx),
};

/** The phases this project uses: an optional phase counts only when enabled. */
const active = (flow) => flow.phases.filter((p) => !p.optional || p.enabled);

/** Whether the page routes to this phase's overview. */
export const hasView = (phase) => !!phase?.view && (!phase.optional || phase.enabled);

export async function phasePage(main, id) {
  const [flow, versions, req, verification, phases] = await Promise.all([get("flow"), get("versions"), get("requirements"), get("verification"), get("mock/phases")]);
  const phase = flow.phases?.find((p) => p.id === id);
  if (!phase || !hasView(phase)) { fill(main, h("p", {}, phase ? `${phase.title} · off for this project` : `No phase named “${id}”`)); return; }
  const version = versions.versions.find((v) => v.label === state.version);
  const metrics = await get(`metrics/${version.label}`).catch(() => ({ parts: {} }));
  const ctx = { flow, versions: versions.versions, version, req, verification, phases, phase, metrics };
  const n = active(flow).indexOf(phase) + 1;
  const when = phase === phaseOf(flow) ? "Current phase" : n < active(flow).indexOf(phaseOf(flow)) + 1 ? "Earlier phase" : "Later phase";
  fill(main, statusStrip(flow, version),
    h("header.page-head", {}, h("p.meta", {}, `Phase ${n} of ${active(flow).length} · ${when}`), h("h1", {}, phase.title)),
    await VIEWS[phase.view](ctx));
}

/** Approved gate steps in a phase's stages, oldest first. */
const approvals = (flow, phase) => flow.gates.filter((g) => phase.stages.includes(g.stage))
  .flatMap((g) => g.history.filter((x) => x.state === "approved").map((x) => ({ gate: g, step: x })));

/** "Files for v36": the selected version's drawings, models and reports, one click away. */
const filesLink = ({ version }) => h("p.files-link", {}, h("a", { href: "#/files" }, `Files for ${version.label}`));

/** Made parts whose manufacturing outputs the version's manifest marks complete (GET /api/metrics, proposed). */
function madeComplete(metrics) {
  const made = Object.values(metrics.parts ?? {}).filter((p) => p.print);
  return { done: made.filter((p) => p.print.complete).length, all: made.length };
}

// The blocker: what stands between the selected version and the design freeze, item by item.

/** One line per finding: the operation, then the record's own words for what collides or is not established. */
const findingLine = (g, f, check, v) => [ref(`finding:${v}/${check.family}/${f.id}`, f.subject?.assembly_operation ?? f.id),
  ` · ${(g.kind === "blocked" ? f.consequence : f.uncertainty) ?? f.consequence ?? f.code}`];

const item = (st, word, what, ...rest) => h("li.blocker-item", {}, status(st, word), h("span.blocker-what", {}, what), ...rest);

function checkBlockers(version) {
  const items = [];
  for (const c of version.checks) {
    if (c.result === "pass") { items.push(item("met", "Passed", ref(`check:${c.family}`, `${c.family} check`))); continue; }
    for (const g of failureGroups(c)) {
      items.push(item(g.outcome, STATUS_WORD[g.outcome], [ref(`check:${c.family}`, `${c.family} check`), ` · ${g.text}`],
        h("ul.blocker-findings", {}, g.findings.map((f) => h("li", {}, findingLine(g, f, c, version.label))))));
    }
  }
  if (!version.checks.length) items.push(item("not_run", "No result", `Checks on ${version.label}`));
  return items;
}

/** The freeze gate's own requirements that are open, besides the full check. */
function gateBlockers(flow, version, metrics) {
  const gate = flow.gates.find((g) => g.id === "design_freeze");
  if (!gate) return [];
  const review = gateReview(gate, flow, version);
  const open3 = flow.gates.filter((g) => g.kind === "provisional+full+human" && !g.history.some((x) => x.state === "approved"));
  const made = madeComplete(metrics);
  const items = [];
  for (const r of review.requirements) {
    if (r.id === "all_gates" && open3.length) items.push(item("not_run", "Missing", `${r.label} · not approved: ${open3.map((g) => stageTitle(flow, g.stage)).join(", ")}`));
    if (r.id === "outputs" && made.done < made.all) items.push(item("not_run", "Missing", `${r.label} · ${made.done} of ${made.all} complete`));
  }
  return items;
}

function blockerPanel({ flow, version, phase, metrics }) {
  const items = [...checkBlockers(version), ...gateBlockers(flow, version, metrics)];
  if (phase.id === "issue") items.push(item("not_run", "Missing", "Frozen design version · none recorded"));
  return h("section.sub.blocker-panel", { "aria-labelledby": "blocker-h" },
    h("h2", { id: "blocker-h" }, "What blocks the ", term("phase", "freeze", "design freeze"), ` on ${version.label}`),
    h("ul.blockers", {}, items));
}

// Brief: the obligations, grouped by verification method.

function obligations({ req, verification, flow, phase }) {
  const rows = req.requirements.map((r) => {
    const v = verification.rows.filter((x) => x.requirement_id === r.id);
    const st = v.some((x) => x.result === "fail") ? "failing" : v.length && v.every((x) => x.result === "pass") ? "met" : "waiting";
    return { r, v, st, method: v[0]?.method ?? "none" };
  });
  const row = ({ r, v, st }) => h("li.obligation", {},
    h("div.obligation-head", {}, ref(r.id), status(st, STATUS_WORD[st])),
    h("p", {}, linkify(r.text)),
    v.length ? h("details.proof", {}, h("summary", {}, "Acceptance criterion"), v.map((x) => h("p", {}, linkify(x.criteria)))) : null);
  const methods = [...Object.keys(METHOD), "none"].filter((k) => rows.some((x) => x.method === k));
  const open = req.assumptions.filter((a) => a.status === "open");
  return [
    h("p", {}, approvals(flow, phase).map(({ gate, step }) => [`${stageTitle(flow, gate.stage)} approved · `, ref(step.decision)])),
    methods.map((k) => {
      const group = rows.filter((x) => x.method === k);
      return h("section.sub", { "aria-labelledby": `obl-${k}` },
        h("h2", { id: `obl-${k}` }, k === "none" ? "No method recorded" : term("verification.method", k, METHOD[k]), ` (${group.length})`),
        h("ol.obligations", {}, group.map(row)));
    }),
    open.length ? h("details.sub", {}, h("summary", {}, `Open assumptions (${open.length})`),
      h("ul.facts", {}, open.map((a) => h("li", {}, ref(a.id), " ", linkify(a.text))))) : null,
  ];
}

// Choose a design: the chosen concept, the risk table and the study scores.

/** A risk's status on the selected version: its check's result, else its requirement's verification. */
function riskStatus(r, version, verification) {
  const c = r.check ? version.checks.find((x) => x.family === r.check) : null;
  if (c) return c.result === "pass" ? status("met", "Passed") : [status("failing", "Failed"), ` · ${failureGroups(c).map((g) => g.text).join(", ")}`];
  const v = verification.rows.filter((x) => x.requirement_id === r.requirement);
  return v.length && v.every((x) => x.result === "pass") ? status("met", "Verified") : status("waiting", `Not verified · ${v.map((x) => x.result).join(", ") || "no result"}`);
}

async function risks({ flow, version, phases, phase, verification }) {
  const [concepts, decisions] = await Promise.all([get("concepts"), get("decisions")]);
  const total = concepts.scoring.find((r) => r.criterion === "total") ?? {};
  const scores = Object.entries(total).filter(([k]) => k !== "criterion" && k !== "weight").sort((a, b) => Number(b[1]) - Number(a[1]));
  const score = (letter) => scores.find(([k]) => k.startsWith(`${letter} `));
  const chosen = flow.gates.find((g) => g.id === "variant")?.history.find((x) => x.state === "approved");
  const dr = decisions.decisions.find((d) => d.id === chosen?.decision);
  const layout = approvals(flow, phase).filter(({ gate }) => gate.id === "layout_freeze");
  const stale = phases.stale.find((s) => s.gate === "layout_freeze");
  return [
    h("section.sub.choice", { "aria-labelledby": "choice-h" },
      h("h2", { id: "choice-h" }, "D chosen · ", ref(chosen?.decision ?? "DR-004"), ` · scored ${score("D")?.[1] ?? "no result"}; A scored ${score("A")?.[1] ?? "no result"}`),
      h("dl.facts", {},
        h("dt", {}, "Chosen variant"), h("dd", {}, concepts.handoff.variant.label),
        h("dt", {}, "Study entry scored"), h("dd", {}, score("D")?.[0] ?? "No result"),
        dr ? [h("dt", {}, "Decision"), h("dd", {}, dr.title)] : null),
      dr ? h("details.sub", {}, h("summary", {}, `Decision summary · ${dr.id}`), h("p", {}, linkify(dr.summary))) : null),
    layout.map(({ step }) => h("p", {}, "Layout · ", stale ? status("stale", `Approved on ${stale.approved_on} · ${plural(stale.changed.length, "result")} changed since`) : status("met", `Approved on ${step.version}`), " · ", ref(step.decision))),
    stale ? h("details.sub", {}, h("summary", {}, `Changed since ${stale.approved_on}`), proposed(),
      table(["Check", stale.approved_on, stale.compared_with], stale.changed.map((x) => [h("code", {}, x.check), x.was, x.now]))) : null,
    h("section.sub", { "aria-labelledby": "risks-h" },
      h("div.obligation-head", {}, h("h2", { id: "risks-h" }, `Open risks · ${version.label}`), proposed()),
      table(["Risk", "Severity", "Requirement", `Status · ${version.label}`, "Decisions"], phases.risks.map((r) => [
        r.title, r.severity, ref(r.requirement), riskStatus(r, version, verification), (r.decisions ?? []).map((d, i) => [i ? ", " : "", ref(d)])]))),
    h("details.sub", {}, h("summary", {}, `Study scores (${scores.length})`),
      h("ol.facts", {}, scores.map(([k, v]) => h("li", {}, `${k} · ${v}`)))),
  ];
}

// Develop and verify: your decisions, the candidates with a compare control, and the coverage ledger.

/** The owner's decisions since the last approval: one line each; the reference opens the decision. */
async function yourDecisions({ flow }) {
  const all = (await get("decisions")).decisions;
  const approved = flow.gates.flatMap((g) => g.history.filter((x) => x.state === "approved").map((x) => ({ ...x, gate: g })))
    .sort((a, b) => a.decision.localeCompare(b.decision)).at(-1);
  const mine = all.filter((d) => d.id > (approved?.decision ?? "") && (d.makers ?? []).some((m) => /owner/.test(m)));
  return h("section.sub", { "aria-labelledby": "mine-h" },
    h("h2", { id: "mine-h" }, "Your decisions on this version"),
    h("p.muted", {}, approved ? [`${plural(mine.length, "decision")} since ${stageTitle(flow, approved.gate.stage)} approved on ${approved.version} · `, ref(approved.decision)] : plural(mine.length, "decision")),
    h("ul.decision-lines", {}, mine.map((d) => h("li", {}, ref(d.id), h("span", {}, d.title), d.status === "deprecated" ? badge("deprecated", "Withdrawn") : null))));
}

/** The last ten versions as chips. A chip compares that version with the selected one in the viewer, here;
 * the select reaches any version. The field diff opens in History / Compare. */
async function iterations({ versions, flow, version }) {
  const recent = versions.slice(-10);
  const events = new Map(flow.gates.flatMap((g) => g.history.filter((x) => x.version).map((x) => [x.version, x])));
  const compare = (label) => {
    set({ compare: label && label !== version.label ? label : null });
    window.dispatchEvent(new HashChangeEvent("hashchange")); // redraw this view: chips and the part changes
  };
  const chip = (v) => {
    const failed = v.checks.filter((c) => c.result === "fail").length;
    const ev = events.get(v.label);
    const on = state.compare === v.label;
    return h("li", {}, h("button.chip-link", { type: "button", "aria-pressed": String(on), "aria-current": v.label === version.label ? "true" : null,
      disabled: v.label === version.label ? true : null, onClick: () => compare(on ? null : v.label) },
      h("span.chip-label", {}, v.label, v.label === version.label ? h("span.visually-hidden", {}, ", selected version") : null),
      h("span.chip-tags", {}, !v.checks.length ? "No checks" : failed ? `${failed} check failed` : "Checks passed",
        ev ? ` · ${ev.decision}` : "", v.glb ? " · 3D" : "")));
  };
  const pick = h("select", { id: "cmp-with", onChange: (e) => compare(e.target.value) },
    h("option", { value: "" }, "No compare"),
    versions.filter((v) => v.label !== version.label).reverse().map((v) => h("option", { value: v.label, selected: state.compare === v.label ? true : null }, `${v.label}${v.glb ? " · 3D" : ""}`)));
  return h("section.sub", { "aria-labelledby": "iter-h" }, h("h2", { id: "iter-h" }, "Candidates"),
    h("div.btn-row", {}, h("label", { for: "cmp-with" }, `Compare ${version.label} with`), pick),
    h("ol.chips", {}, recent.map(chip)),
    state.compare ? await compareSummary(state.compare, version.label) : null);
}

/** Part changes between the compare version and the selected one, with the way to the field diff. */
async function compareSummary(from, to) {
  const changes = await pairChanges(from, to);
  const n = (k) => [...changes.values()].filter((c) => c === k).length;
  return h("div.stack", {},
    h("p.btn-row", {}, badge("added", `${n("added")} added`), badge("removed", `${n("removed")} removed`), badge("changed", `${n("changed")} changed`),
      h("a", { href: `#/history?from=${from}&to=${to}` }, `Field diff ${from} → ${to}`)),
    changes.size ? table(["Part", "Change"], [...changes].map(([pn, c]) => [ref(pn), badge(c)])) : null);
}

const LEDGER = [["failing", "Failed"], ["waiting", "Not verified"], ["met", "Verified"]];

/** Each check and requirement on the selected version: Failed, Not verified or Verified. */
function coverage({ req, verification, version }) {
  const rows = [];
  for (const c of version.checks) {
    const groups = c.result === "fail" ? failureGroups(c) : [];
    rows.push({ s: c.result === "pass" ? "met" : "failing", item: ref(`check:${c.family}`, `${c.family} check`),
      detail: groups.length ? cap(groups.map((g) => g.text).join(", ")) : `Passed · ${version.label}` });
  }
  for (const r of req.requirements) {
    const v = verification.rows.filter((x) => x.requirement_id === r.id);
    const passed = v.length && v.every((x) => x.result === "pass");
    const failedRow = v.find((x) => x.result === "fail");
    const plan = v.map((x) => [term("verification.method", x.method, METHOD[x.method] ?? x.method), ": ", x.criteria]);
    rows.push({ s: failedRow ? "failing" : passed ? "met" : "waiting", item: h("span.req", {}, h("span", {}, linkify(r.text)), ref(r.id)),
      detail: v.length ? h("span", {}, passed ? "Verified · " : "Planned · ", plan) : "No verification planned" });
  }
  const assumptions = req.assumptions.filter((a) => a.status === "open");
  return h("section.sub.ledger", { "aria-labelledby": "ledger-h" },
    h("h2", { id: "ledger-h" }, `Coverage · ${version.label}`),
    h("p", {}, LEDGER.map(([k, label]) => `${rows.filter((r) => r.s === k).length} ${label.toLowerCase()}`).join(" · ")),
    LEDGER.map(([k, label]) => {
      const group = rows.filter((r) => r.s === k);
      return group.length ? h("section.sub", {}, h("h3", {}, `${label} (${group.length})`),
        table(["Item", "Evidence", "Status"], group.map((r) => [r.item, r.detail, status(r.s, label)]))) : null;
    }),
    assumptions.length ? h("section.sub", {}, h("h3", {}, `Flagged assumptions (${assumptions.length})`),
      table(["Assumption", "How it gets checked"], assumptions.map((a) => [h("span.req", {}, h("span", {}, linkify(a.text)), ref(a.id)), linkify(a.validation ?? "Not recorded")]))) : null);
}

/** Results a check could not prove that an owner decision accepted, each for the version it names. */
async function accepted({ phases }) {
  if (!phases.accepted.length) return null;
  const all = (await get("decisions")).decisions;
  return h("section.sub", { "aria-labelledby": "acc-h" },
    h("div.obligation-head", {}, h("h2", { id: "acc-h" }, "Accepted by your decision"), proposed()),
    h("ul.decision-lines", {}, phases.accepted.map((a) => h("li", {},
      status("accepted", "Accepted, not verified"), " · ", ref(a.decision),
      h("span", {}, `${all.find((d) => d.id === a.decision)?.title ?? a.decision} · ${a.version}`)))));
}

// Issue a revision: the freeze-readiness criteria and the release package.

function packet(ctx) {
  const { version } = ctx;
  return h("section.sub", { "aria-labelledby": "packet-h" },
    h("div.obligation-head", {}, h("h2", { id: "packet-h" }, `Freeze criteria · ${version.label}`), proposed()),
    h("ul.blockers", {}, evidenceCriteria(ctx), approvalCriteria(ctx), outputCriteria(ctx)));
}

function evidenceCriteria({ version, req, verification }) {
  const verified = req.requirements.filter((r) => { const v = verification.rows.filter((x) => x.requirement_id === r.id); return v.length && v.every((x) => x.result === "pass"); });
  const failed = version.checks.filter((c) => c.result !== "pass");
  const all = verified.length === req.requirements.length;
  return [
    item(failed.length ? "failing" : "met", failed.length ? "Failed" : "Passed", "Full check", h("span.muted", {}, failed.length ? `Failed: ${failed.map((c) => c.family).join(", ")}` : `Passed · ${version.label}`)),
    item(all ? "met" : "waiting", all ? "Verified" : "Not verified", "Requirements",
      h("span.muted", {}, `${verified.length} of ${req.requirements.length} verified · `, h("a", { href: "#/phase/brief" }, "Obligations"))),
  ];
}

function approvalCriteria({ flow, phases }) {
  const gate = (id) => flow.gates.find((g) => g.id === id);
  const approved = (id) => gate(id)?.history.filter((x) => x.state === "approved").at(-1);
  const quick = gate("detail")?.history.filter((x) => x.state === "provisional").at(-1);
  const stale = phases.stale.find((s) => s.gate === "layout_freeze");
  const layout = approved("layout_freeze");
  const parts = approved("parts");
  const layoutText = stale ? `Approved on ${stale.approved_on} · ${plural(stale.changed.length, "result")} changed since · ` : `Approved on ${layout?.version} · `;
  return [
    layout ? item(stale ? "stale" : "met", stale ? "Stale" : "Approved", "Layout approval", h("span.muted", {}, layoutText, ref(layout.decision))) : null,
    parts ? item("met", "Approved", "Parts approval", h("span.muted", {}, `Approved on ${parts.version} · `, ref(parts.decision))) : null,
    item("not_run", "Not approved", "Detail approval", h("span.muted", {}, quick ? [`Last quick checks · ${quick.version} · `, ref(quick.decision)] : "No result")),
  ];
}

function outputCriteria({ flow, metrics }) {
  const made = madeComplete(metrics);
  const done = made.all && made.done === made.all;
  const trial = flow.gates.find((g) => g.id === "design_freeze")?.conditional?.find((c) => c.id === "physical_trial");
  return [
    item(done ? "met" : "not_run", done ? "Complete" : "Missing", "Manufacturing files for each made part",
      h("span.muted", {}, made.all ? `${made.done} of ${made.all} made parts complete` : "No result")),
    trial ? item("conditional", "Only if called for", trial.label, h("span.muted", {}, trial.when)) : null,
  ];
}

const RELEASE_KINDS = [["model", "Models"], ["drawing", "Drawings"], ["bom", "Parts list"], ["print", "Print layout"], ["guide", "Assembly guide"]];

async function releasePackage({ version }) {
  const files = (await get(`files/${version.label}`)).files;
  return h("section.sub", { "aria-labelledby": "release-h" },
    h("h2", { id: "release-h" }, "Release package"),
    h("dl.facts", {},
      h("dt", {}, "Frozen version"), h("dd", {}, "None recorded"),
      h("dt", {}, [term("phase", "issue", "Issue"), " decision"]), h("dd", {}, "None recorded")),
    h("details.sub", {}, h("summary", {}, `Expected contents · ${version.label} files`),
      h("dl.facts", {}, RELEASE_KINDS.map(([k, label]) => {
        const n = files.filter((f) => f.kind === k).length;
        return [h("dt", {}, label), h("dd", {}, n ? h("a", { href: `#/files?kind=${k}` }, plural(n, "file")) : "None")];
      }))));
}

// Make and test (optional): the trial list.

function trials({ phases }) {
  return [
    h("dl.facts", {}, h("dt", {}, "Issued revision"), h("dd", {}, "None recorded"), h("dt", {}, "Observations"), h("dd", {}, "0")),
    h("section.sub", { "aria-labelledby": "trials-h" },
      h("div.obligation-head", {}, h("h2", { id: "trials-h" }, `Planned trials (${phases.trials.length})`), proposed()),
      h("ol.obligations", {}, phases.trials.map((t) => h("li.obligation", {},
        h("div.obligation-head", {}, h("h3", {}, t.title), status("not_run", "Not run")),
        h("p", {}, linkify(t.aim)), h("p.muted", {}, "Specimens · ", t.parts.map((pn, i) => [i ? ", " : "", ref(pn)])))))),
    h("section.sub", {}, h("h2", {}, "Trial findings"), h("p", {}, "None recorded")),
  ];
}
