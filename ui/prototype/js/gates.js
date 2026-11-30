// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// Gate state as plain facts: a stand-in for the proposed GET /api/gates/<id>?version= (HANDOVER.md, "Proposed
// preview-host API"). The host would evaluate the configured rules. Here each rule maps to one plain requirement,
// and only the evidence the mock record holds is evaluated: the version's checks and the gate's recorded steps.
// Everything else reads "Waiting". The page states what holds and what blocks; it asks nothing and submits nothing.

/** Rule pattern → requirement id, label, who can unblock it, and the full wording where the label shortens it. */
const RULES = [
  [/full_check\.sweep\.unproved/, "sweep", "Evidence for motion between tested positions", "Agent, or a decision",
    "Evidence for every range between tested positions, or a decision accepting the unverified ranges on this version."],
  [/c\.kind == "joint_sweep"/, "joint_sweep", "Passing joint movement test", "Agent", "At least one joint sweep passes."],
  [/c\.kind == "fea"/, "fea", "Passing load simulations", "Agent", "Every load simulation passes."],
  [/full_check\.status/, "full", "Full check", "Agent"],
  [/fast_checks/, "fast", "Quick checks", "Agent"],
  [/drawings\.all/, "drawings", "Published drawings", "Agent"],
  [/light_review\.mechanical/, "reviews", "Mechanical and manufacturing reviews returned", "Agent"],
  [/light_review\.findings/, "major", "Major review findings resolved", "Agent"],
  [/prev_human_gate/, "previous", "Previous gate approved", "Owner"],
  [/provisional\.id in answer\.cites/, "cite", "Approval names this version’s quick-check decision", "Agent"],
  [/answer\.approved/, "answer", "Approval recorded", "Owner"],
  [/selection\.decision/, "selection", "Recorded approach decision", "Agent"],
  [/concept\.handoff/, "handoff", "Concept ready for layout", "Agent"],
  [/gates\.filter/, "all_gates", "Every three-step gate approved", "Owner"],
  [/made_parts/, "outputs", "Manufacturing files for each made part", "Agent"],
  [/frozen\.present/, "frozen", "Frozen design version", "Agent"],
];
const UNKNOWN_RULE = ["unknown", "Requirement not described in the record", "Agent"];

/** The gate's requirements, one per distinct rule, in rule order. The full check repeats at the approval step;
 * it is the same result, so it appears once. Conditional requirements (proposed) follow. */
function requirementsOf(gate) {
  const seen = new Set();
  const out = [];
  for (const rule of Object.values(gate.requires || {}).flat()) {
    const [, id, label, who, full] = RULES.find(([re]) => re.test(rule)) ?? [null, ...UNKNOWN_RULE];
    if (seen.has(id)) continue;
    seen.add(id);
    out.push({ id, label, who, full: full ?? null });
  }
  for (const c of gate.conditional || []) out.push({ id: c.id, label: c.label, who: "Agent", full: c.when, conditional: true });
  return out;
}

const stageIndex = (flow, id) => flow.stages.find((s) => s.id === id)?.index ?? 0;
export const stageTitle = (flow, id) => flow.stages.find((s) => s.id === id)?.title ?? id;
const byStage = (flow) => flow.gates.slice().sort((a, b) => stageIndex(flow, a.stage) - stageIndex(flow, b.stage));
const previousGate = (gate, flow) => byStage(flow).filter((g) => stageIndex(flow, g.stage) < stageIndex(flow, gate.stage)).at(-1);
const approvedStep = (gate) => gate.history.filter((x) => x.state === "approved").at(-1) ?? null;
const lastProvisional = (gate) => gate.history.filter((x) => x.state === "provisional").at(-1) ?? null;
export const at = (step) => [step.version, step.decision].filter(Boolean).join(" · ");

/** The access findings of a failed check, grouped by what is wrong. */
export function failureGroups(check) {
  const blocked = check.findings.filter((f) => f.code === "assembly.part_path_blocked");
  const unverified = check.findings.filter((f) => f.code === "assembly.access_unknown");
  const other = check.findings.filter((f) => !blocked.includes(f) && !unverified.includes(f));
  const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
  return [
    blocked.length ? { kind: "blocked", text: plural(blocked.length, "insertion path blocked", "insertion paths blocked"), findings: blocked } : null,
    unverified.length ? { kind: "unverified", text: plural(unverified.length, "tool path not verified", "tool paths not verified"), findings: unverified } : null,
    other.length ? { kind: "other", text: plural(other.length, "other finding", "other findings"), findings: other } : null,
  ].filter(Boolean);
}

/**
 * The state of one gate on one version.
 * state: approved | reopened | not_reached | blocked | met (requirements met, no approval recorded)
 * Each requirement: {id, label, who, full, status: met | failing | waiting | not_reached | conditional, text}.
 */
export function gateReview(gate, flow, version) {
  const base = { gate, stage: stageTitle(flow, gate.stage), version: version.label, approved: approvedStep(gate), lastQuick: lastProvisional(gate), failed: [], requirements: requirementsOf(gate) };
  const last = gate.history.at(-1);
  if (last?.state === "approved") return { ...base, state: "approved", headline: `Approved${base.approved.version ? ` · ${base.approved.version}` : ""}` };
  if (last?.state === "void") return { ...base, state: "reopened", headline: "Reopened" };
  if (stageIndex(flow, gate.stage) > stageIndex(flow, flow.stage)) {
    return { ...base, state: "not_reached", headline: "Not reached", requirements: base.requirements.map((r) => ({ ...r, status: r.conditional ? "conditional" : "not_reached", text: r.conditional ? "Only if called for" : "Not reached" })) };
  }
  return evaluate(base, gate, flow, version);
}

function evidence(gate, flow, version) {
  const failed = version.checks.filter((c) => c.result === "fail");
  const quickHere = gate.history.find((x) => x.state === "provisional" && x.version === version.label);
  const previous = previousGate(gate, flow);
  const previousApproved = previous ? approvedStep(previous) : null;
  let full = ["met", `Passed · ${version.label}`];
  if (!version.checks.length) full = ["waiting", "Waiting — no result recorded"];
  else if (failed.length) full = ["failing", `Failing — ${failed.map((c) => `${c.family} · ${c.findings.length} findings`).join("; ")}`];
  let prev = ["met", "No earlier gate"];
  if (previous) prev = previousApproved ? ["met", `Met · ${at(previousApproved)}`] : ["waiting", `Waiting — ${stageTitle(flow, previous.stage)} not approved`];
  return { failed, status: { fast: quickHere ? ["met", `Passed · ${at(quickHere)}`] : ["waiting", "Waiting — no gate result"], full, previous: prev } };
}

function evaluate(base, gate, flow, version) {
  const { failed, status } = evidence(gate, flow, version);
  const requirements = base.requirements.map((r) => {
    if (r.conditional) return { ...r, status: "conditional", text: "Only if called for" };
    if (r.id === "answer") return { ...r, status: "waiting", text: "No approval recorded" };
    const [s, text] = status[r.id] ?? ["waiting", r.id === "drawings" || r.id === "sweep" ? "Waiting — not verified" : "Waiting"];
    return { ...r, status: s, text };
  });
  const open = requirements.filter((r) => !["met", "conditional"].includes(r.status) && r.id !== "answer");
  const headline = open.length ? (failed.length ? "Blocked: full check fails" : "Blocked") : "Requirements met; no approval recorded";
  return { ...base, failed, requirements, state: open.length ? "blocked" : "met", headline };
}

const STEP_TEXT = { approved: null, not_reached: ["not_reached", "Not reached"], reopened: ["reopened", "Reopened"], met: ["waiting", "No approval recorded"], blocked: ["blocked", "Blocked"] };

/** The three steps of a staged gate, or the one step of a single-approval gate, each with a short result. */
export function steps(review) {
  const { gate, requirements: req } = review;
  const approval = review.state === "approved" ? ["met", `Approved · ${at(review.approved)}`] : STEP_TEXT[review.state];
  const last = { label: "Approval", status: approval[0], text: approval[1] };
  if (gate.kind !== "provisional+full+human") return [last];
  if (review.state === "approved") {
    return [
      { label: "Quick checks", status: review.lastQuick ? "met" : "not_run", text: review.lastQuick ? `Passed · ${at(review.lastQuick)}` : "No result recorded" },
      { label: "Full check", status: "met", text: `Passed · ${review.approved.version}` },
      last,
    ];
  }
  const quick = req.find((r) => r.id === "fast");
  const full = req.find((r) => r.id === "full");
  let quickText = quick?.text ?? "Not run";
  if (quick?.status !== "met" && review.lastQuick && review.state !== "not_reached") quickText = `Last recorded on ${review.lastQuick.version}`;
  return [
    { label: "Quick checks", status: quick?.status ?? "not_run", text: quickText },
    { label: "Full check", status: full?.status ?? "not_run", text: full?.status === "failing" ? `Failed · ${review.version}` : full?.text ?? "Not run" },
    last,
  ];
}

/** One line for the stage rail: where work is and what has been decided. */
export function railStatus(stage, flow, version) {
  const gate = flow.gates.find((g) => g.stage === stage.id);
  const current = stageIndex(flow, flow.stage);
  if (gate) {
    const review = gateReview(gate, flow, version);
    if (review.state === "blocked" && review.failed.length) return { status: "failing", text: `Full check failed · ${version.label}` };
    const map = { approved: "met", met: "waiting", blocked: "blocked", reopened: "reopened", not_reached: "not_reached" };
    return { status: map[review.state], text: review.state === "met" ? "No approval recorded" : review.headline };
  }
  if (stage.index < current) return { status: "met", text: "Completed" };
  if (stage.index === current) return { status: "waiting", text: "Current stage" };
  return { status: "not_reached", text: "Not reached" };
}

/** The project in three facts: the current stage, the last commitment, and what blocks the next milestone.
 * Milestones are the four commitments, by gate id, from GET /api/flow `milestones` (proposed). */
export function projectStatus(flow, version) {
  const milestones = flow.milestones ?? flow.gates.map((g) => g.id);
  const gates = byStage(flow).filter((g) => milestones.includes(g.id));
  const committed = byStage(flow).filter((g) => approvedStep(g)).at(-1);
  const next = gates.find((g) => !approvedStep(g));
  const failed = version.checks.filter((c) => c.result === "fail");
  let blocker = null;
  if (next && failed.length) blocker = `${failed.map((c) => c.family).join(", ")} fails on ${version.label}`;
  else if (next) blocker = "earlier gates not approved";
  return {
    current: stageTitle(flow, flow.stage),
    committed: committed ? { stage: stageTitle(flow, committed.stage), step: approvedStep(committed) } : null,
    next: next ? { stage: stageTitle(flow, next.stage), blocker } : null,
  };
}
