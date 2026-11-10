// The camera's viewfinder: the camera's frame whole at its own shape on
// the dock's top edge, over a dock with the lens row, a row of Switch
// cameras, the photos taken and Done, and "Take photo" at Record's place.
// Everything it offers is the camera's own:
//
// - Zoom is the video track's `zoom`, which pinching the field moves within
//   the camera's range and step, its factor in the lens row; the picture is
//   never scaled, and the still is taken at the zoom the camera holds. A
//   camera without `zoom` shows no factor, and a pinch does nothing.
// - A photo's shape is the camera's whole still, 4:3 on nearly every phone,
//   or another still size the camera makes: a shape is offered only once
//   a still asked for at that shape has come back at it, never a crop the
//   app makes. The shapes each camera makes are found the first time the
//   choice is opened, and both they and the shape chosen are kept on the
//   phone.
// - The screen stays portrait while the viewfinder follows how the phone
//   is held, by the motion sensor: its glyphs and labels turn a quarter at
//   a time, and each photo goes with the quarters it was held turned, which
//   the photo worker turns upright.
//
// The picture is the camera's own size nearest the screen's, at most
// PREVIEW pixels on its longer side: a phone asked for more answers with a
// stream it scales, which it may not show at all. The shutter takes a
// photo with ImageCapture.takePhoto() where the browser has it, else the
// frame the viewfinder shows. The viewfinder is a step in the page's
// history, so Back closes it, as Done and Escape do. The camera is held
// only while the viewfinder is open and the page is visible: closing it or
// hiding the page stops its tracks, and showing the page again starts
// them. Where there is no camera, or it is refused, the phone's own camera
// app takes the photo instead (capture="environment"), and the page says
// so.

import {holdFocus, iconSvg} from "./photos.js";

const SWITCH = 6;
const PREVIEW = 1920;
// The newest photos the dock shows, and their side in CSS pixels.
const SHOWN = 3, THUMB = 40;
// How long the zoom factor stays filled after a pinch lets go, in ms.
const SETTLE = 1000;
// Shapes a still may take, as width to height with the phone on its side.
const SHAPES = [["4:3", 4, 3], ["16:9", 16, 9], ["1:1", 1, 1]];
// The shape chosen, and the still sizes each camera was found to make, by
// device ID: {[id]: {[shape]: [width, height]}}.
const CHOSEN = "tray.photo-shape", MADE = "tray.camera-shapes";
// The phone is turned once gravity's pull across the screen leans this
// many degrees past halfway towards another side, and only while it is
// upright enough, by this much of gravity, for its edges to say which way.
const LEAN = 10, UPRIGHT = 4.5;

const $ = (id) => document.getElementById(id);

let shown = false;
let stream = null;
// Each opening, closing and hiding starts a new generation; a start of an
// earlier one lets go of what it gets.
let generation = 0;
let starting = null; // {generation, promise}
let facing = "environment";
let track = null;
let capture = null;
let handlers = null; // {photo(file, quarters), said(text), closed()}
let back = null; // the element focus returns to

/** The constraints for the camera facing TOWARDS: a picture of the
 *  camera's own, 4:3 as a phone camera's is, its longer side the screen's
 *  in device pixels up to PREVIEW, and the camera's zoom. */
function constraints(towards) {
  const screenLong = Math.max(screen.width, screen.height) * (window.devicePixelRatio || 1);
  const long = Math.min(PREVIEW, Math.round(screenLong));
  return {
    audio: false,
    video: {facingMode: {ideal: towards}, width: {ideal: long, max: PREVIEW},
            height: {ideal: Math.round((long * 3) / 4), max: PREVIEW}, resizeMode: {ideal: "none"},
            zoom: true},
  };
}

// Zoom

let zoom = null; // {min, max, step, value} while the camera has zoom
let zoomAsked = null; // the value waiting to be applied
let zooming = Promise.resolve(); // settles once the camera holds the last value asked
let settling = 0;

function readZoom() {
  const range = track?.getCapabilities?.().zoom;
  zoom = range && range.max > range.min
    ? {min: range.min, max: range.max, step: range.step || 0.1, value: track.getSettings().zoom ?? range.min}
    : null;
  $("camera-zoom").hidden = zoom === null;
  showZoom(false);
}

function showZoom(live) {
  const label = $("camera-zoom");
  if (zoom === null) return;
  label.textContent = `${zoom.value.toFixed(1)}x`;
  label.toggleAttribute("data-live", live);
  clearTimeout(settling);
}

// Asks the camera for zoom VALUE, kept within its range and on its step;
// one request at a time, the newest value next.
function zoomTo(value) {
  const {min, max, step} = zoom;
  const stepped = min + Math.round((Math.min(max, Math.max(min, value)) - min) / step) * step;
  const next = Math.round(stepped * 1000) / 1000;
  if (next === zoom.value) return;
  zoom.value = next;
  showZoom(true);
  const asking = zoomAsked === null;
  zoomAsked = next;
  if (!asking) return;
  const camera = track;
  zooming = (async () => {
    while (zoomAsked !== null && camera === track) {
      const value = zoomAsked;
      zoomAsked = null;
      await camera.applyConstraints({advanced: [{zoom: value}]}).catch(() => {});
    }
    zoomAsked = null;
  })();
}

// Two fingers on the field: the zoom moves by how far apart they move.
const fingers = new Map();
let pinch = null; // {distance, value}

function spread() {
  const [a, b] = [...fingers.values()];
  return Math.hypot(a.x - b.x, a.y - b.y);
}

function bindPinch(field) {
  field.addEventListener("pointerdown", (event) => {
    fingers.set(event.pointerId, {x: event.clientX, y: event.clientY});
    if (fingers.size === 2 && zoom !== null) {
      pinch = {distance: spread(), value: zoom.value};
      showZoom(true);
    }
  });
  field.addEventListener("pointermove", (event) => {
    if (!fingers.has(event.pointerId)) return;
    fingers.set(event.pointerId, {x: event.clientX, y: event.clientY});
    if (pinch === null || fingers.size !== 2 || zoom === null || pinch.distance === 0) return;
    zoomTo((pinch.value * spread()) / pinch.distance);
  });
  const lift = (event) => {
    fingers.delete(event.pointerId);
    if (fingers.size >= 2 || pinch === null) return;
    pinch = null;
    clearTimeout(settling);
    settling = setTimeout(() => $("camera-zoom").removeAttribute("data-live"), SETTLE);
  };
  for (const name of ["pointerup", "pointercancel"]) field.addEventListener(name, lift);
}

// How the phone is held

let quarters = 0; // clockwise quarter turns from upright, 0 to 3
let turned = 0; // the glyphs' angle in degrees, which turns the short way

function hold(next) {
  if (next === quarters) return;
  const delta = ((((next - quarters) % 4) + 6) % 4) - 2; // -2 to 1 quarters
  quarters = next;
  turned += (delta === -2 ? 2 : delta) * 90;
  const camera = $("camera");
  camera.style.setProperty("--turn", `${turned}deg`);
  camera.toggleAttribute("data-sideways", quarters % 2 === 1);
}

function moved(event) {
  const gravity = event.accelerationIncludingGravity;
  if (gravity?.x == null || gravity?.y == null) return;
  if (Math.hypot(gravity.x, gravity.y) < UPRIGHT) return;
  // 0 with the phone upright, 90 with its right edge up.
  const angle = (Math.atan2(gravity.x, gravity.y) * 180) / Math.PI;
  const from = (((angle - quarters * 90) % 360) + 540) % 360 - 180;
  if (Math.abs(from) < 45 + LEAN) return;
  hold(((Math.round(angle / 90) % 4) + 4) % 4);
}

// The photo's shape

let photoSizes = null; // the camera's still width and height ranges' largest, [w, h]
let shapeChosen = null; // the shape the stills take, or null for the whole frame

const remembered = (key, fallback) => {
  try {
    return JSON.parse(localStorage.getItem(key)) ?? fallback;
  } catch {
    return fallback;
  }
};

const deviceId = () => track?.getSettings().deviceId ?? "";
const madeHere = () => remembered(MADE, {})[deviceId()] ?? null;

// The whole still's shape, [long, short]: the camera's largest still where
// the browser says it, else the picture's.
function whole() {
  const video = $("viewfinder");
  const [w, h] = photoSizes ?? [video.videoWidth || 4, video.videoHeight || 3];
  return [Math.max(w, h), Math.min(w, h)];
}

// The name of the whole still's shape.
function wholeName() {
  const [long, short] = whole();
  const found = SHAPES.find(([, a, b]) => Math.abs(long / short - a / b) < 0.02);
  return found ? found[0] : `${(long / short).toFixed(2)}:1`;
}

// The frame takes the still's shape, the chosen one's or the whole
// still's, standing as the picture stands.
function frameShape() {
  const video = $("viewfinder");
  const found = SHAPES.find(([name]) => name === shapeChosen);
  const [long, short] = found ? [found[1], found[2]] : whole();
  const tall = video.videoHeight > video.videoWidth;
  const frame = $("camera-frame");
  frame.style.setProperty("--wide", tall ? short : long);
  frame.style.setProperty("--tall", tall ? long : short);
}

function showShape() {
  const button = $("camera-shape");
  const name = shapeChosen ?? wholeName();
  button.firstChild.textContent = name;
  button.setAttribute("aria-label", `Photo shape, ${name}`);
  frameShape();
}

// The shape remembered, where this camera makes it, else the whole frame.
function takeRemembered() {
  const wanted = remembered(CHOSEN, null);
  shapeChosen = wanted && madeHere()?.[wanted] ? wanted : null;
  showShape();
}

// The still sizes this camera makes of each shape: a still asked for at
// each shape's largest size within the camera's ranges, kept where it came
// back at that shape.
async function findShapes(gen) {
  const found = {};
  const [w, h] = photoSizes;
  const long = Math.max(w, h), short = Math.min(w, h);
  const full = wholeName();
  for (const [name, a, b] of SHAPES) {
    if (name === full) continue;
    let size = [long, Math.round((long * b) / a)];
    if (size[1] > short) size = [Math.round((short * a) / b), short];
    const [width, height] = w >= h ? size : [size[1], size[0]];
    try {
      const blob = await capture.takePhoto({imageWidth: width, imageHeight: height, ...quietly()});
      const bitmap = await createImageBitmap(blob);
      const ratio = Math.max(bitmap.width, bitmap.height) / Math.min(bitmap.width, bitmap.height);
      bitmap.close();
      if (Math.abs(ratio - a / b) < 0.02) found[name] = [width, height];
    } catch {
      // Not a size this camera makes.
    }
    if (gen !== generation) return null;
  }
  const all = remembered(MADE, {});
  all[deviceId()] = found;
  localStorage.setItem(MADE, JSON.stringify(all));
  return found;
}

// The stills asked for to find the shapes take no fill light; a photo
// takes the camera's own, as it was before them.
let fillLights = [];
let fillLight = null;
const quietly = () => (fillLights.includes("off") ? {fillLightMode: "off"} : {});

// The settings a still is taken with: the chosen shape's size, else the
// largest, and the camera's fill light, as the camera keeps what the last
// still asked for.
function stillSettings() {
  if (photoSizes === null) return undefined;
  const size = shapeChosen ? madeHere()?.[shapeChosen] : photoSizes;
  if (!size) return undefined;
  return {imageWidth: size[0], imageHeight: size[1], ...(fillLight ? {fillLightMode: fillLight} : {})};
}

async function readPhotoSizes(gen) {
  photoSizes = null;
  $("camera-shape").hidden = true;
  if (typeof capture?.getPhotoCapabilities !== "function") return;
  try {
    const known = await capture.getPhotoCapabilities();
    if (gen !== generation) return;
    if (known.imageWidth?.max > 0 && known.imageHeight?.max > 0) {
      photoSizes = [known.imageWidth.max, known.imageHeight.max];
      fillLights = known.fillLightMode ?? [];
      fillLight = (await capture.getPhotoSettings?.().catch(() => null))?.fillLightMode ?? null;
      if (gen !== generation) return;
      $("camera-shape").hidden = false;
      takeRemembered();
    }
  } catch {
    // The camera's stills are taken at its own size; no shape is offered.
  }
}

let busy = Promise.resolve(); // the camera's stills, one at a time

function closeShapes() {
  const shapes = $("camera-shapes");
  if (shapes.hidden) return false;
  shapes.hidden = true;
  shapes.replaceChildren();
  $("camera-shape").hidden = photoSizes === null;
  $("camera-shape").setAttribute("aria-expanded", "false");
  return true;
}

// Opens the shapes: this camera's, once found.
async function openShapes() {
  const shapes = $("camera-shapes");
  const gen = generation;
  $("camera-shape").setAttribute("aria-expanded", "true");
  $("camera-shape").hidden = true;
  shapes.hidden = false;
  const finding = document.createElement("p");
  finding.textContent = "Finding the shapes this camera takes";
  shapes.replaceChildren(finding);
  let made = madeHere();
  if (made === null) {
    const asking = busy.then(() => findShapes(gen));
    busy = asking.catch(() => null);
    made = await busy;
    if (made === null || gen !== generation || shapes.hidden) return;
  }
  const full = wholeName();
  const offered = [full, ...SHAPES.map(([name]) => name).filter((name) => name !== full && made[name])];
  const row = document.createElement("div");
  row.className = "choices";
  for (const name of offered) {
    const choice = document.createElement("button");
    choice.type = "button";
    choice.setAttribute("role", "radio");
    choice.setAttribute("aria-checked", String(name === (shapeChosen ?? full)));
    const label = document.createElement("span");
    label.className = "turns";
    label.textContent = name;
    choice.append(label);
    choice.addEventListener("click", () => {
      shapeChosen = name === full ? null : name;
      localStorage.setItem(CHOSEN, JSON.stringify(shapeChosen));
      showShape();
      closeShapes();
      $("camera-shape").focus();
    });
    row.append(choice);
  }
  const parts = [row];
  if (offered.length === 1) {
    const only = document.createElement("p");
    only.textContent = `This camera takes ${full} photos only`;
    parts.push(only);
  }
  shapes.replaceChildren(...parts);
  row.querySelector('[aria-checked="true"]')?.focus();
}

// The camera

function stop() {
  generation += 1;
  for (const each of stream?.getTracks() ?? []) each.stop();
  stream = null;
  track = null;
  capture = null;
  zoom = null;
  zoomAsked = null;
  fingers.clear();
  pinch = null;
  photoSizes = null;
  shapeChosen = null;
  closeShapes();
  $("camera-shape").hidden = true;
  $("camera-zoom").hidden = true;
  $("viewfinder").srcObject = null;
}

// Starts the camera for generation GEN.
async function start(gen) {
  const towards = facing;
  const next = await navigator.mediaDevices.getUserMedia(constraints(towards));
  if (gen !== generation || !shown) {
    next.getTracks().forEach((each) => each.stop());
    return;
  }
  if (towards !== facing) {
    // Switched while it started: the other camera, then.
    next.getTracks().forEach((each) => each.stop());
    await start(gen);
    return;
  }
  stream = next;
  [track] = stream.getVideoTracks();
  capture = typeof ImageCapture === "function" ? new ImageCapture(track) : null;
  readZoom();
  const video = $("viewfinder");
  video.srcObject = stream;
  video.play().catch(() => {});
  if (video.readyState < 1) await new Promise((done) => video.addEventListener("loadedmetadata", done, {once: true}));
  if (gen !== generation) return;
  showShape();
  await readPhotoSizes(gen);
  const cameras = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "videoinput");
  if (gen === generation) $("camera-switch").hidden = cameras.length < 2;
}

// Starts the camera, unless this generation's start is under way; a
// failure closes the viewfinder and hands the photo to the phone's camera
// app.
function begin() {
  if (starting?.generation === generation) return starting.promise;
  const gen = generation;
  const promise = start(gen).catch((failure) => {
    if (!shown || gen !== generation) return;
    leave();
    const refused = failure?.name === "NotAllowedError";
    handlers.said(refused ? "The camera was refused here, so the phone's camera app takes the photo"
                          : "The camera is unavailable here, so the phone's camera app takes the photo");
    $("camera-input").click();
  }).finally(() => {
    if (starting?.promise === promise) starting = null;
  });
  starting = {generation: gen, promise};
  return promise;
}

// Closes the viewfinder by going Back from its step in the history, which
// popstate then closes.
function leave() {
  if (shown && history.state?.camera) history.back();
  else close();
}

function close() {
  if (!shown) return;
  shown = false;
  stop();
  window.removeEventListener("devicemotion", moved);
  $("camera").hidden = true;
  const returning = back;
  requestAnimationFrame(() => setTimeout(() => returning?.focus?.()));
  handlers.closed();
}

// The photos taken this time, newest first: each the picture's middle as
// the shutter saw it, turned upright as the photo is.
let taken = 0;

function addTaken(video, turn) {
  const ratio = window.devicePixelRatio || 1;
  const side = Math.round(THUMB * ratio);
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = side;
  canvas.className = "turns";
  const context = canvas.getContext("2d");
  const crop = Math.min(video.videoWidth, video.videoHeight);
  context.translate(side / 2, side / 2);
  context.rotate((-turn * Math.PI) / 2);
  if (crop > 0) {
    context.drawImage(video, (video.videoWidth - crop) / 2, (video.videoHeight - crop) / 2, crop, crop,
                      -side / 2, -side / 2, side, side);
  }
  const row = $("camera-taken");
  row.prepend(canvas);
  while (row.children.length > SHOWN) row.lastChild.remove();
  taken += 1;
  $("camera-count").textContent = `${taken} taken`;
}

async function shoot() {
  if (stream === null) return;
  const video = $("viewfinder");
  const turn = quarters;
  await zooming;
  let file = null;
  if (capture !== null) {
    const settings = stillSettings();
    const camera = capture;
    busy = busy.then(() => camera.takePhoto(settings))
      .catch(() => (settings ? camera.takePhoto() : null))
      .catch(() => null);
    file = await busy;
  }
  file ??= await createImageBitmap(video);
  const flash = $("camera");
  flash.dataset.shot = "true";
  setTimeout(() => delete flash.dataset.shot, 120);
  addTaken(video, turn);
  handlers.photo(file, turn);
}

function bind() {
  $("camera-switch").append(iconSvg(SWITCH));
  $("camera-done").addEventListener("click", leave);
  $("shutter").addEventListener("click", () => shoot().catch((failure) => handlers.said(
    `The photo could not be taken: ${failure.message}`)));
  $("camera-switch").addEventListener("click", () => {
    facing = facing === "environment" ? "user" : "environment";
    // A start yet to open its camera takes the other side's when it does.
    if (starting?.generation === generation && stream === null) return;
    stop();
    begin();
  });
  $("camera-shape").addEventListener("click", () => openShapes());
  $("viewfinder").addEventListener("resize", () => shown && showShape());
  $("camera").addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    if (closeShapes()) $("camera-shape").focus();
    else leave();
  });
  bindPinch($("camera-field"));
  window.addEventListener("popstate", () => {
    if (!history.state?.camera) close();
  });
  holdFocus($("camera"));
  document.addEventListener("visibilitychange", () => {
    if (!shown) return;
    if (document.visibilityState === "hidden") stop();
    else if (stream === null) begin();
  });
}

/** Whether the viewfinder is open. */
export const cameraShown = () => shown;

/** Opens the viewfinder. HANDLERS: photo(file, quarters), a Blob or
 *  ImageBitmap the shutter took and the clockwise quarter turns the phone
 *  was held from upright; said(text), news to show; closed(), once it
 *  closes; and label, the instance's band, or "". The camera starts in a
 *  task after the one that shows the viewfinder. */
export function openCamera(given) {
  if (shown) return;
  if (handlers === null) bind();
  handlers = given;
  if (!navigator.mediaDevices?.getUserMedia) {
    given.said("The camera is unavailable here, so the phone's camera app takes the photo");
    $("camera-input").click();
    return;
  }
  shown = true;
  generation += 1;
  history.pushState({camera: true}, "");
  back = document.activeElement;
  facing = "environment";
  taken = 0;
  $("camera-taken").replaceChildren();
  $("camera-count").textContent = "";
  $("camera-band").textContent = given.label ?? "";
  $("camera-band").hidden = !given.label;
  $("camera-switch").hidden = true;
  quarters = turned = 0;
  $("camera").style.setProperty("--turn", "0deg");
  $("camera").removeAttribute("data-sideways");
  window.addEventListener("devicemotion", moved);
  $("camera").hidden = false;
  // Focus, and the camera, wait for the frame that shows the viewfinder:
  // focusing now would lay it out in this task.
  requestAnimationFrame(() => setTimeout(() => {
    if (!shown) return;
    $("shutter").focus();
    begin();
  }));
}
