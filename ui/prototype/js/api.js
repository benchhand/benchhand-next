// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The page's only door to the record: the preview-host HTTP API (HANDOVER.md, "Proposed preview-host API").
// In the prototype each GET maps to a JSON file under /api/ that tools/build_api.py wrote, and the event
// stream is a scripted player that stands in for GET /api/events (Server-Sent Events).

const cache = new Map();

/** Mock toggle: `?make=on` in the page URL turns on the optional Make and test phase, as a project would in
 * its flow profile. */
const MAKE_ON = new URLSearchParams(location.search).get("make") === "on";
const withToggles = (path, body) => {
  if (path === "flow" && MAKE_ON) for (const p of body.phases ?? []) if (p.id === "make") p.enabled = true;
  return body;
};

/** GET /api/<path>. Endpoints with a query (diff, history) map to a file named after the query. */
export async function get(path) {
  if (!cache.has(path)) {
    cache.set(path, fetch(`api/${path}.json`).then((res) => {
      if (!res.ok) throw new Error(`GET /api/${path} returned ${res.status}`);
      return res.json();
    }).then((body) => withToggles(path, body)));
  }
  try {
    return await cache.get(path);
  } catch (err) {
    cache.delete(path);
    throw err;
  }
}

/** Drop a cached GET, so the next read fetches the record again (after an event says it changed). */
export const refresh = (path) => cache.delete(path);

/** GET /api/diff?from=&to=. The prototype ships every pair of the four versions it has GLBs for. */
export const diff = (from, to) => get(`diff/${from}-${to}`);
export const DIFF_PAIRS = [["v26", "v29"], ["v29", "v33"], ["v33", "v36"], ["v26", "v33"], ["v29", "v36"], ["v26", "v36"]];

// The event stream. Real: `new EventSource("/api/events")`, one-way, with Last-Event-ID resume. The mock
// keeps the same surface: subscribers get {id, type, data} and a connection state.
const listeners = new Set();
const stateListeners = new Set();
let connection = "open";
let seq = 100;
let timers = [];

export function onEvent(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}
export function onConnection(fn) {
  stateListeners.add(fn);
  fn(connection);
  return () => stateListeners.delete(fn);
}
function setConnection(next) {
  connection = next;
  for (const fn of stateListeners) fn(next);
}
export function dispatch(type, data) {
  seq += 1;
  const event = { id: String(seq), type, data };
  for (const fn of listeners) fn(event);
  return event;
}

/** Replay a scripted event list from api/mock/events.json. */
export async function simulate(name) {
  stopSimulation();
  const script = (await get("mock/events"))[name];
  setConnection("busy");
  for (const step of script) {
    timers.push(setTimeout(() => dispatch(step.type, step.data), step.at));
  }
  const end = Math.max(...script.map((s) => s.at)) + 50;
  timers.push(setTimeout(() => setConnection("open"), end));
}
export function stopSimulation() {
  for (const t of timers) clearTimeout(t);
  timers = [];
  setConnection("open");
}
/** Drop the stream to show the reconnecting state. EventSource retries on its own. */
export function dropConnection() {
  stopSimulation();
  setConnection("closed");
  timers.push(setTimeout(() => setConnection("open"), 3000));
}
