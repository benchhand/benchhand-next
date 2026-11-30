// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// Checks: one row per check on the selected version, with its kind, status and key numbers. The kinds the page
// knows always show, so a check that never ran reads "No result". A row opens the check's findings.

import { get } from "../api.js";
import { state } from "../state.js";
import { h, fill, status, table, ref } from "../ui.js";
import { failureGroups } from "../gates.js";

/** The check kinds and their key numbers. `family` is the record's check family. */
const KINDS = [
  { family: "fea", title: "Load simulation (FEA)", always: true, metrics: () => ["Max stress: no result", "Safety factor: no result"] },
  { family: "sweep", title: "Motion sweep", always: true, metrics: () => ["Minimum clearance: no result"] },
  { family: "assembly-access", title: "Assembly access", metrics: (c) => [counts(c), ...failureGroups(c).map((g) => g.text)] },
  { family: "cad", title: "CAD validity", metrics: (c, m) => [counts(c), kernelValid(m)] },
  { family: "process", title: "Manufacturability", metrics: (c) => [counts(c)] },
  { family: "stop-reaction", title: "Stop reaction", metrics: (c) => [counts(c)] },
];
const RESULT = { pass: ["met", "Passed"], fail: ["failing", "Failed"], unknown: ["waiting", "Not verified"] };
const OUTCOME_WORDS = [["fail", "failed"], ["unknown", "not verified"], ["pass", "passed"], ["not_applicable", "not applicable"]];

/** "2 failed · 6 not verified · 74 passed · 11 not applicable, of 93 expected" from the check's outcome counts. */
function counts(c) {
  const n = c.outcome_counts ?? {};
  const parts = OUTCOME_WORDS.filter(([k]) => n[k]).map(([k, w]) => `${n[k]} ${w}`);
  return parts.length ? `${parts.join(" · ")}, of ${c.expected ?? c.outcomes} expected` : "Outcomes: no result";
}

/** How many made parts the CAD kernel reports valid, from the version's manufacturing state. */
function kernelValid(m) {
  const made = Object.values(m?.parts ?? {}).filter((p) => p.print);
  if (!made.length) return "Kernel validity: no result";
  return `Kernel valid: ${made.filter((p) => p.print.kernel_valid).length} of ${made.length} made parts`;
}

/** A check's key numbers; a kind that never ran shows its numbers as "no result". */
const numbers = (k, c, m) => (c || k.always ? k.metrics(c, m) : ["No result"]);

export async function checksPage(main) {
  const versions = (await get("versions")).versions;
  const v = versions.find((x) => x.label === state.version);
  const m = await get(`metrics/${v.label}`).catch(() => null);
  const known = KINDS.map((k) => k.family);
  const rows = [...KINDS, ...v.checks.filter((c) => !known.includes(c.family)).map((c) => ({ family: c.family, title: c.family, metrics: (x) => [counts(x)] }))]
    .map((k) => ({ k, c: v.checks.find((x) => x.family === k.family) }));
  fill(main, h("header.page-head", {}, h("p.meta", {}, `Checks · ${v.label}`), h("h1", {}, `${v.checks.length} checks run`)),
    table(["Check", "Status", "Key numbers", "Findings"], rows.map(({ k, c }) => [
      c ? ref(`check:${c.family}`, k.title) : k.title,
      c ? status(...(RESULT[c.result] ?? ["waiting", c.result])) : status("not_run", "No result"),
      h("ul.metric-list", {}, numbers(k, c, m).map((t) => h("li", {}, t))),
      c ? String(c.findings.length) : "No result",
    ]), { num: [3], caption: `Checks on ${v.label}` }));
}
