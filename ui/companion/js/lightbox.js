// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The image lightbox. Any image on the page opens in a modal dialog with its caption from the record. Arrow keys
// step through the other images of its group, Z or the zoom button switches between fit and 1:1, and Escape
// closes it and returns focus to the image that opened it. The modal dialog keeps focus inside itself.

import { copy } from "./copy.js";
import { h, fill, icon } from "./dom.js";

let dialog = null;
let group = [];  // [{src, caption}]
let at = 0;
let opener = null;

function ensure() {
  if (dialog) return dialog;
  dialog = h("dialog.lightbox#lightbox", { "aria-labelledby": "lightbox-caption",
    onClose: () => { opener?.focus(); opener = null; },
    onKeydown: (e) => {
      if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); step(e.key === "ArrowRight" ? 1 : -1); }
      else if (e.key.toLowerCase() === "z" && !e.metaKey && !e.ctrlKey) { e.preventDefault(); zoom(); }
    },
    // A click on the backdrop, outside the frame, closes it.
    onClick: (e) => { if (e.target === dialog) dialog.close(); } });
  document.body.append(dialog);
  return dialog;
}

function zoom() {
  const frame = dialog.querySelector(".lightbox-frame");
  const one = frame.classList.toggle("is-actual");
  const b = dialog.querySelector('[data-key="lb-zoom"]');
  b.setAttribute("aria-pressed", String(one));
  b.title = one ? copy.lightbox.fit : copy.lightbox.actual;
  fill(b, icon(one ? "zoom-out" : "zoom-in"), h("span", {}, one ? copy.lightbox.fitShort : copy.lightbox.actualShort));
}

function step(d) {
  if (group.length < 2) return;
  at = (at + d + group.length) % group.length;
  draw();
}

function draw() {
  const item = group[at];
  const btn = (key, name, label, onClick, attrs = {}) =>
    h("button.btn.btn-icon", { type: "button", "data-key": key, "aria-label": label, title: label, onClick, ...attrs }, icon(name));
  fill(dialog,
    h("div.lightbox-bar", {},
      h("p.lightbox-caption#lightbox-caption", {}, item.caption,
        group.length > 1 ? h("span.muted", {}, ` · ${copy.lightbox.position(at + 1, group.length)}`) : null),
      group.length > 1 ? [btn("lb-prev", "chevron-left", copy.lightbox.prev, () => step(-1)), btn("lb-next", "chevron-right", copy.lightbox.next, () => step(1))] : null,
      h("button.btn", { type: "button", "data-key": "lb-zoom", "aria-pressed": "false", "aria-keyshortcuts": "Z", title: copy.lightbox.actual, onClick: zoom },
        icon("zoom-in"), h("span", {}, copy.lightbox.actualShort)),
      btn("lb-close", "x", copy.lightbox.close, () => dialog.close(), { "aria-keyshortcuts": "Escape" })),
    h("div.lightbox-frame", {}, h("img", { src: item.src, alt: item.caption })));
}

/** Open the lightbox on image `index` of `items` ({src, caption}); `from` gets focus back on close. */
export function openLightbox(items, index, from) {
  ensure();
  group = items;
  at = index;
  opener = from;
  draw();
  if (!dialog.open) dialog.showModal();
  dialog.querySelector('[data-key="lb-close"]').focus();
}

/** An image that opens the lightbox: a button around the picture, labelled by its caption. */
export function lightboxImage(items, index, attrs = {}) {
  const item = items[index];
  return h("button.lightbox-open", { type: "button", "aria-label": copy.lightbox.open(item.caption), title: copy.lightbox.open(item.caption),
    "aria-haspopup": "dialog", "data-key": `img:${index}`, onClick: (e) => openLightbox(items, index, e.currentTarget) },
  h("img", { src: item.src, alt: "", loading: "lazy", ...attrs }));
}
