// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// Hash router and the shell: the header's live status, replay controls and theme.

import { get, onConnection, onEvent, simulate, dropConnection } from "./api.js";
import { flowPage, stagePage, gatePage, liveGates } from "./pages/flow.js";
import { viewerPage } from "./pages/viewer.js";
import { recordPage, diffPage, versionsPage, conceptPage, galleryPage, eventsPage } from "./pages/record.js";
import { h, errorState, loading, toast } from "./ui.js";

const main = document.getElementById("main");
const ROUTES = {
  flow: () => flowPage(main),
  stage: (id) => stagePage(main, id),
  gate: (id, q) => gatePage(main, id, q),
  viewer: (_, q) => viewerPage(main, q),
  diff: (_, q) => diffPage(main, q),
  versions: () => versionsPage(main),
  record: (id, q) => recordPage(main, id, q),
  concept: () => conceptPage(main),
  gallery: () => galleryPage(main),
  events: () => eventsPage(main),
};
const TITLES = { flow: "Flow", stage: "Walkthrough", gate: "Gate card", viewer: "Viewer", diff: "Compare", versions: "Versions", record: "Record", concept: "Concepts", gallery: "Gallery", events: "Events" };

let lastRoute = "";
async function route() {
  const [path, query] = (location.hash.slice(2) || "flow").split("?");
  const [name, id] = path.split("/");
  const q = new URLSearchParams(query || "");
  const render = ROUTES[name] || ROUTES.flow;
  if (name !== "gate") document.body.classList.remove("embed");
  for (const a of document.querySelectorAll("#nav a")) {
    a.toggleAttribute("aria-current", a.getAttribute("href").split("/")[1].split("?")[0] === name);
    if (a.hasAttribute("aria-current")) a.setAttribute("aria-current", "page");
  }
  document.title = `${TITLES[name] ?? "Flow"}${id ? ` · ${id}` : ""} · benchhand`;
  const isNew = path !== lastRoute;
  lastRoute = path;
  if (isNew) main.replaceChildren(loading());
  try {
    await render(id, q);
    if (isNew) main.focus({ preventScroll: true });
  } catch (err) {
    main.replaceChildren(errorState("This page didn't load", `${err.message}. The preview host may have stopped.`,
      h("button.btn", { type: "button", onClick: route }, "Try again")));
  }
}
window.addEventListener("hashchange", route);

// Header.
get("project").then((p) => { document.getElementById("project").textContent = `${p.id} · ${p.units}`; })
  .catch(() => { document.getElementById("project").textContent = "Record unavailable"; });
const live = document.getElementById("live");
const liveText = document.getElementById("live-text");
onConnection((s) => {
  live.dataset.state = s;
  liveText.textContent = { open: "Live", busy: "Building", closed: "Reconnecting" }[s];
});
document.getElementById("simulate").addEventListener("click", () => {
  toast("Replaying the v33 to v36 build. Open the viewer to watch the model swap.");
  simulate("build");
});
document.getElementById("drop").addEventListener("click", dropConnection);
const theme = document.getElementById("theme");
theme.addEventListener("click", () => {
  const dark = document.documentElement.dataset.theme !== "dark";
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  theme.setAttribute("aria-pressed", String(dark));
  route();
});
onEvent((e) => {
  if (e.type === "gate.opened") {
    liveGates[e.data.gate] = { state: e.data.state };
    toast(`The ${e.data.gate} gate is ${e.data.state.replace("_", " ")} on ${e.data.version}.`);
    if (/^#\/(flow|gate)/.test(location.hash || "#/flow")) route();
  }
  if (e.type === "job.finished" && e.data.result === "fail") toast(`${e.data.family} check failed on ${e.data.version}: ${e.data.findings} finding.`);
});

route();
