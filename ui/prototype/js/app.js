// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The shell: top bar (version, views, search, live status, theme), the stage rail, the reading pane and the
// viewer. Routes change only the reading pane; the viewer stays mounted. The page is a read-only companion to
// the agent conversation: structured access to the record and live views. A decision shows only once the record holds it.

import { get, refresh, onConnection, onEvent, simulate } from "./api.js";
import { state, set, subscribe, RAIL_GROUPING } from "./state.js";
import { stagePage } from "./pages/stage.js";
import { historyPage } from "./pages/history.js";
import { filesPage } from "./pages/files.js";
import { bomPage } from "./pages/bom.js";
import { phasePage, hasView, agentNow } from "./pages/phase.js";
import { initDock, syncDock } from "./dock.js";
import { initDrawer, closeDetail } from "./drawer.js";
import { initSearch, openSearch } from "./search.js";
import { railStatus, stageTitle } from "./gates.js";
import { h, fill, errorState, loading, status, toast, announce, loadNames } from "./ui.js";

const main = document.getElementById("main");
const pane = document.getElementById("pane");
const ROUTES = {
  phase: (id) => phasePage(main, id),
  stage: (id) => stagePage(main, id),
  bom: () => bomPage(main),
  history: (_, q) => historyPage(main, q),
  files: (id, q) => filesPage(main, id, q),
};
const VIEW_TITLES = { bom: "Parts list", history: "History", files: "Files" };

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
  const [flow, versions] = await Promise.all([get("flow"), get("versions")]);
  const version = versions.versions.find((v) => v.label === state.version);
  const [path] = routePath(flow);
  const [name, id] = path.split("/");
  const here = name === "stage" ? id || flow.stage : null;
  const row = (s) => {
    const st = railStatus(s, flow, version);
    return h("li", {}, h("a.stage", { href: `#/stage/${s.id}`, "aria-current": s.id === here ? "page" : null },
      h("span.name", {}, s.title, s.id === flow.stage ? h("span.visually-hidden", {}, ", current stage") : null),
      status(st.status, st.text)));
  };
  const grouped = RAIL_GROUPING === "phases" && flow.phases?.length;
  const phaseHead = (p) => {
    const title = hasView(p) ? h("a.phase-link", { href: `#/phase/${p.id}`, "aria-current": name === "phase" && id === p.id ? "page" : null }, p.title) : p.title;
    return [h("h2.phase-name", { id: `phase-${p.id}` }, title), commitments(flow, p)];
  };
  const off = (p) => p.optional && !p.enabled;
  const list = grouped
    ? h("ol.phases", {}, flow.phases.map((p) => (off(p) ? h("li.phase.off", {}, `${p.title} · off for this project`) : h("li.phase", {}, phaseHead(p),
      h("ol.stages", { "aria-labelledby": `phase-${p.id}` }, p.stages.map((sid) => row(flow.stages.find((s) => s.id === sid))))))))
    : h("ol.stages", {}, flow.stages.map(row));
  const nav = document.getElementById("rail");
  nav.replaceChildren(list);
  nav.classList.toggle("open", railOpen);
  places(name, flow, here);
}

/** What was committed in a phase: each approved gate step in its stages, with version and decision. */
function commitments(flow, phase) {
  const steps = flow.gates.filter((g) => phase.stages.includes(g.stage))
    .flatMap((g) => g.history.filter((x) => x.state === "approved").map((x) => ({ stage: stageTitle(flow, g.stage), ...x })));
  if (!steps.length) return h("p.commit.none", {}, "Nothing committed");
  return h("ul.commits", {}, steps.map((x) => h("li.commit", {}, `${x.stage} approved${x.version ? ` · ${x.version}` : ""} · `, h("span.mono", {}, x.decision))));
}

/** The views in the top bar. Under 1280 the first one opens the stage rail. */
function places(name, flow, here) {
  const link = (href, text, on) => h("a.place", { href, "aria-current": on ? "page" : null }, text);
  fill(document.getElementById("places"),
    h("button.btn.stages-toggle", { type: "button", id: "stages-toggle", "aria-expanded": String(railOpen), "aria-controls": "rail",
      onClick: () => showRail(!railOpen, { focus: true }) }, here ? stageTitle(flow, here) : "Stages"),
    link("#/bom", "Parts list", name === "bom"), link("#/files", "Files", name === "files"), link("#/history", "History", name === "history"));
}

const viewTitle = (flow, name, id) => VIEW_TITLES[name] ?? (name === "phase" ? flow.phases?.find((p) => p.id === id)?.title : null) ?? stageTitle(flow, id || flow.stage);

/** Show the reading pane for the hash. A re-render of the same route keeps focus on the control that caused it. */
async function route() {
  const flow = await get("flow");
  const [path, query] = routePath(flow);
  const [name, id] = path.split("/");
  const q = new URLSearchParams(query || "");
  const render = ROUTES[name] || ROUTES.stage;
  if (name !== "history" && state.compare) set({ compare: null });
  const isNew = path !== lastRoute;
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
