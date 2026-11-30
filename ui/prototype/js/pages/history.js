// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// History: any two versions, from and to. The docked viewer draws the compare; this panel shows the part
// and field diff, gate steps between the two, and the drawing and render slider. `obj` filters to one object.

import { get, diff, DIFF_PAIRS } from "../api.js";
import { state, set } from "../state.js";
import { h, fill, badge, table, diffRow, beforeAfter, ref } from "../ui.js";
import { pairChanges } from "../dock.js";
import { history } from "../drawer.js";
import { stageTitle } from "../gates.js";

export async function historyPage(main, params) {
  const [versions, flow] = await Promise.all([get("versions"), get("flow")]);
  const list = versions.versions;
  const labels = list.map((v) => v.label);
  const to = labels.includes(params.get("to")) ? params.get("to") : state.version;
  // From defaults to the version just before To; the top-bar picker is To.
  const earlier = list.filter((v) => v.number < list.find((x) => x.label === to).number);
  const from = labels.includes(params.get("from")) ? params.get("from") : (earlier.at(-1) ?? list[0]).label;
  const obj = params.get("obj") || "";
  if (state.version !== to || state.compare !== from) set({ version: to, compare: from });
  const go = (patch) => {
    const q = new URLSearchParams({ from, to, ...(obj ? { obj } : {}), ...patch });
    if (!q.get("obj")) q.delete("obj");
    location.hash = `#/history?${q}`;
  };
  const pick = (id, value, onChange) => h("select", { id, onChange: (e) => onChange(e.target.value) },
    list.slice().reverse().map((v) => h("option", { value: v.label, selected: v.label === value ? true : null }, `${v.label}${v.glb ? " · 3D" : ""}${v.sealed ? " · sealed" : ""}`)));
  const picker = h("div.btn-row.version-pair", { role: "group", "aria-label": "Versions to compare" },
    h("label", { for: "h-from" }, "From"), pick("h-from", from, (x) => go({ from: x })),
    h("label", { for: "h-to" }, "To"), pick("h-to", to, (x) => go({ to: x })),
    h("button.btn", { type: "button", onClick: () => go({ from: to, to: from }) }, "Swap"),
    obj ? h("span.btn-row", {}, h("span.label", {}, "Only"), ref(obj), h("button.btn", { type: "button", onClick: () => go({ obj: "" }) }, "Show all")) : null);
  fill(main, h("header.page-head", {}, h("p.meta", {}, "History"), h("h1", {}, `Compare ${from} and ${to}`)), timeline(list, flow, from, to), picker,
    obj ? await objectHistory(obj, from, to, list) : await pairBody(from, to, list, flow), stageList(flow));
}

/** The engine's stages, each linked to its page, under the phase that groups it. The rail shows phases only. */
function stageList(flow) {
  const phaseOf = (sid) => flow.phases?.find((p) => p.stages.includes(sid))?.title ?? "";
  return h("details.sub", {}, h("summary", {}, `Stages (${flow.stages.length})`),
    table(["Stage", "Phase"], flow.stages.map((s) => [h("a", { href: `#/stage/${s.id}` }, s.title, s.id === flow.stage ? " · current" : ""), phaseOf(s.id)])));
}

/** The last ten versions as chips: a chip makes that version To, and the chip before it From. */
function timeline(list, flow, from, to) {
  const recent = list.slice(-10);
  const events = new Map(flow.gates.flatMap((g) => g.history.filter((x) => x.version).map((x) => [x.version, x.decision])));
  return h("nav", { "aria-label": "Versions" }, h("ol.chips", {}, recent.map((v) => {
    const prev = list[list.indexOf(v) - 1] ?? v;
    const failed = v.checks.some((c) => c.result === "fail");
    const mark = v.label === to ? "to" : v.label === from ? "from" : null;
    return h("li", {}, h("a.chip-link", { href: `#/history?from=${prev.label}&to=${v.label}`, "aria-current": v.label === to ? "true" : null, "data-mark": mark },
      h("span.chip-label", {}, v.label, mark ? h("span.visually-hidden", {}, mark === "to" ? ", compared version" : ", base version") : null),
      h("span.chip-tags", {}, !v.checks.length ? "No checks" : failed ? "Check failed" : "Checks passed", events.has(v.label) ? ` · ${events.get(v.label)}` : "", v.glb ? " · 3D" : "")));
  })));
}

async function pairBody(from, to, list, flow) {
  const pair = DIFF_PAIRS.find(([a, b]) => a === from && b === to);
  const changes = await pairChanges(from, to);
  const d = pair ? await diff(from, to) : null;
  const count = (c) => [...changes.values()].filter((x) => x === c).length;
  const fv = list.find((v) => v.label === from);
  const tv = list.find((v) => v.label === to);
  const between = flow.gates.flatMap((g) => g.history.map((x, i) => ({ gate: g.id, i, ...x })))
    .filter((x) => x.version && inRange(x.version, fv.number, tv.number));
  return h("div.stack", {},
    DIFF_PAIRS.some(([a, b]) => (a === from && b === to) || (a === to && b === from)) ? null : h("p.notice", {}, `No recorded diff between ${from} and ${to}. Recorded diffs: ${DIFF_PAIRS.map((x) => x.join("–")).join(", ")}. The part list below compares each version's recorded parts.`),
    h("p.btn-row", {}, badge("added", `${count("added")} added`), badge("removed", `${count("removed")} removed`), badge("changed", `${count("changed")} changed`),
      !fv.glb || !tv.glb ? h("span.muted", {}, `No model for ${[fv, tv].filter((v) => !v.glb).map((v) => v.label).join(" or ")}. Models: ${list.filter((v) => v.glb).map((v) => v.label).join(", ")}.`) : null),
    section(`Changed parts (${changes.size})`, d ? partTable(d) : partSet(changes)),
    d ? section("Record fields", h("div.stack", {}, d.record.filter((r) => r.count).map((r) => h("details", { open: r.count < 12 ? true : null },
      h("summary", {}, h("code", {}, r.file), ` · ${r.count} field${r.count === 1 ? "" : "s"}`),
      table(["Field", "Before", "After"], r.changes.map((c) => diffRow(c.path, c.from, c.to))))))) : null,
    section("Gate changes", between.length ? table(["Review", "Step", "Decision"], between.map((x) =>
      [h("a", { href: `#/stage/${flow.gates.find((g) => g.id === x.gate).stage}` }, stageTitle(flow, flow.gates.find((g) => g.id === x.gate).stage)), `${STEP[x.state] ?? x.state} · ${x.version}`, ref(x.decision)])) : h("p", {}, "No gate changes.")),
    section("Checks", table(["Check", from, to], [...new Set([...fv.checks, ...tv.checks].map((c) => c.family))].map((f) =>
      [f, check(fv, f), check(tv, f)]))),
    section("Drawing and render", media(from, to)));
}
const STEP = { provisional: "Quick checks passed", full_passed: "Full check passed", approved: "Approved", void: "Withdrawn" };
const partSet = (changes) => (changes.size ? table(["Part", "Change"], [...changes].map(([pn, c]) => [ref(pn), badge(c)]))
  : h("p", {}, "No part changes."));
const inRange = (label, a, b) => { const n = Number(label.slice(1)); return n > Math.min(a, b) && n <= Math.max(a, b); };
const check = (v, f) => { const c = v.checks.find((x) => x.family === f); return c ? badge(c.result) : "—"; };
const section = (title, body) => h("section.sub", {}, h("h2", {}, title), body);

function partTable(d) {
  if (!d.parts.length) return h("p", {}, "No part changes.");
  return h("ul.changes", {}, d.parts.map((p) => h("li", {}, p.params.length
    ? h("details", { open: d.parts.length < 6 ? true : null }, h("summary", {}, ref(p.PN), " ", badge(p.change), ` ${p.params.length} changed field${p.params.length === 1 ? "" : "s"}`),
      table(["Field", "Before", "After"], p.params.map((x) => diffRow(x.name, x.from, x.to))))
    : h("div.btn-row", {}, ref(p.PN), badge(p.change), p.change === "changed" ? h("span.muted", {}, "model source only") : null))));
}

const DRAWINGS = ["v29", "v36"];
const RENDERS = ["v4", "v10"];
function media(from, to) {
  const panel = (kind, have, src) => {
    const a = have.includes(from) ? from : null;
    const b = have.includes(to) ? to : null;
    if (a && b) return beforeAfter(src(a), src(b), [a, b]);
    return h("p", {}, `No ${kind} for both versions. ${kind[0].toUpperCase()}${kind.slice(1)}s: ${have.join(", ")}.`);
  };
  return h("div.grid.two", {}, panel("drawing", DRAWINGS, (v) => `data/drawings/${v}/GHA-0001-1.png`), panel("render", RENDERS, (v) => `data/renders/${v}/iso.png`));
}

/** Per-object history, limited to the versions between from and to. */
async function objectHistory(obj, from, to, list) {
  const n = (l) => list.find((v) => v.label === l).number;
  let rows = [];
  if (obj.startsWith("GHA-")) rows = (await get(`parts/${obj}`)).history ?? [];
  else if (obj.startsWith("IF-")) rows = await get(`history/${obj}`).then((x) => x.history).catch(() => []);
  const within = rows.filter((r) => inRange(r.version, n(from) - 1, n(to)));
  return section(`${obj}: ${within.length} of ${rows.length} changes in range`, history(within));
}
