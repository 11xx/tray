// The page: the destination row, the microphone button, the text box, the
// queue, recent items and the settings.

import {mintId} from "./id.js";
import * as queue from "./queue.js";
import {Recording, inputs, saveMic, savedMic} from "./record.js";
import {drain} from "./upload.js";

const SETTINGS_KEY = "tray.settings";
const SYNC_TAG = "tray-upload";
const FALLBACK_SETTINGS = {bitrate: 24000, destinations: []};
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
  busy: false,
};

function say(text, tone = "") {
  $("status").textContent = text;
  $("status").dataset.tone = tone;
}

function element(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
}

const clock = (seconds) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;

function when(iso) {
  const date = new Date(iso);
  const time = date.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
  return date.toDateString() === new Date().toDateString()
    ? time
    : `${date.toLocaleDateString([], {month: "short", day: "numeric"})} ${time}`;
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
  renderDestinations();
  $("bitrate").textContent = `${app.settings.bitrate / 1000} kbps`;
}

function renderDestinations() {
  if (!app.settings.destinations.includes(app.hint)) app.hint = null;
  $("destinations").replaceChildren(...app.settings.destinations.map((name) => {
    const button = element("button", {type: "button", textContent: name});
    button.setAttribute("aria-pressed", String(name === app.hint));
    button.addEventListener("click", () => {
      app.hint = app.hint === name ? null : name;
      renderDestinations();
    });
    return button;
  }));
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
    if (waiting === 0 && $("status").dataset.tone === "error") say("");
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
  $("mic").setAttribute("aria-label", "Stop recording");
  $("mic-label").textContent = "Stop";
  say("Recording");
  renderMics();
  tick();
}

async function stopRecording() {
  const recording = app.recording;
  app.recording = null;
  document.body.dataset.recording = "saving";
  $("mic").setAttribute("aria-label", "Saving the recording");
  $("mic-label").textContent = "Saving";
  $("meter-fill").style.transform = "scaleX(0)";
  let entry;
  try {
    entry = await recording.stop();
  } finally {
    document.body.dataset.recording = "false";
    $("mic").setAttribute("aria-label", "Start recording");
    $("mic-label").textContent = "Record";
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

function tick() {
  const recording = app.recording;
  if (!recording) return;
  $("mic-time").textContent = clock(Math.floor(recording.elapsed() / 1000));
  // The meter spans -60 dB to 0 dB of full scale, where speech sits near
  // its upper third.
  const decibels = 20 * Math.log10(Math.max(recording.level(), 1e-6));
  const level = Math.min(1, Math.max(0, (decibels + 60) / 60));
  $("meter-fill").style.transform = `scaleX(${level.toFixed(3)})`;
  requestAnimationFrame(tick);
}

async function sendText(text) {
  const created = new Date();
  await queue.addText({id: mintId(created), text, hint: app.hint, created: created.toISOString()});
  await captured();
}

// The queue and recent items

const STATES = {
  recording: "recording",
  ready: "waiting",
  conflict: "conflict",
  refused: "refused",
};

function queueRow(entry) {
  const what = entry.kind === "voice"
    ? `Voice${entry.duration === null ? "" : ` ${clock(entry.duration)}`}`
    : entry.text.split("\n").find((line) => line.trim()) ?? "";
  const meta = [when(entry.created), "phone", entry.hint, STATES[entry.state]].filter(Boolean);
  const row = element("li", {}, element("div", {className: "text", textContent: what}),
                      element("div", {className: "meta", textContent: meta.join(" | ")}));
  if (entry.error) row.append(element("div", {className: "problem", textContent: entry.error}));
  if (entry.state === "conflict" || entry.state === "refused") {
    const retry = element("button", {type: "button", textContent: "Retry"});
    retry.setAttribute("aria-label", `Retry ${entry.id}`);
    retry.addEventListener("click", async () => {
      await queue.update(entry.id, {state: "ready", error: null});
      await upload();
    });
    const discard = element("button", {type: "button", textContent: "Discard"});
    discard.setAttribute("aria-label", `Discard ${entry.id}`);
    discard.addEventListener("click", () => queue.remove(entry.id));
    row.append(element("div", {className: "actions"}, retry, discard));
  }
  row.dataset.id = entry.id;
  row.dataset.state = entry.state;
  return row;
}

let queued = 0;

async function renderQueue() {
  const entries = await queue.list();
  // Fewer entries means some reached the service, maybe through another
  // page or the service worker.
  if (entries.length < queued) renderRecent();
  queued = entries.length;
  $("queue-count").textContent = String(entries.length);
  $("queue").replaceChildren(...(entries.length
    ? entries.map(queueRow)
    : [element("li", {className: "empty", textContent: "Nothing waiting"})]));
}

function recentText(item) {
  if (item.first_line) return item.first_line;
  if (item.transcript === "pending") return "(transcribing)";
  if (item.transcript === "failed") return "(transcription failed)";
  return "(empty)";
}

function recentRow(item) {
  const source = item.source.replace(/^phone-/, "");
  const meta = [when(item.created), source, item.duration, item.hint, item.state]
    .filter(Boolean).join(" | ");
  const row = element("li", {}, element("div", {className: "text", textContent: recentText(item)}),
                      element("div", {className: "meta", textContent: meta}));
  if (item.targets.length) {
    row.append(element("div", {className: "meta", textContent: `to ${item.targets.join(", ")}`}));
  }
  if (item.note) row.append(element("div", {className: "meta", textContent: item.note}));
  row.dataset.id = item.id;
  return row;
}

async function renderRecent() {
  let items;
  try {
    const response = await fetch("/items?recent=20", {cache: "no-store", signal: AbortSignal.timeout(10000)});
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    ({items} = await response.json());
  } catch {
    if (!$("recent").children.length) {
      $("recent").replaceChildren(element("li", {className: "empty", textContent: "Unavailable offline"}));
    }
    return;
  }
  $("recent").replaceChildren(...(items.length
    ? items.map(recentRow)
    : [element("li", {className: "empty", textContent: "No items yet"})]));
}

// Start

function bind() {
  $("mic").addEventListener("click", toggleRecording);
  $("compose").addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = $("text").value;
    if (!text.trim()) return;
    $("text").value = "";
    try {
      await sendText(text);
      say("Queued");
    } catch (error) {
      $("text").value = text;
      say(`Could not queue: ${error.message}`, "error");
    }
  });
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
