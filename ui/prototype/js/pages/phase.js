// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// A phase's main view, named by the phase's `view` field in GET /api/flow (proposed): obligations (Brief),
// risks (Choose a design), iterations+coverage (Develop and verify), packets (Issue a revision), trials (Make and
// test, optional). Each view states facts from the record; the page asks nothing and submits nothing. Data the
// record has no field for comes from GET /api/phases (proposed, mock/phases.json) and is marked as proposed.
// The rail, the status strip with the live agent line, the viewer and History are shared by every phase.

import { get, DIFF_PAIRS } from "../api.js";
import { state } from "../state.js";
import { h, fill, status, table, ref, linkify, term, badge } from "../ui.js";
import { failureGroups, projectStatus, gateReview, stageTitle } from "../gates.js";

const METHOD = { T: "Test", A: "Analysis", I: "Inspection", D: "Demonstration" };
const cap = (t) => `${t[0].toUpperCase()}${t.slice(1)}`;
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const proposed = (why) => h("span.badge.mock", { title: why }, "Proposed data");

/** What the agent is doing now, from the live stream (js/app.js keeps it current). */
export const agentNow = { text: "No build or check running" };

const phaseOf = (flow) => flow.phases?.find((p) => p.stages.includes(flow.stage));

/** Where the design stands: current phase, last commitment with its decision, what blocks the next milestone,
 * and what the agent is doing now. Plain facts. */
export function statusStrip(flow, version) {
  const st = projectStatus(flow, version);
  return h("dl.status-strip", { "aria-label": "Design status" },
    h("div", {}, h("dt", {}, "Current phase"), h("dd", {}, phaseOf(flow)?.title ?? st.current)),
    st.committed ? h("div", {}, h("dt", {}, "Last approved"), h("dd", {}, `${st.committed.stage}${st.committed.step.version ? ` · ${st.committed.step.version}` : ""} · `, ref(st.committed.step.decision))) : null,
    st.next ? h("div", {}, h("dt", {}, "Next milestone"), h("dd", {}, st.next.blocker ? status("blocked", `${st.next.stage} blocked: ${st.next.blocker}`) : st.next.stage)) : null,
    h("div", {}, h("dt", {}, "Agent"), h("dd", { id: "agent-now" }, agentNow.text)));
}

/** The main view of each phase, by the phase's `view` name. */
const VIEWS = {
  obligations: (ctx) => obligations(ctx),
  risks: async (ctx) => risks(ctx),
  "iterations+coverage": async (ctx) => [blockerPanel(ctx), await yourDecisions(ctx), iterations(ctx), coverage(ctx), accepted(ctx)],
  packets: async (ctx) => [blockerPanel(ctx), packet(ctx), await releasePackage(ctx)],
  trials: (ctx) => trials(ctx),
};

/** The phases this project uses: an optional phase counts only when enabled. */
const active = (flow) => flow.phases.filter((p) => !p.optional || p.enabled);

/** Whether the page routes to this phase's main view. */
export const hasView = (phase) => !!phase?.view && (!phase.optional || phase.enabled);

export async function phasePage(main, id) {
  const [flow, versions, req, verification, phases] = await Promise.all([get("flow"), get("versions"), get("requirements"), get("verification"), get("mock/phases")]);
  const phase = flow.phases?.find((p) => p.id === id);
  if (!phase || !hasView(phase)) { fill(main, h("p", {}, phase ? `${phase.title} is off for this project.` : `No phase named “${id}”.`)); return; }
  const version = versions.versions.find((v) => v.label === state.version);
  const ctx = { flow, versions: versions.versions, version, req, verification, phases, phase };
  const n = active(flow).indexOf(phase) + 1;
  const when = phase === phaseOf(flow) ? "Current phase" : n < active(flow).indexOf(phaseOf(flow)) + 1 ? "Earlier phase" : "Later phase";
  fill(main, statusStrip(flow, version),
    h("header.page-head", {}, h("p.meta", {}, `Phase ${n} of ${active(flow).length} · ${when}`), h("h1", {}, phase.title)),
    await VIEWS[phase.view](ctx));
}

/** Approved gate steps in a phase's stages, oldest first. */
const approvals = (flow, phase) => flow.gates.filter((g) => phase.stages.includes(g.stage))
  .flatMap((g) => g.history.filter((x) => x.state === "approved").map((x) => ({ gate: g, step: x })));

// The blocker: what stands between the selected version and the design freeze, item by item. It names what
// fails or is missing; it never says what to do.

/** One line per finding, in the record's terms: the operation, and what collides or is missing. */
const FINDING_WORDS = {
  blocked: (f) => {
    const hit = /collides with (\S+)/.exec(f.consequence ?? "")?.[1];
    const at = /\(([\d.]+) mm before the end/.exec(f.consequence ?? "")?.[1];
    if (!hit) return `: ${f.consequence}`;
    return ` collides with ${hit}${at ? ` ${Number(at).toFixed(1)} mm before the end of its path` : ""}`;
  },
  envelope: (f) => {
    const tools = [...(f.uncertainty ?? "").matchAll(/tool '([^']+)' is a name only/g)].map((m) => m[1]);
    return `: no envelope recorded for ${tools.length ? tools.join(", or ") : "its tools"}. The tools have names only, so their reach is unknown.`;
  },
  unproven: (f) => {
    const n = Number(/(\d+) segment/.exec(f.uncertainty ?? "")?.[1]);
    return n ? `: ${plural(n, "path segment")} not proven clear` : `: ${f.uncertainty ?? f.consequence}`;
  },
};
const findingLine = (g, f, check, v) => [ref(`finding:${v}/${check.family}/${f.id}`, f.subject?.assembly_operation ?? f.id),
  FINDING_WORDS[g.kind]?.(f) ?? `: ${f.consequence ?? f.code}`];

const STATUS_WORD = { failing: "Failed", waiting: "Not verified", met: "Verified" };

function checkBlockers(version) {
  const items = [];
  for (const c of version.checks) {
    if (c.result === "pass") { items.push(h("li.blocker-item", {}, status("met", "Passed"), h("span.blocker-what", {}, ref(`check:${c.family}`, `${c.family} check`), ` passes on ${version.label}`))); continue; }
    for (const g of failureGroups(c)) {
      items.push(h("li.blocker-item", {}, status(g.outcome, STATUS_WORD[g.outcome]),
        h("span.blocker-what", {}, ref(`check:${c.family}`, `${c.family} check`), `: ${g.text}`),
        h("ul.blocker-findings", {}, g.findings.map((f) => h("li", {}, findingLine(g, f, c, version.label))))));
    }
  }
  if (!version.checks.length) items.push(h("li.blocker-item", {}, status("waiting", "Not verified"), h("span.blocker-what", {}, `No check result on ${version.label}`)));
  return items;
}

/** The freeze gate's own requirements that are not met, besides the full check. */
function gateBlockers(flow, version) {
  const gate = flow.gates.find((g) => g.id === "design_freeze");
  if (!gate) return [];
  const review = gateReview(gate, flow, version);
  const open3 = flow.gates.filter((g) => g.kind === "provisional+full+human" && !g.history.some((x) => x.state === "approved"));
  const items = [];
  for (const r of review.requirements) {
    if (r.id === "all_gates" && open3.length) {
      items.push(h("li.blocker-item", {}, status("not_run", "Missing"), h("span.blocker-what", {}, `${r.label}: ${open3.map((g) => stageTitle(flow, g.stage)).join(" and ")} not approved`)));
    } else if (r.id === "outputs") {
      items.push(h("li.blocker-item", {}, status("not_run", "Missing"), h("span.blocker-what", {}, `${r.label}: no decision confirms the set is complete`)));
    }
  }
  return items;
}

function blockerPanel({ flow, version, phase }) {
  const failed = version.checks.some((c) => c.result !== "pass");
  const freeze = term("phase", "freeze", "design freeze");
  const items = [...checkBlockers(version), ...gateBlockers(flow, version)];
  if (phase.id === "issue") items.push(h("li.blocker-item", {}, status("not_run", "Missing"), h("span.blocker-what", {}, "Release needs a frozen version. None is recorded.")));
  return h("section.sub.blocker-panel", { "aria-labelledby": "blocker-h" },
    h("h2", { id: "blocker-h" }, "What blocks the ", freeze, ` on ${version.label}`),
    h("p", {}, failed ? `The full check on ${version.label} fails, so it cannot be frozen. A new version that passes can be.` : `The full check on ${version.label} passes. These requirements are still open.`),
    h("ul.blockers", {}, items));
}

// Brief: the obligations.

function obligations({ req, verification, version, flow, phase }) {
  const row = (r) => {
    const v = verification.rows.filter((x) => x.requirement_id === r.id);
    const st = v.some((x) => x.result === "fail") ? "failing" : v.length && v.every((x) => x.result === "pass") ? "met" : "waiting";
    return h("li.obligation", {},
      h("div.obligation-head", {}, ref(r.id), status(st, STATUS_WORD[st])),
      h("p", {}, linkify(r.text)),
      v.length ? h("details.proof", {}, h("summary", {}, `Proof: ${v.map((x) => METHOD[x.method] ?? x.method).join(", ")}`),
        v.map((x) => h("p", {}, term("verification.method", x.method, METHOD[x.method] ?? x.method), ". ", linkify(x.criteria))))
        : h("p.muted", {}, "No proof method recorded."));
  };
  const open = req.assumptions.filter((a) => a.status === "open");
  const agreed = approvals(flow, phase);
  return [
    h("p.lead", {}, `Each requirement with the proof it needs. Status is the evidence on ${version.label}, not what was known when the brief was agreed.`),
    agreed.length ? h("p", {}, agreed.map(({ gate, step }) => [`${stageTitle(flow, gate.stage)} approved · `, ref(step.decision)])) : null,
    h("section.sub", { "aria-labelledby": "obl-h" }, h("h2", { id: "obl-h" }, `Obligations (${req.requirements.length})`),
      h("ol.obligations", {}, req.requirements.map(row))),
    open.length ? h("details.sub", {}, h("summary", {}, `Open assumptions (${open.length})`),
      h("ul.facts", {}, open.map((a) => h("li", {}, ref(a.id), " ", linkify(a.text))))) : null,
  ];
}

// Choose a design: the chosen concept and the open risks.

async function risks({ flow, version, phases, phase }) {
  const concepts = await get("concepts");
  const total = concepts.scoring.find((r) => r.criterion === "total") ?? {};
  const scores = Object.entries(total).filter(([k]) => k !== "criterion" && k !== "weight").sort((a, b) => Number(b[1]) - Number(a[1]));
  const score = (letter) => scores.find(([k]) => k.startsWith(`${letter} `))?.[1];
  const chosen = flow.gates.find((g) => g.id === "variant")?.history.find((x) => x.state === "approved");
  const layout = approvals(flow, phase).filter(({ gate }) => gate.id === "layout_freeze");
  const stale = phases.stale.find((s) => s.gate === "layout_freeze");
  const check = (name) => version.checks.find((c) => c.family === name);
  const risk = (r) => {
    const c = r.check ? check(r.check) : null;
    return h("li.risk", {},
      h("div.obligation-head", {}, h("h3", {}, r.title), h("span.severity", {}, `${r.severity} severity`), ref(r.requirement)),
      h("p", {}, linkify(r.open)),
      c && c.result !== "pass" ? h("p.muted", {}, `On ${version.label}: ${failureGroups(c).map((g) => g.text).join(", ")}.`) : null);
  };
  return [
    h("section.sub.choice", { "aria-labelledby": "choice-h" },
      h("h2", { id: "choice-h" }, "D chosen · ", chosen ? ref(chosen.decision) : "DR-004", ` · scored ${score("D") ?? "not recorded"}; A scored ${score("A") ?? "not recorded"}`),
      h("p", {}, "Why D: the shaft-root swivel works whether or not a mount’s shaft turns with Dec. The lead recommended it, and you chose it at the variant gate."),
      h("p.muted", {}, "The concept study’s D is a bought clamp collar in a printed pocket. The chosen D, the shaft-root swivel, is a different design, and the record does not link the two.")),
    layout.map(({ step }) => h("p", {}, "Layout: ", stale ? status("stale", `Approved on ${stale.approved_on} · ${plural(stale.changed.length, "result")} changed since`) : status("met", `Approved on ${step.version}`), " · ", ref(step.decision))),
    stale ? h("details.sub", {}, h("summary", {}, `What changed since ${stale.approved_on}`), proposed(stale.derived_from),
      table(["Check", stale.approved_on, stale.compared_with], stale.changed.map((x) => [h("code", {}, x.check), x.was, x.now]))) : null,
    h("section.sub", { "aria-labelledby": "risks-h" },
      h("div.obligation-head", {}, h("h2", { id: "risks-h" }, `Open risks · ${version.label}`), proposed("The record has no risk register: severity and the linked requirement are proposed fields.")),
      h("ol.risks", {}, phases.risks.map(risk))),
    h("details.sub", {}, h("summary", {}, `All ${scores.length} study scores`),
      h("ol.facts", {}, scores.map(([k, v]) => h("li", {}, `${k} · ${v}`))),
      h("p.muted", {}, "The weighted scores compare designs in the concept study. They are not test results.")),
  ];
}

// Develop and verify: the decisions you made, the candidates, and the coverage ledger.

/** The owner's decisions since the last approval: one line each, with the detail behind the reference. */
async function yourDecisions({ flow }) {
  const all = (await get("decisions")).decisions;
  const approved = flow.gates.flatMap((g) => g.history.filter((x) => x.state === "approved").map((x) => ({ ...x, gate: g })))
    .sort((a, b) => a.decision.localeCompare(b.decision)).at(-1);
  const mine = all.filter((d) => d.id > (approved?.decision ?? "") && (d.makers ?? []).some((m) => /owner/.test(m)));
  return h("section.sub", { "aria-labelledby": "mine-h" },
    h("h2", { id: "mine-h" }, "Your decisions on this version"),
    h("p.muted", {}, approved ? [`${plural(mine.length, "decision")} since ${stageTitle(flow, approved.gate.stage)} was approved on ${approved.version} · `, ref(approved.decision)] : plural(mine.length, "decision")),
    h("ul.decision-lines", {}, mine.map((d) => h("li", {}, ref(d.id), h("span", {}, d.title), d.status === "deprecated" ? badge("deprecated", "Withdrawn") : null))));
}

/** The last ten versions as chips, each with what the record says about it. A chip opens the diff from the
 * version before it in History. */
function iterations({ versions, flow, version }) {
  const recent = versions.slice(-10);
  const events = new Map(flow.gates.flatMap((g) => g.history.filter((x) => x.version).map((x) => [x.version, x])));
  const chip = (v, i) => {
    const prev = i ? recent[i - 1] : versions[versions.indexOf(v) - 1];
    const failed = v.checks.filter((c) => c.result === "fail").length;
    const ev = events.get(v.label);
    return h("li", {}, h("a.chip-link", { href: `#/history?from=${prev?.label ?? v.label}&to=${v.label}`, "aria-current": v.label === version.label ? "true" : null },
      h("span.chip-label", {}, v.label),
      h("span.chip-tags", {}, !v.checks.length ? "No checks" : failed ? `${failed} check failed` : "Checks passed",
        ev ? ` · ${ev.decision}` : "", v.glb ? " · 3D" : "")));
  };
  const lastDecision = [...events.values()].filter((x) => recent.some((v) => v.label === x.version)).at(-1);
  const pair = lastDecision && DIFF_PAIRS.find(([a, b]) => a === lastDecision.version && b === version.label);
  return h("section.sub", { "aria-labelledby": "iter-h" }, h("h2", { id: "iter-h" }, "Candidates"),
    h("ol.chips", {}, recent.map(chip)),
    lastDecision ? h("p", {}, `Since the last gate decision (${lastDecision.version} · `, ref(lastDecision.decision), "): ",
      pair ? h("a", { href: `#/history?from=${lastDecision.version}&to=${version.label}` }, `Compare ${lastDecision.version} and ${version.label}`)
        : `no recorded diff between ${lastDecision.version} and ${version.label}. Recorded diffs: ${DIFF_PAIRS.map((p) => p.join("–")).join(", ")}.`) : null);
}

const LEDGER = [["failing", "Failed"], ["waiting", "Not verified"], ["met", "Verified"]];

/** Each check and requirement on the selected version: Failed, Not verified (no evidence yet) or Verified. */
function coverage({ req, verification, version }) {
  const rows = [];
  for (const c of version.checks) {
    const groups = c.result === "fail" ? failureGroups(c) : [];
    rows.push({ s: c.result === "pass" ? "met" : "failing", item: ref(`check:${c.family}`, `${c.family} check`),
      detail: groups.length ? `${cap(groups.map((g) => g.text).join(", "))}.` : `Passed · ${version.label}` });
  }
  for (const r of req.requirements) {
    const v = verification.rows.filter((x) => x.requirement_id === r.id);
    const passed = v.length && v.every((x) => x.result === "pass");
    const failedRow = v.find((x) => x.result === "fail");
    const plan = v.map((x) => [term("verification.method", x.method, METHOD[x.method] ?? x.method), ": ", x.criteria]);
    rows.push({ s: failedRow ? "failing" : passed ? "met" : "waiting", item: h("span.req", {}, h("span", {}, linkify(r.text)), ref(r.id)),
      detail: v.length ? h("span", {}, passed ? "Verified by " : "Planned, no evidence yet. ", plan) : "No verification planned." });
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

/** Results a check could not prove that you accepted by decision, each for the version it names. */
function accepted({ phases }) {
  if (!phases.accepted.length) return null;
  return h("section.sub", { "aria-labelledby": "acc-h" },
    h("div.obligation-head", {}, h("h2", { id: "acc-h" }, "Accepted by your decision"), proposed("The record has no accepted-result field: this entry is drawn from DR-036.")),
    h("ul.decision-lines", {}, phases.accepted.map((a) => h("li.accepted", {},
      h("span.blocker-what", {}, `${a.item} · ${a.version}`),
      h("span", {}, status("accepted", "Accepted, not verified"), " · ", ref(a.decision)),
      h("span.muted", {}, `${a.evidence} ${a.scope}`)))));
}

// Issue a revision: the freeze-readiness packet and the release package.

function packet({ flow, version, req, verification, phases }) {
  const gates = (id) => flow.gates.find((g) => g.id === id);
  const approved = (id) => gates(id)?.history.filter((x) => x.state === "approved").at(-1);
  const quick = gates("detail")?.history.filter((x) => x.state === "provisional").at(-1);
  const stale = phases.stale.find((s) => s.gate === "layout_freeze");
  const verified = req.requirements.filter((r) => { const v = verification.rows.filter((x) => x.requirement_id === r.id); return v.length && v.every((x) => x.result === "pass"); });
  const failed = version.checks.filter((c) => c.result !== "pass");
  const entry = (label, st, word, ...detail) => h("li.blocker-item", {}, status(st, word), h("span.blocker-what", {}, label), h("span.muted", {}, detail));
  const layout = approved("layout_freeze");
  const parts = approved("parts");
  return h("section.sub", { "aria-labelledby": "packet-h" },
    h("div.obligation-head", {}, h("h2", { id: "packet-h" }, `Freeze-readiness packet · ${version.label}`), proposed("The packet groups existing gate, requirement and check records. Its shape is a proposed endpoint.")),
    h("ul.blockers", {},
      entry("Full check", failed.length ? "failing" : "met", failed.length ? "Failed" : "Verified", failed.length ? `${failed.map((c) => c.family).join(", ")} fails on ${version.label}.` : `Passes on ${version.label}.`),
      entry("Requirements with evidence", verified.length === req.requirements.length ? "met" : "waiting", verified.length === req.requirements.length ? "Verified" : "Not verified",
        `${verified.length} of ${req.requirements.length} verified. `, h("a", { href: "#/phase/brief" }, "Obligations")),
      layout ? entry("Layout approval", stale ? "stale" : "met", stale ? "Stale" : "Approved", stale ? `Approved on ${stale.approved_on}; ${plural(stale.changed.length, "result")} changed since. ` : `Approved on ${layout.version}. `, ref(layout.decision)) : null,
      parts ? entry("Parts approval", "met", "Approved", `Approved on ${parts.version}. `, ref(parts.decision)) : null,
      entry("Detail approval", "not_run", "Not approved", quick ? [`The latest quick-check decision is on ${quick.version} (`, ref(quick.decision), `). It is not a full pass on ${version.label}.`] : "No decision recorded."),
      entry("Manufacturing files for each made part", "not_run", "Missing", "No decision confirms the set is complete."),
      entry("Physical trial", "conditional", "Only if called for", "Needed only when a requirement or the release purpose calls for one.")));
}

const RELEASE_KINDS = [["model", "Models"], ["drawing", "Drawings"], ["bom", "Parts list"], ["print", "Print layout"], ["guide", "Assembly guide"]];

async function releasePackage({ version }) {
  const files = (await get(`files/${version.label}`)).files;
  const issue = term("phase", "issue", "issue");
  return h("section.sub", { "aria-labelledby": "release-h" },
    h("h2", { id: "release-h" }, "Release package"),
    h("p", {}, status("not_reached", "Not issued"), " No version is frozen and no ", issue, " decision is recorded. ", `The ${version.label} files are working copies.`),
    h("details.sub", {}, h("summary", {}, `Expected contents · from the ${version.label} files`),
      h("dl.facts", {}, RELEASE_KINDS.map(([k, label]) => {
        const n = files.filter((f) => f.kind === k).length;
        return [h("dt", {}, label), h("dd", {}, n ? h("a", { href: `#/files?kind=${k}` }, plural(n, "file")) : "None")];
      }))));
}

// Make and test (optional): the trial register.

function trials({ phases, version }) {
  return [
    h("p.lead", {}, "Each trial tests a printed specimen of an issued revision. A finding that needs a design change opens the next revision and links back to the specimen."),
    h("section.sub", { "aria-labelledby": "trials-h" },
      h("div.obligation-head", {}, h("h2", { id: "trials-h" }, "Trial register"), proposed("The record has no trial field: kind, revision, specimen and observations are proposed.")),
      h("p", {}, status("not_run", "0 observations"), ` No issued revision to test. The design is in Develop and verify on ${version.label}.`),
      h("h3", {}, "Planned trials"),
      h("ol.obligations", {}, phases.trials.map((t) => h("li.obligation", {},
        h("h4", {}, t.title), h("p", {}, linkify(t.aim)), h("p.muted", {}, "Specimens: ", t.parts.map((pn, i) => [i ? ", " : "", ref(pn)])))))),
    h("section.sub", {}, h("h2", {}, "Findings for the next revision"), h("p", {}, "No trial findings recorded.")),
  ];
}
