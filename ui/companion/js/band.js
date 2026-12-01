// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The band at the top of every screen: the project, the five phases with what each committed, the table of what
// blocks the next milestone on the latest version, the live status and the Follow latest toggle. Always on
// screen. A phase with a record of its own (Brief, Choose a design) is itself the control that opens that record
// in the side panel, the same way a tab does.

import { copy } from "./copy.js";
import { h, fill, icon, status, term, announce, keepFocus } from "./dom.js";
import { state, set, subscribe } from "./state.js";
import { phaseSummary, blockerFor, byLabel, operationParts } from "./record.js";
import { show } from "./timeline.js";

let rec = null;
let blockerOpen = null;   // null until the owner opens or closes it: then their choice holds
let staleOpen = false;
const PANEL_PHASES = new Set(["brief", "choose"]);
const STATUS_OF = Object.fromEntries(Object.entries(copy.status).map(([k, words]) => [words, k]));
const checkName = (family) => copy.checks.families[family] ?? family;

function staleTip(c) {
  return [copy.phases.staleTip(c.decision, c.version, c.compared),
    ...c.changed.map((x) => copy.phases.staleRow(checkName(x.check), x.was, x.now))].join("\n");
}

/** The stale approval: a short line that names what changed in its tooltip and opens the list in place. */
function staleCommit(c) {
  const tipId = "stale-tip";
  const listId = "stale-list";
  const close = (wrap) => { staleOpen = false; wrap.classList.remove("open"); wrap.querySelector("button").setAttribute("aria-expanded", "false"); };
  const list = h("div.stale-list", { id: listId, role: "region", "aria-label": copy.phases.staleList(c.decision) },
    h("table.data", {},
      h("thead", {}, h("tr", {}, h("th", { scope: "col" }, copy.phases.staleCheck), h("th", { scope: "col" }, c.version), h("th", { scope: "col" }, c.compared))),
      h("tbody", {}, c.changed.map((x) => h("tr", {}, h("th", { scope: "row" }, checkName(x.check)),
        h("td", {}, status(STATUS_OF[x.was] ?? "nodata", x.was)), h("td", {}, status(STATUS_OF[x.now] ?? "nodata", x.now)))))));
  const wrap = h(`span.commit.commit-stale${staleOpen ? ".open" : ""}`, {
    onKeydown: (e) => { if (e.key === "Escape" && staleOpen) { e.stopPropagation(); close(wrap); wrap.querySelector("button").focus(); } } },
  h("button.stale-toggle", { type: "button", "data-key": "stale", "aria-expanded": String(staleOpen), "aria-controls": listId, "aria-describedby": tipId,
    onClick: () => { staleOpen = !staleOpen; wrap.classList.toggle("open", staleOpen); wrap.querySelector("button").setAttribute("aria-expanded", String(staleOpen)); } },
  icon("triangle-alert"), h("span", {}, copy.phases.stale(c.version, c.changed.length)), icon("chevron-down")),
  h("span.tip", { role: "tooltip", id: tipId }, staleTip(c)), list);
  return wrap;
}

function commitLine(c) {
  if (c.kind === "approved") return h("span.commit", {}, status("pass", copy.phases.approved(c.decision)));
  if (c.kind === "chosen") return h("span.commit", {}, copy.phases.chosen(c.title, c.decision));
  return staleCommit(c);
}

function phaseTitle(p, t) {
  const mark = h("span.phase-mark", { "aria-hidden": "true" });
  if (!PANEL_PHASES.has(p.id)) return h("span.phase-title", {}, mark, t);
  const open = state.tab === p.id;
  return h("button.phase-title.phase-open", { type: "button", "data-key": `phase:${p.id}`, "aria-pressed": String(open),
    "aria-controls": "panel-body", title: copy.phases.openTip(t), onClick: () => set({ tab: open ? "changes" : p.id }) },
  mark, h("span", {}, t), icon("chevron-right"));
}

function phase(p) {
  const t = copy.phases.titles[p.id];
  return h(`li.phase.phase-${p.state}${state.tab === p.id ? ".is-open" : ""}`, { "aria-current": p.state === "current" ? "step" : null },
    phaseTitle(p, t),
    p.state === "off" ? null : h("span.visually-hidden", {}, copy.phases[p.state]),
    p.state === "off" ? h("span.commit.muted", {}, copy.phases.off) : null,
    p.commits.map(commitLine));
}

const phases = () => h("ol.phases", { "aria-label": copy.phases.label }, phaseSummary(rec).map(phase));

/** One row per reason a failed check blocks the milestone: the check, the reason, the count, what it concerns. */
function reasonRows(latest, failed) {
  const opPart = operationParts(rec.assembly);
  return failed.flatMap((f) => Object.entries(f.groups).filter(([, list]) => list.length).map(([kind, list]) => ({
    family: f.family, kind, list, opPart, latest })));
}

function openCheck(latest, family, kind) {
  show(latest.label);
  set({ tab: "checks" });
  requestAnimationFrame(() => requestAnimationFrame(() => {
    const row = document.getElementById(`check-${family}`);
    const target = document.getElementById(`check-${family}-${kind}`) ?? row;
    row?.scrollIntoView({ block: "start" });
    target?.scrollIntoView({ block: "nearest" });
    target?.focus({ preventScroll: true });
  }));
}

function reasonRow(r) {
  const reason = copy.checks.groups[r.kind];
  const subject = r.list.map((x) => h("span.subject", {}, h("span.op", {}, x.op), r.opPart.get(x.op) ? h("span.pn", {}, r.opPart.get(x.op)) : null));
  return h("tr", {},
    h("th", { scope: "row" }, checkName(r.family)),
    h("td", {}, status(r.kind === "blocked" ? "fail" : "warn", reason)),
    h("td.num", {}, String(r.list.length)),
    h("td.subjects", {}, subject),
    h("td.go", {}, h("button.link", { type: "button", "data-key": `blocker:${r.family}:${r.kind}`, "aria-label": copy.blocker.openLabel(checkName(r.family), reason),
      onClick: () => openCheck(r.latest, r.family, r.kind) }, copy.blocker.open)));
}

function blocker() {
  const latest = byLabel(rec, rec.latest);
  const b = blockerFor(rec, latest);
  const name = copy.milestones[b.milestone] ?? b.milestone;
  if (!latest.checks.length) return h("div.blocker", {}, status("nodata", copy.blocker.noChecks(latest.label)));
  if (!b.failed.length) return h("div.blocker", {}, status("pass", copy.blocker.clear(name, latest.label)));
  const rows = reasonRows(latest, b.failed);
  // A table taller than two rows starts folded to its header; the header always carries the count.
  const open = blockerOpen ?? rows.length <= 2;
  const c = copy.blocker.cols;
  return h("div.blocker.is-blocked", {},
    h("div.blocker-head", {},
      h("span.blocker-title", {}, icon("circle-x"), h("strong", {}, term(name, copy.glossary[name]), ` ${copy.blocker.blockedOn(latest.label)}`)),
      h("span.blocker-count", {}, copy.blocker.reasons(rows.length)),
      h("button.btn.btn-quiet.blocker-toggle", { type: "button", "data-key": "blocker-toggle", "aria-expanded": String(open), "aria-controls": "blocker-table",
        onClick: () => { blockerOpen = !open; drawBand(); } }, icon(open ? "chevron-up" : "chevron-down"), h("span", {}, open ? copy.blocker.hide : copy.blocker.show))),
    h("table.data.blocker-table", { id: "blocker-table", hidden: !open },
      h("caption.visually-hidden", {}, copy.blocker.table(name, latest.label)),
      h("thead", {}, h("tr", {}, h("th", { scope: "col" }, c.check), h("th", { scope: "col" }, c.reason), h("th.num", { scope: "col" }, c.count),
        h("th", { scope: "col" }, c.subject), h("td", {}))),
      h("tbody", {}, rows.map(reasonRow))));
}

function live() {
  const l = copy.live;
  const words = { open: l.open, busy: l.busy, closed: l.closed, connecting: l.connecting }[state.connection];
  const bits = [h(`span.live-dot.live-${state.connection}`, { "aria-hidden": "true" }),
    state.connection === "closed" ? term(words, l.closedTip) : h("span", {}, words)];
  if (state.pending) bits.push(h("span.live-build", {}, l.building(state.pending.version, state.pending.percent ?? 0)));
  if (state.ready && state.ready !== state.version) {
    bits.push(h("button.btn.btn-accent", { type: "button", "data-key": "ready",
      onClick: () => {
        const v = state.ready;
        set({ ready: null });
        show(v);
        // The pressed button is gone once the version shows: hand focus to the toggle beside it (WCAG 2.4.3).
        requestAnimationFrame(() => document.querySelector('[data-key="follow"]')?.focus());
      } }, l.ready(state.ready)));
  }
  bits.push(h("button.btn.follow", { type: "button", "data-key": "follow", "aria-pressed": String(state.follow), title: l.followTip,
    onClick: () => set({ follow: !state.follow }) }, icon(state.follow ? "circle-check" : "circle"), h("span", {}, l.follow)));
  return h("div.live", { role: "group", "aria-label": l.label }, bits);
}

function themeSwitch() {
  const root = document.documentElement;
  const dark = root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  return h("button.btn.btn-icon.theme", {
    type: "button", role: "switch", "data-key": "theme", "aria-checked": String(dark), "aria-label": copy.theme.label, title: copy.theme.label,
    onClick: () => { root.dataset.theme = dark ? "light" : "dark"; document.dispatchEvent(new Event("bh:theme")); drawBand(); },
  }, icon(dark ? "sun" : "moon"));
}

export function drawBand() {
  const band = document.getElementById("band");
  keepFocus(band, () => fill(band,
    h("div.band-top", {},
      h("p.brand", {}, h("span.product", {}, copy.product), h("span.project", {}, rec.project.id)),
      h("div.band-end", {}, live(), themeSwitch())),
    phases(),
    blocker()));
}

export function initBand(record) {
  rec = record;
  subscribe((_s, patch) => {
    if ("connection" in patch || "pending" in patch || "ready" in patch || "versions" in patch || "follow" in patch || "version" in patch || "tab" in patch) drawBand();
    if (patch.ready) announce(copy.live.released(patch.ready));
  });
  drawBand();
}
