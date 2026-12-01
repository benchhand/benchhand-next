// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The band at the top of every screen: the project, the five phases with what each committed, the table of what
// blocks the next milestone on the latest version, the live status and the Follow latest toggle. Always on
// screen. A phase with a record of its own (Brief, Choose a design) is itself the link to that record's page.

import { copy } from "./copy.js";
import { h, fill, icon, status, term, announce, keepFocus } from "./dom.js";
import { state, set, subscribe } from "./state.js";
import { phaseSummary, blockerFor, byLabel } from "./record.js";
import { show } from "./timeline.js";

let rec = null;
let blockerOpen = false;  // the reasons table starts folded to its one-line header
/** The phases with a page of their own, and the page each opens. */
export const PAGE_OF = { brief: "brief", choose: "design" };
const checkName = (family) => copy.checks.families[family] ?? family;

function staleTip(c) {
  return [copy.phases.staleTip(c.decision, c.version, c.compared),
    ...c.changed.map((x) => copy.phases.staleRow(checkName(x.check), x.was, x.now))].join("\n");
}

/** The stale approval in the band: a warning mark beside the phase's last line; the detail is in its tooltip and
 * on the phase's page. */
function staleMark(c) {
  return term(h("span.stale-mark", {}, icon("triangle-alert"), h("span.visually-hidden", {}, copy.phases.stale(c.version, c.changed.length))),
    staleTip(c), `stale:${c.gate}`);
}

function commitLine(c) {
  if (c.kind === "approved") return h("span.commit", {}, status("pass", copy.phases.approved(c.decision)));
  return h("span.commit", {}, h("span.commit-text", {}, copy.phases.chosen(c.title, c.decision)));
}

function commitLines(p) {
  const lines = p.commits.filter((c) => c.kind !== "stale").map(commitLine);
  const marks = p.commits.filter((c) => c.kind === "stale").map(staleMark);
  if (marks.length && lines.length) lines.at(-1).append(...marks);
  else if (marks.length) lines.push(h("span.commit", {}, marks));
  return lines;
}

function phaseTitle(p, t) {
  const mark = h("span.phase-mark", { "aria-hidden": "true" });
  const page = PAGE_OF[p.id];
  if (!page) return h("span.phase-title", {}, mark, t);
  return h("a.phase-title.phase-open", { href: `#/${page}`, "data-key": `phase:${p.id}`, "aria-current": state.page === page ? "page" : null,
    title: copy.phases.openTip(t),
    onClick: (e) => { if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return; e.preventDefault(); set({ page }); } },
  mark, h("span", {}, t), icon("chevron-right"));
}

function phase(p) {
  const t = copy.phases.titles[p.id];
  return h(`li.phase.phase-${p.state}${state.page && state.page === PAGE_OF[p.id] ? ".is-open" : ""}`, { "aria-current": p.state === "current" ? "step" : null },
    phaseTitle(p, t),
    p.state === "off" ? null : h("span.visually-hidden", {}, copy.phases[p.state]),
    p.state === "off" ? h("span.commit.muted", {}, copy.phases.off) : null,
    commitLines(p));
}

const phases = () => h("ol.phases", { "aria-label": copy.phases.label }, phaseSummary(rec).map(phase));

/** One row per reason a failed check blocks the milestone: the reason, and how many findings give it. */
function reasonRows(latest, failed) {
  return failed.flatMap((f) => Object.entries(f.groups).filter(([, list]) => list.length).map(([kind, list]) => ({
    family: f.family, kind, count: list.length, latest })));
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

function reasonRow(r, families) {
  const reason = copy.checks.groups[r.kind];
  const words = families.length > 1 ? `${checkName(r.family)} · ${reason}` : reason;
  return h("tr", {},
    h("th", { scope: "row" }, status(r.kind === "blocked" ? "fail" : "warn", words)),
    h("td.num", {}, String(r.count)),
    h("td.go", {}, h("button.btn.btn-icon.btn-quiet", { type: "button", "data-key": `blocker:${r.family}:${r.kind}`,
      "aria-label": copy.blocker.openLabel(checkName(r.family), reason), title: copy.blocker.open,
      onClick: () => openCheck(r.latest, r.family, r.kind) }, icon("arrow-up-right"))));
}

function blocker() {
  const latest = byLabel(rec, rec.latest);
  const b = blockerFor(rec, latest);
  const name = copy.milestones[b.milestone] ?? b.milestone;
  if (!latest.checks.length) return h("div.blocker", {}, status("nodata", copy.blocker.noChecks(latest.label)));
  if (!b.failed.length) return h("div.blocker", {}, status("pass", copy.blocker.clear(name, latest.label)));
  const rows = reasonRows(latest, b.failed);
  const families = [...new Set(rows.map((r) => r.family))];
  const open = blockerOpen;
  const c = copy.blocker.cols;
  return h(`div.blocker.is-blocked${open ? ".is-open" : ""}`, {},
    h("div.blocker-head", {},
      icon("circle-x"),
      h("strong.blocker-title", {}, term(name, copy.glossary[name]), ` ${copy.blocker.blockedOn(latest.label)}`),
      h("span.blocker-checks", {}, families.map(checkName).join(", ")),
      h("button.blocker-toggle", { type: "button", "data-key": "blocker-toggle", "aria-expanded": String(open), "aria-controls": "blocker-table",
        title: open ? copy.blocker.hide : copy.blocker.show, onClick: () => { blockerOpen = !open; drawBand(); } },
      h("span", {}, copy.blocker.reasons(rows.length)), icon(open ? "chevron-up" : "chevron-down"))),
    h("div.blocker-body", { id: "blocker-table", hidden: !open },
      h("table.data.blocker-table", {},
        h("caption.visually-hidden", {}, copy.blocker.table(name, latest.label)),
        h("thead", {}, h("tr", {}, h("th", { scope: "col" }, c.reason), h("th.num", { scope: "col" }, c.count),
          h("td", {}, h("span.visually-hidden", {}, c.open)))),
        h("tbody", {}, rows.map((r) => reasonRow(r, families))))));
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
    if (["connection", "pending", "ready", "versions", "follow", "version", "page"].some((k) => k in patch)) drawBand();
    if (patch.ready) announce(copy.live.released(patch.ready));
  });
  drawBand();
}
