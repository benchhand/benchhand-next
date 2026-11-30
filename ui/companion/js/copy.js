// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// Every fixed label, template, empty state and tooltip on the companion page. Components hold no string
// literals of their own: they take one from here and fill it with record fields. A template is a function
// of record values; it adds no claim the record does not hold.

export const copy = {
  product: "benchhand",
  skip: "Skip to the model",
  theme: { label: "Dark theme", on: "On", off: "Off" },

  phases: {
    label: "Where the design stands",
    titles: {
      brief: "Brief",
      choose: "Choose a design",
      develop: "Develop and verify",
      issue: "Issue a revision",
      make: "Make and test",
    },
    current: "Current",
    done: "Done",
    notReached: "Not reached",
    off: "Off",
    approved: (dr) => `Approved · ${dr}`,
    chosen: (title, dr) => `${title} · ${dr}`,
    stale: (version, n) => `Approved on ${version} · ${n} ${n === 1 ? "result" : "results"} changed since`,
    staleTip: (decision, version, compared) => `Approach approved on ${version} (${decision}). Results that differ on ${compared}:`,
    staleRow: (check, was, now) => `${check}: ${was} → ${now}`,
  },

  blocker: {
    blockedOn: (version) => `blocked on ${version}`,
    failed: (check) => `${check} failed`,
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
    closedTip: "The page gets no live updates from this server. Reload when the preview host runs.",
    connecting: "Connecting",
    building: (v, pct) => `Building ${v} · ${pct}%`,
    buildStep: (step) => step,
    released: (v) => `${v} is ready`,
    show: (v) => `Show ${v}`,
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
    zoomIn: "Zoom in",
    zoomOut: "Zoom out",
    keys: ". Arrow keys turn, Shift and arrows pan, plus and minus zoom, 0 fits.",
    legend: "Colours on the model",
    legendChanges: "Changed parts",
    legendFindings: "Parts with findings",
    legendSelect: "Selected part",
    paint: { changed: "Changed", added: "Added", removed: "Removed", fail: "Failed", warn: "Not verified", select: "Selected" },
    unchanged: (base) => `No part changed since ${base}`,
    sideLabel: (v) => v,
  },

  timeline: {
    label: "Versions",
    step: (v) => v,
    stepName: (v, parts) => `${v}, ${parts.join(", ")}`,
    model: "3D model",
    noModel: "no 3D model",
    gate: (gate, state, dr) => `${gate} ${state} · ${dr}`,
    prev: "Previous version",
    next: "Next version",
    latest: "Latest",
    scrub: "Version",
    building: (v) => `${v}, building`,
    current: "shown",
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
    recordCount: (file, n) => `${file} · ${n} ${n === 1 ? "field" : "fields"}`,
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
    counts: (c) => c,
    outcome: { pass: "passed", fail: "failed", unknown: "not verified", not_applicable: "not applicable" },
    of: (n) => `of ${n}`,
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

  status: { fail: "Failed", warn: "Not verified", pass: "Passed", nodata: "No result", stale: "Stale", accepted: "Accepted, not verified" },

  parts: {
    heading: (v, n) => `Parts on ${v} · ${n}`,
    made: "Made",
    bought: "Bought",
    reference: "Reference geometry",
    referenceTip: "Customer equipment drawn for fit. Not supplied.",
    params: "Parameters",
    paramsOf: (v) => `Values on ${v}`,
    noParams: "No parameters recorded",
    show: "Show on model",
    material: "Material",
    process: "Process",
  },

  files: {
    heading: (v) => `Files for ${v}`,
    groups: { model: "Models", drawing: "Drawings", print: "Print plates", report: "Reports" },
    download: (name, size) => `Download ${name}, ${size}`,
    open: (name) => `Open ${name}`,
    none: (v) => `No files recorded for ${v}`,
    unavailable: "Not served",
    unavailableTip: "The server was started without the record, so this file can't be fetched.",
  },

  load: {
    record: "The record",
    error: (what) => `${what} didn't load`,
    retry: "Try again",
    loading: "Loading",
  },
  units: { kb: (n) => `${n} kB`, mb: (n) => `${n} MB` },
};
