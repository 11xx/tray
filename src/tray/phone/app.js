// The app: the data and every effect behind the screen. The screen itself
// is the kit's module (host.js), which this file tells what to show and
// which tells it what a person activated: a destination, Record, Send, a
// queue entry's Retry or Discard, or Settings.

import {startHost} from "./host.js";
import {mintId} from "./id.js";
import * as queue from "./queue.js";
import {Recording, inputs, saveMic, savedMic} from "./record.js";
import {FLAGS} from "./state.js";
import {drain} from "./upload.js";

const SETTINGS_KEY = "tray.settings";
const SYNC_TAG = "tray-upload";
const FALLBACK_SETTINGS = {bitrate: 24000, destinations: []};
const DESTINATION = 1, RECORD = 2, SEND = 3, RETRY = 4, DISCARD = 5;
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
  recording: null,
  saving: false,
  busy: false,
  status: {text: "", error: false},
  entries: [],
  recent: null,
  offline: false,
  host: null,
};

const clock = (seconds) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;

function when(iso) {
  const date = new Date(iso);
  const time = date.toLocaleTimeString([], {hour: "numeric", minute: "2-digit"});
  return date.toDateString() === new Date().toDateString()
    ? time
    : `${date.toLocaleDateString([], {month: "short", day: "numeric"})} ${time}`;
}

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
    recent: (app.recent ?? []).map((item) => ({
      text: item.first_line,
      when: when(item.created),
      source: item.source.replace(/^phone-/, ""),
      duration: item.duration,
      hint: item.hint,
      state: item.state,
      targets: item.targets.join(", "),
      note: item.note,
      transcript: item.transcript,
    })),
  };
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

async function upload() {
  try {
    const waiting = await drain();
    if (waiting === 0 && app.status.error) say("");
  } catch (error) {
    say(`Upload failed: ${error.message}`, "error");
  }
  await Promise.all([renderQueue(), renderRecent()]);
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

async function renderRecent() {
  try {
    const response = await fetch("/items?recent=20", {cache: "no-store", signal: AbortSignal.timeout(10000)});
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    app.recent = (await response.json()).items;
    app.offline = false;
  } catch {
    app.offline = true;
  }
  render();
}

async function act(action) {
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
  }
}

// Start

function bind() {
  $("text").addEventListener("input", render);
  // The note field heads the content, so the dock and the keyboard never
  // cover it or Send while it is in use.
  $("text").addEventListener("focus", () => $("scroller").scrollTo({top: 0}));
  $("mic-choice").addEventListener("change", (event) => saveMic(event.target.value));
  navigator.mediaDevices?.addEventListener("devicechange", renderMics);
  window.addEventListener("online", upload);
  let pending = null;
  new BroadcastChannel(queue.CHANNEL).addEventListener("message", () => {
    pending ??= setTimeout(() => {
      pending = null;
      renderQueue();
    }, 100);
  });
}

async function start() {
  app.host = await startHost({
    canvas: $("screen"),
    scroller: $("scroller"),
    content: $("content"),
    tree: $("tree"),
    fields: [$("text"), $("mic-choice")],
  }, (action) => act(action).catch((error) => say(error.message, "error")), meterLevel);
  render();
  app.host.frame();
  bind();
  navigator.serviceWorker?.register("/sw.js", {type: "module", scope: "/", updateViaCache: "none"})
    .catch(() => {});
  navigator.storage?.persist?.().catch(() => {});
  if (launch.action === "type") $("text").focus();
  await Promise.all([refreshSettings(), renderMics()]);
  if (launch.action === "record") await toggleRecording();
  if (launch.shared) {
    const created = new Date();
    await queue.addText({id: mintId(created), text: launch.shared, hint: app.hint,
                         created: created.toISOString()});
    requestSync();
    say("Shared item queued");
  }
  await queue.recover();
  await upload();
  document.body.dataset.ready = "true";
}

start().catch((error) => say(`The app failed to start: ${error.message}`, "error"));
