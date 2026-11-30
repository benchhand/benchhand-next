// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// Project home (the flow view), the stage walkthrough and the gate card.

import { get, diff, dispatch } from "../api.js";
import { state, set } from "../state.js";
import { h, badge, mockBadge, button, panel, table, empty, toast, diffRow } from "../ui.js";


/** Gate state as the page shows it: the recorded state, overridden by events in this session. */
export const liveGates = {};
const gateState = (g) => liveGates[g.id]?.state ?? g.state;

/** The 13 stages on one line, gates as diamonds. `focus` limits it to a window around one stage. */
export function flowStrip(flow, { focus } = {}) {
  const current = flow.stages.findIndex((s) => s.id === flow.stage);
  let stages = flow.stages;
  if (focus) {
    const i = flow.stages.findIndex((s) => s.id === focus);
    stages = flow.stages.slice(Math.max(0, i - 1), i + 2);
  }
  const items = [];
  stages.forEach((s, n) => {
    const where = s.index < current ? "done" : s.index === current ? "current" : "later";
    if (n > 0) {
      const edge = flow.edges.find((e) => e.to === s.id);
      const gate = edge?.gate ? flow.gates.find((x) => x.id === edge.gate) : null;
      items.push(h("div.link", {}, gate
        ? h("a.gate-link", { href: `#/gate/${gate.id}`, "aria-label": `${gate.id.replace("_", " ")} gate: ${gateState(gate)}` },
          h(`span.gate.${gateState(gate)}`))
        : null));
    }
    items.push(h(`a.node.${where}`, { href: `#/stage/${s.id}`, "aria-current": where === "current" ? "step" : null },
      h("span.idx", {}, String(s.index + 1).padStart(2, "0")), h("span.name", {}, s.title),
      where === "current" ? badge("current", "Now") : null));
  });
  return h("nav.flow", { "aria-label": "Stages" }, items);
}

export async function flowPage(main) {
  const [flow, project] = await Promise.all([get("flow"), get("project")]);
  const open = flow.gates.filter((g) => ["provisional", "full_passed", "void"].includes(gateState(g)));
  const gateRows = flow.gates.slice().sort((a, b) => stageIdx(flow, a) - stageIdx(flow, b));
  main.replaceChildren(
    h("div.page-head", {}, h("h1", {}, project.id), h("p", {}, `Stage ${stageIdx(flow, { stage: flow.stage }) + 1} of 13: ${title(flow, flow.stage)}`)),
    flowStrip(flow),
    h("div.legend", { "aria-label": "Gate legend" }, ["approved", "provisional", "full_passed", "void", "open"].map((s) => badge(s))),
    h("div.grid.two", { style: "align-items: start" },
      panel("Needs you", open.length
        ? h("div.stack", {}, open.map((g) => h("div.btn-row", {}, badge(gateState(g)),
          h("a", { href: `#/gate/${g.id}` }, `${title(flow, g.stage)} gate`), h("span.muted", {}, lastVersion(g)))))
        : empty("No gate is waiting", "The agent is working. A gate opens here when its checks are in.")),
      panel("Gates", table(["Gate", "Kind", "State", "Steps"], gateRows.map((g) => [
        h("a", { href: `#/gate/${g.id}` }, g.id), g.kind, badge(gateState(g)), String(g.history.length)]), { caption: "Gates" }))),
    h("div", { style: "margin-top: var(--sp-4)" }, panel("Gate history: every provisional, void and approved step", h("div.scroll", {}, gateHistory(flow)), { id: "hist" })),
  );
}
const stageIdx = (flow, g) => flow.stages.findIndex((s) => s.id === g.stage);
const SEVERITY = { critical: "fail", major: "fail", minor: "provisional", fixed: "approved", accepted: "approved", deferred: "open" };
const title = (flow, id) => flow.stages.find((s) => s.id === id)?.title ?? id;
const lastVersion = (g) => g.history.at(-1)?.version ?? "";

/** Provisional, void and approved steps, newest first, each with its decision record. */
function gateHistory(flow) {
  const rows = flow.gates.flatMap((g) => g.history.map((x) => ({ gate: g.id, ...x })))
    .sort((a, b) => b.decision.localeCompare(a.decision));
  return table(["Decision", "Gate", "Version", "Step"], rows.map((r) => [
    h("a", { href: `#/record/decisions?id=${r.decision}` }, r.decision), r.gate, r.version ?? "—", badge(r.state)]),
  { caption: "Gate history" });
}

export async function stagePage(main, id) {
  const [flow, guide] = await Promise.all([get("flow"), get("mock/stages")]);
  const s = flow.stages.find((x) => x.id === (id || flow.stages[0].id));
  if (!s) {
    main.replaceChildren(stageNotFound(flow, id));
    return;
  }
  const g = guide.stages[s.id];
  const gate = flow.gates.find((x) => x.stage === s.id);
  const prev = flow.stages[s.index - 1];
  const next = flow.stages[s.index + 1];
  main.replaceChildren(...[
    h("div.page-head", {}, h("span.label", {}, `Stage ${s.index + 1} of 13`), h("h1", {}, s.title), mockBadge("Stage guidance is written for the prototype")),
    flowStrip(flow, { focus: s.id }),
    h("p", {}, s.purpose),
    g.mock ? h("p.mock-note", {}, g.mock) : null,
    h("div.grid.two", {},
      panel("What you see", h("ul.checklist", {}, g.see.map((x) => h("li", {}, x)))),
      panel("What you decide", h("div.stack", {}, h("ul.checklist", {}, g.decide.map((x) => h("li", {}, x))),
        gate ? h("div.btn-row", {}, badge(gateState(gate)), h("a.btn.primary", { href: `#/gate/${gate.id}` }, `Open the ${gate.id.replace("_", " ")} gate`))
          : h("p.muted", {}, "No gate. The stage moves on when this holds: ", h("code", {}, flow.edges.find((e) => e.from === s.id)?.guard ?? "the release approval")))),
      panel("Where to look", h("div.btn-row", {}, g.surfaces.map(([label, href]) => h("a.btn", { href }, label)))),
      g.panel ? panel(g.panel.title, table(["Item", "Detail", "Result"], g.panel.rows.map(([a, b, c]) => [a, b, badge(SEVERITY[c] ?? c, c)])), { actions: [mockBadge(g.mock)] }) : null),
    h("details.dev", {}, h("summary", {}, "Developer: the API calls behind this stage"),
      h("ul.checklist", {}, g.data.map((x) => h("li", {}, h("code", {}, x))))),
    h("nav.stage-nav", { "aria-label": "Stage walkthrough" },
      prev ? h("a.btn", { href: `#/stage/${prev.id}` }, `◀ ${prev.title}`) : h("span"),
      next ? h("a.btn.primary", { href: `#/stage/${next.id}` }, `${next.title} ▶`) : h("a.btn", { href: "#/flow" }, "Back to the flow")),
  ].filter(Boolean));
}

/** An unknown stage id: say so, and offer the stage whose id contains it (`freeze` → `design_freeze`). */
function stageNotFound(flow, id) {
  const near = flow.stages.find((x) => x.id.includes(id));
  return empty("No such stage", `flow.yaml has no stage called ${id}.`, h("div.btn-row", {},
    near ? h("a.btn.primary", { href: `#/stage/${near.id}` }, `Open ${near.title}`) : null,
    h("a.btn", { href: "#/flow" }, "Back to the flow")));
}

// The gate card. One page serves the MCP App card (?embed=1, no chrome) and the standalone page
// that the chat fallback links to.

function evaluate(gate, version, scenario) {
  const family = version?.checks ?? [];
  const failing = scenario === "mock-pass" ? [] : family.filter((c) => c.result === "fail");
  const steps = Object.entries(gate.requires || {});
  return steps.flatMap(([step, list]) => list.map((rule) => {
    let result = "unknown";
    if (/full_check\.status/.test(rule)) result = failing.length ? "fail" : "pass";
    else if (/fast_checks/.test(rule)) result = "pass";
    else if (/answer\.approved/.test(rule)) result = "pending";
    return { step, rule, result };
  }));
}

export async function gatePage(main, id, params) {
  const [flow, versions] = await Promise.all([get("flow"), get("versions")]);
  const gate = flow.gates.find((g) => g.id === id);
  if (!gate) {
    main.replaceChildren(empty("No such gate", `flow.yaml has no gate called ${id}.`, h("a.btn", { href: "#/flow" }, "Back to the flow")));
    return;
  }
  document.body.classList.toggle("embed", params.get("embed") === "1");
  const reached = stageIdx(flow, gate) <= stageIdx(flow, { stage: flow.stage });
  const v = versions.versions.find((x) => x.label === (gate.id === "detail" ? versions.latest : lastVersion(gate))) ?? versions.versions.at(-1);
  const scenario = gate.id === "detail" ? state.scenario : "recorded";
  const checks = evaluate(gate, v, scenario);
  const blocking = checks.filter((c) => c.result === "fail");
  const st = liveGates[id]?.state ?? (gate.id === "detail" && scenario === "mock-pass" ? "full_passed" : gateState(gate));
  const decided = st === "approved";
  main.replaceChildren(h("article.gate-card", { "aria-labelledby": "gate-title" },
    h("div.page-head", {},
      h("span.label", {}, `${gate.kind} gate`), h("h1", { id: "gate-title" }, `${title(flow, gate.stage)} gate`),
      badge(st), v ? h("span.mono", {}, v.label) : null,
      !reached ? mockBadge("This stage isn't reached in the record; the packet shows what the gate would ask.") : null,
      h("a.btn", { href: "#decide", onClick: (e) => { e.preventDefault(); document.getElementById("decide").scrollIntoView(); document.getElementById("gate-note").focus(); } }, "Go to the decision")),
    gate.id === "detail" ? scenarioSwitch() : null,
    h("p", {}, gateBlurb(gate)),
    panel("What this gate needs", h("ul.requires", {}, checks.map((c) =>
      h("li", {}, badge(c.result), h("span.label", {}, c.step), h("code", {}, c.rule))))),
    await sinceLast(gate),
    v ? panel(`Evidence on ${v.label}`, evidence(v, scenario)) : null,
    panel("Renders", h("div.thumbs", {},
      h("figure", {}, h("img", { src: "data/drawings/v36/GHA-0001-1.png", alt: "Drawing sheet 1 of GHA-0001 on v36" }), h("figcaption", {}, h("span.label", {}, "GHA-0001 · sheet 1 · v36"))),
      h("figure", {}, h("img", { src: "data/renders/v10/iso.png", alt: "Iso render of the assembly on v10" }), h("figcaption", {}, h("span.label", {}, "Assembly · iso · v10 (latest render in the record)"))))),
    panel("Flow", flowStrip(flow, { focus: gate.stage })),
    panel("This gate's history", gate.history.length ? table(["Decision", "Version", "Step"], gate.history.map((x) => [x.decision, x.version ?? "—", badge(x.state)]))
      : empty("No step yet", "This gate hasn't opened on any version.")),
    decideBar(gate, v, blocking, decided)));
}

function scenarioSwitch() {
  const opt = (value, text) => h("option", { value, selected: state.scenario === value ? true : null }, text);
  return h("div.btn-row", {}, h("label.label", { for: "scenario" }, "Packet"),
    h("select", { id: "scenario", onChange: (e) => { set({ scenario: e.target.value }); window.dispatchEvent(new HashChangeEvent("hashchange")); } },
      opt("recorded", "v36 as recorded: a full check fails"), opt("mock-pass", "Mock: v36 with every check passing")));
}

const gateBlurb = (gate) => ({
  intent: "Approve the intent: what the product must do and the approach.",
  variant: "Pick the concept variant that goes to layout.",
  layout_freeze: "Freeze the layout: parts, joints and placements stop moving.",
  parts: "Approve every part's model after the light mechanical review.",
  detail: "Approve the detail: fits, tolerances and a drawing for every made part.",
  analysis: "Approve the analysis: each case against its requirement.",
  design_freeze: "Seal one version as the design of record.",
  release: "Release the frozen version for manufacture.",
}[gate.id] ?? "");

function evidence(v, scenario) {
  return h("div.stack", {}, v.checks.length ? v.checks.map((c) => {
    const result = scenario === "mock-pass" ? "pass" : c.result;
    return h("div.stack", {}, h("div.btn-row", {}, badge(result), h("strong", {}, c.family), h("span.muted", {}, `${c.outcomes} outcomes · ${c.producer}`)),
      result === "fail" && c.findings.length ? findingsTable(c.findings) : null);
  }) : empty("No check on this version", "Checks run after each build. None ran on this version."));
}

function findingsTable(findings) {
  const rows = (list) => table(["Finding", "Severity", "What it means", "Remedy"], list.map((f) => [f.code, f.severity, f.consequence, f.remedy]));
  const order = { critical: 0, major: 1, minor: 2 };
  const sorted = findings.slice().sort((a, b) => (order[a.severity] ?? 3) - (order[b.severity] ?? 3));
  if (sorted.length <= 4) return rows(sorted);
  return h("div.stack", {}, rows(sorted.slice(0, 4)),
    h("details", {}, h("summary", {}, `${sorted.length - 4} more findings`), rows(sorted.slice(4))));
}

/** Re-approval: the parts that changed since the gate's last step, each row opening to its field changes. */
async function sinceLast(gate) {
  const last = gate.history.filter((x) => x.version).at(-1);
  if (!last) return null;
  const ref = ["v26", "v29", "v33"].includes(last.version) ? last.version : "v26";
  const d = await diff(ref, "v36");
  const parts = `${d.parts.length} part${d.parts.length === 1 ? "" : "s"}`;
  const step = `${STEP_WORDS[last.state] ?? last.state} on ${last.version} (${last.decision})`;
  const lead = ref === last.version
    ? `${parts} changed since this gate's last step, ${step}.`
    : `This gate's last step was ${step}. The prototype has no model for ${last.version}, so this compares ${ref}, the closest version it has, with v36: ${parts} differ.`;
  return panel(`What changed since the last step: ${ref} to v36`, h("div.stack", {}, h("p", {}, lead),
    h("ul.changes", {}, d.parts.map(partChange)),
    h("a.btn", { href: `#/diff?from=${ref}&to=v36` }, "Open the full comparison")));
}
const STEP_WORDS = { approved: "approved", provisional: "provisional", void: "void", full_passed: "checks passed" };

/** How many fields a part change carries: a dash for a removed part, which has none to compare. */
function changedFields(p) {
  if (p.change === "removed") return "—";
  if (!p.params.length) return p.change === "added" ? "new part" : "model source only";
  return `${p.params.length} field${p.params.length === 1 ? "" : "s"}`;
}

function partChange(p) {
  const head = [h("span.mono", {}, p.PN), badge(p.change), h("span.muted", {}, changedFields(p))];
  if (!p.params.length) return h("li", {}, h("div.btn-row", {}, head));
  return h("li", {}, h("details", {}, h("summary", {}, head),
    table(["Field", "Before", "After"], p.params.map((x) => diffRow(x.name, x.from, x.to)))));
}

function decideBar(gate, v, blocking, decided) {
  const noteId = "gate-note";
  const why = h("p.muted", { id: "gate-why" }, blocking.length
    ? `Approve is off: the full check fails on ${v?.label}. Request changes, or fix it and rebuild.`
    : decided ? "This gate is approved on this version." : "Your approval goes to flow.transition with channel app.");
  const result = h("div", { role: "status", "aria-live": "polite" });
  const act = (decision) => async (e) => {
    const btn = e.currentTarget;
    if (btn.getAttribute("aria-busy") === "true") return;
    btn.setAttribute("aria-busy", "true");
    btn.setAttribute("aria-disabled", "true"); // not `disabled`, which would drop focus to the body
    await new Promise((r) => setTimeout(r, 700));
    liveGates[gate.id] = { state: decision === "approved" ? "approved" : "open" };
    dispatch("gate.decided", { gate: gate.id, version: v?.label, decision, channel: "app", note: document.getElementById(noteId).value || null });
    toast(decision === "approved" ? `${gate.id} gate approved on ${v?.label}.` : `Changes requested on the ${gate.id} gate.`);
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  };
  return h("div.decide", { id: "decide" },
    h("label.label", { for: noteId }, "Note for the agent (optional)"),
    h("textarea", { id: noteId, placeholder: "What should change, or why you approve" }),
    h("div.btn-row", {},
      button("Approve", { kind: "primary", disabled: blocking.length > 0 || decided, onClick: act("approved"), describedBy: "gate-why" }),
      button("Request changes", { onClick: act("changes_requested"), disabled: decided }),
      h("a.btn", { href: `#/gate/${gate.id}?embed=${document.body.classList.contains("embed") ? "0" : "1"}` },
        document.body.classList.contains("embed") ? "Open the full page" : "Show as the App card")),
    why, result,
    h("p.muted", {}, "If your chat app can't show this card, the agent posts a link to this page in the chat and asks you there. Your reply there counts the same as these buttons."));
}
