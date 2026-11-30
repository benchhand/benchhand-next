// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// History: any two versions, from and to. The docked viewer draws the compare; this panel shows the part
// and field diff, gate steps between the two, and the drawing and render slider. `obj` filters to one object.

import { get, diff, DIFF_PAIRS } from "../api.js";
import { state, set } from "../state.js";
import { h, fill, badge, table, empty, diffRow, beforeAfter, ref } from "../ui.js";
import { pairChanges } from "../dock.js";
import { history } from "../drawer.js";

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
    h("label.label", { for: "h-from" }, "From"), pick("h-from", from, (x) => go({ from: x })),
    h("label.label", { for: "h-to" }, "To"), pick("h-to", to, (x) => go({ to: x })),
    h("button.btn", { type: "button", onClick: () => go({ from: to, to: from }) }, "Swap"),
    obj ? h("span.btn-row", {}, h("span.label", {}, "Only"), ref(obj), h("button.btn", { type: "button", onClick: () => go({ obj: "" }) }, "Show all")) : null);
  fill(main, h("div.stage-head", {}, h("span.label", {}, "History"), h("h1", {}, `${from} → ${to}`)), picker,
    obj ? await objectHistory(obj, from, to, list) : await pairBody(from, to, list, flow));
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
    h("p.btn-row", {}, badge("added", `${count("added")} added`), badge("removed", `${count("removed")} removed`), badge("changed", `${count("changed")} changed`),
      !fv.glb || !tv.glb ? h("span.muted", {}, `3D compare needs a model on both: ${list.filter((v) => v.glb).map((v) => v.label).join(", ")}.`) : null),
    section("Parts", d ? partTable(d) : partSet(changes, from, to)),
    d ? section("Record fields", h("div.stack", {}, d.record.filter((r) => r.count).map((r) => h("details", { open: r.count < 12 ? true : null },
      h("summary", {}, h("code", {}, r.file), ` · ${r.count} field${r.count === 1 ? "" : "s"}`),
      table(["Field", "Before", "After"], r.changes.map((c) => diffRow(c.path, c.from, c.to))))))) : null,
    section("Gate steps between them", between.length ? table(["Gate", "Step", "Version", "Decision"], between.map((x) =>
      [ref(`gate:${x.gate}:${x.i}`, x.gate.replace("_", " ")), badge(x.state), x.version, ref(x.decision)])) : empty("No gate step", `No gate moved between ${from} and ${to}.`)),
    section("Checks", table(["Check", from, to], [...new Set([...fv.checks, ...tv.checks].map((c) => c.family))].map((f) =>
      [f, check(fv, f), check(tv, f)]))),
    section("Drawing and render", media(from, to)));
}
const partSet = (changes, from, to) => (changes.size ? table(["Part", "Change"], [...changes].map(([pn, c]) => [ref(pn), badge(c)]))
  : empty("No part changed", `${from} and ${to} carry the same parts.`));
const inRange = (label, a, b) => { const n = Number(label.slice(1)); return n > Math.min(a, b) && n <= Math.max(a, b); };
const check = (v, f) => { const c = v.checks.find((x) => x.family === f); return c ? badge(c.result) : "—"; };
const section = (title, body) => h("section.sub", {}, h("h2.label", {}, title), body);

function partTable(d) {
  if (!d.parts.length) return empty("No part changed", "Both versions carry the same part models.");
  return h("ul.changes", {}, d.parts.map((p) => h("li", {}, p.params.length
    ? h("details", { open: d.parts.length < 6 ? true : null }, h("summary", {}, ref(p.PN), " ", badge(p.change), ` ${p.params.length} field${p.params.length === 1 ? "" : "s"}`),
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
    return empty(`No ${kind} pair`, `${kind[0].toUpperCase()}${kind.slice(1)}s exist for ${have.join(" and ")}. Pick those two to slide between them.`);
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
