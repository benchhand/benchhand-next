// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// Facts derived from the record: where the design stands, what blocks the next milestone, what changed between
// two versions and which parts a check's findings concern. Pure functions over API bodies; no strings of their own
// except record values.

import { get, diff, DIFF_PAIRS } from "./api.js";

export async function loadRecord() {
  const [versions, flow, phases, partsIndex, assembly, project] = await Promise.all([
    get("versions"), get("flow"), get("mock/phases"), get("parts/index"), get("assembly"), get("project")]);
  return { versions: versions.versions, latest: versions.latest, flow, phases, parts: partsIndex.parts, assembly, project };
}

const gateById = (flow, id) => flow.gates.find((g) => g.id === id);
const lastApproval = (gate) => [...(gate?.history ?? [])].reverse().find((h) => h.state === "approved");
/** A decision title without its gate prefix: "VARIANT gate: D shaft-root swivel" -> "D shaft-root swivel". */
const choiceOf = (title) => title.replace(/^[A-Z_ ]+gate:\s*/, "");

/** A phase's place against the current phase. */
function phaseState(p, i, currentIndex) {
  if (p.optional && !p.enabled) return "off";
  if (i < currentIndex) return "done";
  return i === currentIndex ? "current" : "notReached";
}

/** The owner commitment a decision records, when the record names its basis items as changed since
 * (`flow.commitments[].invalidations`, record product 1.2.0). A legacy record has no commitments, so it has none. */
export function invalidatedBy(rec, decision) {
  const c = (rec.flow.commitments ?? []).filter((x) => x.decision === decision && x.invalidations?.length).at(-1);
  if (!c) return null;
  return { version: c.version, observed: c.invalidations.at(-1).observed_on,
    changed: [...new Set(c.invalidations.flatMap((i) => i.changed))] };
}

/** What a gate committed: an approval, the chosen concept, or a commitment whose basis the record says changed. */
function commitOf(rec, g) {
  const a = lastApproval(g);
  if (!a) return null;
  const stale = invalidatedBy(rec, a.decision);
  const base = { gate: g.id, decision: a.decision, version: a.version, stale };
  if (g.id === "variant") return { ...base, kind: "chosen", title: choiceOf(a.title) };
  if ((rec.flow.milestones ?? []).includes(g.id) || stale) return { ...base, kind: "approved" };
  return null;
}

/** The five phases with their state and what each committed, from flow.json and the proposed phase fields. */
export function phaseSummary(rec) {
  const { flow } = rec;
  const currentIndex = flow.phases.findIndex((p) => p.stages.includes(flow.stage));
  return flow.phases.map((p, i) => ({
    id: p.id,
    state: phaseState(p, i, currentIndex),
    commits: flow.gates.filter((g) => p.stages.includes(g.stage)).map((g) => commitOf(rec, g)).filter(Boolean),
  }));
}

/** Assembly-access findings in the groups the owner reads: blocked paths, missing tool envelopes, unproven paths. */
export function findingGroups(check) {
  const groups = { blocked: [], tool: [], unproven: [], other: [] };
  for (const f of check.findings ?? []) {
    const op = f.subject?.assembly_operation ?? f.subject?.part ?? f.id;
    const segments = f.uncertainty?.match(/(\d+) segment/)?.[1] ?? null;
    if (f.code === "assembly.part_path_blocked") groups.blocked.push({ op, finding: f });
    else if (f.code === "assembly.access_unknown" && /is a name only/.test(f.uncertainty ?? "")) groups.tool.push({ op, finding: f });
    else if (f.code === "assembly.access_unknown") groups.unproven.push({ op, finding: f, segments });
    else groups.other.push({ op, finding: f });
  }
  return groups;
}

/** The next open milestone and the failed checks on a version that block it. */
export function blockerFor(rec, version) {
  const milestone = (rec.flow.milestones ?? []).map((id) => gateById(rec.flow, id)).find((g) => g && g.state !== "approved");
  const failed = version.checks.filter((c) => c.result === "fail");
  return { milestone: milestone?.id ?? null, failed: failed.map((c) => ({ family: c.family, groups: findingGroups(c) })) };
}

export const withModel = (rec) => rec.versions.filter((v) => v.glb);
export const byLabel = (rec, label) => rec.versions.find((v) => v.label === label);

/** The version a compare defaults to: the closest earlier version that has a model. */
export function previousModel(rec, v) {
  return withModel(rec).filter((x) => x.number < v.number).at(-1) ?? null;
}
export function nearestModel(rec, v) {
  const models = withModel(rec);
  if (!models.length) return null;
  return models.reduce((a, b) => (Math.abs(b.number - v.number) < Math.abs(a.number - v.number) ? b : a));
}

const FLIP = { added: "removed", removed: "added", changed: "changed" };

/** Changes from `from` to `to`: the recorded diff when the pair has one, else the recorded part lists. */
export async function changesBetween(from, to) {
  const pair = DIFF_PAIRS.find(([a, b]) => (a === from.label && b === to.label) || (a === to.label && b === from.label));
  if (pair) {
    const d = await diff(pair[0], pair[1]);
    const flip = pair[0] !== from.label;
    const parts = d.parts.map((p) => ({
      pn: p.PN, change: flip ? FLIP[p.change] : p.change,
      params: (p.params ?? []).map((x) => (flip ? { name: x.name, from: x.to, to: x.from } : x)),
    }));
    const records = d.record.filter((r) => r.count > 0).flatMap((r) => r.changes.map((c) => ({
      file: r.file, path: c.path, from: flip ? c.to : c.from, to: flip ? c.from : c.to })));
    return { recorded: true, parts, records };
  }
  const a = new Set(from.parts);
  const b = new Set(to.parts);
  const parts = [...[...b].filter((pn) => !a.has(pn)).map((pn) => ({ pn, change: "added", params: [] })),
    ...[...a].filter((pn) => !b.has(pn)).map((pn) => ({ pn, change: "removed", params: [] }))];
  return { recorded: false, parts, records: [] };
}

/** Assembly operation id -> part number, resolving `@occurrence` references. */
export function operationParts(assembly) {
  const occ = new Map(assembly.occurrences.map((o) => [o.id, o.PN]));
  return new Map(assembly.operations.map((o) => [o.id, o.part?.startsWith("@") ? occ.get(o.part.slice(1)) ?? o.part : o.part]));
}

/** Part number -> worst finding outcome on a version: "fail" or "warn" (not verified). */
export function findingMarks(rec, version) {
  const opPart = operationParts(rec.assembly);
  const out = new Map();
  for (const c of version.checks) {
    for (const f of c.findings ?? []) {
      const pn = opPart.get(f.subject?.assembly_operation) ?? f.subject?.part;
      if (!pn) continue;
      if (f.outcome === "fail") out.set(pn, "fail");
      else if (!out.has(pn)) out.set(pn, "warn");
    }
  }
  return out;
}

/** Customer equipment, drawn for fit and ghosted on the model. */
export const referenceParts = (rec) => new Set(rec.assembly.subassemblies.filter((s) => s.id === "customer-equipment").flatMap((s) => s.parts));

/** The worst check result on a version, for its timeline step. */
export function worstResult(version) {
  const r = version.checks.map((c) => c.result);
  if (!r.length) return "nodata";
  if (r.includes("fail")) return "fail";
  if (r.includes("unknown")) return "warn";
  return "pass";
}
