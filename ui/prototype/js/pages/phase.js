// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// A phase's main view, named by the phase's `view` field in GET /api/flow (proposed): obligations (Brief),
// risks (Choose a design), iterations+coverage (Develop and verify), packets (Issue a revision), trials (Make and
// test, optional). Only iterations+coverage is built; the others show a placeholder line. Each view states facts from the record; the page asks nothing and submits nothing. The rail, the status strip with the live agent
// line, the viewer and History are shared by every phase.

import { get, DIFF_PAIRS } from "../api.js";
import { state } from "../state.js";
import { h, fill, status, table, ref, linkify, term } from "../ui.js";
import { failureGroups, projectStatus, stageTitle } from "../gates.js";

const METHOD = { T: "Test", A: "Analysis", I: "Inspection", D: "Demonstration" };
const cap = (t) => `${t[0].toUpperCase()}${t.slice(1)}`;

/** What the agent is doing now, from the live stream (js/app.js keeps it current). */
export const agentNow = { text: "No build or check running" };

/** Where the design stands: current stage, last commitment with its decision, what blocks the next milestone,
 * and what the agent is doing now. Plain facts. */
export function statusStrip(flow, version) {
  const st = projectStatus(flow, version);
  return h("dl.status-strip", { "aria-label": "Design status" },
    h("div", {}, h("dt", {}, "Current stage"), h("dd", {}, st.current)),
    st.committed ? h("div", {}, h("dt", {}, "Last approved"), h("dd", {}, `${st.committed.stage}${st.committed.step.version ? ` · ${st.committed.step.version}` : ""} · `, ref(st.committed.step.decision))) : null,
    st.next ? h("div", {}, h("dt", {}, "Next milestone"), h("dd", {}, st.next.blocker ? status("blocked", `${st.next.stage} blocked: ${st.next.blocker}`) : st.next.stage)) : null,
    h("div", {}, h("dt", {}, "Agent"), h("dd", { id: "agent-now" }, agentNow.text)));
}

/** The built main views, by the phase's `view` name. Every other phase routes here too and shows a placeholder
 * line until its view is ported (obligations, risks, packets, trials: being designed). */
const VIEWS = {
  "iterations+coverage": async (phase, ctx) => [iterations(ctx), await coverage(ctx)],
};

/** The phases this project uses: an optional phase counts only when enabled. */
const active = (flow) => flow.phases.filter((p) => !p.optional || p.enabled);

/** Whether the page routes to this phase's main view: every phase the project uses has one, built or not. */
export const hasView = (phase) => !!phase?.view && (!phase.optional || phase.enabled);

export async function phasePage(main, id) {
  const [flow, versions, req, verification] = await Promise.all([get("flow"), get("versions"), get("requirements"), get("verification")]);
  const phase = flow.phases?.find((p) => p.id === id);
  if (!phase) { fill(main, h("p", {}, `No phase named “${id}”.`)); return; }
  const version = versions.versions.find((v) => v.label === state.version);
  const ctx = { flow, versions: versions.versions, version, req, verification };
  const view = VIEWS[phase.view];
  fill(main, statusStrip(flow, version),
    h("header.page-head", {}, h("p.meta", {}, `Phase ${active(flow).indexOf(phase) + 1} of ${active(flow).length}`), h("h1", {}, phase.title)),
    view ? await view(phase, ctx) : h("p.notice", {}, `${phase.title} view · design in progress`),
    h("section.sub", {}, h("h2", {}, "Stages"), h("ul.stage-links", {}, phase.stages.map((sid) => h("li", {}, h("a", { href: `#/stage/${sid}` }, stageTitle(flow, sid)))))));
}

// Develop and verify: candidate chips and the coverage ledger.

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
async function coverage({ req, verification, version, flow }) {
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
  const freeze = projectStatus(flow, version).next;
  const assumptions = req.assumptions.filter((a) => a.status === "open");
  return h("section.sub.ledger", { "aria-labelledby": "ledger-h" },
    h("h2", { id: "ledger-h" }, `Coverage · ${version.label}`),
    freeze?.blocker ? h("p.blocker", {}, status("blocked", `${freeze.stage} blocked: ${freeze.blocker}.`)) : null,
    h("p", {}, LEDGER.map(([k, label]) => `${rows.filter((r) => r.s === k).length} ${label.toLowerCase()}`).join(" · ")),
    LEDGER.map(([k, label]) => {
      const group = rows.filter((r) => r.s === k);
      return group.length ? h("section.sub", {}, h("h3", {}, `${label} (${group.length})`),
        table(["Item", "Evidence", "Status"], group.map((r) => [r.item, r.detail, status(r.s, label)]))) : null;
    }),
    assumptions.length ? h("section.sub", {}, h("h3", {}, `Flagged assumptions (${assumptions.length})`),
      table(["Assumption", "How it gets checked"], assumptions.map((a) => [h("span.req", {}, h("span", {}, linkify(a.text)), ref(a.id)), linkify(a.validation ?? "Not recorded")]))) : null);
}
