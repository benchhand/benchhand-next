// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The band at the top of every screen: the project, the five phases with what each committed, the one line that
// says what blocks the next milestone on the latest version, and the live status. Always on screen.

import { copy } from "./copy.js";
import { h, fill, icon, status, term, announce } from "./dom.js";
import { state, set, subscribe } from "./state.js";
import { phaseSummary, blockerFor, byLabel } from "./record.js";
import { show } from "./timeline.js";

let rec = null;

function commitLine(c) {
  if (c.kind === "approved") return h("span.commit", {}, status("pass", copy.phases.approved(c.decision)));
  if (c.kind === "chosen") return h("span.commit", {}, copy.phases.chosen(c.title, c.decision));
  const tip = [copy.phases.staleTip(c.decision, c.version, c.compared), ...c.changed.map((x) => copy.phases.staleRow(x.check, x.was, x.now))].join("\n");
  return h("span.commit.commit-stale", {}, icon("triangle-alert"), term(copy.phases.stale(c.version, c.changed.length), tip));
}

function phases() {
  const t = copy.phases.titles;
  return h("ol.phases", { "aria-label": copy.phases.label }, phaseSummary(rec).map((p) =>
    h(`li.phase.phase-${p.state}`, { "aria-current": p.state === "current" ? "step" : null },
      h("span.phase-title", {}, h("span.phase-mark", { "aria-hidden": "true" }), t[p.id]),
      h("span.phase-state.visually-hidden", {}, copy.phases[p.state]),
      p.state === "off" ? h("span.commit.muted", {}, copy.phases.off) : null,
      p.commits.map(commitLine))));
}

function blocker() {
  const latest = byLabel(rec, rec.latest);
  const b = blockerFor(rec, latest);
  const name = copy.milestones[b.milestone] ?? b.milestone;
  const milestone = term(name, copy.glossary[name]);
  if (!latest.checks.length) return h("p.blocker", {}, status("nodata", copy.blocker.noChecks(latest.label)));
  if (!b.failed.length) return h("p.blocker", {}, status("pass", copy.blocker.clear(name, latest.label)));
  const groupBits = (groups) => Object.entries(groups).filter(([, list]) => list.length).map(([k, list]) => h("span.count", {}, copy.blocker.group[k](list.length)));
  return h("p.blocker.is-blocked", {},
    h("span.blocker-head", {}, icon("circle-x"), h("strong", {}, milestone, ` ${copy.blocker.blockedOn(latest.label)}`)),
    b.failed.map((f) => h("span.blocker-check", {},
      h("button.link", { type: "button", onClick: () => { show(latest.label); set({ tab: "checks" }); } },
        copy.blocker.failed(copy.checks.families[f.family] ?? f.family)),
      groupBits(f.groups))));
}

function live() {
  const l = copy.live;
  const words = { open: l.open, busy: l.busy, closed: l.closed, connecting: l.connecting }[state.connection];
  const bits = [h(`span.live-dot.live-${state.connection}`, { "aria-hidden": "true" }),
    state.connection === "closed" ? term(words, l.closedTip) : h("span", {}, words)];
  if (state.pending) bits.push(h("span.live-build", {}, l.building(state.pending.version, state.pending.percent ?? 0)));
  if (state.ready && state.ready !== state.version) {
    bits.push(h("button.btn.btn-accent", { type: "button", onClick: () => { show(state.ready); set({ ready: null }); } }, l.show(state.ready)));
  }
  return h("div.live", { role: "group", "aria-label": l.label }, bits);
}

function themeSwitch() {
  const root = document.documentElement;
  const dark = root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  return h("button.btn.btn-icon.theme", {
    type: "button", role: "switch", "aria-checked": String(dark), "aria-label": copy.theme.label, title: copy.theme.label,
    onClick: () => { root.dataset.theme = dark ? "light" : "dark"; document.dispatchEvent(new Event("bh:theme")); drawBand(); },
  }, icon(dark ? "sun" : "moon"));
}

export function drawBand() {
  fill(document.getElementById("band"),
    h("div.band-top", {},
      h("p.brand", {}, h("span.product", {}, copy.product), h("span.project", {}, rec.project.id)),
      phases(),
      h("div.band-end", {}, live(), themeSwitch())),
    blocker());
}

export function initBand(record) {
  rec = record;
  subscribe((_s, patch) => {
    if ("connection" in patch || "pending" in patch || "ready" in patch || "versions" in patch) drawBand();
    if (patch.ready) announce(copy.live.released(patch.ready));
  });
  drawBand();
}
