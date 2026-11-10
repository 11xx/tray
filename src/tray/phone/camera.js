// The camera's viewfinder: the camera's frame whole at its own shape on
// the dock's top edge, over a dock with the lens row, a row of Switch
// cameras, the photos taken and Done, and "Take photo" at Record's place.
// Everything it offers is the camera's own:
//
// - Zoom is the video track's `zoom`, which pinching the field moves within
//   the camera's range and step, its factor in the lens row; the picture is
//   never scaled, and the still is taken at the zoom the camera holds. A
//   camera without `zoom` shows no factor, and a pinch does nothing.
// - The lenses are the phone's own cameras the browser lists on one side,
//   each a chip in the lens row once that side has two. A lens is known by
//   the focal lengths its still's EXIF records, as no label or capability
//   names them, and inputs of one physical focal length are one lens,
//   listed whole and cropped. 1x is the main wide lens, the one whose 35 mm
//   equivalent is nearest MAIN, whichever camera the browser opens by
//   default, and each lens's factor is its equivalent over that one's. A
//   side's lenses are found the first time it shows, from the camera it
//   opens by default, before its picture opens, and kept on the phone by
//   device ID, as is its 1x lens, which the viewfinder opens by device ID.
//   A pinch moves the effective factor, the lens's times its zoom, and
//   crosses to the next lens at its factor.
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
// The focal lengths found of each video input, by device ID:
// {[id]: {facing, mm, eq}}, mm the physical one and eq its 35 mm
// equivalent, each null where the still records none.
const FOUND = "tray.camera-lenses";
// The 1x lens of each side that has lenses, by side: {[facing]: id}.
const ONE = "tray.camera-1x";
// The 35 mm equivalent a phone's camera app calls 1x: its main wide lens
// sits at about 23 to 28 mm.
const MAIN = 26;
// A pinch crosses to the next shorter lens only this far below the lens's
// own factor, and to a longer one at that lens's factor, so a hand held at
// a crossing stays on one lens.
const CROSS = 0.9;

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

/** The constraints for the camera WHICH names, {facingMode} or
 *  {deviceId}: a picture of the camera's own, 4:3 as a phone camera's is,
 *  its longer side the screen's in device pixels up to PREVIEW, and the
 *  camera's zoom. */
function constraints(which) {
  const screenLong = Math.max(screen.width, screen.height) * (window.devicePixelRatio || 1);
  const long = Math.min(PREVIEW, Math.round(screenLong));
  return {
    audio: false,
    video: {...which, width: {ideal: long, max: PREVIEW},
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
  $("camera-zoom").hidden = zoom === null || lenses.length > 0;
  if (aimed === null) showZoom(held(), false);
}

// The effective factor the camera holds: its lens's times its zoom.
const held = () => (lens?.factor ?? 1) * (zoom?.value ?? 1);

// The factor shows on the chip of the lens showing, as "1.4x", else as
// the camera's zoom, "1.4x" with its one decimal always.
const factorShown = () => lens?.chip ?? $("camera-zoom");

function showZoom(value, live) {
  clearTimeout(settling);
  if (lens !== null) lens.chip.firstChild.textContent = named(value);
  else if (zoom !== null) $("camera-zoom").textContent = `${value.toFixed(1)}x`;
  else return;
  factorShown().toggleAttribute("data-live", live);
}

// Asks the camera for zoom VALUE, kept within its range and on its step;
// one request at a time, the newest value next.
function zoomTo(value, live = true) {
  const {min, max, step} = zoom;
  const stepped = min + Math.round((Math.min(max, Math.max(min, value)) - min) / step) * step;
  const next = Math.round(stepped * 1000) / 1000;
  if (next === zoom.value) return;
  zoom.value = next;
  showZoom(held(), live);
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

// Lenses

let lensId = null; // the input asked for by device ID, else null for the side's 1x
let lenses = []; // the side's lenses, shortest first: {id, factor, chip}; none below two
let lens = null; // the lens showing, of lenses
let aimed = null; // the effective factor asked of a lens while it opens
let failed = new Set(); // the inputs that would not open since the viewfinder opened

// A factor as the phone's camera app names it: "0.5x", "1x", "2.4x".
const named = (factor) => `${Math.round(factor * 10) / 10}x`;

// The focal lengths a JPEG's EXIF records, {mm, eq}: FocalLength
// (0x920a), a rational in mm, and FocalLengthIn35mmFilm (0xa405), each
// null where it records none.
function focalLengths(buffer) {
  const found = {mm: null, eq: null};
  const view = new DataView(buffer);
  try {
    if (view.getUint16(0) !== 0xffd8) return found;
    for (let at = 2; view.getUint8(at) === 0xff && view.getUint16(at) !== 0xffda; at += 2 + view.getUint16(at + 2)) {
      if (view.getUint16(at) !== 0xffe1 || view.getUint32(at + 4) !== 0x45786966) continue;
      const tiff = at + 10;
      const little = view.getUint16(tiff) === 0x4949;
      const u16 = (offset) => view.getUint16(tiff + offset, little);
      const u32 = (offset) => view.getUint32(tiff + offset, little);
      const read = (ifd, depth) => {
        for (let n = 0; n < u16(ifd); n++) {
          const entry = ifd + 2 + n * 12, tag = u16(entry), type = u16(entry + 2);
          if (tag === 0x8769 && depth === 0) read(u32(entry + 8), 1);
          if (tag === 0x920a && type === 5) found.mm = u32(u32(entry + 8)) / u32(u32(entry + 8) + 4) || null;
          if (tag === 0xa405 && type === 3) found.eq = u16(entry + 8) || null;
        }
      };
      read(u32(4), 0);
      break;
    }
  } catch {
    // A still cut short records what was read of it.
  }
  return found;
}

// The focal lengths of the camera STREAM shows, from a still at its
// smallest size, without fill light where it can.
async function stillFocalLengths(stream) {
  try {
    const camera = new ImageCapture(stream.getVideoTracks()[0]);
    const known = await camera.getPhotoCapabilities();
    const size = known.imageWidth?.min > 0 && known.imageHeight?.min > 0
      ? {imageWidth: known.imageWidth.min, imageHeight: known.imageHeight.min} : {};
    const off = known.fillLightMode?.includes("off") ? {fillLightMode: "off"} : {};
    const still = await camera.takePhoto({...size, ...off});
    return focalLengths(await still.slice(0, 1 << 17).arrayBuffer());
  } catch {
    return {mm: null, eq: null};
  }
}

const release = (camera) => camera?.getTracks().forEach((each) => each.stop());

// The video inputs the browser lists, each with the side it says it faces.
async function listInputs() {
  const all = await navigator.mediaDevices.enumerateDevices();
  return all.filter((d) => d.kind === "videoinput")
    .map((d) => ({id: d.deviceId, facing: d.getCapabilities?.().facingMode?.[0] ?? null}));
}

// The inputs of side TOWARDS whose focal lengths are not yet found, where
// the side has two or more: OWN, the camera it opens by default, and each
// listed facing that way.
function unfound(listed, own, towards) {
  if (!own || typeof ImageCapture !== "function") return [];
  const side = listed.filter((d) => d.id === own || d.facing === towards).map((d) => d.id);
  const found = remembered(FOUND, {});
  return side.length < 2 ? [] : side.filter((id) => !(id in found));
}

// Finds the focal lengths of each input of UNKNOWN, one still each, OWN's
// on OPENED, which it stops: one camera is open at a time, so the picture
// waits, with the lens row saying so.
async function findLenses(gen, opened, own, unknown, towards) {
  const finding = $("camera-finding");
  finding.textContent = `Finding the ${towards === "user" ? "front" : "back"} camera's lenses`;
  finding.hidden = false;
  const going = () => gen === generation && shown && towards === facing;
  for (const id of [own, ...unknown].filter((each, n, all) => unknown.includes(each) && all.indexOf(each) === n)) {
    let camera = opened;
    if (id !== own) {
      release(opened);
      camera = await navigator.mediaDevices.getUserMedia({audio: false, video: {deviceId: {exact: id}}})
        .catch(() => null);
    }
    const lengths = camera === null ? {mm: null, eq: null}
      : going() ? await stillFocalLengths(camera) : null;
    release(camera);
    if (lengths === null || !going()) break;
    const found = remembered(FOUND, {});
    found[id] = {facing: towards, ...lengths};
    localStorage.setItem(FOUND, JSON.stringify(found));
  }
  release(opened);
}

// The lenses of side TOWARDS: each input listed on that side with a 35 mm
// equivalent, the whole of each physical focal length, 1x the one nearest
// MAIN on a ratio scale, each factor its equivalent over 1x's, and the 1x
// lens showing. None where the still of OWN, the camera that opened,
// records no equivalent, or the side has one lens. Keeps the side's 1x
// lens, and answers its device ID, else null.
function takeLenses(listed, own, towards) {
  const found = remembered(FOUND, {});
  const side = found[own]?.eq ? listed.filter((d) => found[d.id]?.facing === towards && found[d.id].eq)
    .map((d) => ({id: d.id, ...found[d.id]}))
    .sort((a, b) => a.eq - b.eq) : [];
  const same = (a, b) => a.mm && b.mm && Math.abs(a.mm - b.mm) <= 0.02 * Math.max(a.mm, b.mm);
  const kept = [];
  for (const each of side) {
    if (!kept.some((one) => same(one, each))) kept.push(each);
  }
  const off = (each) => Math.abs(Math.log(each.eq / MAIN));
  const main = kept.reduce((best, each) => (best === null || off(each) < off(best) ? each : best), null);
  lenses = kept.length < 2 ? [] : kept.map((each) => ({id: each.id, factor: each.eq / main.eq}));
  lens = lenses.find((each) => each.id === main.id) ?? null;
  showLenses();
  const ones = remembered(ONE, {});
  ones[towards] = lens?.id;
  localStorage.setItem(ONE, JSON.stringify(ones));
  return lens?.id ?? null;
}

// One chip a lens, in order of factor, at places that hold whichever
// lens shows.
function showLenses() {
  const row = $("camera-chips");
  row.replaceChildren(...lenses.map((each) => {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.setAttribute("role", "radio");
    const label = document.createElement("span");
    label.className = "turns";
    chip.append(label);
    chip.addEventListener("click", () => {
      if (each !== lens) openLens(each, each.factor, false);
      else if (zoom !== null && track !== null) zoomTo(zoom.min, false);
    });
    each.chip = chip;
    return chip;
  }));
  row.hidden = lenses.length === 0;
  $("camera-zoom").hidden = zoom === null || lenses.length > 0;
  markLenses();
}

function markLenses() {
  for (const each of lenses) {
    each.chip.setAttribute("aria-checked", String(each === lens));
    if (each === lens) continue;
    each.chip.firstChild.textContent = named(each.factor);
    each.chip.removeAttribute("data-live");
  }
}

// Opens lens NEXT at effective factor ASKED, the picture's place and
// shape held while it opens.
function openLens(next, asked, live) {
  closeShapes();
  lens = next;
  lensId = next.id;
  aimed = asked;
  letGo();
  markLenses();
  showZoom(asked, live);
  begin();
}

// Moves the effective factor to ASKED: past the lens's own factor by
// CROSS to the next shorter lens, up to a longer lens's factor to that
// lens, else the lens's own zoom. A lens still opening takes it once open.
function aim(asked, live = true) {
  if (track === null) {
    if (lens === null) return;
    aimed = asked;
    showZoom(asked, live);
    return;
  }
  const at = lenses.indexOf(lens);
  const shorter = at > 0 ? lenses[at - 1] : null;
  const longer = at >= 0 ? lenses[at + 1] ?? null : null;
  if (shorter !== null && asked < lens.factor * CROSS) openLens(shorter, asked, live);
  else if (longer !== null && asked >= longer.factor) openLens(longer, asked, live);
  else if (zoom !== null) zoomTo(asked / (lens?.factor ?? 1), live);
}

// Two fingers on the field: the effective factor moves by how far apart
// they move.
const fingers = new Map();
let pinch = null; // {distance, value}

function spread() {
  const [a, b] = [...fingers.values()];
  return Math.hypot(a.x - b.x, a.y - b.y);
}

function bindPinch(field) {
  field.addEventListener("pointerdown", (event) => {
    fingers.set(event.pointerId, {x: event.clientX, y: event.clientY});
    if (fingers.size === 2 && (zoom !== null || lens !== null)) {
      pinch = {distance: spread(), value: aimed ?? held()};
      showZoom(pinch.value, true);
    }
  });
  field.addEventListener("pointermove", (event) => {
    if (!fingers.has(event.pointerId)) return;
    fingers.set(event.pointerId, {x: event.clientX, y: event.clientY});
    if (pinch === null || fingers.size !== 2 || pinch.distance === 0) return;
    aim((pinch.value * spread()) / pinch.distance);
  });
  const lift = (event) => {
    fingers.delete(event.pointerId);
    if (fingers.size >= 2 || pinch === null) return;
    pinch = null;
    clearTimeout(settling);
    settling = setTimeout(() => factorShown().removeAttribute("data-live"), SETTLE);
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
  if (!video.videoWidth) return; // the shape it had, until a picture shows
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

// The camera's still sizes, and the shape pill where it has them, which
// stays in place while a lens opens.
async function readPhotoSizes(gen) {
  photoSizes = null;
  try {
    const known = await capture.getPhotoCapabilities();
    if (gen !== generation) return;
    if (known.imageWidth?.max > 0 && known.imageHeight?.max > 0) {
      photoSizes = [known.imageWidth.max, known.imageHeight.max];
      fillLights = known.fillLightMode ?? [];
      fillLight = (await capture.getPhotoSettings?.().catch(() => null))?.fillLightMode ?? null;
      if (gen !== generation) return;
      takeRemembered();
    }
  } catch {
    // The camera's stills are taken at its own size; no shape is offered.
  }
  if (gen === generation) $("camera-shape").hidden = photoSizes === null;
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
  if (photoSizes === null) return;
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

// Lets the camera go, its controls left as they are.
function letGo() {
  generation += 1;
  release(stream);
  stream = null;
  track = null;
  capture = null;
  zoomAsked = null;
}

function stop() {
  letGo();
  zoom = null;
  lensId = null;
  lenses = [];
  lens = null;
  aimed = null;
  showLenses();
  $("camera-finding").hidden = true;
  fingers.clear();
  pinch = null;
  photoSizes = null;
  shapeChosen = null;
  closeShapes();
  $("camera-shape").hidden = true;
  $("camera-zoom").hidden = true;
  $("viewfinder").srcObject = null;
}

// Starts the camera for generation GEN: the lens asked for, else the
// side's 1x lens. A side whose 1x lens is not known, or no longer listed,
// opens its default and finds its lenses where they are not yet known,
// then opens its 1x lens.
async function start(gen) {
  const towards = facing, fresh = lensId === null;
  const one = remembered(ONE, {})[towards];
  if (fresh && one && !failed.has(one)) {
    const listed = await listInputs();
    if (gen !== generation || !shown) return;
    if (towards === facing && listed.some((d) => d.id === one)) lensId = one;
  }
  const wanted = lensId;
  const next = await navigator.mediaDevices.getUserMedia(
    constraints(wanted === null ? {facingMode: {ideal: towards}} : {deviceId: {exact: wanted}}));
  if (gen !== generation || !shown) {
    release(next);
    return;
  }
  if (towards !== facing) {
    // Switched while it started: the other side's 1x, then.
    release(next);
    lensId = lens = aimed = null;
    lenses = [];
    showLenses();
    await start(gen);
    return;
  }
  const listed = await listInputs();
  if (gen !== generation || !shown) {
    release(next);
    return;
  }
  if (fresh) {
    const own = next.getVideoTracks()[0]?.getSettings().deviceId ?? "";
    const unknown = unfound(listed, own, towards);
    if (unknown.length > 0) await findLenses(gen, next, own, unknown, towards);
    if (gen !== generation || !shown) return;
    if (towards !== facing) {
      // Switched while it found them: the other side's, then.
      release(next);
      lensId = null;
      await start(gen);
      return;
    }
    const main = takeLenses(listed, own, towards);
    if (unknown.length > 0 || (main !== null && main !== own && !failed.has(main))) {
      release(next);
      lensId = main !== null && !failed.has(main) ? main : null;
      await start(gen);
      return;
    }
    if (main !== own) {
      lens = lenses.find((each) => each.id === own) ?? null;
      markLenses();
    }
  }
  $("camera-finding").hidden = true;
  stream = next;
  [track] = stream.getVideoTracks();
  capture = typeof ImageCapture === "function" ? new ImageCapture(track) : null;
  readZoom();
  if (aimed !== null) {
    const asked = aimed;
    aimed = null;
    aim(asked, pinch !== null);
    if (gen !== generation) return; // crossed on to another lens
  }
  const video = $("viewfinder");
  video.srcObject = stream;
  video.play().catch(() => {});
  if (video.readyState < 1) await new Promise((done) => video.addEventListener("loadedmetadata", done, {once: true}));
  if (gen !== generation) return;
  showShape();
  await readPhotoSizes(gen);
  if (gen === generation) $("camera-switch").hidden = listed.length < 2;
}

// Starts the camera, unless this generation's start is under way; a
// failure closes the viewfinder and hands the photo to the phone's camera
// app.
function begin() {
  if (starting?.generation === generation) return starting.promise;
  const gen = generation;
  const promise = start(gen).catch((failure) => {
    if (!shown || gen !== generation) return;
    if (lensId !== null) {
      // A lens that will not open: the side's 1x instead, else its default.
      failed.add(lensId);
      stop();
      begin();
      return;
    }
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

// Takes a photo with the lens showing, once the lens opening or the
// lenses being found are ready.
async function shoot() {
  const turn = quarters;
  while (stream === null && starting !== null) await starting.promise;
  if (stream === null) return;
  const video = $("viewfinder");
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
  failed = new Set();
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
