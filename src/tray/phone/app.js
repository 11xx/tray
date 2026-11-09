// The app: the data and every effect behind the screen. The screen itself
// is the kit's module (host.js), which this file tells what to show and
// which tells it what a person activated: a destination, Record, Send, a
// queue entry's Retry or Discard, a recent row, Handled, Show older items,
// or Settings.
//
// The recent list holds the open items, or with Handled pressed every
// item; the choice is kept on the phone. It follows the service's event
// stream while the page is visible: each new generation, each reconnection
// and each return to the page fetches it again, as many rows as it shows,
// and the opened row's item with it, so an item triaged elsewhere leaves
// the open list, and an opened row that leaves the list closes. It holds
// every item fetched, however many pages of them; the screen builds only
// the rows near the viewport. At rest nothing else runs.

import {startHost} from "./host.js";
import {mintId} from "./id.js";
import * as queue from "./queue.js";
import {Recording, inputs, prepareMeter, saveMic, savedMic} from "./record.js";
import {FLAGS} from "./state.js";
import {drain} from "./upload.js";

const SETTINGS_KEY = "tray.settings";
const HANDLED_KEY = "tray.handled";
const SYNC_TAG = "tray-upload";
const FALLBACK_SETTINGS = {bitrate: 24000, destinations: []};
const DESTINATION = 1, RECORD = 2, SEND = 3, RETRY = 4, DISCARD = 5, EXPAND = 7, OLDER = 8, HANDLED = 9;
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
  recording: null,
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

function view() {
  const {destinations, bitrate} = app.settings;
  let flags = 0;
  if (app.recording) flags |= FLAGS.recording;
  if (app.saving) flags |= FLAGS.saving;
  if ($("text").value.trim()) flags |= FLAGS.hasNote;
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
    picked: destinations.indexOf(app.hint),
    started: app.recording ? performance.now() - app.recording.elapsed() : 0,
    bitrate,
    destinations,
    status: app.status.text,
    statusError: app.status.error,
    queue: app.entries.map((entry) => ({
      what: entry.kind === "voice" ? "" : firstLine(entry.text),
      when: when(entry.created),
      hint: entry.hint,
      error: entry.error,
      voice: entry.kind === "voice",
      state: entry.state,
      duration: entry.duration,
    })),
    expanded,
    stamp: expanded >= 0 ? stamp(recent[expanded].created) : "",
    body: fetched?.body ?? "",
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
    const audio = item.parts.find((part) => part.kind === "audio");
    made = {
      id: item.id,
      text: item.first_line,
      when: when(item.created),
      source: item.source === "phone" ? (audio ? "voice" : "text") : item.source,
      duration: audio?.duration == null ? null : clock(audio.duration),
      hint: item.hint,
      state: item.state,
      targets: item.targets.join(", "),
      note: item.note,
      transcript: audio?.transcript ?? "none",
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
    // No media devices: only the automatic choice is offered.
  }
  const options = mics.filter((mic) => mic.deviceId && mic.label)
    .map((mic) => new Option(mic.label, mic.deviceId));
  select.replaceChildren(new Option("Automatic: the phone microphone", ""), ...options);
  const saved = savedMic();
  select.value = options.some((option) => option.value === saved) ? saved : "";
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
  const recording = await Recording.start({
    id: mintId(created),
    hint: app.hint,
    created: created.toISOString(),
    bitrate: app.settings.bitrate,
  });
  app.recording = recording;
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
  let entry;
  try {
    entry = await recording.stop();
  } finally {
    app.saving = false;
    document.body.dataset.recording = "false";
    render();
  }
  say(entry ? `Recorded ${clock(entry.duration)}` : "Nothing was recorded");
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

async function sendText(text) {
  const created = new Date();
  await queue.addText({id: mintId(created), text, hint: app.hint, created: created.toISOString()});
  await captured();
}

async function sendNote() {
  const field = $("text");
  const text = field.value;
  if (!text.trim()) {
    field.focus();
    return;
  }
  field.value = "";
  render();
  // The note is queued in a task of its own: the tap's ends sooner, and its
  // frame shows the field cleared.
  await new Promise((next) => setTimeout(next));
  try {
    await sendText(text);
    say("Queued");
  } catch (error) {
    field.value = text;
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

// A note's text and its transcripts, in order, a blank line between them.
function wholeText(item) {
  const texts = [item.text, ...item.parts.map((part) => part.transcript_text ?? "")]
    .filter((text) => text.trim());
  return texts.length === 1 ? texts[0] : texts.map((text) => text.trim()).join("\n\n");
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
    app.bodies.set(id, {body: wholeText(item), generation});
    app.failedBodies.delete(id);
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
  const control = action >> 8, row = action & 0xff;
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

function bind() {
  $("text").addEventListener("input", render);
  $("mic-choice").addEventListener("change", (event) => saveMic(event.target.value));
  navigator.mediaDevices?.addEventListener("devicechange", renderMics);
  window.addEventListener("online", () => upload());
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") listen();
    else unlisten();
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
  await upload({recent: false});
  await recent;
  listen();
  document.body.dataset.ready = "true";
}

start().catch((error) => say(`The app failed to start: ${error.message}`, "error"));
