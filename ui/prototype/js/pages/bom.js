// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The parts list (BOM): made, bought and customer-furnished lines in separate groups, counted as lines and as
// pieces. Each row names the part over its part number and its quantity; material, supplier and catalogue
// numbers are one click away in the part's detail. A row and the viewer share the page's one selection.

import { get } from "../api.js";
import { state, select } from "../state.js";
import { h, fill, table, partCell } from "../ui.js";
import { csvHref } from "../drawer.js";

/** Customer-furnished lines: the record says so in the designation or the material. No supply-responsibility
 * field exists yet (proposed); the PN prefix is not evidence. */
const isCustomer = (r) => /customer/i.test(`${r.designation ?? ""} ${r.material ?? ""}`);
const GROUPS = [
  { id: "make", title: "Made", test: (r) => r.make_buy === "make" },
  { id: "buy", title: "Bought", test: (r) => r.make_buy === "buy" && !isCustomer(r) },
  { id: "customer", title: "Customer-furnished, not supplied", test: (r) => r.make_buy === "buy" && isCustomer(r) },
];
const qty = (r) => (r.qty === "" || r.qty === undefined || r.qty === null ? null : Number(r.qty));
/** "8 lines · 8 pcs", summed by unit; a missing quantity is not zero. */
export function counts(rows) {
  const byUnit = new Map();
  for (const r of rows) if (qty(r) !== null) byUnit.set(r.unit || "pcs", (byUnit.get(r.unit || "pcs") ?? 0) + qty(r));
  const missing = rows.filter((r) => qty(r) === null).length;
  return [`${rows.length} line${rows.length === 1 ? "" : "s"}`, ...[...byUnit].map(([u, n]) => `${n} ${u}`), missing ? `${missing} without quantity` : null].filter(Boolean).join(" · ");
}

export async function bomBody() {
  const bom = await get("bom");
  const unclassified = bom.rows.filter((r) => !GROUPS.some((g) => g.test(r)));
  const groups = [...GROUPS.map((g) => ({ ...g, rows: bom.rows.filter(g.test) })), { id: "other", title: "Not classified", rows: unclassified }].filter((g) => g.rows.length);
  return h("div.stack", {},
    h("p.btn-row", {}, h("span", {}, counts(bom.rows)), h("a", { href: csvHref(bom.rows), download: "bom.csv" }, "Download CSV")),
    groups.map((g) => h("section.sub", { "aria-labelledby": `bom-${g.id}` }, h("h3", { id: `bom-${g.id}` }, `${g.title} · ${counts(g.rows)}`),
      table(["Part", "Qty (pcs)"], g.rows.map((r) => [partCell(r.PN, r.title), qty(r) === null ? "Not recorded" : String(qty(r))]), {
        num: [1], onRow: (i) => select("part", g.rows[i].PN), rowKey: (i) => g.rows[i].PN, selected: (i) => state.selection?.id === g.rows[i].PN,
        caption: `${g.title} parts`,
      }))),
    h("p.muted", {}, "The BOM is the current record, not a snapshot of the selected version."));
}

export async function bomPage(main) {
  fill(main, h("header.page-head", {}, h("p.meta", {}, "Bill of materials"), h("h1", {}, "Parts list")), await bomBody());
}
