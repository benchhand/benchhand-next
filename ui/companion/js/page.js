// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The pages of the two phases with a record of their own. Brief holds the intent decision and the requirements;
// Choose a design holds the variant decision, the alternatives it weighed with the chosen one marked, any approval
// in that phase whose check results changed since, and the concept study. Each page replaces the workbench under
// the band; Back or Escape returns to it, and the browser's Back does the same.

import { copy } from "./copy.js";
import { get } from "./api.js";
import { h, fill, status, icon, fmt, skeleton, errorState, term } from "./dom.js";
import { lightboxImage } from "./lightbox.js";
import { state, set, subscribe, readPage, readHidden } from "./state.js";
import { phaseSummary } from "./record.js";

let rec = null;
let entered = false;   // the page was opened from the workbench, so Back can pop that history entry
let drawn = null;
const STATUS_OF = Object.fromEntries(Object.entries(copy.status).map(([k, words]) => [words, k]));
const checkName = (family) => copy.checks.families[family] ?? family;
const unitOf = (key) => key.match(/_(mm|deg)$/)?.[1] ?? null;
const withUnit = (key, v) => (unitOf(key) && typeof v === "number" ? copy.parts.withUnit(fmt(v), unitOf(key)) : fmt(v));

const decisionOf = (decisions, gateId) => {
  const g = rec.flow.gates.find((x) => x.id === gateId);
  const a = [...(g?.history ?? [])].reverse().find((x) => x.state === "approved");
  return a ? decisions.find((d) => d.id === a.decision) : null;
};

function decisionBlock(d) {
  if (!d) return null;
  return h("section.decision", { "aria-labelledby": `dr-${d.id}` },
    h("h2.page-section", { id: `dr-${d.id}` }, d.title),
    h("p.muted", {}, copy.brief.decided(d.id, d.date)),
    d.summary ? h("p.prose", {}, d.summary) : null,
    d.refs?.length ? h("p.refs", {}, h("span.muted", {}, copy.brief.refs), d.refs.map((r) => h("span.chip-ref", {}, r))) : null);
}

async function briefPage() {
  const [{ decisions }, req] = await Promise.all([get("decisions"), get("requirements")]);
  const uc = rec.project.use_case ?? {};
  const field = (label, f) => (f?.value ? [h("dt", {}, label), h("dd.prose", {}, f.value)] : null);
  const c = copy.brief.cols;
  return [h("div.page-main", {},
    decisionBlock(decisionOf(decisions, "intent")),
    uc.purpose?.value || uc.users?.value ? h("dl.fields", {}, field(copy.brief.purpose, uc.purpose), field(copy.brief.users, uc.users)) : null),
  h("section.page-aside", { "aria-labelledby": "req-title" },
      h("h2.page-section", { id: "req-title" }, copy.brief.requirementsOf(req.requirements.length)),
      h("table.data.req-table", {},
        h("thead", {}, h("tr", {}, h("th", { scope: "col" }, c.id), h("th", { scope: "col" }, c.text),
          h("th", { scope: "col" }, c.priority), h("th", { scope: "col" }, c.verified))),
        h("tbody", {}, req.requirements.map((r) => h("tr", {},
          h("th", { scope: "row" }, r.id),
          h("td.prose", {}, r.text),
          h("td", {}, copy.brief.priority[r.priority] ?? r.priority),
          h("td", {}, r.verification?.method ? copy.brief.method[r.verification.method] ?? r.verification.method : ""))))))];
}

/** An approval in this phase whose check results changed since: an "Out of date" chip that opens the results it
 * rested on, then and now. */
function staleBlock(c, decisions) {
  const d = decisions.find((x) => x.id === c.decision);
  const tableId = `stale-table-${c.decision}`;
  const table = h("table.data.stale-table", { id: tableId, hidden: true },
    h("caption.visually-hidden", {}, copy.phases.staleList(c.decision)),
    h("thead", {}, h("tr", {}, h("th", { scope: "col" }, copy.phases.staleCheck), h("th", { scope: "col" }, c.version), h("th", { scope: "col" }, c.compared))),
    h("tbody", {}, c.changed.map((x) => h("tr", {}, h("th", { scope: "row" }, checkName(x.check)),
      h("td", {}, status(STATUS_OF[x.was] ?? "nodata", x.was)), h("td", {}, status(STATUS_OF[x.now] ?? "nodata", x.now))))));
  const toggle = (e) => {
    const open = e.currentTarget.getAttribute("aria-expanded") !== "true";
    e.currentTarget.setAttribute("aria-expanded", String(open));
    table.hidden = !open;
  };
  return h("section.stale", { "aria-labelledby": `stale-${c.decision}` },
    h("h2.page-section", { id: `stale-${c.decision}` }, d ? d.title : c.decision),
    h("p.stale-line", {}, term([icon("triangle-alert"), h("span", {}, copy.phases.stale), icon("chevron-down")],
      copy.phases.staleTip(c.version, c.compared), `stale-chip:${c.decision}`,
      { className: "chip-stale", "aria-expanded": "false", "aria-controls": tableId, onClick: toggle })),
    table);
}

/** One alternative: its name, chosen or not, and the record fields it carries. */
function option(o) {
  const params = Object.entries(o.params ?? {});
  return h(`li.option${o.chosen ? ".is-chosen" : ""}`, {},
    h("h3.option-name", {}, h("span", {}, o.label), o.chosen ? status("pass", copy.choose.chosen) : h("span.muted", {}, copy.choose.notChosen)),
    o.summary ? h("p.prose", {}, o.summary) : null,
    params.length ? h("table.data.option-params", {},
      h("caption.visually-hidden", {}, copy.choose.paramsOf(o.label)),
      h("tbody", {}, params.map(([k, v]) => h("tr", {}, h("th", { scope: "row" }, k), h(typeof v === "number" ? "td.val" : "td", {}, withUnit(k, v)))))) : null);
}

const optionLetter = (name) => name.match(/^([A-Z])\b/)?.[1] ?? null;

async function designPage() {
  const [{ decisions }, concepts] = await Promise.all([get("decisions"), get("concepts")]);
  const variant = decisionOf(decisions, "variant");
  const ho = concepts.handoff ?? {};
  const options = [
    ho.variant ? { label: ho.variant.label, chosen: true, summary: ho.variant.summary, params: ho.variant.params } : null,
    ...(ho.alternatives ?? []).map((a) => ({ label: a.label, chosen: a.disposition === "chosen" })),
  ].filter(Boolean);
  const phase = phaseSummary(rec).find((p) => p.id === "choose");
  const stale = phase?.commits.filter((c) => c.kind === "stale") ?? [];
  const total = concepts.scoring?.find((s) => s.criterion === "total");
  const rows = (concepts.scoring ?? []).filter((r) => r.criterion !== "total");
  const study = total ? Object.entries(total).filter(([k]) => k !== "criterion" && k !== "weight")
    .map(([name, score]) => ({ name, score: Number(score), image: concepts.images?.find((i) => i.includes(`concept-${optionLetter(name)}-`)) }))
    .sort((a, b) => b.score - a.score) : [];
  const pictures = study.filter((x) => x.image).map((x) => ({ src: x.image, caption: copy.choose.image(x.name) }));
  return [h("div.page-main", {},
    decisionBlock(variant),
    h("section", { "aria-labelledby": "alt-title" },
      h("h2.page-section", { id: "alt-title" }, variant ? copy.choose.weighed(variant.id) : copy.choose.alternatives),
      h("ul.options", {}, options.map(option)))),
  h("div.page-aside", {},
    stale.map((c) => staleBlock(c, decisions)),
    study.length ? h("section", { "aria-labelledby": "study-title" },
      h("h2.page-section", { id: "study-title" }, copy.choose.study(concepts.study)),
      h("ul.concepts", {}, study.map((s, i) => h("li.concept", {},
        s.image ? lightboxImage(pictures, pictures.findIndex((x) => x.src === s.image), { width: "320", height: "240" }) : null,
        h("span.concept-name", {}, s.name),
        scoreBlock(s, rows, total, i))))) : null)];
}

/** A candidate's score, and a fold with its breakdown: criterion, weight, score and weighted value, then the
 * total. Weighted is weight times score over 5, so the weights' 100 is the most a candidate can reach. */
function scoreBlock(s, rows, total, i) {
  const id = `score-${i}`;
  const has = rows.some((r) => r.weight !== undefined && r[s.name] !== undefined);
  const table = has ? h("table.data.score-table", { id, hidden: true },
    h("caption.visually-hidden", {}, copy.choose.scoreOf(s.name)),
    h("thead", {}, h("tr", {}, ["criterion", "weight", "score", "weighted"].map((c) =>
      h(c === "criterion" ? "th" : "th.num", { scope: "col" }, copy.choose.cols[c])))),
    h("tbody", {}, rows.map((r) => h("tr", {}, h("th", { scope: "row" }, r.criterion),
      h("td.num", {}, fmt(Number(r.weight))), h("td.num", {}, fmt(Number(r[s.name]))),
      h("td.num", {}, fmt(Number(r.weight) * Number(r[s.name]) / 5))))),
    h("tfoot", {}, h("tr", {}, h("th", { scope: "row" }, copy.choose.totalRow), h("td.num", {}, fmt(Number(total.weight))), h("td"),
      h("td.num", {}, fmt(s.score))))) : null;
  const toggle = (e) => {
    const open = e.currentTarget.getAttribute("aria-expanded") !== "true";
    e.currentTarget.setAttribute("aria-expanded", String(open));
    table.hidden = !open;
  };
  return h("div.concept-score", {},
    term([h("span", {}, copy.choose.score), " ", h("span.val", {}, fmt(s.score)), has ? icon("chevron-down") : null],
      copy.choose.scoreTip, `score:${i}`, has ? { className: "score-toggle", "aria-expanded": "false", "aria-controls": id, onClick: toggle } : {}),
    table);
}

const RENDER = { brief: briefPage, design: designPage };
/** The phase each page belongs to. */
export const PHASE_OF = { brief: "brief", design: "choose" };

/** Leave the page for the workbench: pop the history entry the page added, or replace it when opened directly. */
export function closePage() {
  if (entered) history.back();
  else set({ page: null });
}

async function drawPage() {
  const main = document.getElementById("main");
  const el = document.getElementById("page");
  const was = drawn;
  drawn = state.page;
  main.hidden = !!state.page;
  el.hidden = !state.page;
  if (!state.page) {
    fill(el);
    document.title = copy.docTitle;
    window.dispatchEvent(new Event("resize"));   // the viewer was hidden: let it size its canvas again
    if (was) document.querySelector(`[data-key="phase:${PHASE_OF[was]}"]`)?.focus();
    return;
  }
  const title = copy.phases.titles[PHASE_OF[state.page]];
  const body = h(`div.page-body.page-${state.page}`, { "aria-busy": "true" }, skeleton(6));
  fill(el, h("div.page-head", {},
    h("button.btn.btn-quiet.page-back", { type: "button", "data-key": "page-back", "aria-keyshortcuts": "Escape", title: copy.page.backTip,
      onClick: closePage }, icon("arrow-left"), h("span", {}, copy.page.back)),
    h("h1.page-title", { id: "page-title", tabindex: "-1" }, title)), body);
  el.setAttribute("aria-labelledby", "page-title");
  document.title = copy.page.docTitle(title);
  el.querySelector("#page-title").focus();
  try {
    const content = await RENDER[state.page]();
    if (drawn !== state.page) return;
    fill(body, content);
  } catch (err) {
    fill(body, errorState(title, err.message, () => drawPage()));
  } finally {
    body.removeAttribute("aria-busy");
  }
}

/** Escape on a page goes back to the workbench, unless it closed a definition or the lightbox first. */
function escKey(e) {
  if (e.key !== "Escape" || !state.page || e.defaultPrevented) return;
  if (e.target.closest?.("dialog") || document.querySelector("dialog[open]")) return;
  e.preventDefault();
  closePage();
}

export function initPage(record) {
  rec = record;
  subscribe((_s, patch) => {
    if (!("page" in patch)) return;
    if (patch.page && !patch.fromHistory) entered = true;
    if (!patch.page) entered = false;
    drawPage();
  });
  window.addEventListener("popstate", () => set({ page: readPage(), hidden: readHidden(), fromHistory: true }));
  document.addEventListener("keydown", escKey);
  if (state.page) drawPage();
}
