// The camera's viewfinder: the rear camera's picture over the whole
// screen, with Close, the shutter and, where the phone has two cameras,
// Switch. The shutter takes a photo with ImageCapture.takePhoto(), the
// camera's own still, where the browser has it, else the frame the
// viewfinder shows. The camera is held only while the viewfinder is open
// and the page is visible: closing it or hiding the page stops its tracks,
// and showing the page again starts them. Where there is no camera, or it
// is refused, the phone's own camera app takes the photo instead
// (capture="environment"), and the page says so.

import {holdFocus, iconSvg} from "./photos.js";

const REMOVE = 4, SWITCH = 6;

const $ = (id) => document.getElementById(id);

let shown = false;
let stream = null;
let starting = null;
let facing = "environment";
let capture = null;
let handlers = null; // {photo(file), said(text), closed()}
let back = null; // the element focus returns to

// The constraints for the camera facing FACING: its largest picture.
const constraints = () => ({
  audio: false,
  video: {facingMode: {ideal: facing}, width: {ideal: 4096}, height: {ideal: 4096}},
});

function stop() {
  for (const track of stream?.getTracks() ?? []) track.stop();
  stream = null;
  capture = null;
  $("viewfinder").srcObject = null;
}

async function start() {
  const next = await navigator.mediaDevices.getUserMedia(constraints());
  if (!shown || document.visibilityState === "hidden") {
    next.getTracks().forEach((track) => track.stop());
    return;
  }
  stream = next;
  const [track] = stream.getVideoTracks();
  capture = typeof ImageCapture === "function" ? new ImageCapture(track) : null;
  const video = $("viewfinder");
  video.srcObject = stream;
  await video.play().catch(() => {});
  const cameras = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "videoinput");
  $("camera-switch").hidden = cameras.length < 2;
}

// Starts the camera, unless it is starting already; a failure closes the
// viewfinder and hands the photo to the phone's camera app.
function begin() {
  starting ??= start().catch((failure) => {
    if (!shown) return;
    close();
    const refused = failure?.name === "NotAllowedError";
    handlers.said(refused ? "The camera was refused here, so the phone's camera app takes the photo"
                          : "The camera is unavailable here, so the phone's camera app takes the photo");
    $("camera-input").click();
  }).finally(() => {
    starting = null;
  });
  return starting;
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
  $("camera-close").addEventListener("click", close);
  $("shutter").addEventListener("click", () => shoot().catch((failure) => handlers.said(
    `The photo could not be taken: ${failure.message}`)));
  $("camera-switch").addEventListener("click", () => {
    facing = facing === "environment" ? "user" : "environment";
    stop();
    begin();
  });
  $("camera").addEventListener("keydown", (event) => {
    if (event.key === "Escape") close();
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

/** Closes the viewfinder, releasing the camera. */
export const closeCamera = close;
