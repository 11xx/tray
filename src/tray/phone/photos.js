// Photos on the page's side: the photo worker (encode.js) that makes parts
// and thumbnails, the handles thumbnails are drawn by (host.js's images),
// and the full-screen view of a photo at its own size, which zooms
// (zoom.js) and which Back closes.

import {GRID, GRID_STROKE, ICONS} from "./draw.js";
import {zoomer} from "./zoom.js";

/** The side in pixels of a photo's thumbnail among the note box's parts,
 *  48 CSS pixels at a phone's density of 3.5. */
export const THUMB = 168;

/** An opened note's photo's thumbnail's longer side in pixels: the whole
 *  photo, which the note shows from 184 CSS pixels wide to its text's
 *  width. */
export const WHOLE = 720;

let worker = null;
let asked = 0;
const waiting = new Map();
let handles = 0;

function encoder() {
  if (worker === null) {
    worker = new Worker(new URL("./encode.js", import.meta.url), {type: "module"});
    worker.onmessage = ({data}) => {
      const answer = waiting.get(data.id);
      waiting.delete(data.id);
      if (data.error === null) answer?.resolve(data);
      else answer?.reject(new Error(data.error));
    };
    worker.onerror = (event) => {
      event.preventDefault();
      for (const answer of waiting.values()) answer.reject(new Error("the photo worker stopped"));
      waiting.clear();
      worker = null;
    };
  }
  return worker;
}

function ask(message) {
  const id = ++asked;
  return new Promise((resolve, reject) => {
    waiting.set(id, {resolve, reject});
    encoder().postMessage({thumb: THUMB, ...message, id});
  });
}

/** Whether the photo worker has work in hand. */
export const working = () => waiting.size > 0;

/** A new handle for a thumbnail. */
export const handle = () => ++handles;

/** FILE, an image Blob or ImageBitmap, made a part: {part: {blob, type,
 *  sha256, size, width, height}, thumb}, kept as taken with KEEP, and
 *  turned upright by QUARTERS, the clockwise quarter turns the phone was
 *  held from upright as the camera took it. */
export const make = (file, keep, quarters = 0) => ask({file, keep, quarters});

/** The thumbnail of a part's photo BLOB. */
export const thumbOf = async (held) => (await ask({held})).thumb;

/** The thumbnail of the whole photo at the address SOURCE, or of the
 *  photo Blob SOURCE, uncropped. */
export const thumbAt = async (source) =>
  (await ask({...(typeof source === "string" ? {url: source} : {held: source}), thumb: WHOLE, whole: true})).thumb;

/** Holds keyboard focus inside DIALOG while it is shown: Tab from its
 *  last control goes to its first, and Shift Tab back. The page under it
 *  is left as it is, as making it inert would restyle every element of it
 *  in one frame; the dialog covers it, takes every tap, and is aria-modal
 *  for screen readers. */
export function holdFocus(dialog) {
  dialog.addEventListener("keydown", (event) => {
    if (event.key !== "Tab") return;
    const controls = [...dialog.querySelectorAll("button")].filter((b) => b.checkVisibility());
    const at = controls.indexOf(document.activeElement);
    const next = at + (event.shiftKey ? -1 : 1);
    if (at >= 0 && next >= 0 && next < controls.length) return;
    event.preventDefault();
    controls.at(event.shiftKey ? -1 : 0)?.focus();
  });
}

/** ICON (draw.js's ICONS) as an SVG element, for controls the page draws
 *  itself. */
export function iconSvg(icon) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", `0 0 ${GRID} ${GRID}`);
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", ICONS[icon]);
  path.setAttribute("fill", "none");
  path.setAttribute("stroke", "currentColor");
  path.setAttribute("stroke-width", String(GRID_STROKE));
  path.setAttribute("stroke-linecap", "round");
  path.setAttribute("stroke-linejoin", "round");
  svg.append(path);
  return svg;
}

const REMOVE = 4;

// The full-screen view

let shown = null; // {back: the element focus returns to}
let zoom = null;

/** Whether a photo is shown full screen. */
export const viewing = () => shown !== null;

function closeView() {
  const viewer = document.getElementById("viewer");
  if (shown === null) return;
  viewer.hidden = true;
  zoom.hide();
  document.getElementById("viewer-image").removeAttribute("src");
  const {back} = shown;
  shown = null;
  requestAnimationFrame(() => setTimeout(() => back?.focus?.()));
}

/** Shows the photo at URL full screen, named NAME, until Back, Escape or
 *  its close control: at fit, or with FROM as the pinch that opens it
 *  has it (zoom.js's show). */
export function viewPhoto(url, name, from = null) {
  const viewer = document.getElementById("viewer");
  const image = document.getElementById("viewer-image");
  const close = document.getElementById("viewer-close");
  if (!close.firstChild) {
    close.append(iconSvg(REMOVE));
    close.addEventListener("click", () => history.back());
    viewer.addEventListener("keydown", (event) => {
      if (event.key === "Escape") history.back();
    });
    window.addEventListener("popstate", closeView);
    holdFocus(viewer);
    zoom = zoomer(viewer, image);
  }
  if (shown === null) history.pushState({photo: true}, "");
  shown ??= {back: document.activeElement};
  image.alt = name;
  viewer.setAttribute("aria-label", name);
  viewer.hidden = false;
  zoom.show(url, from);
  requestAnimationFrame(() => setTimeout(() => shown !== null && close.focus()));
}
