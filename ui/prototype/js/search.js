// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// Global search, opened with Ctrl-K or Cmd-K: stages, parts, interfaces, joints, decisions, requirements, checks
// and the selected version's files. A stage opens its page; any other result opens the same drawer as a reference ID.

import { get } from "./api.js";
import { state } from "./state.js";
import { h, openRef } from "./ui.js";

async function index() {
  const [flow, parts, ifs, asm, dec, req, versions, files] = await Promise.all([get("flow"), get("parts/index"), get("interfaces"), get("assembly"), get("decisions"),
    get("requirements"), get("versions"), get(`files/${state.version}`)]);
  const v = versions.versions.find((x) => x.label === state.version);
  const phaseOf = (sid) => flow.phases?.find((p) => p.stages.includes(sid))?.title ?? "";
  return [
    ...flow.stages.map((s) => ({ id: s.id, kind: "Stage", label: s.title, text: phaseOf(s.id), href: `#/stage/${s.id}` })),
    ...parts.parts.map((p) => ({ id: p.PN, kind: "Part", text: p.title })),
    ...ifs.interfaces.map((i) => ({ id: i.id, kind: "Interface", text: `${i.type} · ${i.from} to ${i.to}` })),
    ...asm.joints.map((j) => ({ id: j.id, kind: "Joint", text: `${j.type} · ${j.parent} to ${j.child}` })),
    ...dec.decisions.map((d) => ({ id: d.id, kind: "Decision", text: d.title })),
    ...req.requirements.map((r) => ({ id: r.id, kind: "Requirement", text: r.text })),
    ...req.assumptions.map((r) => ({ id: r.id, kind: "Assumption", text: r.text })),
    ...req.open_questions.map((r) => ({ id: r.id, kind: "Question", text: r.question })),
    ...v.checks.map((c) => ({ id: `check:${c.family}`, kind: "Check", text: `${c.family} on ${v.label}`, label: c.family })),
    ...files.files.map((f) => ({ id: `file:${f.id}`, kind: "File", text: `${f.format} · ${f.part ?? "assembly"}`, label: f.name })),
  ];
}

/** Open a result: a stage's page, else the drawer for the reference. */
const go = (it) => (it.href ? location.assign(it.href) : openRef(it.id));

export function openSearch() {
  if (document.getElementById("search")) return;
  const back = document.activeElement;
  const input = h("input", { id: "search-q", type: "search", autocomplete: "off", "aria-label": "Search", "aria-controls": "search-results", role: "combobox", "aria-expanded": "true" });
  const results = h("ul", { id: "search-results", role: "listbox", "aria-label": "Results" });
  const status = h("p.muted", { role: "status" });
  const dlg = h("dialog.search", { id: "search", "aria-label": "Search" },
    h("label.label", { for: "search-q" }, "Search stages, parts, interfaces, decisions, requirements, checks and files"), input, status, results);
  let items = [];
  let active = 0;
  const pickItem = (it) => { dlg.close(); go(it); };
  const draw = () => {
    const q = input.value.trim().toLowerCase();
    const hits = q ? items.filter((it) => `${it.id} ${it.label ?? ""} ${it.text}`.toLowerCase().includes(q)).slice(0, 30) : items.slice(0, 0);
    active = Math.min(active, Math.max(0, hits.length - 1));
    results.replaceChildren(...hits.map((it, i) => h("li", { role: "option", id: `sr-${i}`, "aria-selected": String(i === active), onClick: () => pickItem(it) },
      h("span.label", {}, it.kind), h("strong", {}, it.label ?? it.id), h("span.muted", {}, it.text))));
    input.setAttribute("aria-activedescendant", hits.length ? `sr-${active}` : "");
    status.textContent = q ? `${hits.length} result${hits.length === 1 ? "" : "s"}` : "";
    return hits;
  };
  input.addEventListener("input", () => { active = 0; draw(); });
  input.addEventListener("keydown", (e) => {
    const hits = draw();
    if (e.key === "ArrowDown") { e.preventDefault(); active = Math.min(hits.length - 1, active + 1); draw(); }
    if (e.key === "ArrowUp") { e.preventDefault(); active = Math.max(0, active - 1); draw(); }
    if (e.key === "Enter" && hits[active]) { e.preventDefault(); pickItem(hits[active]); }
  });
  dlg.addEventListener("close", () => { dlg.remove(); if (!document.body.classList.contains("drawer-open")) back?.focus?.(); });
  dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });
  document.body.append(dlg);
  dlg.showModal();
  index().then((x) => { items = x; draw(); }).catch((err) => { status.textContent = `Search didn't load: ${err.message}.`; });
}

export function initSearch() {
  // Only the modifier shortcut: a single-key one fires while speech input types (WCAG 2.1.4), and the
  // prototype has no settings page to turn one off.
  document.addEventListener("keydown", (e) => {
    if (e.key.toLowerCase() === "k" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); openSearch(); }
  });
}
