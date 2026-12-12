// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// Print every fixed string and template in js/copy.js as one line of text, so the page's copy can be linted as
// prose: `node ui/companion/tools/copy_text.mjs | slopvac lint --stdin --format json`. A template is filled with
// sample values (a version label, then counts) so the sentence it makes is what gets read.

import { copy } from "../js/copy.js";

const SAMPLE = ["v4", 3, "v36", 2, "GHA-0118"];
const lines = [];

function walk(value, path) {
  if (typeof value === "string") lines.push(value);
  else if (typeof value === "function") {
    try {
      const out = value(...SAMPLE.slice(0, Math.max(1, value.length)));
      if (typeof out === "string") lines.push(out);
    } catch {
      lines.push(`(template ${path} needs other arguments)`);
    }
  } else if (value && typeof value === "object") for (const [k, v] of Object.entries(value)) walk(v, `${path}.${k}`);
}

walk(copy, "copy");
// One string per paragraph, so a label is never read as part of the sentence next to it.
process.stdout.write(`${[...new Set(lines)].map((l) => (/[.?!]$/.test(l) ? l : `${l}.`)).join("\n\n")}\n`);
