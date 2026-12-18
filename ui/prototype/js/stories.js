// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// Every component in isolation, in each state it has. Hover, focus-visible and active are live: point,
// tab or press. The rest are rendered as fixed states.

import { get } from "./api.js";
import { h, badge, mockBadge, button, panel, loading, empty, errorState, table, props, tabs, diffRow, beforeAfter, knownValue, linkify } from "./ui.js";

const root = document.getElementById("stories");
const story = (name, note, ...nodes) => h("section.panel", { "aria-labelledby": `s-${name}` },
  h("header", {}, h("h2.label", { id: `s-${name}` }, name), h("span.muted", {}, note)), h("div.content.stack", {}, nodes));

let selected = 1;
function selectableTable() {
  const wrap = h("div");
  const draw = () => wrap.replaceChildren(table(["ID", "Requirement"], [["REQ-001", "Holds the harness"], ["REQ-002", "Fits 18 to 25 mm shafts"], ["REQ-003", "Breaks away above 30 N"]],
    { onRow: (i) => { selected = i; draw(); }, selected: (i) => i === selected, caption: "Selectable rows" }));
  draw();
  return wrap;
}

async function main() {
  const project = await get("project");
  root.replaceChildren(
    story("Button", "default · hover · focus-visible · active · disabled · loading · selected",
      h("div.btn-row", {}, button("Default"), button("Primary", { kind: "primary" }), button("Danger", { kind: "danger" }),
        button("Disabled", { disabled: true }), button("Saving", { busy: true }), button("Selected", { pressed: true }), button("Not selected", { pressed: false }))),
    story("Badge", "every gate, check and diff state; shape and word, not colour alone",
      h("div.btn-row", {}, ["approved", "provisional", "full_passed", "void", "open", "pending", "pass", "fail", "unknown", "added", "removed", "changed", "current"].map((s) => badge(s)), mockBadge("A mock"))),
    story("Panel", "default; with actions", panel("Title", h("p", {}, "Body text.")), panel("With actions", h("p", {}, "Body."), { actions: [button("Action")] })),
    story("States", "loading · empty · error", loading(), empty("Nothing selected", "Pick a part in the 3D view or the tree."),
      errorState("Couldn't load this object", "GET /api/parts/GHA-0001 returned 503.", button("Try again"))),
    story("Table", "default · hover · focus-visible · selected (click or Enter)", selectableTable()),
    story("Properties", "label and value pairs", props([["Material", "ASA"], ["Process", "fdm"], ["Empty value", ""]])),
    story("Tabs", "arrow keys move; selected tab underlined", tabs([{ id: "a", label: "First", render: () => h("p", {}, "First panel") },
      { id: "b", label: "Second", render: () => h("p", {}, "Second panel") }, { id: "c", label: "Third", render: () => h("p", {}, "Third panel") }])),
    story("Diff row", "changed · added · removed", table(["Field", "Before", "After"], [diffRow("params.D", 52, 52.4), diffRow("interfaces[IF-030].fit", null, "H7/g6"), diffRow("parts.GHA-0121", "present", null)])),
    story("Known value", "value, status, sources popover, note", knownValue(project.use_case.service_class)),
    story("Reference IDs", "every ID opens the drawer", h("p", {}, linkify("Bush GHA-0118 in IF-027, hinge J-002, per DR-042 and REQ-002."))),
    story("Before and after", "drag the range or use the arrow keys", beforeAfter("data/renders/v4/iso.png", "data/renders/v10/iso.png", ["v4", "v10"])),
  );
}
main().catch((err) => root.replaceChildren(errorState("Stories didn't load", err.message)));
