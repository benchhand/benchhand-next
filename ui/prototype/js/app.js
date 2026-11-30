// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The shell: top bar (version picker, search, live status, theme), the stage rail, the main panel and the
// viewer dock. Routes change only the main panel; the dock and the drawer stay mounted.

import { get, onConnection, onEvent, simulate } from "./api.js";
import { state, set, subscribe } from "./state.js";
import { stagePage, liveGates, gateState, OPEN } from "./pages/stage.js";
import { historyPage } from "./pages/history.js";
import { filesPage } from "./pages/files.js";
import { initDock, syncDock } from "./dock.js";
import { initDrawer, closeDetail } from "./drawer.js";
import { initSearch, openSearch } from "./search.js";
import { h, fill, errorState, loading, toast, announce, loadNames } from "./ui.js";

const main = document.getElementById("main");
const ROUTES = {
  stage: (id) => stagePage(main, id),
  history: (_, q) => historyPage(main, q),
  files: (id, q) => filesPage(main, id, q),
};

let lastRoute = "";
const focusKey = (el) => (el.id ? `#${el.id}` : `${el.tagName}|${el.getAttribute("aria-label") ?? ""}|${el.textContent.trim()}`);
function restoreFocus(key) {
  for (const el of main.querySelectorAll("a, button, select, textarea, input, [tabindex]")) {
    if (focusKey(el) === key && !el.disabled) { el.focus({ preventScroll: true }); return; }
  }
  main.focus({ preventScroll: true });
}

function settle(isNew, keep) {
  if (keep) restoreFocus(keep);
  else if (isNew) { main.focus({ preventScroll: true }); main.scrollTop = 0; }
}

/** The route's path, with the empty hash resolved to the current stage. */
const routePath = (flow) => {
  const [path, query] = (location.hash.slice(2) || "").split("?");
  return [path || `stage/${flow.stage}`, query];
};

let railOpen = false;
async function rail() {
  const flow = await get("flow");
  const current = flow.stages.findIndex((s) => s.id === flow.stage);
  const [path] = routePath(flow);
  const [name, id] = path.split("/");
  const here = name === "stage" ? id || flow.stage : null;
  const gateOf = (s) => flow.gates.find((g) => g.stage === s.id);
  const shown = flow.stages.find((s) => s.id === here);
  const nav = document.getElementById("rail");
  nav.classList.toggle("open", railOpen);
  // Under 768 the stage list folds behind this button; History and Files stay beside it.
  const toggle = h("button.btn.stages-toggle", { type: "button", "aria-expanded": String(railOpen), "aria-controls": "stage-list",
    onClick: () => { railOpen = !railOpen; rail(); } },
  shown ? `Stage ${String(shown.index + 1).padStart(2, "0")} · ${shown.title}` : "Stages");
  nav.replaceChildren(
    toggle,
    h("ol.stages", { id: "stage-list" }, flow.stages.map((s) => {
      const g = gateOf(s);
      const where = s.index < current ? "done" : s.index === current ? "now" : "later";
      return h("li", {}, h(`a.stage.${where}`, { href: `#/stage/${s.id}`, "aria-current": s.id === here ? "page" : null },
        h("span.idx", {}, String(s.index + 1).padStart(2, "0")), h("span.name", {}, s.title),
        g ? h(`span.gate.${gateState(g)}`, { title: `Gate: ${gateState(g).replace("_", " ")}` }, h("span.visually-hidden", {}, `, gate ${gateState(g).replace("_", " ")}`)) : null,
        where === "now" ? h("span.visually-hidden", {}, ", current stage") : null));
    })),
    h("ul.places", {},
      h("li", {}, h("a.place", { href: "#/history", "aria-current": name === "history" ? "page" : null }, "History")),
      h("li", {}, h("a.place", { href: "#/files", "aria-current": name === "files" ? "page" : null }, "Files"))));
  needs(flow);
}

/** The top-bar indicator: the open gates, linking to the first one's stage. */
function needs(flow) {
  const open = flow.gates.filter((g) => OPEN.includes(gateState(g)));
  const el = document.getElementById("needs");
  el.hidden = !open.length;
  if (!open.length) return;
  const first = flow.stages.find((s) => s.id === open[0].stage);
  el.href = `#/stage/${first.id}`;
  el.textContent = open.length === 1 ? `${first.title} gate needs you` : `${open.length} gates need you`;
}

const viewTitle = (flow, name, id) => (ROUTES[name] && name !== "stage"
  ? name[0].toUpperCase() + name.slice(1)
  : flow.stages.find((s) => s.id === (id || flow.stage))?.title ?? "Stage");

/** Show the main panel for the hash. A re-render of the same route keeps focus on the control that caused it. */
async function route() {
  const flow = await get("flow");
  const [path, query] = routePath(flow);
  const [name, id] = path.split("/");
  const q = new URLSearchParams(query || "");
  const render = ROUTES[name] || ROUTES.stage;
  if (name !== "history" && state.compare) set({ compare: null });
  const isNew = path !== lastRoute;
  if (isNew) { railOpen = false; closeDetail({ restore: false }); }
  rail();
  document.title = `${viewTitle(flow, name, id)} · benchhand`;
  lastRoute = path;
  const active = document.activeElement;
  const keep = !isNew && active && active !== main && main.contains(active) ? focusKey(active) : null;
  if (isNew) main.replaceChildren(loading());
  try {
    await render(id, q);
    settle(isNew, keep);
  } catch (err) {
    fill(main, errorState("This view didn't load", `${err.message}.`, h("button.btn", { type: "button", onClick: route }, "Try again")));
  }
}
window.addEventListener("hashchange", route);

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

// Live: a disclosure button for the replay menu. Connection changes are spoken by the page's live region.
const live = document.getElementById("live");
const liveText = document.getElementById("live-text");
const liveToggle = document.getElementById("live-toggle");
const liveMenu = document.getElementById("live-menu");
const showLiveMenu = (open) => { liveMenu.hidden = !open; liveToggle.setAttribute("aria-expanded", String(open)); };
liveToggle.addEventListener("click", () => showLiveMenu(liveMenu.hidden));
document.addEventListener("click", (e) => { if (!live.contains(e.target)) showLiveMenu(false); });
live.addEventListener("keydown", (e) => { if (e.key === "Escape" && !liveMenu.hidden) { e.stopPropagation(); showLiveMenu(false); liveToggle.focus(); } });
const LIVE_WORDS = { open: "Live", busy: "Building", closed: "Reconnecting" };
onConnection((s) => {
  const was = live.dataset.state;
  live.dataset.state = s;
  liveText.textContent = LIVE_WORDS[s];
  if (was !== s && s !== "busy") announce(s === "open" ? "Live updates connected." : "Live updates lost. Reconnecting.");
});
document.getElementById("simulate").addEventListener("click", () => { set({ version: "v33" }); simulate("build"); showLiveMenu(false); });
const theme = document.getElementById("theme");
theme.addEventListener("click", () => {
  const dark = document.documentElement.dataset.theme !== "dark";
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  theme.setAttribute("aria-checked", String(dark));
  theme.querySelector(".switch-state").textContent = dark ? "On" : "Off";
  set({ theme: dark ? "dark" : "light" });
});

// The sticky offsets: the dock sits under the top bar (768 and up) or under the stage row (under 768).
const measure = () => {
  const root = document.documentElement.style;
  root.setProperty("--top-h", `${document.querySelector(".topbar").offsetHeight}px`);
  root.setProperty("--rail-h", `${document.getElementById("rail").offsetHeight}px`);
};
const sizes = new ResizeObserver(measure);
sizes.observe(document.querySelector(".topbar"));
sizes.observe(document.getElementById("rail"));
onEvent((e) => {
  if (e.type === "gate.opened") {
    liveGates[e.data.gate] = { state: e.data.state };
    toast(`The ${e.data.gate} gate is ${e.data.state.replace("_", " ")} on ${e.data.version}.`);
    route();
  }
  if (e.type === "job.finished" && e.data.result === "fail") toast(`${e.data.family} check failed on ${e.data.version}: ${e.data.findings} finding.`);
  if (e.type === "gate.decided") rail();
  const said = ANNOUNCE[e.type]?.(e.data);
  if (said) announce(said);
});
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
