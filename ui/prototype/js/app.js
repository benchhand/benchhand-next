// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The shell: top bar (version picker, search, live status, theme), the stage rail, the main panel and the
// viewer dock. Routes change only the main panel; the dock and the drawer stay mounted.

import { get, onConnection, onEvent, simulate, dropConnection } from "./api.js";
import { state, set, subscribe } from "./state.js";
import { stagePage, liveGates, gateState } from "./pages/stage.js";
import { historyPage } from "./pages/history.js";
import { filesPage } from "./pages/files.js";
import { initDock, syncDock } from "./dock.js";
import { initDrawer } from "./drawer.js";
import { initSearch, openSearch } from "./search.js";
import { h, errorState, loading, toast, announce } from "./ui.js";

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

async function rail() {
  const flow = await get("flow");
  const current = flow.stages.findIndex((s) => s.id === flow.stage);
  const [path] = (location.hash.slice(2) || "").split("?");
  const [name, id] = path.split("/");
  const here = name === "stage" ? id || flow.stage : null;
  const gateOf = (s) => flow.gates.find((g) => g.stage === s.id);
  document.getElementById("rail").replaceChildren(
    h("ol.stages", {}, flow.stages.map((s) => {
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
  // On the narrow strip, keep the current entry in view.
  document.querySelector("#rail [aria-current]")?.scrollIntoView({ block: "nearest", inline: "nearest" });
}

const viewTitle = (flow, name, id) => (ROUTES[name] && name !== "stage"
  ? name[0].toUpperCase() + name.slice(1)
  : flow.stages.find((s) => s.id === (id || flow.stage))?.title ?? "Stage");

/** Show the main panel for the hash. A re-render of the same route keeps focus on the control that caused it. */
async function route() {
  const flow = await get("flow");
  const [path, query] = (location.hash.slice(2) || `stage/${flow.stage}`).split("?");
  const [name, id] = path.split("/");
  const q = new URLSearchParams(query || "");
  const render = ROUTES[name] || ROUTES.stage;
  if (name !== "history" && state.compare) set({ compare: null });
  rail();
  document.title = `${viewTitle(flow, name, id)} · benchhand`;
  const isNew = path !== lastRoute;
  lastRoute = path;
  const active = document.activeElement;
  const keep = !isNew && active && active !== main && main.contains(active) ? focusKey(active) : null;
  if (isNew) main.replaceChildren(loading());
  try {
    await render(id, q);
    settle(isNew, keep);
  } catch (err) {
    main.replaceChildren(errorState("This view didn't load", `${err.message}.`, h("button.btn", { type: "button", onClick: route }, "Try again")));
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
const live = document.getElementById("live");
const liveText = document.getElementById("live-text");
onConnection((s) => {
  live.dataset.state = s;
  liveText.textContent = { open: "Live", busy: "Building", closed: "Reconnecting" }[s];
});
document.getElementById("simulate").addEventListener("click", () => { set({ version: "v33" }); simulate("build"); live.open = false; });
document.getElementById("drop").addEventListener("click", () => { dropConnection(); live.open = false; });
const theme = document.getElementById("theme");
theme.addEventListener("click", () => {
  const dark = document.documentElement.dataset.theme !== "dark";
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  theme.setAttribute("aria-pressed", String(dark));
  set({ theme: dark ? "dark" : "light" });
});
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
topbar().then(() => Promise.all([route(), syncDock()])).catch((err) => {
  main.replaceChildren(errorState("The record didn't load", `${err.message}.`, h("button.btn", { type: "button", onClick: () => location.reload() }, "Reload")));
});
