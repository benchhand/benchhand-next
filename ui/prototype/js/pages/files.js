// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// Files: every file of the selected version, grouped by kind and filtered by part, and the release review: the
// files included and the release requirements still open. Each file opens in the detail view.

import { get } from "../api.js";
import { state, set } from "../state.js";
import { h, fill, status, table, empty, ref } from "../ui.js";
import { KIND_WORDS } from "../drawer.js";

export async function filesPage(main, sub, params) {
  if (sub === "release") return releasePage(main);
  const data = await get(`files/${state.version}`);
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
    h("label", { for: "f-kind" }, "Kind"),
    h("select", { id: "f-kind", onChange: (e) => go({ kind: e.target.value }) }, h("option", { value: "" }, "All kinds"),
      kinds.map((k) => h("option", { value: k, selected: k === kind ? true : null }, KIND_WORDS[k]))),
    h("label", { for: "f-part" }, "Part"),
    h("select", { id: "f-part", onChange: (e) => go({ part: e.target.value }) }, h("option", { value: "" }, "All parts"),
      parts.map((p) => h("option", { value: p, selected: p === part ? true : null }, p))));
  fill(main, h("header.page-head", {}, h("p.meta", {}, `Files · ${state.version}${data.sealed ? " · sealed" : " · not sealed"}`), h("h1", {}, `${data.files.length} files`)),
    h("p", {}, h("a", { href: "#/files/release" }, `Release files · ${state.version}`)), filters,
    shown.length ? h("div.stack", {}, kinds.filter((k) => shown.some((f) => f.kind === k)).map((k) => group(k, shown.filter((f) => f.kind === k))),
      !kind || kind === "render" ? (kinds.includes("render") ? null : noRenders()) : null)
      : empty("No file matches", "Clear a filter to see more.", h("button.btn", { type: "button", onClick: () => go({ kind: "", part: "" }) }, "Clear filters")));
}

/** Renders exist only where the record has them; say where. */
const RENDER_VERSIONS = ["v4", "v10"];
const noRenders = () => h("section.sub", {}, h("h2", {}, "Renders"),
  h("p", {}, `No renders on ${state.version}. Renders: ${RENDER_VERSIONS.join(", ")}.`),
  h("button.btn", { type: "button", onClick: () => set({ version: RENDER_VERSIONS.at(-1) }) }, `Show ${RENDER_VERSIONS.at(-1)} files`));

/** One kind's files: the file, then its part. A failed check shows beside the file name. */
function group(kind, files) {
  return h("section.sub", {}, h("h2", {}, `${KIND_WORDS[kind]} (${files.length})`),
    table(["File", "Part"], files.map((f) => [
      h("span.file-name", {}, ref(`file:${f.id}`, f.name), f.result === "fail" ? status("failing", "Check failed") : null), f.part ? ref(f.part) : "Assembly"])));
}

/** What a release includes, checked against the selected version's files and gates. */
async function releasePage(main) {
  const v = state.version;
  const body = await releaseBody();
  fill(main, h("header.page-head", {}, h("p.meta", {}, `Release files · ${v}`), h("h1", {}, body.title)),
    h("p.btn-row", {}, h("a", { href: "#/files" }, "All files"), h("a", { href: "#/stage/release" }, "Release stage")), ...body);
}

/** The release package as sections: release requirements, missing files and included files. `title` says
 * whether every file is present. */
export async function releaseBody() {
  const [data, index, flow] = await Promise.all([get(`files/${state.version}`), get("parts/index"), get("flow")]);
  const versions = (await get("versions")).versions;
  const v = versions.find((x) => x.label === state.version);
  const made = index.parts.filter((p) => p.make_buy === "make" && v.parts.includes(p.PN));
  const has = (pred) => data.files.find(pred);
  const freeze = flow.gates.find((g) => g.id === "design_freeze");
  const files = [
    item("Assembly STEP", has((f) => f.name === "assembly.step")),
    ...made.map((p) => item(`${p.PN} STEP`, has((f) => f.part === p.PN && f.format === "STEP"), p.PN)),
    ...made.map((p) => item(`${p.PN} drawing (PDF)`, has((f) => f.part === p.PN && f.kind === "drawing" && f.format === "PDF"), p.PN)),
    item("BOM (CSV)", has((f) => f.kind === "bom")),
    item("Assembly guide", has((f) => f.kind === "guide")),
    item("Print layout", has((f) => f.kind === "print")),
    item("Analysis report", has((f) => f.name === "analysis-report.pdf")),
  ];
  const requirements = [
    ...v.checks.map((c) => ({ label: `${c.family} check`, ok: c.result === "pass", why: c.result === "pass" ? `Passed · ${v.label}` : `Failed · ${v.label}` })),
    { label: "Design freeze approval", ok: freeze.state === "approved", why: freeze.state === "approved" ? "Approved" : "Not approved" },
    { label: "Sealed version", ok: v.sealed, why: v.sealed ? "Sealed" : `${v.label} is not sealed` },
  ];
  const missing = files.filter((r) => !r.ok);
  const out = [
    h("section.sub", {}, h("h3", {}, "Release requirements"), table(["Requirement", "Status"], requirements.map((r) => [r.label, status(r.ok ? "met" : "failing", r.why)]))),
    missing.length ? h("section.sub", {}, h("h3", {}, `Missing files (${missing.length})`), table(["File", "Status"], missing.map((r) => [r.part ? ref(r.part, r.label) : r.label, status("failing", "Missing")]))) : null,
    h("section.sub", {}, h("h3", {}, "Included files"), table(["Item", "File"], files.filter((r) => r.ok).map((r) => [r.label, h("span.file-name", {}, ref(`file:${r.file.id}`, r.file.name))]))),
  ].filter(Boolean);
  out.title = missing.length ? `${missing.length} files missing` : "All release files present";
  return out;
}
const item = (label, file, part) => ({ label, file, part, ok: !!file });
