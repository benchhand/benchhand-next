// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// Every fixed label, template, empty state and tooltip on the companion page. Components hold no string
// literals of their own: they take one from here and fill it with record fields. A template is a function
// of record values; it adds no claim the record does not hold.

export const copy = {
  product: "benchhand",
  skip: "Skip to the model",
  theme: { label: "Dark theme" },

  phases: {
    pinbar: "Status",
    label: "Where the design stands",
    titles: {
      brief: "Brief",
      choose: "Choose a design",
      develop: "Develop and verify",
      issue: "Issue a revision",
      make: "Make and test",
    },
    short: { brief: "Brief", choose: "Choose", develop: "Develop", issue: "Issue", make: "Make" },
    current: "Current",
    done: "Done",
    notReached: "Not reached",
    off: "Not planned",
    step: (n, total) => `${n}/${total}`,
    stepLabel: (n, total, title) => `Phase ${n} of ${total}: ${title}. Show all phases.`,
    approved: (dr) => `Approved · ${dr}`,
    chosen: (title, dr) => `${title} · ${dr}`,
    stale: (version, n) => `Approved on ${version} · ${n} ${n === 1 ? "result" : "results"} changed since`,
    staleTip: (decision, version, compared) => `Approved on ${version} · ${decision}. Changed on ${compared}:`,
    staleRow: (check, was, now) => `${check}: ${was} → ${now}`,
  },

  blocker: {
    blockedOn: (version) => `blocked on ${version}`,
    failed: (check) => `${check} failed`,
    pinned: (milestone, check) => `${milestone} blocked: ${check.toLowerCase()} failed`,
    pinnedCounts: (counts) => `(${counts.join(" · ")})`,
    pinnedLabel: (milestone, version, check, details) => `${milestone} blocked on ${version}: ${check} failed, ${details}. Show the full status.`,
    clear: (milestone, version) => `No failed check on ${version} blocks ${milestone.toLowerCase()}`,
    noChecks: (version) => `No check results on ${version}`,
    group: {
      blocked: (n) => `${n} insertion ${n === 1 ? "path" : "paths"} blocked`,
      tool: (n) => `${n} tool ${n === 1 ? "envelope" : "envelopes"} missing`,
      unproven: (n) => `${n} ${n === 1 ? "path" : "paths"} not proven clear`,
      other: (n) => `${n} other ${n === 1 ? "finding" : "findings"}`,
    },
  },
  milestones: { design_freeze: "Design freeze", release: "Issue" },
  glossary: {
    "Design freeze": "The version you commit as the design. A failed full check can't be frozen.",
    Issue: "Releasing a frozen version with its files as a revision.",
  },

  live: {
    label: "Live updates",
    open: "Live",
    busy: "Live · receiving",
    closed: "Not connected",
    closedTip: "No live updates. Reload the page to reconnect.",
    connecting: "Connecting",
    follow: "Follow latest",
    followTip: "Show each new version as soon as the agent releases it.",
    building: (v, pct) => `Building ${v} · ${pct}%`,
    released: (v) => `${v} is ready`,
    ready: (v) => `${v} ready`,
    checkDone: (family, v, result) => `${family} on ${v}: ${result}`,
    announceRelease: (v) => `${v} released. The model now shows ${v}.`,
  },

  viewer: {
    region: "Model",
    canvas: (v) => `3D model of ${v}`,
    title: (v) => v,
    comparedWith: (base) => `compared with ${base}`,
    nearestModel: (v) => `model ${v}`,
    modes: { label: "Compare", single: "Single", overlay: "Overlay", side: "Side by side" },
    base: "Compare with",
    baseOption: (v) => v,
    baseNoModel: (v) => `${v} (no model)`,
    noModel: (v) => `No 3D model for ${v}`,
    noModelNext: (v) => `Show ${v}`,
    noModelHint: (v) => `${v} is the nearest version with a model.`,
    loading: (v) => `Loading ${v}`,
    error: (v) => `The ${v} model didn't load`,
    retry: "Try again",
    fit: "Fit model to view",
    camera: "Move camera",
    orbit: { left: "Turn left", right: "Turn right", up: "Tilt up", down: "Tilt down" },
    pan: { left: "Pan left", right: "Pan right", up: "Pan up", down: "Pan down" },
    padRows: { turn: "Turn", pan: "Pan", zoom: "Zoom" },
    zoomIn: "Zoom in",
    zoomOut: "Zoom out",
    keys: ". Arrow keys turn, Shift and arrows pan, plus and minus zoom, 0 fits.",
    legend: "Colours on the model",
    paint: { changed: "Changed", added: "Added", removed: "Removed", fail: "Failed", warn: "Not verified", select: "Selected" },
  },

  timeline: {
    label: "Versions",
    stepName: (v, parts) => `${v}, ${parts.join(", ")}`,
    model: "3D model",
    noModel: "no 3D model",
    gate: (gate, state, dr) => `${gate} ${state} · ${dr}`,
    prev: "Previous version",
    next: "Next version",
    latest: "Latest",
    scrub: "Version",
    building: (v) => `${v}, building`,
    base: "compared",
  },

  tabs: { label: "Record of the shown version", changes: "Changes", checks: "Checks", parts: "Parts", files: "Files" },

  changes: {
    heading: (from, to) => `${from} → ${to}`,
    parts: "Parts",
    noDiff: (from, to) => `No recorded diff between ${from} and ${to}`,
    partSet: "Part list",
    noChange: (from, to) => `No part changed between ${from} and ${to}`,
    samePartList: (from, to) => `${from} and ${to} list the same parts`,
    noBase: (v) => `${v} is the first version`,
    change: { changed: "Changed", added: "Added", removed: "Removed" },
    records: "Record files",
    field: (file, path) => `${file} · ${path}`,
    empty: "none",
    was: "was",
    now: "now",
  },

  checks: {
    heading: (v) => `Checks on ${v}`,
    families: {
      "assembly-access": "Assembly access",
      cad: "CAD validity",
      fea: "Load simulation",
      sweep: "Motion sweep",
      process: "Process",
      "stop-reaction": "Stop reaction",
    },
    familyTip: {
      "assembly-access": "Can each part and tool reach its place in assembly order.",
      cad: "Each solid is valid and closed.",
      fea: "Stress and safety factor under the recorded loads.",
      sweep: "Clearance between parts over each joint's range.",
    },
    outcome: { pass: "passed", fail: "failed", unknown: "not verified", not_applicable: "not applicable" },
    passedOf: (n, total) => `${n} of ${total} passed`,
    noResult: (v) => `No result on ${v}`,
    none: (v) => `No check ran on ${v}`,
    groups: {
      blocked: "Insertion path blocked",
      tool: "Tool envelope missing",
      unproven: "Path not proven clear",
      other: "Other findings",
    },
    segments: (n) => `${n} ${n === "1" ? "segment" : "segments"}`,
  },

  status: { fail: "Failed", warn: "Not verified", pass: "Passed", nodata: "No result" },

  parts: {
    heading: (v, n) => `Parts on ${v} · ${n}`,
    made: "Made",
    bought: "Bought",
    reference: "Reference geometry",
    referenceTip: "Customer equipment drawn for fit. Not supplied.",
    params: "Parameters",
    paramsOf: (v) => `Values on ${v}`,
    noParams: "No parameters recorded",
    material: "Material",
    withUnit: (value, unit) => `${value} ${unit}`,
  },

  files: {
    heading: (v) => `Files for ${v}`,
    groups: { model: "Models", drawing: "Drawings", print: "Print plates", report: "Reports" },
    download: (name, size) => `Download ${name}, ${size}`,
    open: (name) => `Open ${name}`,
    none: (v) => `No files recorded for ${v}`,
    unavailable: "No download available",
  },

  load: {
    record: "The record",
    error: (what) => `${what} didn't load`,
    retry: "Try again",
  },
  units: { kb: (n) => `${n} kB`, mb: (n) => `${n} MB` },
};
