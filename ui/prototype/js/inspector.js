// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The object inspector: whatever is selected (a part, an interface, a requirement, a decision), its
// properties, parameters, interfaces, checks, decisions and history. The viewer and the record pages share it.

import { get } from "./api.js";
import { state, select } from "./state.js";
import { h, badge, props, table, empty, errorState, loading, diffRow, fmt } from "./ui.js";

const link = (kind, id) => h("button.btn", { type: "button", onClick: () => select(kind, id) }, id);

/** Every finding in a version's checks that touches a part, through the interface or operation it names. */
export async function findingsFor(pn, version) {
  const [versions, ifs, asm] = await Promise.all([get("versions"), get("interfaces"), get("assembly")]);
  const v = versions.versions.find((x) => x.label === version);
  const ownIfs = new Set(ifs.interfaces.filter((i) => i.from === pn || i.to === pn).map((i) => i.id));
  const ownOps = new Set(asm.operations.filter((o) => o.part === pn).map((o) => o.id));
  const out = [];
  for (const family of v?.checks || []) {
    for (const f of family.findings) {
      const s = f.subject || {};
      if (ownIfs.has(s.interface) || ownOps.has(s.assembly_operation) || s.part === pn) out.push({ family: family.family, ...f });
    }
  }
  return out;
}

async function partView(pn) {
  const body = await get(`parts/${pn}`);
  const p = body.part;
  const findings = await findingsFor(pn, state.version);
  const params = Object.entries(body.params || {});
  return h("div.stack", {},
    h("div", {}, h("span.label", {}, "Part"), h("h3", {}, `${pn} · ${p.title}`)),
    historyJump(body.history),
    props([["Revision", p.rev], ["Material", p.material], ["Process", p.process], ["Finish", p.finish],
      ["Make or buy", p.make_buy], ["Supplier", body.bom?.supplier], ["BOM quantity", body.bom?.qty]]),
    h("h3.label", {}, `Checks on ${state.version}`),
    findings.length
      ? table(["Finding", "Severity", "Outcome"], findings.map((f) => [f.code, badge(f.severity === "major" ? "fail" : "unknown", f.severity), f.outcome]))
      : h("p.muted", {}, "No finding names this part, its interfaces or its operations."),
    h("h3.label", {}, `Interfaces (${body.interfaces.length})`),
    body.interfaces.length
      ? h("div.btn-row", {}, body.interfaces.map((i) => link("interface", i.id)))
      : h("p.muted", {}, "No interface names this part."),
    h("h3.label", {}, `Parameters on the latest version (${params.length})`),
    params.length ? table(["Name", "Value"], params.slice(0, 40).map(([k, v]) => [k, fmt(v)])) : h("p.muted", {}, "This part has no parameters."),
    h("h3.label", {}, `Decisions (${body.decisions.length})`),
    h("div.btn-row", {}, body.decisions.map((d) => link("decision", d))),
    historyHeading(),
    history(body.history),
  );
}

/** The history sits at the end of a long inspector; this button at the top jumps to it. */
const historyJump = (rows) => h("div", {}, h("button.btn", { type: "button", onClick: (e) => {
  const target = e.currentTarget.closest(".stack").querySelector(".insp-history");
  target.scrollIntoView({ block: "start" });
  target.focus({ preventScroll: true });
} }, `History (${rows?.length ?? 0})`));
const historyHeading = () => h("h3.label.insp-history", { tabindex: "-1" }, "History");

/** Per-object history: each version where the object changed, with its field changes. */
export function history(rows) {
  if (!rows?.length) return h("p.muted", {}, "No recorded change.");
  return h("ol.stack", { style: "padding-left: 1rem; margin: 0" }, rows.slice().reverse().map((r) =>
    h("li", {}, h("div.btn-row", {}, h("button.btn", { type: "button", onClick: () => location.hash = `#/viewer?v=${r.version}` }, r.version), badge(r.change)),
      (r.params || r.fields || []).length
        ? table(["Field", "Before", "After"], (r.params || r.fields).slice(0, 8).map((c) => diffRow(c.name || c.path, c.from, c.to)))
        : h("p.muted", {}, r.change === "changed" ? "Model source changed; no parameter changed." : ""))));
}

async function interfaceView(id) {
  const ifs = await get("interfaces");
  const i = ifs.interfaces.find((x) => x.id === id);
  if (!i) return empty("Not in this record", `${id} is not in hw/interfaces.yaml.`);
  let hist = null;
  try { hist = await get(`history/${id}`); } catch { hist = { history: [] }; }
  return h("div.stack", {},
    h("div", {}, h("span.label", {}, "Interface"), h("h3", {}, `${id} · ${i.type}`)),
    historyJump(hist.history),
    h("p", {}, i.description),
    props([["From", link("part", i.from)], ["To", link("part", i.to)], ["Type", i.type]]),
    i.functional ? table(["Functional", "Value"], Object.entries(i.functional).map(([k, v]) => [k, fmt(v)])) : null,
    historyHeading(), history(hist.history));
}

async function requirementView(id) {
  const req = await get("requirements");
  const r = req.requirements.find((x) => x.id === id);
  if (!r) return empty("Not in this record", `${id} is not in hw/requirements.yaml.`);
  const ver = (await get("verification")).rows.filter((x) => x.requirement_id === id);
  return h("div.stack", {},
    h("div", {}, h("span.label", {}, "Requirement"), h("h3", {}, id)),
    h("p", {}, r.text),
    props([["Priority", r.priority], ["Source", r.source], ["Rationale", r.rationale],
      ["Verification", r.verification?.method], ["Risk", r.risk?.level ?? fmt(r.risk)]]),
    ver.length ? table(["Method", "Criteria", "Result"], ver.map((x) => [x.method, x.criteria, x.result])) : null);
}

async function decisionView(id) {
  const d = (await get("decisions")).decisions.find((x) => x.id === id);
  if (!d) return empty("Not in this record", `${id} has no file under hw/decisions.`);
  return h("div.stack", {},
    h("div", {}, h("span.label", {}, "Decision"), h("h3", {}, `${d.id} · ${d.title}`)),
    h("div.btn-row", {}, badge(d.status), d.gate ? badge(d.gate.state, `${d.gate.gate} gate · ${d.gate.state}`) : null),
    props([["Date", d.date], ["Decided by", (d.makers || []).join(", ")], ["File", h("code", {}, d.file)]]),
    h("p", {}, d.summary),
    d.refs.length ? h("div.btn-row", {}, d.refs.filter((r) => r !== d.id).slice(0, 12).map((r) =>
      link(r.startsWith("GHA") ? "part" : r.startsWith("IF") ? "interface" : r.startsWith("REQ") ? "requirement" : "decision", r))) : null);
}

const VIEWS = { part: partView, interface: interfaceView, requirement: requirementView, decision: decisionView };

/** Render the inspector into `host` for the current selection. `idle` builds what shows when nothing is selected. */
export async function renderInspector(host, { idle } = {}) {
  const sel = state.selection;
  if (!sel) {
    const fallback = () => empty("Nothing selected", "Pick a part in the 3D view or the tree, or a row in a record table.");
    const node = idle ? await idle().catch(fallback) : fallback();
    if (!state.selection) host.replaceChildren(node);
    return;
  }
  host.replaceChildren(loading(`Loading ${sel.id}`));
  try {
    const node = await VIEWS[sel.kind](sel.id);
    if (state.selection === sel) host.replaceChildren(node);
  } catch (err) {
    host.replaceChildren(errorState("Couldn't load this object", `${err.message}.`,
      h("button.btn", { type: "button", onClick: () => renderInspector(host) }, "Try again")));
  }
}
