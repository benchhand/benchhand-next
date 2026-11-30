// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The band at the top of every screen: the project, the five phases with what each committed, the one line that
// says what blocks the next milestone on the latest version, the live status and the Follow latest toggle.
// Always on screen. Under 768 px each phase shows its number and short name; its full name and commitments
// open from it as a tooltip, so nothing is dropped at 320.

import { copy } from "./copy.js";
import { h, fill, icon, status, term, announce, keepFocus } from "./dom.js";
import { state, set, subscribe } from "./state.js";
import { phaseSummary, blockerFor, byLabel } from "./record.js";
import { show } from "./timeline.js";

let rec = null;
const checkName = (family) => copy.checks.families[family] ?? family;

function staleTip(c) {
  return [copy.phases.staleTip(c.decision, c.version, c.compared),
    ...c.changed.map((x) => copy.phases.staleRow(checkName(x.check), x.was, x.now))].join("\n");
}

/** A commitment as one line of text, for the narrow tooltip. */
function commitText(c) {
  if (c.kind === "approved") return copy.phases.approved(c.decision);
  if (c.kind === "chosen") return copy.phases.chosen(c.title, c.decision);
  return staleTip(c);
}

function commitLine(c) {
  if (c.kind === "approved") return h("span.commit", {}, status("pass", copy.phases.approved(c.decision)));
  if (c.kind === "chosen") return h("span.commit", {}, copy.phases.chosen(c.title, c.decision));
  return h("span.commit.commit-stale", {}, icon("triangle-alert"), term(copy.phases.stale(c.version, c.changed.length), staleTip(c)));
}

function phase(p, i) {
  const t = copy.phases.titles[p.id];
  const extra = p.state === "off" ? [copy.phases.off] : p.commits.map(commitText);
  const narrow = [`${i + 1}. ${t} · ${copy.phases[p.state]}`, ...extra].join("\n");
  return h(`li.phase.phase-${p.state}`, { "aria-current": p.state === "current" ? "step" : null },
    h("div.phase-wide", {},
      h("span.phase-title", {}, h("span.phase-mark", { "aria-hidden": "true" }), t),
      p.state === "off" ? null : h("span.visually-hidden", {}, copy.phases[p.state]),
      p.state === "off" ? h("span.commit.muted", {}, copy.phases.off) : null,
      p.commits.map(commitLine)),
    h("div.phase-narrow", {}, h("span.phase-mark", { "aria-hidden": "true" }),
      term(h("span", {}, h("span.phase-num", {}, String(i + 1)), h("span.phase-short", {}, copy.phases.short[p.id])), narrow, `phase:${p.id}`)));
}

const phases = () => h("ol.phases", { "aria-label": copy.phases.label }, phaseSummary(rec).map(phase));

function blocker() {
  const latest = byLabel(rec, rec.latest);
  const b = blockerFor(rec, latest);
  const name = copy.milestones[b.milestone] ?? b.milestone;
  if (!latest.checks.length) return h("p.blocker", {}, status("nodata", copy.blocker.noChecks(latest.label)));
  if (!b.failed.length) return h("p.blocker", {}, status("pass", copy.blocker.clear(name, latest.label)));
  const groupBits = (groups) => Object.entries(groups).filter(([, list]) => list.length)
    .map(([k, list]) => h("span.count", {}, copy.blocker.group[k](list.length)));
  return h("p.blocker.is-blocked", {},
    h("span.blocker-head", {}, icon("circle-x"), h("strong", {}, term(name, copy.glossary[name]), ` ${copy.blocker.blockedOn(latest.label)}`)),
    b.failed.map((f) => h("span.blocker-check", {},
      h("button.link", { type: "button", "data-key": `blocker:${f.family}`, onClick: () => { show(latest.label); set({ tab: "checks" }); } },
        copy.blocker.failed(checkName(f.family))),
      groupBits(f.groups))));
}

function live() {
  const l = copy.live;
  const words = { open: l.open, busy: l.busy, closed: l.closed, connecting: l.connecting }[state.connection];
  const bits = [h(`span.live-dot.live-${state.connection}`, { "aria-hidden": "true" }),
    state.connection === "closed" ? term(words, l.closedTip) : h("span", {}, words)];
  if (state.pending) bits.push(h("span.live-build", {}, l.building(state.pending.version, state.pending.percent ?? 0)));
  if (state.ready && state.ready !== state.version) {
    bits.push(h("button.btn.btn-accent", { type: "button", "data-key": "ready",
      onClick: () => { const v = state.ready; set({ ready: null }); show(v); } }, l.ready(state.ready)));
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
      phases(),
      h("div.band-end", {}, live(), themeSwitch())),
    blocker()));
}

export function initBand(record) {
  rec = record;
  subscribe((_s, patch) => {
    if ("connection" in patch || "pending" in patch || "ready" in patch || "versions" in patch || "follow" in patch || "version" in patch) drawBand();
    if (patch.ready) announce(copy.live.released(patch.ready));
  });
  drawBand();
  // The band is sticky under 1024 px: keep focused content clear of it (WCAG 2.4.11).
  new ResizeObserver(() => document.documentElement.style.setProperty("--band-h", `${document.getElementById("band").offsetHeight}px`))
    .observe(document.getElementById("band"));
}
