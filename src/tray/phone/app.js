// The app: the data and every effect behind the screen. The screen itself
// is the kit's module (host.js), which this file tells what to show and
// which tells it what a person activated: a destination, Record, Send,
// Link, Photo, Camera, a part's remove, a queue entry's Retry or Discard,
// a recent row or one of its photos, Handled, Show older items, or a
// setting.
//
// The composer is the note being written: the note field's text and the
// parts it holds, photos and, while Link is on, recordings. It is kept in
// the queue's draft as it changes, each change stored in a task after the
// one whose frame shows it, so a reload or a killed app finds it as it
// was. Send queues it as one note and empties it, and Link turns off.
//
// The recent list holds the open items, or with Handled pressed every
// item; the choice is kept on the phone. It follows the service's event
// stream while the page is visible: each new generation, each reconnection
// and each return to the page fetches it again, as many rows as it shows,
// and the opened row's item with it, so an item triaged elsewhere leaves
// the open list, and an opened row that leaves the list closes. It holds
// every item fetched, however many pages of them; the screen builds only
// the rows near the viewport. At rest nothing else runs.

import {cameraShown, openCamera} from "./camera.js";
import {startHost} from "./host.js";
import {mintId} from "./id.js";
import * as photos from "./photos.js";
import * as queue from "./queue.js";
import {PHONE_CHOICE, Recording, choices, chosenMic, inputs, prepareMeter, saveMic} from "./record.js";
import {ATTACHMENTS, FLAGS, MICROPHONES, MODES} from "./state.js";
import {drain} from "./upload.js";

const SETTINGS_KEY = "tray.settings";
const HANDLED_KEY = "tray.handled";
const ORIGINALS_KEY = "tray.originals";
const SYNC_TAG = "tray-upload";
const FALLBACK_SETTINGS = {bitrate: 24000, destinations: []};
const DESTINATION = 1, RECORD = 2, SEND = 3, RETRY = 4, DISCARD = 5, EXPAND = 7, OLDER = 8, HANDLED = 9,
      LINK = 10, PHOTO = 11, CAMERA = 12, REMOVE = 13, VIEW = 14, ORIGINALS = 15;
// How long typing rests before the draft's text is stored.
const TYPING = 400;
// Recent photos' thumbnails kept, at most.
const THUMBS_KEPT = 48;
// Recent items to a page, the most the service answers at once, and how
// long a burst of changes is gathered into one fetch.
const PAGE = 20, MOST = 100, SETTLE = 150, RECONNECT = 5000;
// Older rows shown a layout: laying out a row first measures its texts,
// so a page shown at once would hold one frame for all of them. The next
// rows wait until the page shows the last.
const OLDER_STEP = 4;
const $ = (id) => document.getElementById(id);

// A launch's action and shared text are taken once: the address goes back
// to "/" before anything acts on them, so a reload never repeats them.
const launch = (() => {
  const params = new URLSearchParams(location.search);
  const shared = location.pathname === "/share"
    ? ["title", "text", "url"].map((key) => params.get(key)?.trim()).filter(Boolean).join("\n")
    : "";
  if (location.pathname !== "/" || location.search) history.replaceState(null, "", "/");
  return {action: params.get("action"), shared};
})();

const app = {
  settings: JSON.parse(localStorage.getItem(SETTINGS_KEY) ?? "null") ?? FALLBACK_SETTINGS,
  hint: null,
  // Whether the recent list shows handled items as well as open ones.
  showHandled: localStorage.getItem(HANDLED_KEY) === "true",
  // The note being composed: Link, and its parts in order, each {id, kind,
  // type, blob, sha256, size, duration, width, height, image}, IMAGE a
  // photo's thumbnail's handle.
  draft: {linked: false, parts: []},
  originals: localStorage.getItem(ORIGINALS_KEY) === "true",
  // The microphones the settings offer, and the kind of the one chosen.
  mics: [PHONE_CHOICE],
  microphone: MICROPHONES.phone,
  recording: null,
  recordingInto: null,
  saving: false,
  busy: false,
  status: {text: "", error: false},
  entries: [],
  recent: null,
  more: false,
  loadingOlder: false,
  offline: false,
  expanded: null,
  // Bodies fetched this session by item ID: {body, generation}.
  bodies: new Map(),
  // Recent photos' thumbnails by blob: the handle, 0 while it is made.
  thumbs: new Map(),
  loadingBodies: new Set(),
  failedBodies: new Set(),
  generation: null,
  host: null,
};

const clock = (seconds) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;

// Dates as the screen shows them, formatted once each: formatting is slow,
// and every render shows every row's. The formats and what counts as today
// are made again when the day changes.
const formats = {day: "", until: 0, time: null, date: null, full: null, done: new Map()};

// Starts the day's formats once the day has changed.
function newDay() {
  if (Date.now() < formats.until) return;
  const now = new Date();
  formats.until = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1).getTime();
  const today = now.toDateString();
  if (formats.day !== today) {
    formats.day = today;
    formats.time = new Intl.DateTimeFormat([], {hour: "numeric", minute: "2-digit"});
    formats.date = new Intl.DateTimeFormat([], {month: "short", day: "numeric"});
    formats.full = new Intl.DateTimeFormat([], {
      weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
    });
    formats.done.clear();
  }
}

function formatted(kind, iso) {
  newDay();
  const today = formats.day;
  const key = `${kind} ${iso}`;
  let text = formats.done.get(key);
  if (text === undefined) {
    const date = new Date(iso);
    if (kind === "when") {
      const time = formats.time.format(date);
      text = date.toDateString() === today ? time : `${formats.date.format(date)} ${time}`;
    } else if (date.getFullYear() === new Date().getFullYear()) {
      text = formats.full.format(date);
    } else {
      text = date.toLocaleString([], {
        weekday: "short", month: "short", day: "numeric", year: "numeric",
        hour: "numeric", minute: "2-digit",
      });
    }
    formats.done.set(key, text);
  }
  return text;
}

const when = (iso) => formatted("when", iso);
const stamp = (iso) => formatted("stamp", iso);

// The screen

function firstLine(text) {
  return text.split("\n").find((line) => line.trim()) ?? "";
}

const clocks = (durations) => durations.map((seconds) => clock(seconds ?? 0)).join(", ");

// What the expanded row shows of ITEM, the note fetched whole: its text,
// its recordings with their transcripts, and its photos' blobs.
function opened(item) {
  const audio = item.parts.filter((part) => part.kind === "audio");
  return {
    body: item.text,
    recordings: audio.map((part) => ({transcript: part.transcript_text ?? "", duration: part.duration,
                                      state: part.transcript})),
    photos: item.parts.filter((part) => part.kind === "image").map((part) => part.blob.replace("sha256:", "")),
  };
}

function view() {
  const {destinations, bitrate} = app.settings;
  let flags = 0;
  if (app.recording) flags |= FLAGS.recording;
  if (app.saving) flags |= FLAGS.saving;
  if ($("text").value.trim() || app.draft.parts.length > 0) flags |= FLAGS.hasNote;
  if (app.recent !== null) flags |= FLAGS.recentLoaded;
  if (app.offline) flags |= FLAGS.offline;
  if (app.more) flags |= FLAGS.more;
  if (app.loadingOlder) flags |= FLAGS.loadingOlder;
  if (app.showHandled) flags |= FLAGS.showHandled;
  const recent = app.recent ?? [];
  const expanded = recent.findIndex((item) => item.id === app.expanded);
  const fetched = app.bodies.get(app.expanded);
  return {
    flags,
    modes: (app.draft.linked ? MODES.linked : 0) | (app.originals ? MODES.originals : 0) |
           (app.recordingInto === "draft" ? MODES.into : 0),
    microphone: app.microphone,
    attachments: app.draft.parts.map((part) => ({kind: part.kind, image: part.image ?? 0,
                                                 duration: part.duration})),
    picked: destinations.indexOf(app.hint),
    started: app.recording ? performance.now() - app.recording.elapsed() : 0,
    bitrate,
    destinations,
    status: app.status.text,
    statusError: app.status.error,
    queue: app.entries.map((entry) => {
      const audio = entry.parts.filter((part) => part.kind === "audio");
      return {
        what: firstLine(entry.text ?? ""),
        when: when(entry.created),
        hint: entry.hint,
        error: entry.error,
        recordings: audio.length,
        photos: entry.parts.length - audio.length,
        state: entry.state,
        duration: audio.length ? audio.reduce((sum, part) => sum + (part.duration ?? 0), 0) : null,
      };
    }),
    expanded,
    stamp: expanded >= 0 ? stamp(recent[expanded].created) : "",
    body: fetched?.body ?? "",
    recordings: fetched?.recordings ?? [],
    photos: (fetched?.photos ?? []).map((blob) => app.thumbs.get(blob) ?? 0),
    bodyState: fetched ? "shown" : app.failedBodies.has(app.expanded) ? "failed" : "loading",
    // Every item; the host makes rows of those it shows.
    recent,
    row,
  };
}

// Each recent item as a row, made once for each item the service sends and
// each day it is shown on, so a render reuses the rows it showed before.
let rows = new WeakMap(), rowsDay = "";

function row(item) {
  newDay();
  if (rowsDay !== formats.day) {
    rows = new WeakMap();
    rowsDay = formats.day;
  }
  let made = rows.get(item);
  if (made === undefined) {
    const audio = item.parts.filter((part) => part.kind === "audio");
    const images = item.parts.length - audio.length;
    const timed = audio.filter((part) => part.duration != null);
    made = {
      id: item.id,
      text: item.first_line,
      when: when(item.created),
      source: item.source !== "phone" ? item.source : item.parts.length ? "" : "text",
      duration: timed.length ? clocks(timed.map((part) => part.duration)) : null,
      recordings: audio.length,
      photos: images,
      hint: item.hint,
      state: item.state,
      targets: item.targets.join(", "),
      note: item.note,
      transcript: audio[0]?.transcript ?? "none",
    };
    rows.set(item, made);
  }
  return made;
}

function render() {
  app.host?.update(view());
}

function say(text, tone = "") {
  app.status = {text, error: tone === "error"};
  $("status").textContent = text;
  render();
}

// The meter spans -60 dB to 0 dB of full scale, where speech sits near its
// upper third.
function meterLevel() {
  if (!app.recording) return null;
  const decibels = 20 * Math.log10(Math.max(app.recording.level(), 1e-6));
  return Math.min(1, Math.max(0, (decibels + 60) / 60));
}

// Settings

async function refreshSettings() {
  try {
    const response = await fetch("/settings", {cache: "no-store", signal: AbortSignal.timeout(5000)});
    if (response.ok) {
      const {bitrate, destinations} = await response.json();
      app.settings = {bitrate, destinations};
      localStorage.setItem(SETTINGS_KEY, JSON.stringify(app.settings));
    }
  } catch {
    // Offline: the last settings seen stay in use.
  }
  if (!app.settings.destinations.includes(app.hint)) app.hint = null;
  render();
}

async function renderMics() {
  const select = $("mic-choice");
  let mics = [];
  try {
    mics = await inputs();
  } catch {
    // No media devices: only the phone's microphone is offered.
  }
  app.mics = [PHONE_CHOICE, ...choices(mics)];
  select.replaceChildren(...app.mics.map((choice) => new Option(choice.name, choice.deviceId)));
  showMic(chosenMic(mics));
}

function showMic(choice) {
  $("mic-choice").value = choice.deviceId;
  if (app.microphone === MICROPHONES[choice.kind]) return;
  app.microphone = MICROPHONES[choice.kind];
  render();
}

// Capture

function requestSync() {
  navigator.serviceWorker?.ready
    .then((registration) => registration.sync?.register(SYNC_TAG))
    .catch(() => {});
}

async function upload({recent = true} = {}) {
  try {
    const waiting = await drain();
    if (waiting === 0 && app.status.error) say("");
  } catch (error) {
    say(`Upload failed: ${error.message}`, "error");
  }
  await Promise.all([renderQueue(), recent && renderRecent()]);
}

function captured() {
  requestSync();
  return upload();
}

async function startRecording() {
  const created = new Date();
  const into = app.draft.linked ? "draft" : null;
  if (into && app.draft.parts.length >= ATTACHMENTS) {
    say(`A note holds at most ${ATTACHMENTS} recordings and photos`, "error");
    return;
  }
  const recording = await Recording.start({
    id: mintId(created),
    hint: app.hint,
    created: created.toISOString(),
    bitrate: app.settings.bitrate,
    into,
  });
  app.recording = recording;
  app.recordingInto = into;
  document.body.dataset.recording = "true";
  say("Recording");
  renderMics();
}

async function stopRecording() {
  const recording = app.recording;
  app.recording = null;
  app.saving = true;
  document.body.dataset.recording = "saving";
  render();
  const into = app.recordingInto;
  let entry;
  try {
    entry = await recording.stop();
  } finally {
    app.saving = false;
    app.recordingInto = null;
    document.body.dataset.recording = "false";
    render();
  }
  if (into === "draft") {
    if (entry) app.draft.parts.push(entry);
    say(entry ? `Recorded ${clock(entry.duration)} into the note` : "Nothing was recorded");
    return;
  }
  say(entry ? `Recorded ${clock(entry.parts[0].duration)}` : "Nothing was recorded");
  // The upload runs on its own, so the next recording need not wait for it.
  captured();
}

async function toggleRecording() {
  if (app.busy) return;
  app.busy = true;
  try {
    if (app.recording) await stopRecording();
    else await startRecording();
  } catch (error) {
    say(`Recording failed: ${error.message}`, "error");
  } finally {
    app.busy = false;
  }
}

// The composer

// Changes to the stored draft, in order, each in a task after the frame
// that shows it.
let storing = Promise.resolve();
let typing = null;

function store(change) {
  storing = storing.then(() => new Promise((next) => setTimeout(next))).then(change)
    .catch((error) => say(`Could not keep the draft: ${error.message}`, "error"));
  return storing;
}

function storeText() {
  clearTimeout(typing);
  typing = null;
  return store(() => queue.saveDraft({text: $("text").value, linked: app.draft.linked}));
}

function typed() {
  render();
  clearTimeout(typing);
  typing = setTimeout(storeText, TYPING);
}

// Lets a thumbnail go once the page no longer shows it.
function forget(image) {
  if (image) app.host.shown().then(() => app.host.forgetImage(image));
}

// A part's record as stored, without its handle.
const stored = ({image, ...part}) => part;

// Link settles where the next recording goes; one already running goes
// where it was meant to.
function toggleLink() {
  app.draft.linked = !app.draft.linked;
  say(app.draft.linked ? "Recordings now join this note" : "Recordings now send at once");
  storeText();
}

// Photos join the composer in the order given, each as the photo worker
// finishes it.
async function addPhotos(files) {
  let added = 0;
  for (const file of files) {
    if (app.draft.parts.length >= ATTACHMENTS) {
      say(`A note holds at most ${ATTACHMENTS} recordings and photos`, "error");
      return;
    }
    let made;
    try {
      made = await photos.make(file, app.originals);
    } catch (error) {
      say(`Could not read a photo: ${error.message}`, "error");
      continue;
    }
    const image = photos.handle();
    app.host.addImage(image, made.thumb);
    const part = {id: crypto.randomUUID(), kind: "image", ...made.part, image, at: Date.now()};
    app.draft.parts.push(part);
    added += 1;
    say(added === 1 ? "Photo added" : `${added} photos added`);
    store(() => queue.addDraftPart(stored(part)));
  }
}

function removePart(index) {
  const [part] = app.draft.parts.splice(index, 1);
  if (!part) return;
  say(part.kind === "image" ? "Photo removed" : "Recording removed");
  forget(part.image);
  store(() => queue.removeDraftPart(part.id));
}

function takePhoto() {
  openCamera({
    photo: (file) => addPhotos([file]),
    said: (text) => say(text),
    closed: () => render(),
  });
}

async function restoreDraft() {
  const draft = await queue.loadDraft();
  const field = $("text");
  if (!field.value) field.value = draft.text;
  app.draft.linked = draft.linked;
  const known = new Set(app.draft.parts.map((part) => part.id));
  app.draft.parts.push(...draft.parts.filter((part) => !known.has(part.id)));
  render();
  for (const part of app.draft.parts) {
    if (part.kind !== "image" || part.image) continue;
    try {
      const thumb = await photos.thumbOf(part.blob);
      part.image = photos.handle();
      app.host.addImage(part.image, thumb);
      render();
    } catch {
      // Shown as an empty tile; it still goes with the note.
    }
  }
}

async function sendNote() {
  const field = $("text");
  const text = field.value;
  const parts = app.draft.parts;
  if (!text.trim() && parts.length === 0) {
    field.focus();
    return;
  }
  field.value = "";
  app.draft = {linked: false, parts: []};
  clearTimeout(typing);
  render();
  const created = new Date();
  // The note is queued in a task of its own, after the draft's changes so
  // far: the tap's ends sooner, and its frame shows the composer cleared.
  try {
    await store(() => queue.sendDraft({id: mintId(created), text, hint: app.hint, created: created.toISOString(),
                                       parts: parts.map((part) => part.id)}));
    say("Queued");
    for (const part of parts) forget(part.image);
    captured();
  } catch (error) {
    field.value = text;
    app.draft.parts = parts;
    say(`Could not queue: ${error.message}`, "error");
  }
}

// The queue and recent items

let queued = 0;

async function renderQueue() {
  const entries = await queue.list();
  // Fewer entries means some reached the service, maybe through another
  // page or the service worker.
  if (entries.length < queued) renderRecent();
  queued = entries.length;
  app.entries = entries;
  render();
}

async function fetchJSON(path) {
  const response = await fetch(path, {cache: "no-store", signal: AbortSignal.timeout(10000)});
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

// Up to WANT items older than BEFORE (an item ID, or null for the newest),
// in pages of at most MOST, and whether older ones follow: every item with
// HANDLED, else the open ones.
async function fetchItems(want, handled, before = null) {
  const items = [];
  let more = true;
  const states = handled ? "" : "&state=open";
  while (more && items.length < want) {
    const room = Math.min(want - items.length, MOST - 1);
    const after = items.at(-1)?.id ?? before;
    const query = after === null ? "" : `&before=${encodeURIComponent(after)}`;
    const {items: page} = await fetchJSON(`/items?recent=${room + 1}${states}${query}`);
    items.push(...page.slice(0, room));
    more = page.length > room;
  }
  return {items, more};
}

// The newest items, as many as are shown, and whether older ones follow.
async function fetchRecent() {
  const wanted = () => Math.max(app.recent?.length ?? 0, PAGE);
  const want = wanted(), handled = app.showHandled;
  try {
    const {items, more} = await fetchItems(want, handled);
    // Older rows shown, or Handled pressed, while this was fetched: fetch
    // again, rather than show fewer or the other list.
    if (wanted() > want || app.showHandled !== handled) {
      fetchAgain = true;
      return;
    }
    app.recent = items;
    app.more = more;
    app.offline = false;
    closeGone();
  } catch {
    app.offline = true;
  }
  render();
}

// One fetch at a time: a request while one runs makes one more after it.
let fetching = null, fetchAgain = false;

function renderRecent() {
  if (fetching) {
    fetchAgain = true;
    return fetching;
  }
  fetching = (async () => {
    do {
      fetchAgain = false;
      await fetchRecent();
    } while (fetchAgain);
  })().finally(() => {
    fetching = null;
  });
  return fetching;
}

async function showOlder() {
  const shown = app.recent ?? [];
  if (app.loadingOlder || shown.length === 0) return;
  const handled = app.showHandled;
  app.loadingOlder = true;
  render();
  try {
    const {items: older, more} = await fetchItems(PAGE, handled, shown.at(-1).id);
    for (let at = 0; at < older.length && app.showHandled === handled; at += OLDER_STEP) {
      const known = new Set(app.recent.map((item) => item.id));
      app.recent = [...app.recent, ...older.slice(at, at + OLDER_STEP).filter((item) => !known.has(item.id))];
      render();
      await app.host.shown();
    }
    if (app.showHandled === handled) app.more = more;
  } catch (error) {
    say(`Could not load older items: ${error.message}`, "error");
  } finally {
    app.loadingOlder = false;
    render();
  }
}

// The thumbnails of the photos whose blobs are BLOBS, made one at a time
// in the photo worker from the service's copy; the oldest kept go once
// more than THUMBS_KEPT are.
async function loadThumbs(blobs) {
  for (const blob of blobs) {
    if (app.thumbs.has(blob)) {
      const image = app.thumbs.get(blob);
      app.thumbs.delete(blob);
      app.thumbs.set(blob, image);
      continue;
    }
    app.thumbs.set(blob, 0);
    try {
      const image = photos.handle();
      app.host.addImage(image, await photos.thumbAt(`/blobs/${blob}`));
      app.thumbs.set(blob, image);
    } catch {
      app.thumbs.delete(blob);
      continue;
    }
    render();
  }
  const shown = new Set(app.bodies.get(app.expanded)?.photos ?? []);
  for (const [blob, image] of app.thumbs) {
    if (app.thumbs.size <= THUMBS_KEPT) break;
    if (shown.has(blob) || image === 0) continue;
    app.thumbs.delete(blob);
    forget(image);
  }
}

function viewPhoto(row, index) {
  const item = app.recent?.[row];
  const blobs = item ? app.bodies.get(item.id)?.photos ?? [] : [];
  if (index < blobs.length) photos.viewPhoto(`/blobs/${blobs[index]}`, `Photo ${index + 1} of ${blobs.length}`);
}

// The opened row's item, fetched unless this generation's copy is kept.
async function loadBody(id, again = false) {
  const kept = app.bodies.get(id);
  if (app.loadingBodies.has(id) || (kept && kept.generation === app.generation && !again)) return;
  const generation = app.generation;
  app.loadingBodies.add(id);
  render();
  try {
    const item = await fetchJSON(`/items/${encodeURIComponent(id)}`);
    app.bodies.set(id, {...opened(item), generation});
    app.failedBodies.delete(id);
    loadThumbs(app.bodies.get(id).photos);
  } catch {
    if (!kept) app.failedBodies.add(id);
  } finally {
    app.loadingBodies.delete(id);
    render();
  }
}

// The opened row closes once its item has left the list.
function closeGone() {
  if (app.expanded !== null && !app.recent.some((item) => item.id === app.expanded)) app.expanded = null;
}

// Handled pressed: the open items alone show at once, from those held; every
// item shows once fetched.
function toggleHandled() {
  app.showHandled = !app.showHandled;
  localStorage.setItem(HANDLED_KEY, String(app.showHandled));
  if (!app.showHandled && app.recent !== null) {
    app.recent = app.recent.filter((item) => item.state === "open");
    closeGone();
  }
  render();
  renderRecent();
}

function toggle(row) {
  const item = app.recent?.[row];
  if (!item) return;
  app.expanded = app.expanded === item.id ? null : item.id;
  render();
  // The body is asked for in a task of its own, so the tap's ends sooner.
  const opened = app.expanded;
  if (opened) setTimeout(() => loadBody(opened));
}

// Something changed, or may have: fetch the list and the opened row again,
// once a burst has settled.
let settling = null;

function changed() {
  settling ??= setTimeout(() => {
    settling = null;
    renderRecent();
    if (app.expanded) loadBody(app.expanded, true);
  }, SETTLE);
}

// The service's event stream, open while the page is visible: its
// heartbeat would keep a hidden page's phone radio awake, so a hidden page
// closes it, and showing the page opens it again, which fetches what
// changed meanwhile. The browser reconnects on its own after a dropped
// connection; an answer that is not a stream closes it for good, so it is
// opened again later.
let stream = null, reopen = null;

function listen() {
  if (stream !== null || document.visibilityState === "hidden") return;
  const events = stream = new EventSource("/events");
  events.addEventListener("open", changed);
  events.addEventListener("message", (event) => {
    const {generation} = JSON.parse(event.data);
    if (generation === app.generation) return;
    app.generation = generation;
    changed();
  });
  events.addEventListener("error", () => {
    if (events.readyState !== EventSource.CLOSED || stream !== events) return;
    stream = null;
    reopen = setTimeout(() => {
      reopen = null;
      listen();
    }, RECONNECT);
  });
}

function unlisten() {
  clearTimeout(reopen);
  reopen = null;
  stream?.close();
  stream = null;
}

// Carries out ACTION, whose recent row counts from FIRST.
async function act(action, first) {
  const control = (action >> 8) & 0xff, row = action & 0xff, at = action >>> 16;
  const entry = app.entries[row];
  switch (control) {
    case DESTINATION: {
      const name = app.settings.destinations[row];
      app.hint = app.hint === name ? null : name;
      render();
      break;
    }
    case RECORD:
      await toggleRecording();
      break;
    case SEND:
      await sendNote();
      break;
    case LINK:
      toggleLink();
      break;
    case PHOTO:
      $("photo-input").click();
      break;
    case CAMERA:
      if (!cameraShown()) takePhoto();
      break;
    case REMOVE:
      removePart(row);
      break;
    case VIEW:
      viewPhoto(first + row, at);
      break;
    case ORIGINALS:
      app.originals = !app.originals;
      localStorage.setItem(ORIGINALS_KEY, String(app.originals));
      render();
      break;
    case RETRY:
      if (entry) {
        await queue.update(entry.id, {state: "ready", error: null});
        await upload();
      }
      break;
    case DISCARD:
      if (entry) await queue.remove(entry.id);
      break;
    case EXPAND:
      toggle(first + row);
      break;
    case OLDER:
      await showOlder();
      break;
    case HANDLED:
      toggleHandled();
      break;
  }
}

// Start

// Files from a picker join the composer; the picker is emptied, so the
// same photo can be picked again.
function picked(event) {
  const files = [...event.target.files];
  event.target.value = "";
  if (files.length > 0) addPhotos(files);
}

function bind() {
  $("text").addEventListener("input", typed);
  $("photo-input").addEventListener("change", picked);
  $("camera-input").addEventListener("change", picked);
  window.addEventListener("pagehide", () => typing !== null && storeText());
  $("mic-choice").addEventListener("change", (event) => {
    saveMic(event.target.value);
    showMic(app.mics.find((choice) => choice.deviceId === event.target.value) ?? PHONE_CHOICE);
  });
  navigator.mediaDevices?.addEventListener("devicechange", renderMics);
  window.addEventListener("online", () => upload());
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") listen();
    else {
      unlisten();
      if (typing !== null) storeText();
    }
  });
  let pending = null;
  new BroadcastChannel(queue.CHANNEL).addEventListener("message", () => {
    pending ??= setTimeout(() => {
      pending = null;
      renderQueue();
    }, 100);
  });
}

async function start() {
  // The settings and the recent list are fetched while the screen loads;
  // they show once it has.
  const settings = refreshSettings();
  const recent = renderRecent();
  app.host = await startHost({
    tiles: $("tiles"),
    dock: $("dock"),
    scroller: $("scroller"),
    content: $("content"),
    tree: $("tree"),
    fields: [$("text"), $("mic-choice")],
  }, (action, first) => act(action, first).catch((error) => say(error.message, "error")), meterLevel,
  // Said as news, not as an error an upload clears: the page goes on drawing.
  (trouble) => say(trouble));
  render();
  app.host.frame();
  bind();
  prepareMeter();
  navigator.serviceWorker?.register("/sw.js", {type: "module", scope: "/", updateViaCache: "none"})
    .catch(() => {});
  navigator.storage?.persist?.().catch(() => {});
  if (launch.action === "type") $("text").focus();
  await Promise.all([settings, renderMics()]);
  if (launch.action === "record") await toggleRecording();
  if (launch.shared) {
    const created = new Date();
    await queue.addText({id: mintId(created), text: launch.shared, hint: app.hint,
                         created: created.toISOString()});
    requestSync();
    say("Shared item queued");
  }
  await queue.recover();
  await restoreDraft();
  await upload({recent: false});
  await recent;
  listen();
  document.body.dataset.ready = "true";
}

start().catch((error) => say(`The app failed to start: ${error.message}`, "error"));
