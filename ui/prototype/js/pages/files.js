// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// Files: every output of the selected version, grouped by kind and filtered by part, and the release
// package: what ships and what is still missing. Each row opens the file in the drawer.

import { get } from "../api.js";
import { state, set } from "../state.js";
import { h, fill, badge, table, empty, ref } from "../ui.js";
import { KIND_WORDS, bytes, csvHref, downloadLink } from "../drawer.js";

export async function filesPage(main, sub, params) {
  if (sub === "release") return releasePage(main);
  const [data, bom] = await Promise.all([get(`files/${state.version}`), get("bom")]);
  const kind = params.get("kind") || "";
  const part = params.get("part") || "";
  const go = (patch) => {
    const q = new URLSearchParams({ kind, part, ...patch });
    for (const [k, v] of [...q]) if (!v) q.delete(k);
    location.hash = `#/files${q.size ? `?${q}` : ""}`;
  };
  const shown = data.files.filter((f) => (!kind || f.kind === kind) && (!part || f.part === part));
  const kinds = Object.keys(KIND_WORDS).filter((k) => data.files.some((f) => f.kind === k));
  const parts = [...new Set(data.files.map((f) => f.part).filter(Boolean))].sort();
  const filters = h("div.btn-row", { role: "group", "aria-label": "Filter files" },
    h("label.label", { for: "f-kind" }, "Kind"),
    h("select", { id: "f-kind", onChange: (e) => go({ kind: e.target.value }) }, h("option", { value: "" }, "All kinds"),
      kinds.map((k) => h("option", { value: k, selected: k === kind ? true : null }, KIND_WORDS[k]))),
    h("label.label", { for: "f-part" }, "Part"),
    h("select", { id: "f-part", onChange: (e) => go({ part: e.target.value }) }, h("option", { value: "" }, "All parts and the assembly"),
      parts.map((p) => h("option", { value: p, selected: p === part ? true : null }, p))),
    h("a.btn", { href: csvHref(bom.rows), download: `bom-${state.version}.csv` }, "BOM as CSV"),
    h("a.btn", { href: "#/files/release" }, "Release package"));
  fill(main, h("div.stage-head", {}, h("span.label", {}, "Files"), h("h1", {}, `${state.version} · ${data.files.length} files`),
    badge(data.sealed ? "sealed" : "draft")), filters,
    shown.length ? h("div.stack", {}, kinds.filter((k) => shown.some((f) => f.kind === k)).map((k) => group(k, shown.filter((f) => f.kind === k))),
      !kind || kind === "render" ? (kinds.includes("render") ? null : noRenders()) : null)
      : empty("No file matches", "Clear a filter to see more.", h("button.btn", { type: "button", onClick: () => go({ kind: "", part: "" }) }, "Clear filters")));
}

/** Renders exist only where the record has them; say where. */
const RENDER_VERSIONS = ["v4", "v10"];
const noRenders = () => h("section.sub", {}, h("h2.label", {}, "Renders (0)"),
  empty(`No renders on ${state.version}`, `The record has renders for ${RENDER_VERSIONS.join(" and ")}.`,
    h("button.btn", { type: "button", onClick: () => set({ version: RENDER_VERSIONS.at(-1) }) }, `Show ${RENDER_VERSIONS.at(-1)} files`)));

/** One kind's files. The version's state is in the header; a row carries a badge only when its check fails. */
function group(kind, files) {
  return h("section.sub", {}, h("h2.label", {}, `${KIND_WORDS[kind]} (${files.length})`),
    table(["File", "Part", "Format", "Size", "Made in", ""], files.map((f) => [
      h("span.btn-row", {}, ref(`file:${f.id}`, f.name), f.result === "fail" ? badge("fail", "Check fails") : null), f.part ? ref(f.part) : "Assembly", f.format, bytes(f.size),
      h("a", { href: `#/stage/${f.stage}` }, f.stage.replace("_", " ")), downloadLink(f)])));
}

/** What a release ships, checked against the selected version's files and gates. */
async function releasePage(main) {
  const [data, index, flow] = await Promise.all([get(`files/${state.version}`), get("parts/index"), get("flow")]);
  const versions = (await get("versions")).versions;
  const v = versions.find((x) => x.label === state.version);
  const made = index.parts.filter((p) => p.make_buy === "make" && v.parts.includes(p.PN));
  const has = (pred) => data.files.find(pred);
  const freeze = flow.gates.find((g) => g.id === "design_freeze");
  const rows = [
    item("Assembly STEP", has((f) => f.name === "assembly.step")),
    ...made.map((p) => item(`${p.PN} STEP`, has((f) => f.part === p.PN && f.format === "STEP"), p.PN)),
    ...made.map((p) => item(`${p.PN} drawing (PDF)`, has((f) => f.part === p.PN && f.kind === "drawing" && f.format === "PDF"), p.PN)),
    item("BOM (CSV)", has((f) => f.kind === "bom")),
    item("Assembly guide", has((f) => f.kind === "guide")),
    item("Print layout", has((f) => f.kind === "print")),
    item("Analysis report", has((f) => f.name === "analysis-report.pdf")),
    ...v.checks.map((c) => ({ label: `${c.family} check`, ok: c.result === "pass", why: c.result === "pass" ? null : `fails on ${v.label}`, file: has((f) => f.check === c.family) })),
    { label: "Design freeze approval", ok: freeze.state === "approved", why: freeze.state === "approved" ? null : `the gate is ${freeze.state}`, link: h("a", { href: "#/stage/design_freeze" }, "Design freeze") },
    { label: "Sealed version", ok: v.sealed, why: v.sealed ? null : `${v.label} is a draft` },
  ];
  const missing = rows.filter((r) => !r.ok);
  fill(main, h("div.stage-head", {}, h("span.label", {}, "Release package"), h("h1", {}, `${v.label}: ${missing.length ? `${missing.length} missing` : "ready to ship"}`), badge(v.sealed ? "sealed" : "draft")),
    h("p.btn-row", {}, h("a", { href: "#/files" }, "All files"), h("a", { href: "#/stage/release" }, "Release stage")),
    missing.length ? h("section.sub", {}, h("h2.label", {}, "Missing"), table(["Item", "Why"], missing.map((r) => [r.part ? ref(r.part, r.label) : r.label, r.why ?? "—"]))) : null,
    h("section.sub", {}, h("h2.label", {}, "Ships"), table(["Item", "File", ""], rows.filter((r) => r.ok).map((r) => [r.label, r.file ? ref(`file:${r.file.id}`, r.file.name) : r.link ?? "—", r.file ? downloadLink(r.file) : ""]))));
}
const item = (label, file, part) => ({ label, file, part, ok: !!file, why: file ? null : "not produced on this version" });
