// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The shell: top bar (version, views, search, live status, theme), the stage rail, the reading pane and the
// viewer. Routes change only the reading pane; the viewer stays mounted. The page is a read-only companion to
// the agent conversation: structured access to the record and live views. A decision shows only once the record holds it.

import { get, refresh, onConnection, onEvent, simulate } from "./api.js";
import { state, set, subscribe } from "./state.js";
import { stagePage } from "./pages/stage.js";
import { historyPage } from "./pages/history.js";
import { filesPage } from "./pages/files.js";
import { bomPage } from "./pages/bom.js";
import { checksPage } from "./pages/checks.js";
import { phasePage, hasView, agentNow } from "./pages/phase.js";
import { initDock, syncDock } from "./dock.js";
import { initDrawer, closeDetail } from "./drawer.js";
import { initSearch, openSearch } from "./search.js";
import { stageTitle } from "./gates.js";
import { h, fill, errorState, loading, status, toast, announce, loadNames } from "./ui.js";

const main = document.getElementById("main");
const pane = document.getElementById("pane");
const ROUTES = {
  phase: (id) => phasePage(main, id),
  stage: (id) => stagePage(main, id),
  bom: () => bomPage(main),
  checks: () => checksPage(main),
  history: (_, q) => historyPage(main, q),
  files: (id, q) => filesPage(main, id, q),
};
const VIEW_TITLES = { bom: "Parts", checks: "Checks", history: "History", files: "Files" };

let lastRoute = "";
const focusKey = (el) => (el.id ? `#${el.id}` : `${el.tagName}|${el.getAttribute("aria-label") ?? ""}|${el.textContent.trim()}`);
function restoreFocus(key) {
  for (const el of main.querySelectorAll("a, button, select, input, [tabindex]")) {
    if (focusKey(el) === key && !el.disabled) { el.focus({ preventScroll: true }); return; }
  }
  main.focus({ preventScroll: true });
}

/** The route's path. The empty hash opens the current phase's main view, or the current stage when the page
 * has no view for that phase. */
const currentPhase = (flow) => flow.phases?.find((p) => p.stages.includes(flow.stage));
const routePath = (flow) => {
  const [path, query] = (location.hash.slice(2) || "").split("?");
  const phase = currentPhase(flow);
  return [path || (hasView(phase) ? `phase/${phase.id}` : `stage/${flow.stage}`), query];
};

// The stage rail. From 1280 up it is a column; under 1280 the Stages button shows it over the reading pane.
let railOpen = false;
function showRail(open, { focus = false } = {}) {
  railOpen = open;
  const rail = document.getElementById("rail");
  rail.classList.toggle("open", open);
  document.getElementById("stages-toggle")?.setAttribute("aria-expanded", String(open));
  if (open && focus) rail.querySelector("a[aria-current]")?.focus();
}

async function rail() {
  const [flow, phases] = await Promise.all([get("flow"), get("mock/phases")]);
  const [path] = routePath(flow);
  const [name, id] = path.split("/");
  const here = name === "stage" ? id || flow.stage : null;
  const current = currentPhase(flow);
  const off = (p) => p.optional && !p.enabled;
  const phaseRow = (p) => h("li.phase", {},
    h("a.phase-link", { href: `#/phase/${p.id}`, "aria-current": (name === "phase" && id === p.id) || (here && p.stages.includes(here)) ? "page" : null },
      h("span.name", {}, p.title),
      p === current ? h("span.phase-now", {}, "Current phase") : null),
    commitments(flow, p, phases.stale));
  const nav = document.getElementById("rail");
  nav.replaceChildren(h("h2.visually-hidden", {}, "Phases"),
    h("ol.phases", {}, flow.phases.map((p) => (off(p) ? h("li.phase.off", {}, `${p.title} · off for this project`) : phaseRow(p)))));
  nav.classList.toggle("open", railOpen);
  places(name, id, current);
}

/** What was committed in a phase: each approved gate step in its stages, with version and decision. An approval
 * whose results have changed since (GET /api/phases `stale`, proposed) shows as stale, not as approved. */
function commitments(flow, phase, stale = []) {
  const steps = flow.gates.filter((g) => phase.stages.includes(g.stage))
    .flatMap((g) => g.history.filter((x) => x.state === "approved").map((x) => ({ gate: g.id, stage: stageTitle(flow, g.stage), ...x })));
  if (!steps.length) return h("p.commit.none", {}, "Nothing committed");
  return h("ul.commits", {}, steps.map((x) => {
    const old = stale.find((s) => s.gate === x.gate && s.decision === x.decision);
    if (old) return h("li.commit.stale", {}, `${x.stage} · `, h("span.mono", {}, x.decision), status("stale", `Approved on ${old.approved_on} · ${old.changed.length} results changed since`));
    return h("li.commit", {}, `${x.stage} approved${x.version ? ` · ${x.version}` : ""} · `, h("span.mono", {}, x.decision));
  }));
}

/** The workbench tabs in the top bar: the phase's overview, then Parts, Checks, Files and History / Compare,
 * the same from every phase. Under 1280 the first control opens the phase rail. */
let lastPhase = null;
function places(name, id, current) {
  if (name === "phase") lastPhase = id;
  const link = (href, text, on) => h("a.place", { href, "aria-current": on ? "page" : null }, text);
  fill(document.getElementById("places"),
    h("button.btn.stages-toggle", { type: "button", id: "stages-toggle", "aria-expanded": String(railOpen), "aria-controls": "rail",
      onClick: () => showRail(!railOpen, { focus: true }) }, "Phases"),
    link(`#/phase/${lastPhase ?? current?.id}`, "Overview", name === "phase" || name === "stage"),
    link("#/bom", "Parts", name === "bom"), link("#/checks", "Checks", name === "checks"), link("#/files", "Files", name === "files"),
    link("#/history", ["History", h("span.place-more", {}, "\u00a0/ Compare")], name === "history"));
}

const viewTitle = (flow, name, id) => VIEW_TITLES[name] ?? (name === "phase" ? flow.phases?.find((p) => p.id === id)?.title : null) ?? stageTitle(flow, id || flow.stage);

/** Show the reading pane for the hash. A re-render of the same route keeps focus on the control that caused it. */
async function route() {
  const flow = await get("flow");
  const [path, query] = routePath(flow);
  const [name, id] = path.split("/");
  const q = new URLSearchParams(query || "");
  const render = ROUTES[name] || ROUTES.stage;
  const isNew = path !== lastRoute;
  // A compare set on History or on Develop's candidates stays while that view stays; leaving it ends it.
  if (isNew && name !== "history" && state.compare) set({ compare: null });
  if (isNew) { showRail(false); closeDetail({ restore: false }); }
  rail();
  document.title = `${viewTitle(flow, name, id)} · benchhand`;
  lastRoute = path;
  const active = document.activeElement;
  const keep = !isNew && active && active !== main && main.contains(active) ? focusKey(active) : null;
  if (isNew) main.replaceChildren(loading());
  try {
    await render(id, q);
    if (keep) restoreFocus(keep);
    else if (isNew) { pane.scrollTop = 0; main.focus({ preventScroll: true }); }
  } catch (err) {
    fill(main, errorState("This view didn't load", `${err.message}.`, h("button.btn", { type: "button", onClick: route }, "Try again")));
  }
}
window.addEventListener("hashchange", route);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && railOpen) { showRail(false); document.getElementById("stages-toggle")?.focus(); }
});

document.querySelector(".skip").addEventListener("click", (e) => { e.preventDefault(); main.focus(); });

// Top bar.
async function topbar() {
  const [p, versions] = await Promise.all([get("project"), get("versions")]);
  document.getElementById("project").textContent = p.id;
  state.version = state.version || versions.latest;
  const pick = document.getElementById("version");
  pick.replaceChildren(...versions.versions.slice().reverse().map((v) => h("option", { value: v.label, selected: v.label === state.version ? true : null },
    `${v.label}${v.label === versions.latest ? " · latest" : ""}${v.sealed ? " · sealed" : ""}`)));
  pick.addEventListener("change", () => set({ version: pick.value }));
  subscribe((s, patch) => {
    if (!("version" in patch)) return;
    pick.value = s.version;
    if (!location.hash.startsWith("#/history")) route();
  });
}
document.getElementById("search-open").addEventListener("click", openSearch);
if (/Mac|iPhone|iPad/.test(navigator.userAgent)) document.getElementById("search-kbd").textContent = "⌘K";

// Live: the event stream's state. The prototype's stream is a scripted replay (window.__bhReplay() runs it).
const live = document.getElementById("live");
const liveText = document.getElementById("live-text");
const LIVE_WORDS = { open: "Live", busy: "Building", closed: "Live updates paused" };
onConnection((s) => {
  const was = live.dataset.state;
  live.dataset.state = s;
  liveText.textContent = LIVE_WORDS[s];
  if (was !== s && s !== "busy") announce(s === "open" ? "Live updates connected." : "Live updates paused. Showing the last recorded review.");
});
window.__bhReplay = () => { set({ version: "v33" }); simulate("build"); };

// Theme: follows the system's colour scheme until the switch sets it for the session.
const theme = document.getElementById("theme");
const systemDark = window.matchMedia("(prefers-color-scheme: dark)");
let themeChosen = false;
function applyTheme(dark) {
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  theme.setAttribute("aria-checked", String(dark));
  if (state.theme !== (dark ? "dark" : "light")) set({ theme: dark ? "dark" : "light" });
}
applyTheme(systemDark.matches);
systemDark.addEventListener("change", (e) => { if (!themeChosen) applyTheme(e.matches); });
theme.addEventListener("click", () => {
  themeChosen = true;
  applyTheme(document.documentElement.dataset.theme !== "dark");
});

/** A gate event confirms nothing on its own: reread the flow, and report the decision only when the record
 * holds it for that gate and version. */
async function confirmDecision(data) {
  refresh("flow");
  const flow = await get("flow");
  const gate = flow.gates.find((g) => g.id === data.gate);
  const step = gate?.history.find((x) => x.decision === data.decision && x.version === data.version);
  if (step) {
    const what = step.state === "void" ? "reopened" : step.state === "approved" ? "approved" : "recorded";
    toast(`${stageTitle(flow, gate.stage)} on ${step.version} ${what} · ${step.decision}`);
  }
  route();
}
onEvent((e) => {
  if (e.type === "gate.decided" || e.type === "gate.opened") confirmDecision(e.data);
  if (e.type === "record.changed" && /requirements/.test(e.data.path ?? "")) { refresh("requirements"); route(); }
  if (e.type === "job.finished" && e.data.result === "fail") toast(`${e.data.family} check failed on ${e.data.version} · ${e.data.findings} findings`);
  // What the agent is doing now, from the live stream.
  const doing = AGENT_NOW[e.type]?.(e.data);
  if (doing) {
    agentNow.text = doing;
    const line = document.getElementById("agent-now");
    if (line) line.textContent = doing;
  }
  const said = ANNOUNCE[e.type]?.(e.data);
  if (said) announce(said);
});
const AGENT_NOW = {
  "build.started": (d) => `Building ${d.version}`,
  "build.progress": (d) => `Building · ${d.percent}% · ${d.step}`,
  "build.finished": (d) => `Build of ${d.version} finished: ${d.result}`,
  "job.queued": (d) => `${d.family ?? "Check"} queued on ${d.version ?? "the build"}`,
  "job.finished": (d) => `${d.family} check ${d.result === "fail" ? "failed" : "passed"} on ${d.version}`,
};
const ANNOUNCE = {
  "record.changed": (d) => `${d.path} changed.`,
  "build.started": (d) => `Build of ${d.version} started.`,
  "build.progress": (d) => `Build ${d.percent}%: ${d.step}.`,
  "build.finished": (d) => `Build of ${d.version} finished: ${d.result}.`,
  "glb.released": (d) => `The ${d.version} model is ready.`,
  "job.finished": (d) => (d.result === "fail" ? null : `${d.family} check passed on ${d.version}.`),
};

initDrawer();
initSearch();
initDock();
loadNames().then(topbar).then(() => Promise.all([route(), syncDock()])).catch((err) => {
  fill(main, errorState("The record didn't load", `${err.message}.`, h("button.btn", { type: "button", onClick: () => location.reload() }, "Reload")));
});
