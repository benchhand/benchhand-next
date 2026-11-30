// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The record inspector, compare, versions, concepts, gallery and the event log.

import { get, diff, DIFF_PAIRS, onEvent } from "../api.js";
import { select, isSelected, subscribe } from "../state.js";
import { renderInspector } from "../inspector.js";
import { h, badge, panel, table, tabs, empty, props, diffRow, beforeAfter, fmt, mockBadge } from "../ui.js";

let unsub = [];
const clear = () => { for (const u of unsub) u(); unsub = []; };

function withInspector(main, title, lead, content) {
  const inspector = h("div");
  main.replaceChildren(h("div.page-head", {}, h("h1", {}, title), h("p", {}, lead)),
    h("div.grid", { style: "grid-template-columns: minmax(0, 2fr) minmax(16rem, 1fr); align-items: start" },
      content, h("section.panel", { "aria-labelledby": "insp-h" }, h("header", {}, h("h2.label", { id: "insp-h" }, "Inspector")),
        h("div.content", { "aria-live": "polite" }, inspector))));
  renderInspector(inspector);
  unsub.push(subscribe((s, patch) => {
    if (!("selection" in patch)) return;
    for (const tr of main.querySelectorAll("tr[data-sel]")) tr.setAttribute("aria-selected", String(tr.dataset.sel === `${s.selection?.kind}:${s.selection?.id}`));
    renderInspector(inspector);
  }));
}

/** A table whose rows select an object in the shared selection. */
function selTable(headers, items, kind, cells) {
  const t = table(headers, items.map(cells), { onRow: (i) => select(kind, items[i].id ?? items[i].PN), selected: (i) => isSelected(kind, items[i].id ?? items[i].PN) });
  t.querySelectorAll("tbody tr").forEach((tr, i) => { tr.dataset.sel = `${kind}:${items[i].id ?? items[i].PN}`; });
  return t;
}

export async function recordPage(main, tab, params) {
  clear();
  const [project, req, ifs, bom, ver, dec, versions, analysis] = await Promise.all([get("project"), get("requirements"), get("interfaces"),
    get("bom"), get("verification"), get("decisions"), get("versions"), get("analysis")]);
  if (params.get("id")) select("decision", params.get("id"));
  const latest = versions.versions.find((v) => v.label === versions.latest);
  const uc = project.use_case || {};
  const list = [
    { id: "usecase", label: "Use case", render: () => h("div.stack", {}, props([["Status", badge(uc.status === "confirmed" ? "approved" : "provisional", uc.status)], ["Decision", uc.decision],
      ["Service class", fmt(uc.service_class?.class ?? uc.service_class)], ["Purpose", fmt(uc.purpose?.summary ?? uc.purpose)], ["Users", fmt(uc.users?.summary ?? uc.users)],
      ["Environment", fmt(uc.environment?.summary ?? uc.environment)], ["Loads", `${(uc.loads || []).length} load cases`]])) },
    { id: "requirements", label: `Requirements (${req.requirements.length})`, render: () => selTable(["ID", "Requirement", "Priority", "Verification"], req.requirements, "requirement",
      (r) => [r.id, r.text, r.priority, r.verification?.method ?? ""]) },
    { id: "questions", label: `Open questions (${req.open_questions.filter((q) => q.status !== "resolved").length})`, render: () => table(["ID", "Question", "Status", "Material"],
      req.open_questions.map((q) => [q.id, q.question, badge(q.status === "resolved" ? "approved" : "open", q.status), q.material_to_choice ? "yes" : "no"])) },
    { id: "assumptions", label: `Assumptions (${req.assumptions.length})`, render: () => table(["ID", "Assumption", "Status", "Owner"], req.assumptions.map((a) => [a.id, a.text, a.status, a.owner])) },
    { id: "interfaces", label: `Interfaces (${ifs.interfaces.length})`, render: () => selTable(["ID", "From", "To", "Type", "Description"], ifs.interfaces, "interface",
      (i) => [i.id, i.from, i.to, i.type, i.description]) },
    { id: "bom", label: `BOM (${bom.rows.length})`, render: () => selTable(["PN", "Qty", "Title", "Material", "Process", "Make or buy"], bom.rows, "part",
      (r) => [r.PN, r.qty, r.title, r.material, r.process, r.make_buy]) },
    { id: "verification", label: "Verification", render: () => table(["Requirement", "Method", "Criteria", "Result"], ver.rows.map((r) => [r.requirement_id, r.method, r.criteria, r.result])) },
    { id: "decisions", label: `Decisions (${dec.decisions.length})`, render: () => selTable(["ID", "Decision", "Status", "Gate step", "Date"], dec.decisions, "decision",
      (d) => [d.id, d.title, badge(d.status), d.gate ? badge(d.gate.state, `${d.gate.gate}${d.gate.version ? ` · ${d.gate.version}` : ""}`) : "", d.date]) },
    { id: "checks", label: `Checks on ${versions.latest}`, render: () => h("div.stack", {}, latest.checks.map((c) => h("div.stack", {},
      h("div.btn-row", {}, badge(c.result), h("strong", {}, c.family), h("span.muted", {}, `${c.outcomes} outcomes`)),
      c.findings.length ? table(["Finding", "Severity", "Subject", "Remedy"], c.findings.map((f) => [f.code, f.severity, fmt(f.subject), f.remedy])) : h("p.muted", {}, "No findings.")))) },
    { id: "analysis", label: `Analysis (${analysis.cases.length})`, render: () => table(["Case", "Title", "Subject", "Requirements"],
      analysis.cases.map((c) => [c.id ?? c.file, c.title ?? "", fmt(c.subject ?? ""), (c.requirements || []).join(", ")])) },
  ];
  const initial = list.some((t) => t.id === tab) ? tab : "requirements";
  withInspector(main, "Record", `${project.id} · the files under hw/, as the preview host serves them`,
    h("section.panel", { "aria-label": "Record" }, h("div.content", {}, tabs(list, initial, (id) => history.replaceState(null, "", `#/record/${id}`)))));
}

export async function diffPage(main, params) {
  clear();
  const pairKey = `${params.get("from") || "v29"}-${params.get("to") || "v33"}`;
  const [from, to] = DIFF_PAIRS.find(([a, b]) => `${a}-${b}` === pairKey) ?? DIFF_PAIRS[1];
  const d = await diff(from, to);
  const picker = h("div.btn-row", { role: "group", "aria-label": "Version pair" }, DIFF_PAIRS.map(([a, b]) =>
    h("a.btn", { href: `#/diff?from=${a}&to=${b}`, "aria-current": a === from && b === to ? "true" : null, "aria-pressed": String(a === from && b === to) }, `${a} → ${b}`)));
  const counts = ["added", "removed", "changed"].map((c) => badge(c, `${d.parts.filter((p) => p.change === c).length} ${c}`));
  const checkRows = (side) => d.checks[side].map((c) => `${c.family}: ${c.result}`).join(", ") || "none";
  main.replaceChildren(
    h("div.page-head", {}, h("h1", {}, `Compare ${from} and ${to}`), h("p", {}, "Geometry, record fields, checks, drawings and renders")), picker,
    h("div.grid", {},
      panel("Parts", h("div.stack", {}, h("div.btn-row", {}, counts, h("a.btn.primary", { href: `#/viewer?v=${to}&cmp=${from}` }, "Open in 3D, overlaid")),
        d.parts.length ? table(["Part", "Change", "Parameter", "Before", "After"], d.parts.flatMap((p) => (p.params.length ? p.params.slice(0, 6) : [null]).map((x, i) =>
          [i === 0 ? p.PN : "", i === 0 ? badge(p.change) : "", ...(x ? diffRow(x.name, x.from, x.to) : [h("span.muted", {}, p.change === "changed" ? "model source only" : "—"), "", ""])])))
          : empty("No part changed", `${from} and ${to} carry the same part models.`))),
      panel("Record fields", h("div.stack", {}, d.record.map((r) => h("details", { open: r.count > 0 && r.count < 40 ? true : null },
        h("summary", {}, h("code", {}, r.file), ` · ${r.count} field${r.count === 1 ? "" : "s"} changed${r.count > r.changes.length ? `, first ${r.changes.length} shown` : ""}`),
        r.count ? table(["Field", "Before", "After"], r.changes.map((c) => diffRow(c.path, c.from, c.to))) : h("p.muted", {}, "No change."))))),
      panel("Checks before and after", props([[from, checkRows("from")], [to, checkRows("to")]])),
      h("div.grid.two", {},
        mediaPanel("Drawing: GHA-0001 sheet 1", (v) => `data/drawings/${v}/GHA-0001-1.png`, DRAWINGS, from, to,
          "drawing", "the prototype carries this sheet for v29 and v36 only"),
        mediaPanel("Render: assembly iso", (v) => `data/renders/${v}/iso.png`, RENDERS, from, to,
          "render", "the record's renders stop at v10"))));
}
const DRAWINGS = ["v29", "v36"];
const RENDERS = ["v4", "v10"];

/** A before/after slider for the compare pair when the prototype has both images; else the closest pair it has, and why. */
function mediaPanel(title, src, have, from, to, what, why) {
  const num = (v) => Number(v.slice(1));
  const nearest = (v) => have.reduce((x, y) => (Math.abs(num(y) - num(v)) < Math.abs(num(x) - num(v)) ? y : x));
  let [a, b] = [nearest(from), nearest(to)];
  if (a === b) [a, b] = [have[0], have.at(-1)];
  const missing = [from, to].filter((v) => !have.includes(v));
  const note = missing.length ? `No ${what} for ${missing.join(" or ")}: ${why}, so this shows ${a} and ${b}.` : `${from} and ${to}, as compared.`;
  return panel(`${title} · ${a} → ${b}`, h("div.stack", {}, beforeAfter(src(a), src(b), [a, b]), h("p.muted", {}, note)));
}

export async function versionsPage(main) {
  clear();
  const [versions, flow] = await Promise.all([get("versions"), get("flow")]);
  const marks = new Map();
  for (const g of flow.gates) for (const x of g.history) if (x.version) marks.set(x.version, [...(marks.get(x.version) || []), { gate: g.id, ...x }]);
  main.replaceChildren(h("div.page-head", {}, h("h1", {}, "Versions"), h("p", {}, `${versions.versions.length} sealed builds; newest first`)),
    panel("History", table(["Version", "Parts", "Gate steps", "Checks", ""], versions.versions.slice().reverse().map((v) => [
      v.label, String(v.parts.length),
      h("div.btn-row", {}, (marks.get(v.label) || []).map((m) => badge(m.state, `${m.gate} · ${m.decision}`))),
      h("div.btn-row", {}, v.checks.map((c) => badge(c.result, c.family))),
      h("a", { href: `#/viewer?v=${v.label}` }, v.glb ? "Open in 3D" : "Open record")]), { caption: "Versions" })));
}

export async function conceptPage(main) {
  clear();
  const c = await get("concepts");
  const chosen = "concept-D";
  const score = new Map(c.scoring.map((r) => [Object.values(r)[0], r]));
  main.replaceChildren(h("div.page-head", {}, h("h1", {}, "Concepts"), h("p", {}, `${c.images.length} clamp alternatives from ${c.study}; the variant gate chose ${c.handoff.variant.label}`)),
    h("div.thumbs", { style: "grid-template-columns: repeat(auto-fill, minmax(min(100%, 18rem), 1fr))" }, c.images.map((src) => {
      const name = src.split("/").pop().replace(".png", "");
      const letter = name.split("-")[1];
      const row = [...score.values()].find((r) => Object.values(r).some((v) => String(v).startsWith(letter)));
      return h(`figure${name.startsWith(chosen) ? ".chosen" : ""}`, {},
        h("a", { href: src, target: "_blank", rel: "noopener" }, h("img", { src, alt: `Concept ${name.replace("concept-", "").replaceAll("-", " ")}` })),
        h("figcaption", {}, h("strong", {}, name.replace("concept-", "").replaceAll("-", " ")),
          name.startsWith(chosen) ? badge("approved", "Chosen at the variant gate") : null,
          row ? h("span.muted", {}, Object.entries(row).slice(1, 4).map(([k, v]) => `${k} ${v}`).join(" · ")) : null));
    })),
    panel("Hand-off to layout", props(Object.entries(c.handoff.variant.params).map(([k, v]) => [k, fmt(v)]))));
}

export async function galleryPage(main) {
  clear();
  const fig = (src, cap) => h("figure", {}, h("a", { href: src, target: "_blank", rel: "noopener" }, h("img", { src, alt: cap, loading: "lazy" })), h("figcaption", {}, h("span.label", {}, cap)));
  main.replaceChildren(h("div.page-head", {}, h("h1", {}, "Gallery"), h("p", {}, "Renders and drawings per version")),
    panel("v36 drawings", h("div.thumbs", {}, fig("data/drawings/v36/GHA-0001-1.png", "GHA-0001 · sheet 1 · v36"))),
    panel("v29 drawings", h("div.thumbs", {}, fig("data/drawings/v29/GHA-0001-1.png", "GHA-0001 · sheet 1 · v29"))),
    panel("v10 renders", h("div.thumbs", {}, ["iso", "front", "exploded"].map((n) => fig(`data/renders/v10/${n}.png`, `Assembly · ${n} · v10`)))),
    panel("v4 renders", h("div.thumbs", {}, ["iso", "front", "exploded"].map((n) => fig(`data/renders/v4/${n}.png`, `Assembly · ${n} · v4`)))),
    h("p.muted", {}, "The prototype carries a sample: one drawing sheet for two versions, three renders for two. The record holds 146 drawing sheets and 36 renders."));
}

const eventLog = [];
onEvent((e) => { eventLog.push(e); if (eventLog.length > 200) eventLog.shift(); });

export async function eventsPage(main) {
  clear();
  const log = h("pre.log", { "aria-live": "polite", tabindex: "0", "aria-label": "Event log" });
  const draw = () => { log.textContent = eventLog.length ? eventLog.map((e) => `id: ${e.id}\nevent: ${e.type}\ndata: ${JSON.stringify(e.data)}\n`).join("\n") : "No events yet. Replay a build from the header."; };
  draw();
  unsub.push(onEvent(draw));
  const types = [["record.changed", "path, revision", "file watcher on design/ and hw/"], ["job.queued · job.started · job.finished", "job, kind, result", "job store"],
    ["build.started · build.progress · build.finished", "job, version, step, percent, result", "job store (build jobs)"],
    ["glb.released", "version, url", "build job, after the version seals"], ["gate.opened · gate.decided", "gate, version, state or decision, channel", "flow.transition commit (SQLite WAL)"],
    ["facts.changed", "table, revision", "fact cache commit (SQLite WAL)"]];
  main.replaceChildren(h("div.page-head", {}, h("h1", {}, "Events"), h("p", {}, "GET /api/events: one Server-Sent Events stream per page"), mockBadge("Replayed from api/mock/events.json")),
    h("div.grid.two", {}, panel("Stream", log), panel("Event types", table(["Type", "Data", "Raised by"], types))));
}
