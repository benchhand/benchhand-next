// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The page's only door to the record: the preview-host HTTP API, which the prototype's mock serves as JSON
// files under /api/ (ui/prototype/HANDOVER.md, "Proposed preview-host API"). The event stream is GET
// /api/events (Server-Sent Events). `?live=replay` plays the recorded stream in api/mock/events.json instead.

const cache = new Map();

/** GET /api/<path>, cached until `refresh(path)`. */
export async function get(path) {
  if (!cache.has(path)) {
    cache.set(path, fetch(`api/${path}.json`).then((res) => {
      if (!res.ok) throw new Error(`GET /api/${path} returned ${res.status}`);
      return res.json();
    }));
  }
  try {
    return await cache.get(path);
  } catch (err) {
    cache.delete(path);
    throw err;
  }
}
export const refresh = (path) => cache.delete(path);

/** The precomputed diff pairs the mock holds (ui/prototype/api/diff/). */
export const DIFF_PAIRS = [["v26", "v29"], ["v29", "v33"], ["v33", "v36"], ["v26", "v33"], ["v29", "v36"], ["v26", "v36"]];
export const diff = (from, to) => get(`diff/${from}-${to}`);

const listeners = new Set();
const connectionListeners = new Set();
let connection = "connecting";

export function onEvent(fn) { listeners.add(fn); return () => listeners.delete(fn); }
export function onConnection(fn) { connectionListeners.add(fn); fn(connection); return () => connectionListeners.delete(fn); }
function setConnection(next) { connection = next; for (const fn of connectionListeners) fn(next); }
function dispatch(type, data) { for (const fn of listeners) fn({ type, data }); }

export const REPLAY = new URLSearchParams(location.search).get("live") === "replay";
const TYPES = ["record.changed", "job.queued", "job.started", "job.finished", "build.started", "build.progress",
  "build.finished", "glb.released", "gate.opened", "gate.decided", "facts.changed"];

/** Connect to the stream, or start the recorded replay. The replay's first event is the version it builds. */
export async function connect({ delay = Number(new URLSearchParams(location.search).get("at") ?? 1500) } = {}) {
  if (REPLAY) {
    const script = (await get("mock/events")).build;
    setConnection("open");
    setTimeout(() => {
      setConnection("busy");
      for (const step of script) setTimeout(() => dispatch(step.type, step.data), step.at);
      setTimeout(() => setConnection("open"), Math.max(...script.map((s) => s.at)) + 50);
    }, delay);
    return;
  }
  if (!("EventSource" in window)) { setConnection("closed"); return; }
  const source = new EventSource("api/events");
  source.onopen = () => setConnection("open");
  source.onerror = () => setConnection(source.readyState === EventSource.CLOSED ? "closed" : "connecting");
  for (const type of TYPES) source.addEventListener(type, (e) => dispatch(type, JSON.parse(e.data)));
}

/** The version the replay builds, so the page can start from the record as it stood before it. */
export async function replayTarget() {
  if (!REPLAY) return null;
  const script = (await get("mock/events")).build;
  return script.find((s) => s.type === "glb.released")?.data.version ?? null;
}
