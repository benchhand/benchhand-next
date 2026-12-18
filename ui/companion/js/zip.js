// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// Download all: every file of the shown version that the record serves, fetched and packed client-side into one
// zip with the vendored fflate (vendor/fflate/fflate.js, MIT). Progress counts the files fetched; a failed fetch
// names the file and stops, so the owner never gets a zip with a file silently missing.

import { zip } from "../vendor/fflate/fflate.js";

/** Fetch `files` ({name, url}) and pack them. `onProgress(done, total)` after each fetch; resolves with a Blob. */
export async function packAll(files, onProgress) {
  const entries = {};
  let done = 0;
  for (const f of files) {
    const res = await fetch(f.url).catch(() => null);
    if (!res?.ok) throw Object.assign(new Error(f.name), { file: f.name });
    // Files already compressed (3MF, GLB) gain nothing from deflate: store them as they are.
    const level = /\.(3mf|glb|png|zip)$/i.test(f.name) ? 0 : 6;
    entries[f.path] = [new Uint8Array(await res.arrayBuffer()), { level }];
    done += 1;
    onProgress(done, files.length);
  }
  const bytes = await new Promise((resolve, reject) => zip(entries, (err, out) => (err ? reject(err) : resolve(out))));
  return new Blob([bytes], { type: "application/zip" });
}

/** Hand a Blob to the browser as a download named `name`. */
export function save(blob, name) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
