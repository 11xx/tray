// The camera's viewfinder: the rear camera's picture over the whole
// screen, with Close, the shutter and, where the phone has two cameras,
// Switch. The picture is the camera's own size nearest the screen's, at
// most PREVIEW pixels on its longer side: a phone asked for more answers
// with a stream it scales, which it may not show at all. The shutter takes
// a photo with ImageCapture.takePhoto(), the camera's own still whatever
// the picture's size, where the browser has it, else the frame the
// viewfinder shows. The viewfinder is a step in the page's history, so
// Back closes it, as Close and Escape do. The camera is held only while
// the viewfinder is open and the page is visible: closing it or hiding the
// page stops its tracks, and showing the page again starts them. Where
// there is no camera, or it is refused, the phone's own camera app takes
// the photo instead (capture="environment"), and the page says so.

import {holdFocus, iconSvg} from "./photos.js";

const REMOVE = 4, SWITCH = 6;
const PREVIEW = 1920;

const $ = (id) => document.getElementById(id);

let shown = false;
let stream = null;
// Each opening, closing and hiding starts a new generation; a start of an
// earlier one lets go of what it gets.
let generation = 0;
let starting = null; // {generation, promise}
let facing = "environment";
let capture = null;
let handlers = null; // {photo(file), said(text), closed()}
let back = null; // the element focus returns to

// The constraints for the camera facing TOWARDS: a picture of the camera's
// own, 4:3 as a phone camera's is, its longer side the screen's in device
// pixels up to PREVIEW.
function constraints(towards) {
  const screenLong = Math.max(screen.width, screen.height) * (window.devicePixelRatio || 1);
  const long = Math.min(PREVIEW, Math.round(screenLong));
  return {
    audio: false,
    video: {facingMode: {ideal: towards}, width: {ideal: long, max: PREVIEW},
            height: {ideal: Math.round((long * 3) / 4), max: PREVIEW}, resizeMode: {ideal: "none"}},
  };
}

function stop() {
  generation += 1;
  for (const track of stream?.getTracks() ?? []) track.stop();
  stream = null;
  capture = null;
  $("viewfinder").srcObject = null;
}

// Starts the camera for generation GEN.
async function start(gen) {
  const towards = facing;
  const next = await navigator.mediaDevices.getUserMedia(constraints(towards));
  if (gen !== generation || !shown) {
    next.getTracks().forEach((track) => track.stop());
    return;
  }
  if (towards !== facing) {
    // Switched while it started: the other camera, then.
    next.getTracks().forEach((track) => track.stop());
    await start(gen);
    return;
  }
  stream = next;
  const [track] = stream.getVideoTracks();
  capture = typeof ImageCapture === "function" ? new ImageCapture(track) : null;
  const video = $("viewfinder");
  video.srcObject = stream;
  video.play().catch(() => {});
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
  $("camera").hidden = true;
  const returning = back;
  requestAnimationFrame(() => setTimeout(() => returning?.focus?.()));
  handlers.closed();
}

async function shoot() {
  if (stream === null) return;
  const video = $("viewfinder");
  let file = null;
  if (capture !== null) {
    try {
      file = await capture.takePhoto();
    } catch {
      file = null;
    }
  }
  file ??= await createImageBitmap(video);
  const flash = $("camera");
  flash.dataset.shot = "true";
  setTimeout(() => delete flash.dataset.shot, 120);
  handlers.photo(file);
}

function bind() {
  $("camera-close").append(iconSvg(REMOVE));
  $("camera-switch").append(iconSvg(SWITCH));
  $("camera-close").addEventListener("click", leave);
  $("shutter").addEventListener("click", () => shoot().catch((failure) => handlers.said(
    `The photo could not be taken: ${failure.message}`)));
  $("camera-switch").addEventListener("click", () => {
    facing = facing === "environment" ? "user" : "environment";
    // A start under way takes the other camera when it ends.
    if (starting?.generation === generation) return;
    stop();
    begin();
  });
  $("camera").addEventListener("keydown", (event) => {
    if (event.key === "Escape") leave();
  });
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

/** Opens the viewfinder. HANDLERS: photo(file), a Blob or ImageBitmap the
 *  shutter took; said(text), news to show; closed(), once it closes. The
 *  camera starts in a task after the one that shows the viewfinder. */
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
  $("camera-switch").hidden = true;
  $("camera").hidden = false;
  // Focus, and the camera, wait for the frame that shows the viewfinder:
  // focusing now would lay it out in this task.
  requestAnimationFrame(() => setTimeout(() => {
    if (!shown) return;
    $("shutter").focus();
    begin();
  }));
}
