// The app: the data and every effect behind the screen. The screen itself
// is the kit's module (host.js), which this file tells what to show and
// which tells it what a person activated: a hint label, Add, Record, Send,
// Link, Photo, Camera, Discard draft, a part's remove, Retry for every
// capture that failed and may yet go, a failed capture, a recent row or one
// of their photos, Discard on an opened capture, Archive, Unarchive,
// Discard or Restore on an opened row, Undo, Handled, Show older items, or
// a setting: Photos, Theme or Dark style. The settings are kept on the
// phone.
//
// The composer is the note being written: the note field's text and the
// parts it holds, photos and, while Link is on, recordings. It is kept in
// the queue's draft as it changes, each change stored in a task after the
// one whose frame shows it, so a reload or a killed app finds it as it
// was. Send queues it as one note and empties it, and Link returns to what
// was set by hand before it. Discard draft empties it at once, text and
// every part together, and its receipt offers Undo, which puts the draft
// back as it was, parts in order and Link as it stood. It is offered only
// while the composer holds something and no recording runs or is saved,
// so a recording joining the note is never part of what it discards.
//
// The recent list holds the open items, or with Handled pressed every
// item; the choice is kept on the phone. The service counts the open items
// with each page it sends, and the screen shows the count. It follows the service's event
// stream while the page is visible: each new generation, each reconnection
// and each return to the page fetches it again, as many rows as it shows,
// and the opened row's item with it, so an item triaged elsewhere leaves
// the open list, and an opened row that leaves the list closes. It holds
// every item fetched, however many pages of them; the screen builds only
// the rows near the viewport. At rest nothing else runs.
//
// A failed capture opens as a recent row does, one note open at a time:
// its text, its recordings and its photos as the phone holds them, why it
// failed, and Discard, which takes it out of the queue at once, with Undo.
// For the Undo window the page alone holds it, its parts included, so no
// upload sends it, and a page closed meanwhile leaves it discarded. The
// notice above the dock offers Retry while any failed capture may yet go
// (upload.js's curable), and else says to open them to discard them.
//
// This device discards and restores its own notes alone: an opened row
// offers Discard when its note is open and this device sent it, and
// Restore when this device discarded it and its media is still held; the
// service refuses the rest. An open note sent from elsewhere says so where
// Discard would be. Any open note offers Archive, which takes it out of the
// open list untriaged, and an archived one, under Handled, Unarchive, which
// brings it back, whichever device sent it. Each needs the service, and
// none queues.
//
// After Send, a recording sent at once, Discard draft, a Discard or an
// Archive, the receipt above the dock names what was sent, what it held
// and where it went, and offers Undo for the Undo window, until the next
// message replaces it; then the notice slot holds what it held before, or
// nothing. A capture's receipt says "kept" in place of "sent" while the
// capture waits on the phone, its upload failed or the phone offline.
// What was sent is kept on the page meanwhile, even once its receipt
// comes. Undoing a capture still queued takes it out of the queue, while
// no upload runs, so it never reaches the service; one the service holds,
// or may, is discarded there first, and one the service cannot be asked
// about stays as it is. Either way the composer gets back only what the
// service no longer keeps open: its text after the composer's, and its
// parts after the composer's, as anything joins it. Undoing a Discard
// restores the note, or puts a failed capture back in the queue as it was,
// failed and in its place; undoing an Archive unarchives it, and undoing
// Discard draft gives the composer the draft back, after anything it
// holds.
//
// Link says where recordings go: into the note being written, or each a
// note of its own. A person sets it by hand; besides, as the composer comes
// to hold anything, text, a photo or a recording, Link turns on by itself
// for this visit, and says so once. A choice made by hand while the
// composer holds something stands for that note, through a reload, and as
// the composer is sent or emptied Link returns to what was set by hand
// before it. Link turned on while a recording runs makes that recording
// join the note when it stops. Record from the home screen's shortcut
// always records a note of its own.
//
// The hint labels are the service's one list, which Emacs and the triager
// read too. Add opens a field in the row's start that adds a label at the
// row's end; a label held past a tap is removed at once, with Undo on the
// receipt, which puts it back in its place. A label the list already holds,
// in any case, or an empty one, is refused with a word. Both need the
// service, and neither queues. A note keeps the hint it was made with,
// whatever becomes of the label.
//
// The hint label picked lasts for the visit, through every Send, as
// captures for one hint tend to come together and the pick guards against
// filing one for another. A visit ends as the page loads anew, but for the
// reload into an update, or comes back after AWAY or more in the
// background, and the pick with it. Picking never reorders the row.
//
// Record held while recording discards the recording: a press longer than
// a tap shows the hold on the record bar, one held for the hold's length
// drops the recording, and one let go sooner keeps recording; neither's
// click stops it. "Discard recording" does the same for keys and screen
// readers.
//
// An update ready (update.js) applies itself at a quiet moment: the page
// started and in front, and for QUIET nothing touched or typed, and nothing a reload
// would cut off or lose: no recording running or being saved, no Undo
// window or hold, neither the note field nor the label field focused nor
// the label field open, no row opened, no photo viewer, camera, picker or
// photo being made, and no upload sending. Until then the notice offers
// Update, which applies it at once, but never while recording. Either way
// the draft is stored first, and the reload keeps the visit: the hint label
// picked and Link turned on by itself. Applying waits until no upload runs
// and every request the page asked is answered, then starts neither until
// the reload; it never holds the upload lock while the new worker takes
// over, as the old worker's Background Sync may be waiting on the lock,
// and the takeover waits for the old worker's events. An update that does
// not take over in time stays ready, and is tried again once REAPPLY has
// passed, at a quiet moment or on a refused page at once; one that takes
// over later still reloads the page.
//
// Every request to the service names this page's build (upload.js's
// nameBuild). A service whose client gate refuses the build answers the
// list, a note, the settings, the labels, Discard, Restore, Archive and
// Unarchive with a
// tray-client-refused/1 refusal; the page is then refused until the
// service answers it again. A refused page says it needs an update and
// looks for one, and takes it as soon as it is ready, without waiting for
// a quiet moment, though never while recording. Its Update asks again
// when none is ready, saying meanwhile that it is updating. Captures still
// upload, as the gate never refuses them, and the list that cannot load
// says it waits for the update.

import {cameraShown, openCamera} from "./camera.js";
import {startHost} from "./host.js";
import {mintId} from "./id.js";
import * as photos from "./photos.js";
import * as queue from "./queue.js";
import {PHONE_CHOICE, Recording, choices, chosenMic, inputs, prepareMeter, saveMic} from "./record.js";
import {ATTACHMENTS, FLAGS, MICROPHONES, MODES} from "./state.js";
import * as updates from "./update.js";
import {clientHeaders, curable, drain, exclusive, failed, nameBuild, reason} from "./upload.js";

const SETTINGS_KEY = "tray.settings";
const HANDLED_KEY = "tray.handled";
const ORIGINALS_KEY = "tray.originals";
// The Theme and Dark style chosen, read by index.html too, before the page's
// first paint.
const THEME_KEY = "tray.theme";
const DARK_STYLE_KEY = "tray.dark-style";
// What the reload into an update carries of the visit, for the tab alone.
const VISIT_KEY = "tray.visit";
const THEMES = ["system", "light", "dark"], DARK_STYLES = ["standard", "black"];
const SYNC_TAG = "tray-upload";
const FALLBACK_SETTINGS = {bitrate: 24000, hints: [], undo_seconds: 8, discard_hold_ms: 1500, version: "",
                           instance_label: ""};
const DESTINATION = 1, RECORD = 2, SEND = 3, RETRY = 4, DISCARD = 5, EXPAND = 7, OLDER = 8, HANDLED = 9,
      LINK = 10, PHOTO = 11, CAMERA = 12, REMOVE = 13, VIEW = 14, ORIGINALS = 15, UNDO = 16,
      DISCARD_NOTE = 17, RESTORE_NOTE = 18, DROP = 19, THEME = 20, DARK_STYLE = 21, ENTRY = 22,
      ADD_HINT = 23, REMOVE_HINT = 24, UPDATE = 25, ARCHIVE_NOTE = 26, UNARCHIVE_NOTE = 27, EMPTY = 28;
const DEVICE_SCHEMA = "tray-device/1", HINT_SCHEMA = "tray-hint/1", CLIENT_REFUSED = "tray-client-refused/1";
// The most hint labels the service's list holds.
const MOST_HINTS = 16;
// How long the page may lie in the background within one visit.
const AWAY = 10 * 60 * 1000;
// How long a press lasts before it is a hold, not a tap: Android's own
// long-press timeout.
const TAP = 400;
// How long typing rests before the draft's text is stored.
const TYPING = 400;
// Recent photos' thumbnails kept, at most: an opened note's every photo,
// and some of the last opened.
const THUMBS_KEPT = 24;
// Recent items to a page, the most the service answers at once, and how
// long a burst of changes is gathered into one fetch.
const PAGE = 20, MOST = 100, SETTLE = 150, RECONNECT = 5000;
// Older rows shown a layout: laying out a row first measures its texts,
// so a page shown at once would hold one frame for all of them. The next
// rows wait until the page shows the last.
const OLDER_STEP = 4;
// How long a moment stays quiet before an update ready applies, how long
// applying it may take before the page stops waiting for it, and how long
// after an apply that failed the page waits before it tries again.
const QUIET = 2000, APPLYING = 10000, REAPPLY = 10000;
// How long what the app says counts as just said: shown over the failed
// captures' notice, long enough to read its two lines.
const JUST_SAID = 8000;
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

// The settings kept on the phone, the hint labels among them, which a copy
// kept by an older app names destinations.
function savedSettings() {
  const {destinations, ...saved} = JSON.parse(localStorage.getItem(SETTINGS_KEY) ?? "null") ?? {};
  return {...FALLBACK_SETTINGS, hints: destinations ?? [], ...saved};
}

// The visit as the reload into an update carried it, read once.
const carried = (() => {
  const visit = JSON.parse(sessionStorage.getItem(VISIT_KEY) ?? "null");
  sessionStorage.removeItem(VISIT_KEY);
  return visit ?? {hint: null, auto: false};
})();

const app = {
  settings: savedSettings(),
  // This device's ID, once read.
  device: null,
  // What Undo would undo while the receipt offers it: {kind: "capture",
  // what, id, content: {text, hint, parts}}, WHAT "Note" or "Recording", or
  // {kind: "draft", content}, a draft discarded, or {kind: "entry", entry},
  // a failed capture discarded, as the queue stored it, or
  // {kind: "discard" or "archive", id, item}, or {kind: "hint", name, place}, a label
  // removed from PLACE in the row, with the receipt's title and meta, and
  // at, when it was offered.
  undo: null,
  // While Record is held to discard: {at, for}, when the hold shows, in ms
  // after the recording started, and how long from then it runs.
  holding: null,
  hint: carried.hint,
  // Whether the field that adds a hint label is open.
  adding: false,
  // When the page last went to the background, by Date.now(), or null.
  hidden: null,
  // Whether the recent list shows handled items as well as open ones.
  showHandled: localStorage.getItem(HANDLED_KEY) === "true",
  // The note being composed: its parts in order, each {id, kind, type,
  // blob, sha256, size, duration, width, height, image}, IMAGE a photo's
  // thumbnail's handle; and Link: BASE, as set by hand while the composer
  // held nothing, CHOSEN, as set by hand for this note or null, AUTO
  // whether it turned on by itself this visit, and HOLDS whether the
  // composer held anything when Link last settled (settleLink).
  draft: {parts: [], base: false, chosen: null, auto: false, holds: false},
  originals: localStorage.getItem(ORIGINALS_KEY) === "true",
  // The Theme and Dark style chosen (state.js's appearance).
  theme: localStorage.getItem(THEME_KEY) ?? "system",
  darkStyle: localStorage.getItem(DARK_STYLE_KEY) ?? "standard",
  // The microphones the settings offer, and the kind of the one chosen.
  mics: [PHONE_CHOICE],
  microphone: MICROPHONES.phone,
  recording: null,
  // Where the recording running goes: "draft", into the note; "alone", a
  // note of its own; null, into the note if Link is on as it stops.
  recordingInto: null,
  saving: false,
  busy: false,
  // What the app says in the notice, and while it is just said, the timer
  // that ends that.
  status: {text: "", error: false, fresh: null},
  entries: [],
  // The queue entry an upload is sending now, by ID, or null.
  sending: null,
  recent: null,
  // The service's count of open items, with the last page it sent.
  openCount: 0,
  more: false,
  loadingOlder: false,
  offline: false,
  expanded: null,
  // The failed queue entry shown whole, by ID, or null; while one is, no
  // recent row is.
  entry: null,
  // Bodies fetched this session by item ID: {body, generation}.
  bodies: new Map(),
  // Recent photos' thumbnails by blob: the handle, 0 while it is made.
  thumbs: new Map(),
  // Their photos' heights over their widths by blob, as the thumbnails,
  // which stand upright, have them.
  shapes: new Map(),
  loadingBodies: new Set(),
  failedBodies: new Set(),
  generation: null,
  host: null,
  // An update is ready, and is being applied.
  update: false,
  updating: false,
  // The service refuses this page's build, and Update looks for the new
  // one.
  refused: false,
  seeking: false,
};

const clock = (seconds) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;

// Dates as the screen shows them, formatted once each: formatting is slow,
// and every render shows every row's. The formats and what counts as today
// are made again when the day changes. A recent row shows its time, under
// its day's heading: "Today", "Yesterday" or the date.
const formats = {day: "", yesterday: "", until: 0, time: null, date: null, weekday: null, full: null,
                 done: new Map()};

// Starts the day's formats once the day has changed.
function newDay() {
  if (Date.now() < formats.until) return;
  const now = new Date();
  formats.until = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1).getTime();
  const today = now.toDateString();
  if (formats.day !== today) {
    formats.day = today;
    formats.yesterday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1).toDateString();
    formats.time = new Intl.DateTimeFormat([], {hour: "numeric", minute: "2-digit"});
    formats.date = new Intl.DateTimeFormat([], {month: "short", day: "numeric"});
    formats.weekday = new Intl.DateTimeFormat([], {weekday: "short", month: "short", day: "numeric"});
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
    if (kind === "when" || kind === "time") {
      const time = formats.time.format(date);
      text = kind === "time" || date.toDateString() === today ? time : `${formats.date.format(date)} ${time}`;
    } else if (kind === "day") {
      const day = date.toDateString();
      text = day === today ? "Today" : day === formats.yesterday ? "Yesterday"
        : date.getFullYear() === new Date().getFullYear() ? formats.weekday.format(date)
        : date.toLocaleDateString([], {weekday: "short", month: "short", day: "numeric", year: "numeric"});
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
const time = (iso) => formatted("time", iso);
const dayOf = (iso) => formatted("day", iso);
const stamp = (iso) => formatted("stamp", iso);

// The screen

function firstLine(text) {
  return text.split("\n").find((line) => line.trim()) ?? "";
}

const clocks = (durations) => durations.map((seconds) => clock(seconds ?? 0)).join(", ");

// A receipt's meta line for a note of PARTS for HINT: one recording's
// length, or how many there are, how many photos, or "text" for neither,
// then where it goes, "0:07, for arc".
function receiptMeta(parts, hint) {
  const audio = parts.filter((part) => part.kind === "audio");
  const photos = parts.length - audio.length;
  const counted = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;
  const held = [audio.length === 1 ? clock(audio[0].duration ?? 0) : audio.length ? counted(audio.length, "recording") : "",
                photos ? counted(photos, "photo") : ""].filter(Boolean);
  return [...(held.length ? held : ["text"]), ...(hint ? [`for ${hint}`] : [])].join(", ");
}

// The title of the receipt of the capture UNDO: sent, until its upload
// fails or the phone is offline, and kept while it waits on the phone.
function captureTitle({what, id}) {
  const failed = app.entries.some((entry) => entry.id === id && entry.error);
  return `${what} ${failed || app.offline ? "kept" : "sent"}`;
}

// Offers Undo of the capture ID, a WHAT of CONTENT, on its receipt.
function offerCapture(what, id, content) {
  offerUndo(captureTitle({what, id}), receiptMeta(content.parts, content.hint),
            {kind: "capture", what, id, content});
}

// Keeps the receipt of a capture saying what became of it, and tells a
// screen reader when that changes.
function followReceipt() {
  const undo = app.undo;
  if (undo?.kind !== "capture") return;
  const title = captureTitle(undo);
  if (title === undo.title) return;
  undo.title = title;
  announce(undo.meta ? `${title}. ${undo.meta}` : title);
}

// What the expanded row shows of ITEM, the note fetched whole: its text,
// its recordings with their transcripts, and its photos' blobs with their
// heights over their widths as the service has them, or 0.
function opened(item) {
  const audio = item.parts.filter((part) => part.kind === "audio");
  const images = item.parts.filter((part) => part.kind === "image");
  return {
    body: item.text,
    recordings: audio.map((part) => ({transcript: part.transcript_text ?? "", duration: part.duration,
                                      state: part.transcript})),
    photos: images.map((part) => part.blob.replace("sha256:", "")),
    shapes: images.map((part) => (part.width && part.height ? part.height / part.width : 0)),
  };
}

// What the failed queue ENTRY shows opened, as opened() does for an item:
// what the phone holds of it, its photos by their blobs' digests.
function entryOpened(entry) {
  const audio = entry.parts.filter((part) => part.kind === "audio");
  const images = entry.parts.filter((part) => part.kind === "image");
  return {
    body: entry.text ?? "",
    recordings: audio.map((part) => ({transcript: "", duration: part.duration, state: "none"})),
    photos: images.map((part) => part.sha256),
    shapes: images.map((part) => (part.width && part.height ? part.height / part.width : 0)),
  };
}

// What ITEM's opened row offers this device: "discard", "restore",
// "unarchive", or null, "elsewhere" for an open note another device or a
// client sent. An open note, "discard" or "elsewhere", offers Archive too.
function offerOf(item) {
  if (!item || app.device === null) return null;
  if (item.state === "open") return item.device === app.device ? "discard" : "elsewhere";
  if (item.state === "archived") return "unarchive";
  if (item.state === "discarded" && item.discarded_by === app.device && !item.purged) return "restore";
  return null;
}

// The app's version as Settings shows it, the build this page runs: a
// build's commit, and the digest of its files after .dirty, by their first
// 7 hex digits, so the version fits its row on the narrowest screen.
const shownVersion = (version) =>
  version.replace(/\+g([0-9a-f]{7})[0-9a-f]+/, "+g$1").replace(/(\.dirty\.[0-9a-f]{7})[0-9a-f]+$/, "$1");

function view() {
  const {hints, bitrate} = app.settings;
  let flags = 0;
  if (app.undo !== null) flags |= FLAGS.undo;
  if (app.status.fresh !== null) flags |= FLAGS.justSaid;
  if (app.holding !== null) flags |= FLAGS.holding;
  if (app.recording) flags |= FLAGS.recording;
  if (app.saving) flags |= FLAGS.saving;
  if ($("text").value.trim() || app.draft.parts.length > 0) flags |= FLAGS.hasNote;
  if (app.recent !== null) flags |= FLAGS.recentLoaded;
  if (app.offline) flags |= FLAGS.offline;
  if (app.more) flags |= FLAGS.more;
  if (app.loadingOlder) flags |= FLAGS.loadingOlder;
  if (app.showHandled) flags |= FLAGS.showHandled;
  if (app.adding) flags |= FLAGS.adding;
  if (app.update) flags |= FLAGS.update;
  if (app.refused) flags |= FLAGS.refused;
  if (app.seeking || app.updating) flags |= FLAGS.updating;
  const recent = app.recent ?? [];
  const expanded = recent.findIndex((item) => item.id === app.expanded);
  const entries = queued();
  const entry = entries.findIndex((held) => held.id === app.entry);
  const fetched = entry >= 0 ? entryOpened(entries[entry]) : app.bodies.get(app.expanded);
  return {
    flags,
    modes: (linked() ? MODES.linked : 0) | (app.originals ? MODES.originals : 0) |
           (recordingJoins() ? MODES.into : 0) |
           (app.theme === "light" ? MODES.themeLight : app.theme === "dark" ? MODES.themeDark : 0) |
           (app.darkStyle === "black" ? MODES.styleBlack : 0),
    theme: app.theme,
    darkStyle: app.darkStyle,
    microphone: app.microphone,
    attachments: app.draft.parts.map((part) => ({kind: part.kind, image: part.image ?? 0,
                                                 duration: part.duration})),
    picked: hints.indexOf(app.hint),
    started: app.recording ? performance.now() - app.recording.elapsed() : 0,
    holdAt: app.holding?.at ?? 0,
    holdFor: app.holding?.for ?? 0,
    receipt: app.undo?.title ?? "",
    receiptMeta: app.undo?.meta ?? "",
    undoAt: app.undo?.at ?? 0,
    undoFor: app.undo ? app.settings.undo_seconds * 1000 : 0,
    bitrate,
    destinations: hints,
    status: app.status.text,
    statusError: app.status.error,
    version: shownVersion(updates.running || app.settings.version),
    label: app.settings.instance_label,
    openCount: app.openCount,
    queue: entries.map((held) => {
      const audio = held.parts.filter((part) => part.kind === "audio");
      return {
        what: firstLine(held.text ?? ""),
        when: when(held.created),
        hint: held.hint,
        error: failed(held) ? reason(held) : "",
        recordings: audio.length,
        photos: held.parts.length - audio.length,
        state: held.id === app.sending ? "sending" : failed(held) ? (curable(held) ? "failed" : "refused")
          : held.state,
        duration: audio.length ? audio.reduce((sum, part) => sum + (part.duration ?? 0), 0) : null,
      };
    }),
    entry,
    expanded,
    stamp: entry >= 0 ? stamp(entries[entry].created) : expanded >= 0 ? stamp(recent[expanded].created) : "",
    body: fetched?.body ?? "",
    recordings: fetched?.recordings ?? [],
    photos: (fetched?.photos ?? []).map((blob) => app.thumbs.get(blob) ?? 0),
    shapes: (fetched?.photos ?? []).map((blob, i) => app.shapes.get(blob) ?? fetched.shapes[i]),
    bodyState: fetched ? "shown" : app.failedBodies.has(app.expanded) ? "failed" : "loading",
    offer: expanded >= 0 ? offerOf(recent[expanded]) : null,
    // Every item; the host makes rows of those it shows, and places them
    // again once TODAY is another day.
    recent,
    row,
    today: formats.day,
  };
}

// The queue's entries the screen shows: a recording still being made is
// Record's to show, not the queue's.
const queued = () => app.entries.filter((entry) => entry.state !== "recording");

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
      when: time(item.created),
      day: dayOf(item.created),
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
  settleUpdate();
}

// Tells a screen reader TEXT, leaving the notice and Undo as they are.
function announce(text) {
  $("status").textContent = text;
}

// Says TEXT in place of anything said before, an Undo offered with it
// included: to a screen reader always, and in the notice above the dock
// when TONE is "error" or "shown", for what the screen does not show
// otherwise, such as work under way, over the failed captures' notice for
// its first JUST_SAID ms. News the screen already shows, as a photo added,
// is left to the screen reader.
function say(text, tone = "") {
  endUndo();
  clearTimeout(app.status.fresh);
  const said = {text: tone ? text : "", error: tone === "error", fresh: null};
  if (tone) {
    said.fresh = setTimeout(() => {
      said.fresh = null;
      render();
    }, JUST_SAID);
  }
  app.status = said;
  $("status").textContent = text;
  render();
}

// Lets go of the thumbnails UNDO kept for the composer.
function release(undo) {
  for (const part of undo.content?.parts ?? []) forget(part.image);
}

// Takes Undo off the notice; what it kept goes, unless an undo of it
// is under way, which settles what becomes of it.
function endUndo() {
  const undo = app.undo;
  if (undo === null) return;
  app.undo = null;
  clearTimeout(undo.timer);
  if (!undo.busy) release(undo);
}

// Offers Undo of UNDO for the Undo window, on a receipt saying TITLE over
// META, which a screen reader hears.
function offerUndo(title, meta, undo) {
  say(meta ? `${title}. ${meta}` : title);
  Object.assign(undo, {title, meta, at: performance.now()});
  app.undo = undo;
  undo.timer = setTimeout(() => {
    if (app.undo !== undo) return;
    endUndo();
    render();
  }, app.settings.undo_seconds * 1000);
  render();
}

// The meter spans -60 dB to 0 dB of full scale, where speech sits near its
// upper third.
function meterLevel() {
  if (!app.recording) return null;
  const decibels = 20 * Math.log10(Math.max(app.recording.level(), 1e-6));
  return Math.min(1, Math.max(0, (decibels + 60) / 60));
}

// The service

nameBuild(updates.running);

// A request the service refused for this page's build.
class Refused extends Error {}

// The requests asked and not yet answered, and while an update is being
// applied, what resolves once the page has stopped waiting for it.
const asking = new Set();
let applied = null;

// Asks the service for PATH as INIT says, naming this page's build, once
// no update is being applied (applyUpdate). A refusal of the build marks
// the page refused, and any other answer under 500 marks it answered
// again; a 5xx may come from between the phone and the service, and says
// nothing of the build.
async function ask(path, init = {}) {
  while (applied) await applied;
  const request = fetch(path, {...init, headers: {...clientHeaders(), ...init.headers}});
  asking.add(request);
  const response = await request.finally(() => asking.delete(request));
  if (response.status === 426) {
    const answer = await response.clone().json().catch(() => null);
    if (answer?.schema === CLIENT_REFUSED) refuse(true);
  } else if (response.status < 500) {
    refuse(false);
  }
  return response;
}

// Marks the page refused by the service, or answered again. A page newly
// refused looks for the update at once.
function refuse(refused) {
  if (app.refused === refused) return;
  app.refused = refused;
  if (refused) {
    announce("Update needed");
    updates.check();
  }
  render();
}

// Settings

// Hint snapshot reconciliation state for this page visit. Snapshots sharing a
// store timeline order by their monotonic revision; distinct timelines and
// acknowledged writes order by real request start/completion barriers on a
// single logical clock. Each active or staged request summarizes completed
// overlapping peers in O(1) state rather than retaining completed tokens, and
// a store notification invalidates earlier requests and staged evidence as
// soon as it arrives.
const MAX_SEEN_TIMELINES = 16;
let hintTimeline = null;
let hintRevision = null;
let hintInstalled = false;
let hintAnchorStart = 0;
let hintApplyCount = 0;
let hintClock = 0;
let hintsInvalidatedThrough = 0;
let appliedSettingsSeq = 0;
const activeHintRequests = new Set();
const seenHintRevisions = new Map();
let stagedRead = null;
const stagedMutations = new Map();
let pendingHintReconcile = false;
let reconcileStreak = 0;
let settling = null;
// Monotonic token for occurrences and edits of the native Add hint field.
let hintEdit = 0;

const hintRevisionOf = (value) =>
  Number.isSafeInteger(value) && value >= 0 ? value : null;

const hintTimelineOf = (value) =>
  typeof value === "string" && value.length > 0 ? value : null;

// A request is live while it can still change the store (any in-flight
// mutation) or install a snapshot (any read started after the latest event).
const isLiveHintRequest = (request) =>
  request.mutation || request.start > hintsInvalidatedThrough;

function hasLiveHintRequest(except = null) {
  for (const request of activeHintRequests) {
    if (request !== except && isLiveHintRequest(request)) return true;
  }
  return false;
}

function evictOldest(map, scoreOf, keepKey = null) {
  if (map.size <= MAX_SEEN_TIMELINES) return;
  let oldestKey = null;
  let oldestScore = Infinity;
  for (const [key, value] of map) {
    const score = scoreOf(value);
    if (key !== keepKey && score < oldestScore) {
      oldestScore = score;
      oldestKey = key;
    }
  }
  if (oldestKey !== null) map.delete(oldestKey);
}

function observeVersionedRevision(timeline, revision, ackedAt) {
  if (timeline === null || revision === null || revision < 1) return ackedAt;
  const prev = seenHintRevisions.get(timeline);
  if (prev && revision <= prev.rev) return prev.ackedAt;
  seenHintRevisions.set(timeline, {rev: revision, ackedAt});
  evictOldest(seenHintRevisions, (info) => info.ackedAt, hintTimeline);
  return ackedAt;
}

function pruneSeenRevisions() {
  if (activeHintRequests.size > 0 || stagedRead !== null || stagedMutations.size > 0) return;
  seenHintRevisions.clear();
  if (hintTimeline !== null && hintRevision !== null && hintRevision >= 1) {
    seenHintRevisions.set(hintTimeline, {rev: hintRevision, ackedAt: 0});
  }
}

function startHintRequest({mutation = false, reconcile = false} = {}) {
  if (!reconcile) reconcileStreak = 0;
  const token = {
    start: ++hintClock,
    seenApply: hintApplyCount,
    mutation,
    peerTimeline: null,
    peerRevision: null,
    peerRevTau: 0,
    peerAckedAt: 0,
    peerUnknown: false,
    outcome: null,
    tau: null,
  };
  activeHintRequests.add(token);
  return token;
}

function foldPeer(target, outcome, tau) {
  if (outcome.kind === "noop") return;
  if (outcome.kind === "unknown") {
    target.peerUnknown = true;
    return;
  }
  if (outcome.kind === "acked" || !outcome.versioned) {
    if (tau > target.peerAckedAt) target.peerAckedAt = tau;
    return;
  }
  if (tau < target.start) return;
  const {timeline, revision} = outcome;
  if (target.peerTimeline === null) {
    target.peerTimeline = timeline;
    target.peerRevision = revision;
    target.peerRevTau = tau;
    return;
  }
  if (target.peerTimeline === timeline) {
    if (revision > target.peerRevision) {
      target.peerRevision = revision;
      if (tau > target.peerRevTau) target.peerRevTau = tau;
    }
    return;
  }
  if (tau > target.peerRevTau) {
    if (target.peerRevTau > target.peerAckedAt) target.peerAckedAt = target.peerRevTau;
    target.peerTimeline = timeline;
    target.peerRevision = revision;
    target.peerRevTau = tau;
  } else if (tau > target.peerAckedAt) {
    target.peerAckedAt = tau;
  }
}

function effectiveBarrier(candidate) {
  let barrier = candidate.start;
  if (candidate.versioned) {
    if (
      stagedRead !== null &&
      stagedRead.versioned &&
      stagedRead.timeline === candidate.timeline &&
      stagedRead.revision <= candidate.revision &&
      stagedRead.start > barrier
    ) {
      barrier = stagedRead.start;
    }
    if (
      hintInstalled &&
      hintTimeline === candidate.timeline &&
      hintRevision !== null &&
      hintRevision <= candidate.revision &&
      hintAnchorStart > barrier
    ) {
      barrier = hintAnchorStart;
    }
  }
  return barrier;
}

function requiredPeerBarrier(candidate) {
  const {token} = candidate;
  let required = token.peerAckedAt;
  if (token.peerTimeline !== null) {
    const sameTimelineOrder =
      candidate.versioned &&
      token.peerTimeline === candidate.timeline &&
      token.peerRevision <= candidate.revision;
    if (!sameTimelineOrder && token.peerRevTau > required) {
      required = token.peerRevTau;
    }
  }
  return required;
}

function candidateDisposition(candidate, ignoreToken = null) {
  const {token} = candidate;
  if (token.peerUnknown) return "ambiguous";
  const barrier = effectiveBarrier(candidate);
  const required = requiredPeerBarrier(candidate);
  if (required >= barrier) {
    if (candidate.versioned) {
      for (const other of activeHintRequests) {
        if (other !== ignoreToken && isLiveHintRequest(other) && other.start > required) {
          return "staged";
        }
      }
    }
    return "ambiguous";
  }
  return hasLiveHintRequest(ignoreToken) ? "pending" : "proven";
}

function stageReadCandidate(candidate) {
  if (
    stagedRead !== null &&
    stagedRead.versioned &&
    candidate.versioned &&
    stagedRead.timeline === candidate.timeline &&
    (candidate.revision < stagedRead.revision ||
      (candidate.revision === stagedRead.revision && candidate.start <= stagedRead.start))
  ) {
    return;
  }
  stagedRead = candidate;
}

function stageMutationCandidate(candidate) {
  const prev = stagedMutations.get(candidate.timeline);
  if (!prev || candidate.revision > prev.revision) {
    stagedMutations.set(candidate.timeline, candidate);
    evictOldest(stagedMutations, (staged) => staged.tau);
  }
}

function currentPostEventAnchor() {
  if (stagedRead !== null && stagedRead.start > hintsInvalidatedThrough) {
    return stagedRead;
  }
  if (hintInstalled && hintAnchorStart > hintsInvalidatedThrough) {
    const versioned = hintTimeline !== null && hintRevision !== null && hintRevision >= 1;
    return {timeline: hintTimeline, revision: hintRevision, versioned, start: hintAnchorStart};
  }
  return null;
}

function retireSupersededMutations(winner, winnerBarrier) {
  for (const [tl, staged] of stagedMutations) {
    if (
      staged === winner ||
      (winner.versioned && tl === winner.timeline && staged.revision <= winner.revision) ||
      staged.tau < winnerBarrier
    ) {
      stagedMutations.delete(tl);
    }
  }
}

function installHintSnapshot(hints, timeline, revision, anchorStart = 0, tau = null) {
  hintTimeline = timeline;
  hintRevision = revision;
  hintInstalled = true;
  if (anchorStart > hintAnchorStart) hintAnchorStart = anchorStart;
  hintApplyCount += 1;
  if (timeline !== null && revision !== null && revision >= 1) {
    observeVersionedRevision(timeline, revision, tau ?? ++hintClock);
  }
  if (stagedRead !== null && stagedRead.versioned && timeline !== null &&
      revision !== null && revision >= 1 &&
      stagedRead.timeline === timeline && stagedRead.revision <= revision) {
    if (stagedRead.start > hintAnchorStart) hintAnchorStart = stagedRead.start;
    stagedRead = null;
  }
  keepHints(hints);
  return true;
}

function installProven(candidate) {
  const barrier = effectiveBarrier(candidate);
  stagedRead = null;
  retireSupersededMutations(candidate, barrier);
  pendingHintReconcile = false;
  return installHintSnapshot(candidate.hints, candidate.timeline, candidate.revision, barrier, candidate.tau);
}

function settleHints() {
  if (stagedRead !== null) {
    if (stagedRead.start <= hintsInvalidatedThrough) {
      stagedRead = null;
    } else if (
      stagedRead.versioned &&
      stagedRead.timeline === hintTimeline &&
      hintRevision !== null &&
      stagedRead.revision <= hintRevision
    ) {
      if (stagedRead.start > hintAnchorStart) hintAnchorStart = stagedRead.start;
      stagedRead = null;
    }
  }

  const anchor = currentPostEventAnchor();
  if (anchor !== null && anchor.versioned) {
    const mutation = stagedMutations.get(anchor.timeline);
    if (mutation) {
      if (mutation.revision <= anchor.revision) {
        stagedMutations.delete(anchor.timeline);
      } else {
        const disp = candidateDisposition(mutation);
        if (disp === "proven") {
          installProven(mutation);
          return;
        }
        if (disp === "pending" || disp === "staged") {
          const dropsPick = app.hint !== null && !mutation.hints.includes(app.hint);
          if (disp === "pending" && !dropsPick && !pendingHintReconcile &&
              mutation.timeline === hintTimeline && mutation.revision > hintRevision) {
            const barrier = effectiveBarrier(mutation);
            stagedRead = null;
            stagedMutations.delete(anchor.timeline);
            installHintSnapshot(mutation.hints, mutation.timeline, mutation.revision, barrier, mutation.tau);
          }
          return;
        }
        stagedMutations.delete(anchor.timeline);
        stagedRead = null;
        pendingHintReconcile = true;
        return;
      }
    }
  }

  if (stagedRead !== null) {
    const disp = candidateDisposition(stagedRead);
    if (disp === "proven") {
      installProven(stagedRead);
      return;
    }
    if (disp === "pending" || disp === "staged") return;
    stagedRead = null;
    pendingHintReconcile = true;
    return;
  }

  for (const [tl, mutation] of stagedMutations) {
    if (mutation.start <= hintsInvalidatedThrough) continue;
    const disp = candidateDisposition(mutation);
    if (disp === "proven") {
      installProven(mutation);
      return;
    }
    if (disp === "ambiguous") {
      stagedMutations.delete(tl);
      pendingHintReconcile = true;
    }
  }
}

function finishHintRequest(token) {
  if (token) {
    if (token.outcome === null) {
      token.outcome = {kind: token.mutation ? "unknown" : "noop"};
    }
    if (token.tau === null && token.outcome.kind !== "noop") {
      token.tau = ++hintClock;
    }
    activeHintRequests.delete(token);
    if (token.outcome.kind !== "noop") {
      for (const other of activeHintRequests) foldPeer(other, token.outcome, token.tau);
      if (stagedRead !== null && stagedRead.token !== token) {
        foldPeer(stagedRead.token, token.outcome, token.tau);
      }
      for (const staged of stagedMutations.values()) {
        if (staged.token !== token) foldPeer(staged.token, token.outcome, token.tau);
      }
    }
  }
  settleHints();
  if (!hasLiveHintRequest()) {
    if (settling === null && stagedMutations.size > 0) {
      stagedMutations.clear();
      pendingHintReconcile = true;
    }
    if (pendingHintReconcile) {
      pendingHintReconcile = false;
      if (settling === null && reconcileStreak < 3) {
        reconcileStreak += 1;
        refreshSettings({reconcile: true});
      }
    }
    pruneSeenRevisions();
  }
}

// Reconciles an incoming hint snapshot against the latest accepted one and
// any overlapping requests. Returns true when installed immediately, false
// when ignored or staged pending commit-order proof or confirmation.
function acceptHintSnapshot(hints, timeline, revision, token) {
  const versioned = revision !== null && revision >= 1 && timeline !== null;
  const seed = revision === 0 && timeline === null;
  const nextTimeline = versioned ? timeline : null;
  const nextRevision = versioned || seed ? revision : null;
  const predatesChange = token.start <= hintsInvalidatedThrough;

  if (predatesChange && !token.mutation) {
    token.outcome = {kind: "noop"};
    return false;
  }

  const endTick = ++hintClock;
  const tau = versioned ? observeVersionedRevision(nextTimeline, nextRevision, endTick) : endTick;
  token.outcome = {
    kind: "snapshot",
    timeline: nextTimeline,
    revision: nextRevision,
    versioned,
    seed,
  };
  token.tau = tau;

  const candidate = {
    hints,
    timeline: nextTimeline,
    revision: nextRevision,
    versioned,
    seed,
    start: token.start,
    tau,
    mutation: token.mutation,
    token,
  };
  const sameAsInstalled = versioned && nextTimeline === hintTimeline;

  if (sameAsInstalled && nextRevision <= hintRevision) {
    if (!token.mutation && !predatesChange && token.start > hintAnchorStart) {
      hintAnchorStart = token.start;
    }
    return false;
  }

  // Never let a lower-revision reply on the same timeline discard an already
  // staged higher-revision read or mutation; a post-event read still anchors.
  if (versioned) {
    const higherMutation = stagedMutations.get(nextTimeline);
    if (higherMutation && higherMutation.revision > nextRevision) {
      if (!token.mutation && !predatesChange) stageReadCandidate(candidate);
      return false;
    }
    if (stagedRead !== null && stagedRead.versioned && stagedRead.timeline === nextTimeline &&
        (token.mutation ? nextRevision <= stagedRead.revision : nextRevision < stagedRead.revision)) {
      return false;
    }
  }

  if (predatesChange) {
    const anchor = currentPostEventAnchor();
    const provenAfterAnchor =
      anchor !== null &&
      versioned &&
      anchor.versioned &&
      nextTimeline === anchor.timeline &&
      nextRevision > anchor.revision;

    if (!provenAfterAnchor) {
      if (versioned) stageMutationCandidate(candidate);
      else if (settling === null) pendingHintReconcile = true;
      return false;
    }
  }

  const disp = candidateDisposition(candidate, token);
  if (disp === "proven") return installProven(candidate);

  const dropsPick = app.hint !== null && !hints.includes(app.hint);
  if (disp === "pending" || disp === "staged") {
    const canInstallPending =
      disp === "pending" &&
      !dropsPick &&
      !pendingHintReconcile &&
      (predatesChange
        ? sameAsInstalled
        : !hintInstalled || sameAsInstalled || (token.mutation && token.seenApply === hintApplyCount));
    if (canInstallPending) {
      if (predatesChange) {
        stagedRead = null;
        stagedMutations.delete(nextTimeline);
      }
      return installHintSnapshot(hints, nextTimeline, nextRevision, effectiveBarrier(candidate), tau);
    }
    if (!token.mutation) stageReadCandidate(candidate);
    else if (versioned) stageMutationCandidate(candidate);
    else pendingHintReconcile = true;
    return false;
  }

  stagedRead = null;
  if (predatesChange) stagedMutations.delete(nextTimeline);
  pendingHintReconcile = true;
  return false;
}

async function refreshSettings({reconcile = false} = {}) {
  const token = startHintRequest({reconcile});
  try {
    const response = await ask("/settings", {cache: "no-store", signal: AbortSignal.timeout(5000)});
    if (response.ok) {
      const {bitrate, hints, destinations, undo_seconds, discard_hold_ms, version,
             instance_label, hints_revision, hints_timeline} = await response.json();
      let updated = false;
      if (token.start >= appliedSettingsSeq) {
        appliedSettingsSeq = token.start;
        app.settings = {...FALLBACK_SETTINGS, bitrate, hints: app.settings.hints, version,
                        instance_label: instance_label ?? "",
                        ...(undo_seconds ? {undo_seconds} : {}),
                        ...(discard_hold_ms ? {discard_hold_ms} : {})};
        localStorage.setItem(SETTINGS_KEY, JSON.stringify(app.settings));
        updated = true;
      }
      const list = Array.isArray(hints) ? hints : Array.isArray(destinations) ? destinations : [];
      if (!acceptHintSnapshot(list, hintTimelineOf(hints_timeline), hintRevisionOf(hints_revision), token) && updated) render();
      return;
    }
  } catch {
    // Offline: the last settings seen stay in use.
  } finally {
    finishHintRequest(token);
  }
  if (!app.settings.hints.includes(app.hint)) app.hint = null;
  render();
}

// Shows HINTS, the service's hint labels in their order, and keeps them;
// a pick the list no longer holds is let go.
function keepHints(hints) {
  app.settings = {...app.settings, hints};
  localStorage.setItem(SETTINGS_KEY, JSON.stringify(app.settings));
  if (!hints.includes(app.hint)) app.hint = null;
  render();
}

// Coalesce store notifications while marking earlier requests pre-event and
// retiring staged evidence as soon as the event arrives.
function changed() {
  hintsInvalidatedThrough = ++hintClock;
  pendingHintReconcile = false;
  stagedRead = null;
  stagedMutations.clear();
  settling ??= setTimeout(() => {
    settling = null;
    renderRecent();
    refreshSettings();
    if (app.expanded) loadBody(app.expanded, true);
  }, SETTLE);
}

// Hint labels

// A label as the service keeps it: one line, its whitespace runs as one
// space.
const labelOf = (text) => text.replace(/[\s\p{C}]+/gu, " ").trim();

// Asks the service to add or remove, as ACTION says, the label BODY names:
// {ok, hints, error}, or null when the service cannot be reached. Reconciles
// any accepted list snapshot before releasing the request slot.
async function changeHints(action, body) {
  const token = startHintRequest({mutation: true});
  try {
    let response;
    try {
      response = await ask(`/hints/${action}`, {
        method: "POST", headers: {"Content-Type": "application/json"}, cache: "no-store",
        body: JSON.stringify({schema: HINT_SCHEMA, ...body}), signal: AbortSignal.timeout(10000),
      });
    } catch {
      return null;
    }
    const answer = await response.json().catch(() => null);
    if (response.ok && Array.isArray(answer?.hints)) {
      acceptHintSnapshot(
        answer.hints,
        hintTimelineOf(answer.timeline),
        hintRevisionOf(answer.revision),
        token,
      );
      return {ok: true, hints: answer.hints, error: null};
    }
    if (response.ok) {
      token.outcome = {kind: "acked"};
    } else if (response.status >= 400 && response.status < 500) {
      token.outcome = {kind: "noop"};
    }
    return {ok: false, hints: null, error: answer?.error ?? `HTTP ${response.status}`};
  } finally {
    finishHintRequest(token);
  }
}

// Opens the field that adds a label, in Add's place, with the keyboard.
async function openAdding() {
  if (app.settings.hints.length >= MOST_HINTS) {
    say(`The row holds at most ${MOST_HINTS} labels. Hold one to remove it`, "error");
    return;
  }
  app.adding = true;
  hintEdit += 1;
  render();
  await app.host.shown();
  if (app.adding) $("hint").focus();
}

// Closes the field that adds a label, and empties it.
function closeAdding() {
  if (!app.adding) return;
  app.adding = false;
  hintEdit += 1;
  const field = $("hint");
  field.value = "";
  if (document.activeElement === field) field.blur();
  render();
}

// Adds the label typed into the field at the row's end; an empty one, or
// one the row holds in any case, is refused with a word, the field kept.
async function addHint() {
  const field = $("hint");
  const raw = field.value;
  const edit = hintEdit;
  const label = labelOf(raw);
  const held = app.settings.hints.find((name) => name.toLowerCase() === label.toLowerCase());
  if (!label) {
    say("Type a label to add", "error");
    return;
  }
  if (held !== undefined) {
    say(`${held} is already a label`, "error");
    return;
  }
  const answer = await changeHints("add", {hint: label});
  if (answer === null) say("Adding a label needs the service, which cannot be reached", "error");
  else if (!answer.ok) say(`Could not add the label: ${answer.error}`, "error");
  else {
    if (app.adding && hintEdit === edit && field.value === raw) closeAdding();
    say(`${label} added`);
    // The row shows its end, where the label went, when the field is closed.
    if (!app.adding) {
      await app.host.shown();
      if (!app.adding) document.querySelector("#tree .scrolls")?.scrollTo({left: 1e6});
    }
  }
}

// Removes the label NAME at once, and offers Undo, which puts it back in
// its place.
async function removeHint(name) {
  const place = app.settings.hints.indexOf(name);
  if (place < 0) return;
  const answer = await changeHints("remove", {hint: name});
  if (answer === null) say("Removing a label needs the service, which cannot be reached", "error");
  else if (!answer.ok) say(`Could not remove the label: ${answer.error}`, "error");
  else offerUndo("Label removed", name, {kind: "hint", name, place});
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

// Each entry an upload sends shows as being sent while it is; the queue is
// read again only for an entry the screen does not hold yet, and once the
// upload is over (upload).
function sending(id) {
  app.sending = id;
  if (id === null) return;
  if (app.entries.some((entry) => entry.id === id)) render();
  else renderQueue();
}

// Sends what waits in the queue, unless an update is being applied, which
// the reload would cut off; the new page sends it.
async function upload({recent = true} = {}) {
  if (!app.updating) {
    try {
      const waiting = await drain(sending);
      if (waiting === 0 && app.status.error) say("");
    } catch (error) {
      say(`Upload failed: ${error.message}`, "error");
    }
  }
  await Promise.all([renderQueue(), recent && renderRecent()]);
}

function captured() {
  requestSync();
  return upload();
}

// Starts a recording: into the note while Link is on, else a note of its
// own, as it always is ALONE.
async function startRecording(alone = false) {
  const created = new Date();
  const into = !alone && linked() ? "draft" : null;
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
  app.recordingInto = into ?? (alone ? "alone" : null);
  document.body.dataset.recording = "true";
  say("Recording");
  renderMics();
}

// While a recording stopping into the note is saved, settles once it has
// joined the composer, or turned out empty; else null.
let joining = null;

async function stopRecording() {
  const recording = app.recording;
  // A recording Link took for the note goes on its own if the note is full.
  const into = app.recordingInto === "draft" || (recordingJoins() && app.draft.parts.length < ATTACHMENTS)
    ? "draft" : null;
  app.recordingInto = into ?? "alone";
  app.recording = null;
  app.saving = true;
  document.body.dataset.recording = "saving";
  render();
  if (into === "draft") {
    let joined;
    joining = new Promise((resolve) => { joined = resolve; });
    try {
      const part = await stopAndSave(recording, into);
      if (part) {
        app.draft.parts.push(part);
        say(settled(`Recorded ${clock(part.duration)} into the note`));
      } else {
        say("Nothing was recorded", "shown");
      }
    } finally {
      joining = null;
      joined();
    }
    return;
  }
  const entry = await stopAndSave(recording, into);
  if (entry) {
    offerCapture("Recording", entry.id, {text: "", hint: entry.hint, parts: entry.parts});
  } else {
    say("Nothing was recorded", "shown");
  }
  // The upload runs on its own, so the next recording need not wait for it.
  captured();
}

// Stops RECORDING, INTO as Recording.stop's, and answers what it saved;
// Record says it is saving meanwhile.
async function stopAndSave(recording, into) {
  try {
    return await recording.stop(into);
  } finally {
    app.saving = false;
    app.recordingInto = null;
    document.body.dataset.recording = "false";
    render();
  }
}

// Stops the recording running and keeps nothing of it.
async function dropRecording() {
  if (app.recording === null || app.busy) return;
  app.busy = true;
  const recording = app.recording;
  app.recording = null;
  app.recordingInto = null;
  app.saving = true;
  document.body.dataset.recording = "saving";
  render();
  try {
    await recording.cancel();
    say("Recording discarded");
  } catch (error) {
    say(`Could not discard the recording: ${error.message}`, "error");
  } finally {
    app.saving = false;
    app.busy = false;
    document.body.dataset.recording = "false";
    render();
  }
}

// The press on Record now, while it may become a hold: {at, recording,
// shown, done}, AT its performance.now() and RECORDING whether a
// recording was running as it went down; its click, if it was longer than
// a tap and went down while recording, stops nothing. A press on a hint
// label held past a tap removes the label; LABEL is the timer that looks,
// a tap's length after a press, whether it is still on one, so a touch
// that starts a scroll, cancelled sooner, asks nothing of the module.
// REMOVED says the press removed a label, so its click, which lands on the
// label that took its place, picks nothing.
let press = null, lastPress = null, label = null, removed = false;

function endHold() {
  if (press !== null) {
    clearTimeout(press.shown);
    clearTimeout(press.done);
    press = null;
  }
  if (app.holding !== null) {
    app.holding = null;
    render();
  }
}

// A pointer went down on, or came up from, the control whose action
// ACTION() names, AT its performance.now().
function pressed(action, down, at) {
  clearTimeout(label);
  label = null;
  if (!down) {
    endHold();
    return;
  }
  removed = false;
  label = setTimeout(() => {
    label = null;
    const held = action();
    if (((held >> 8) & 0xff) !== DESTINATION) return;
    removed = true;
    removeHint(app.settings.hints[held & 0xff]).catch((error) => say(error.message, "error"));
  }, Math.max(0, at + TAP - performance.now()));
  if (app.recording === null || app.busy) {
    lastPress = {recording: false};
    return;
  }
  if (((action() >> 8) & 0xff) !== RECORD) return;
  endHold();
  lastPress = {recording: true};
  const hold = app.settings.discard_hold_ms;
  const after = (ms) => Math.max(0, at + ms - performance.now());
  press = {
    at,
    shown: setTimeout(() => {
      if (app.recording === null) return;
      const started = performance.now() - app.recording.elapsed();
      app.holding = {at: Math.max(0, Math.round(at + TAP - started)), for: hold - TAP};
      render();
    }, after(TAP)),
    done: setTimeout(() => {
      endHold();
      dropRecording();
    }, after(hold)),
  };
}

// Stops the recording running, or starts one, ALONE as startRecording's.
async function toggleRecording(alone = false) {
  if (app.busy) return;
  app.busy = true;
  try {
    if (app.recording) await stopRecording();
    else await startRecording(alone);
  } catch (error) {
    say(`Recording failed: ${error.message}`, "error");
  } finally {
    app.busy = false;
  }
}

// The composer

// Changes to the stored draft, in order, each in a task after the frame
// that shows it. One that fails stops none after it.
let storing = Promise.resolve();
let typing = null;

// Whether Link is on: as chosen by hand for this note, else on by itself,
// else as set by hand before it.
const linked = () => app.draft.chosen ?? (app.draft.auto || app.draft.base);

// Whether the composer holds anything.
const holding = () => $("text").value.trim() !== "" || app.draft.parts.length > 0;

// Whether the recording running joins the note when it stops: it began
// into it, or began on its own, not from the shortcut, and Link is on.
const recordingJoins = () => app.recordingInto === "draft" || (app.recording !== null && app.recordingInto === null &&
                                                                   linked());

// Settles Link as the composer comes to hold something, turning it on by
// itself, or as it comes to hold nothing, returning it to what was set by
// hand before. Answers what a screen reader is to hear of it: "Recordings
// join this note" as it turns on by itself, else "".
function settleLink() {
  const holds = holding();
  if (holds === app.draft.holds) return "";
  app.draft.holds = holds;
  const was = linked();
  if (holds) app.draft.auto = true;
  else Object.assign(app.draft, {auto: false, chosen: null});
  if (!holds) storeText();
  return holds && !was && linked() ? "Recordings join this note" : "";
}

// NEWS of a change to the composer, with what settling Link after it has
// to say, so a screen reader hears both: "Photo added. Recordings join
// this note".
const settled = (news) => [news, settleLink()].filter(Boolean).join(". ");

// Runs CHANGE after the changes before it; resolves to its result, or
// rejects with its failure.
function store(change) {
  const done = storing.then(() => new Promise((next) => setTimeout(next))).then(change);
  storing = done.catch(() => {});
  return done;
}

// Runs CHANGE as store does, saying so when it fails.
function keep(change) {
  return store(change).catch((error) => say(`Could not keep the draft: ${error.message}`, "error"));
}

function storeText() {
  clearTimeout(typing);
  typing = null;
  return keep(() => queue.saveDraft({text: $("text").value, linked: app.draft.base, chosen: app.draft.chosen}));
}

function typed() {
  const link = settleLink();
  if (link) announce(link);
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

// Link turned by hand: for the note the composer holds, or, holding
// nothing, for the notes to come.
function toggleLink() {
  const on = !linked();
  if (holding()) app.draft.chosen = on;
  else app.draft.base = on;
  say(on ? "Recordings now join this note" : "Recordings now send at once");
  storeText();
}

// Photos join the composer in the order given, each as the photo worker
// finishes it, turned upright by QUARTERS, the clockwise quarter turns the
// phone was held from upright as the camera took them.
async function addPhotos(files, quarters = 0) {
  let added = 0;
  for (const file of files) {
    if (app.draft.parts.length >= ATTACHMENTS) {
      say(`A note holds at most ${ATTACHMENTS} recordings and photos`, "error");
      return;
    }
    let made;
    try {
      made = await photos.make(file, app.originals, quarters);
    } catch (error) {
      say(`Could not read a photo: ${error.message}`, "error");
      continue;
    }
    const image = photos.handle();
    app.host.addImage(image, made.thumb);
    const part = {id: crypto.randomUUID(), kind: "image", ...made.part, image, at: Date.now()};
    app.draft.parts.push(part);
    added += 1;
    say(settled(added === 1 ? "Photo added" : `${added} photos added`));
    keep(() => queue.addDraftPart(stored(part)));
  }
}

function removePart(index) {
  const [part] = app.draft.parts.splice(index, 1);
  if (!part) return;
  say(settled(part.kind === "image" ? "Photo removed" : "Recording removed"));
  forget(part.image);
  keep(() => queue.removeDraftPart(part.id));
}

function takePhoto() {
  openCamera({
    photo: (file, quarters) => addPhotos([file], quarters),
    said: (text) => say(text, "shown"),
    closed: () => render(),
    label: app.settings.instance_label,
  });
}

// Puts DRAFT, loadDraft's, in the composer and shows the screen, or, given
// {error}, says the draft could not be read.
function restoreDraft(draft) {
  if (draft.error) {
    say(`Could not restore the draft: ${draft.error.message}`, "error");
    return;
  }
  $("text").value = draft.text;
  app.draft.base = draft.linked;
  app.draft.chosen = draft.chosen;
  app.draft.auto ||= carried.auto;
  app.draft.parts.push(...draft.parts);
  // A composer found holding something keeps Link as set by hand: Link
  // turns on by itself only for a note begun this visit.
  app.draft.holds ||= holding();
  render();
}

// Draws the thumbnails of the composer's photos that have none.
async function drawThumbnails() {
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

// Whether a Send waits for a recording joining the note.
let sendWaits = false;

// Sends the composer as one note. A recording stopping into the note goes
// with it: Send waits for it to join the composer, and a Send tapped
// meanwhile adds nothing to the wait.
async function sendNote() {
  if (joining) {
    if (sendWaits) return;
    sendWaits = true;
    await joining;
    sendWaits = false;
  }
  const field = $("text");
  const text = field.value;
  const {parts, chosen, auto, base} = app.draft;
  if (!text.trim() && parts.length === 0) {
    field.focus();
    return;
  }
  field.value = "";
  app.draft = {parts: [], base, chosen: null, auto: false, holds: false};
  clearTimeout(typing);
  render();
  const created = new Date();
  // The note is queued in a task of its own, after the draft's changes so
  // far: the tap's ends sooner, and its frame shows the composer cleared.
  const id = mintId(created), hint = app.hint;
  try {
    await store(() => queue.sendDraft({id, text, hint, created: created.toISOString(),
                                       parts: parts.map((part) => part.id), linked: base}));
    offerCapture("Note", id, {text, hint, parts, link: {chosen, auto}});
    captured();
  } catch (error) {
    // Nothing was queued, and the stored draft is as it was.
    field.value = text;
    app.draft = {...app.draft, parts: [...parts, ...app.draft.parts], chosen, auto, holds: true};
    say(`Could not queue: ${error.message}`, "error");
  }
}

// Empties the composer of its text and every part, and offers Undo, which
// gives them back with Link as it stood. A recording running or being
// saved is never part of it, here or in the stored draft.
async function discardDraft() {
  if (app.recording || app.saving || joining || !holding()) return;
  const field = $("text");
  const text = field.value;
  const {parts, chosen, auto, base} = app.draft;
  field.value = "";
  app.draft = {parts: [], base, chosen: null, auto: false, holds: false};
  clearTimeout(typing);
  typing = null;
  render();
  try {
    await store(() => queue.emptyDraft({parts: parts.map((part) => part.id), linked: base}));
    offerUndo("Draft discarded", receiptMeta(parts, null),
              {kind: "draft", content: {text, parts, link: {chosen, auto}}});
  } catch (error) {
    // The stored draft is as it was.
    field.value = text;
    app.draft = {...app.draft, parts: [...parts, ...app.draft.parts], chosen, auto, holds: true};
    say(`Could not discard the draft: ${error.message}`, "error");
  }
}

// Undo, Discard, Restore, Archive and Unarchive

// What a note Restore, Unarchive or Undo reopens becomes: open, untriaged.
const REOPENED = {state: "open", triaged: null, discarded_by: null, targets: []};

// Asks the service to discard or restore the note ID for this device, or
// to archive or unarchive it, which names no device: {ok, status, error},
// or null when the service cannot be reached.
async function changeNote(id, action) {
  const device = action === "discard" || action === "restore" ? {
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({schema: DEVICE_SCHEMA, device: app.device}),
  } : {};
  let response;
  try {
    response = await ask(`/items/${encodeURIComponent(id)}/${action}`, {
      method: "POST", cache: "no-store", ...device, signal: AbortSignal.timeout(10000),
    });
  } catch {
    return null;
  }
  if (response.ok) return {ok: true, status: response.status, error: null};
  const answer = await response.json().catch(() => null);
  return {ok: false, status: response.status, error: answer?.error ?? `HTTP ${response.status}`};
}

// Puts ITEM, as the service now has it, in the recent list in its place,
// or takes it out where the list does not show its state.
function placeItem(item) {
  if (app.recent === null) return;
  const recent = app.recent.filter((held) => held.id !== item.id);
  const shows = app.showHandled || item.state === "open";
  const key = (held) => `${held.created} ${held.id}`;
  const at = recent.findIndex((held) => key(held) < key(item));
  if (shows && (at >= 0 || !app.more)) recent.splice(at >= 0 ? at : recent.length, 0, item);
  app.recent = recent;
  closeGone();
  render();
}

// Gives the composer back CONTENT, {text, hint, parts, link}, of a note the
// service does not keep open or of a draft discarded, after what it holds,
// as anything joining it goes, and Link as LINK had it; with REMOVE, its
// entry leaves the queue in the same write.
async function giveBack(content, remove) {
  clearTimeout(typing);
  typing = null;
  await storing;
  const field = $("text");
  const text = field.value.trim() && content.text.trim() ? `${field.value.trimEnd()}\n\n${content.text}`
               : field.value.trim() ? field.value : content.text;
  const now = Date.now();
  const parts = content.parts.map((part, i) => ({...part, id: crypto.randomUUID(), at: now + i}));
  // Link is as it was for the note given back.
  const link = content.link ?? {chosen: app.draft.chosen, auto: app.draft.auto};
  await queue.returnToDraft({remove: remove ? content.id : null, text, linked: app.draft.base,
                             chosen: link.chosen, parts: parts.map(stored)});
  field.value = text;
  app.draft.parts.push(...parts);
  Object.assign(app.draft, link, {holds: holding()});
  if (content.hint && app.settings.hints.includes(content.hint)) app.hint = content.hint;
}

// Undoes a capture, under the upload lock so no upload sends it meanwhile:
// answers "returned", "unreachable", or why the service would not.
function undoCapture(undo) {
  const content = {...undo.content, id: undo.id};
  return exclusive(async () => {
    const entry = await queue.get(undo.id);
    if (entry && !entry.posted) {
      await giveBack(content, true);
      return "returned";
    }
    const answer = await changeNote(undo.id, "discard");
    if (answer === null) return "unreachable";
    if (answer.ok || (answer.status === 404 && entry)) {
      await giveBack(content, Boolean(entry));
      return "returned";
    }
    return answer.error;
  });
}

async function undo() {
  const offered = app.undo;
  if (offered === null || offered.busy) return;
  const parts = offered.content?.parts.length ?? 0;
  if (app.draft.parts.length + parts > ATTACHMENTS) {
    say(`Undo would leave the note with more than ${ATTACHMENTS} recordings and photos;` +
        " send or remove some first", "error");
    return;
  }
  offered.busy = true;
  say("Undoing", "shown");
  try {
    if (offered.kind === "hint") {
      const answer = await changeHints("add", {hint: offered.name, at: offered.place});
      if (answer === null) say("Undo needs the service, which cannot be reached. The label stays removed", "error");
      else if (!answer.ok) say(`Could not undo: ${answer.error}`, "error");
      else say(`${offered.name} is back`);
      return;
    }
    if (offered.kind === "discard" || offered.kind === "archive") {
      const discarded = offered.kind === "discard";
      const answer = await changeNote(offered.id, discarded ? "restore" : "unarchive");
      if (answer === null) {
        say(`Undo needs the service, which cannot be reached. The note stays ${discarded ? "discarded" : "archived"}`,
            "error");
      } else if (!answer.ok) say(`Could not undo: ${answer.error}`, "error");
      else {
        placeItem({...offered.item, ...REOPENED});
        say(discarded ? "Note restored" : "Note unarchived");
      }
      return;
    }
    if (offered.kind === "draft") {
      await giveBack(offered.content, false);
      say("The draft is back");
      return;
    }
    if (offered.kind === "entry") {
      await queue.putBack(offered.entry);
      await renderQueue();
      say("The note is back in the queue");
      return;
    }
    const outcome = await undoCapture(offered);
    if (outcome === "returned") {
      say("The note is back in the composer");
      renderQueue();
      return;
    }
    release(offered);
    say(outcome === "unreachable" ? "Undo needs the service, which cannot be reached. The note stays sent"
                                  : `Could not undo: ${outcome}`, "error");
  } catch (error) {
    release(offered);
    say(`Could not undo: ${error.message}`, "error");
  }
}

// Asks the service to ACTION the note of recent row ROW, when its offer is
// one of OFFERS, DOING saying what that is when the service cannot be
// reached; answers the note, placed in the list as CHANGES make it, or
// null when nothing changed.
async function changeRow(row, action, offers, doing, changes) {
  const item = app.recent?.[row];
  if (!offers.includes(offerOf(item))) return null;
  const answer = await changeNote(item.id, action);
  if (answer === null) {
    say(`${doing} needs the service, which cannot be reached`, "error");
    return null;
  }
  if (!answer.ok) {
    say(`Could not ${action}: ${answer.error}`, "error");
    return null;
  }
  placeItem({...item, ...changes});
  return item;
}

async function discardNote(row) {
  const item = await changeRow(row, "discard", ["discard"], "Discarding",
                               {state: "discarded", discarded_by: app.device});
  if (item) offerUndo("Note discarded", "", {kind: "discard", id: item.id, item});
}

// Takes the failed queue ENTRY out of the queue and offers Undo, which
// puts it back as it was.
async function discardEntry(entry) {
  let held;
  try {
    held = await queue.take(entry.id);
  } catch (error) {
    say(`Could not discard: ${error.message}`, "error");
    return;
  }
  // The receipt shows over a queue without the entry.
  app.entries = app.entries.filter((kept) => kept.id !== entry.id);
  app.entry = null;
  if (held) offerUndo("Note discarded", receiptMeta(entry.parts, entry.hint), {kind: "entry", entry: held});
  await renderQueue();
}

async function restoreNote(row) {
  if (await changeRow(row, "restore", ["restore"], "Restoring", REOPENED)) say("Note restored");
}

async function archiveNote(row) {
  const item = await changeRow(row, "archive", ["discard", "elsewhere"], "Archiving", {state: "archived"});
  if (item) offerUndo("Note archived", "", {kind: "archive", id: item.id, item});
}

async function unarchiveNote(row) {
  if (await changeRow(row, "unarchive", ["unarchive"], "Unarchiving", REOPENED)) say("Note unarchived");
}

// The queue and recent items

let entriesKnown = 0;

async function renderQueue() {
  const entries = await queue.list();
  // Fewer entries means some reached the service, maybe through another
  // page or the service worker.
  if (entries.length < entriesKnown) renderRecent();
  entriesKnown = entries.length;
  app.entries = entries;
  // The opened entry folds once it has left the queue, or is failed no more.
  if (app.entry !== null && !entries.some((entry) => entry.id === app.entry && failed(entry))) app.entry = null;
  followReceipt();
  render();
}

async function fetchJSON(path) {
  const response = await ask(path, {cache: "no-store", signal: AbortSignal.timeout(10000)});
  if (response.status === 426 && app.refused) throw new Refused("HTTP 426");
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

// Up to WANT items older than BEFORE (an item ID, or null for the newest),
// in pages of at most MOST, and whether older ones follow: every item with
// HANDLED, else the open ones. The service's count of open items comes
// with them.
async function fetchItems(want, handled, before = null) {
  const items = [];
  let more = true;
  let open = 0;
  const states = handled ? "" : "&state=open";
  while (more && items.length < want) {
    const room = Math.min(want - items.length, MOST - 1);
    const after = items.at(-1)?.id ?? before;
    const query = after === null ? "" : `&before=${encodeURIComponent(after)}`;
    const answer = await fetchJSON(`/items?recent=${room + 1}${states}${query}`);
    items.push(...answer.items.slice(0, room));
    more = answer.items.length > room;
    open = answer.open;
  }
  return {items, more, open};
}

// The newest items, as many as are shown, and whether older ones follow.
async function fetchRecent() {
  const wanted = () => Math.max(app.recent?.length ?? 0, PAGE);
  const want = wanted(), handled = app.showHandled;
  try {
    const {items, more, open} = await fetchItems(want, handled);
    // Older rows shown, or Handled pressed, while this was fetched: fetch
    // again, rather than show fewer or the other list.
    if (wanted() > want || app.showHandled !== handled) {
      fetchAgain = true;
      return;
    }
    app.recent = items;
    app.more = more;
    app.openCount = open;
    app.offline = false;
    closeGone();
  } catch (error) {
    app.offline = !(error instanceof Refused);
  }
  followReceipt();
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
    const {items: older, more, open} = await fetchItems(PAGE, handled, shown.at(-1).id);
    app.openCount = open;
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
// in the photo worker from SOURCE(blob), the service's copy unless given;
// the oldest kept go once more than THUMBS_KEPT are.
async function loadThumbs(blobs, source = (blob) => `/blobs/${blob}`) {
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
      const thumb = await photos.thumbAt(source(blob));
      app.shapes.set(blob, thumb.height / thumb.width);
      app.host.addImage(image, thumb);
      app.thumbs.set(blob, image);
    } catch {
      app.thumbs.delete(blob);
      continue;
    }
    render();
  }
  const entry = app.entries.find((held) => held.id === app.entry);
  const shown = new Set(entry ? entryOpened(entry).photos : app.bodies.get(app.expanded)?.photos ?? []);
  for (const [blob, image] of app.thumbs) {
    if (app.thumbs.size <= THUMBS_KEPT) break;
    if (shown.has(blob) || image === 0) continue;
    app.thumbs.delete(blob);
    app.shapes.delete(blob);
    forget(image);
  }
}

// The address the opened failed entry's photo is shown from, while it is.
let entryPhoto = null;

// Photo INDEX of the opened note at its full size, the opened entry's own
// file or recent row ROW's stored photo: {url, name}, or null.
function photoOf(row, index) {
  const entry = app.entries.find((held) => held.id === app.entry);
  if (entry) {
    const images = entry.parts.filter((part) => part.kind === "image");
    if (index >= images.length) return null;
    if (entryPhoto) URL.revokeObjectURL(entryPhoto);
    entryPhoto = URL.createObjectURL(images[index].blob);
    return {url: entryPhoto, name: `Photo ${index + 1} of ${images.length}`};
  }
  const item = app.recent?.[row];
  const blobs = item ? app.bodies.get(item.id)?.photos ?? [] : [];
  return index < blobs.length ? {url: `/blobs/${blobs[index]}`, name: `Photo ${index + 1} of ${blobs.length}`}
    : null;
}

// Shows PHOTO, photoOf's, full screen, as the pinch FROM has it, if any.
function viewPhoto(photo, from = null) {
  if (photo !== null) photos.viewPhoto(photo.url, photo.name, from);
}

// Two fingers that land on an opened note's photo and spread by OPENS
// open it full screen, the photo going on following them (zoom.js). The
// listeners are passive, and those that follow the fingers are there only
// while two rest on a photo, so a scroll's touches cost nothing and are
// never held up.
const OPENS = 1.08;
function watchPinches() {
  let pinch = null; // {photo, rect, at, apart}
  const spread = ([a, b]) => Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY) || 1;
  const kinds = ["touchmove", "touchend", "touchcancel"];
  const stop = () => {
    pinch = null;
    for (const kind of kinds) removeEventListener(kind, follow);
  };
  const follow = (event) => {
    if (pinch === null || event.touches.length !== 2) {
      stop();
      return;
    }
    if (spread(event.touches) / pinch.apart < OPENS) return;
    const {photo, rect, at, apart} = pinch;
    stop();
    viewPhoto(photo, {rect, at, apart, touches: event.touches});
  };
  $("scroller").addEventListener("touchstart", async (event) => {
    stop();
    if (event.touches.length !== 2) return;
    const touches = [...event.touches];
    const control = touches.map((touch) => touch.target.closest?.("#tree button")).find(Boolean);
    if (!control) return;
    const {action, first} = await app.host.actionOf(control);
    if (((action >> 8) & 0xff) !== VIEW) return;
    const photo = photoOf(first + (action & 0xff), action >>> 16);
    if (photo === null) return;
    const [a, b] = touches;
    pinch = {photo, rect: control.getBoundingClientRect(), apart: spread(touches),
             at: {x: (a.clientX + b.clientX) / 2, y: (a.clientY + b.clientY) / 2}};
    for (const kind of kinds) addEventListener(kind, follow, {passive: true});
  }, {passive: true});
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
  app.entry = null;
  render();
  // The body is asked for in a task of its own, so the tap's ends sooner.
  const opened = app.expanded;
  if (opened) setTimeout(() => loadBody(opened));
}

// The failed queue entry at ROW opened, or folded again; its photos'
// thumbnails are made from the phone's copies.
function toggleEntry(row) {
  const entry = queued()[row];
  if (!entry || !failed(entry)) return;
  app.entry = app.entry === entry.id ? null : entry.id;
  app.expanded = null;
  render();
  if (app.entry) {
    const images = new Map(entry.parts.filter((part) => part.kind === "image").map((part) => [part.sha256, part.blob]));
    setTimeout(() => loadThumbs([...images.keys()], (blob) => images.get(blob)));
  }
}

// Updates

// Whether a photo picker is open.
let picking = false;

// Whether a reload now would cut off or lose nothing, of what the head of
// this file lists; settleUpdate waits out the QUIET without a touch.
function quiet() {
  const focused = document.activeElement;
  return document.body.dataset.ready === "true" && document.visibilityState === "visible" &&
    app.recording === null && !app.saving && !app.busy &&
    joining === null && app.undo === null && app.holding === null && press === null && !app.adding &&
    focused !== $("text") && focused !== $("hint") && app.expanded === null && app.entry === null &&
    !cameraShown() && !photos.viewing() && !photos.working() && !picking && app.sending === null;
}

// Applies the update ready once the moment has stayed quiet for QUIET, or
// on a refused page at once: called on every render and every touch, each
// of which starts the wait again. After an apply that failed, neither
// tries again before REAPPLY has passed.
let lull = null, retryAt = 0;

function settleUpdate() {
  clearTimeout(lull);
  lull = null;
  if (!app.update || app.updating) return;
  const after = Math.max(retryAt - performance.now(), app.refused ? 0 : QUIET);
  lull = setTimeout(() => {
    lull = null;
    if (app.refused || quiet()) applyUpdate();
  }, after);
}

function updateReady() {
  if (app.update) return;
  app.update = true;
  document.body.dataset.update = "ready";
  announce("Update ready");
  render();
}

// Looks for the update a refused page needs, saying it is updating until
// the update is ready or there is none to take.
async function seekUpdate() {
  if (app.seeking) return;
  app.seeking = true;
  render();
  if (!(await updates.check())) lostUpdate();
}

function lostUpdate() {
  app.seeking = false;
  render();
}

// Applies the update ready, never while recording: the draft stored, the
// visit kept for the reload, and once no upload runs and every request
// asked is answered, none of the page's own starting after (upload, ask):
// a request the old worker sees as the new one takes over can keep it from
// ever taking over. An update that does not take over within APPLYING
// stays ready for the next attempt.
async function applyUpdate() {
  if (app.updating || app.recording !== null || app.saving) return;
  app.updating = true;
  document.body.dataset.update = "applying";
  say("Updating", "shown");
  let asked = false, done = () => {};
  applied = new Promise((resolve) => { done = resolve; });
  try {
    if (typing !== null) storeText();
    await storing;
    sessionStorage.setItem(VISIT_KEY, JSON.stringify({hint: app.hint, auto: app.draft.auto}));
    await exclusive(() => {});
    await Promise.allSettled(asking);
    asked = updates.apply();
    if (!asked) throw new Error("no update is ready");
    await new Promise((resolve) => setTimeout(resolve, APPLYING));
    throw new Error("the new version did not take over");
  } catch (error) {
    sessionStorage.removeItem(VISIT_KEY);
    Object.assign(app, {update: asked, updating: false, seeking: false});
    if (asked) document.body.dataset.update = "ready";
    else delete document.body.dataset.update;
    retryAt = performance.now() + REAPPLY;
    applied = null;
    done();
    say(`Could not update: ${error.message}`, "error");
  }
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
    const {generation, version} = JSON.parse(event.data);
    updates.named(version);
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

// Carries out ACTION, whose recent row counts from FIRST, its pointer held
// down for HELD milliseconds.
async function act(action, first, held = 0) {
  const control = (action >> 8) & 0xff, row = action & 0xff, at = action >>> 16;
  const entry = queued()[row];
  switch (control) {
    case DESTINATION: {
      // A press held past a tap removed the label rather than pick it.
      if (held >= TAP || removed) {
        removed = false;
        break;
      }
      const name = app.settings.hints[row];
      app.hint = app.hint === name ? null : name;
      render();
      break;
    }
    case ADD_HINT:
      await openAdding();
      break;
    case UPDATE:
      if (app.update) await applyUpdate();
      else await seekUpdate();
      break;
    case REMOVE_HINT:
      await removeHint(app.settings.hints[row]);
      break;
    case RECORD:
      // A press held past a tap from while recording discarded the
      // recording, or was let go to keep it.
      if (held >= TAP && lastPress?.recording) {
        if (app.recording !== null) say("Still recording");
        break;
      }
      await toggleRecording();
      break;
    case DROP:
      await dropRecording();
      break;
    case UNDO:
      await undo();
      break;
    case DISCARD_NOTE:
      await discardNote(first + row);
      break;
    case RESTORE_NOTE:
      await restoreNote(first + row);
      break;
    case ARCHIVE_NOTE:
      await archiveNote(first + row);
      break;
    case UNARCHIVE_NOTE:
      await unarchiveNote(first + row);
      break;
    case SEND:
      await sendNote();
      break;
    case EMPTY:
      await discardDraft();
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
      viewPhoto(photoOf(first + row, at));
      break;
    case ORIGINALS:
      app.originals = row === 1;
      localStorage.setItem(ORIGINALS_KEY, String(app.originals));
      render();
      break;
    case THEME:
      app.theme = THEMES[row];
      localStorage.setItem(THEME_KEY, app.theme);
      render();
      break;
    case DARK_STYLE:
      app.darkStyle = DARK_STYLES[row];
      localStorage.setItem(DARK_STYLE_KEY, app.darkStyle);
      render();
      break;
    case RETRY:
      for (const held of app.entries) {
        if (failed(held) && curable(held)) await queue.update(held.id, {state: "ready", status: null, error: null});
      }
      await upload();
      break;
    case DISCARD:
      if (entry) await discardEntry(entry);
      break;
    case ENTRY:
      toggleEntry(row);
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
  const hint = $("hint");
  hint.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      addHint().catch((error) => say(error.message, "error"));
    } else if (event.key === "Escape") {
      closeAdding();
    }
  });
  hint.addEventListener("input", () => {
    hintEdit += 1;
    if (app.status.error) say("");
  });
  // Left empty, the field closes as it loses the focus; holding a label
  // being typed, it stays open for it.
  hint.addEventListener("blur", () => !labelOf(hint.value) && closeAdding());
  for (const input of [$("photo-input"), $("camera-input")]) {
    input.addEventListener("click", () => { picking = true; });
    input.addEventListener("change", (event) => {
      picking = false;
      picked(event);
    });
    input.addEventListener("cancel", () => {
      picking = false;
      settleUpdate();
    });
  }
  window.addEventListener("pagehide", () => typing !== null && storeText());
  $("mic-choice").addEventListener("change", (event) => {
    saveMic(event.target.value);
    showMic(app.mics.find((choice) => choice.deviceId === event.target.value) ?? PHONE_CHOICE);
  });
  navigator.mediaDevices?.addEventListener("devicechange", renderMics);
  window.addEventListener("online", () => upload());
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      if (app.hidden !== null && Date.now() - app.hidden >= AWAY && app.hint !== null) {
        app.hint = null;
        render();
      }
      app.hidden = null;
      listen();
      updates.check();
      settleUpdate();
    } else {
      app.hidden = Date.now();
      unlisten();
      if (typing !== null) storeText();
    }
  });
  // A touch, a key, a scroll or the focus moving starts the wait for a
  // quiet moment again.
  for (const kind of ["pointerdown", "pointerup", "keydown", "focusin", "focusout"]) {
    window.addEventListener(kind, settleUpdate, {capture: true, passive: true});
  }
  $("scroller").addEventListener("scroll", settleUpdate, {passive: true});
  window.addEventListener("popstate", settleUpdate);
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
  const device = queue.device().then((id) => {
    app.device = id;
    render();
  });
  // The draft is read from the phone, never waiting on the service.
  const draft = queue.recover().then(() => queue.loadDraft()).catch((error) => ({error}));
  const host = startHost({
    tiles: $("tiles"),
    dock: $("dock"),
    scroller: $("scroller"),
    content: $("content"),
    tree: $("tree"),
    fields: [$("text"), $("mic-choice"), $("hint")],
  }, (action, first, held) => act(action, first, held).catch((error) => say(error.message, "error")), meterLevel,
  // Said as news, not as an error an upload clears: the page goes on drawing.
  (trouble) => say(trouble, "shown"), pressed);
  // render draws nothing until app.host is set: the composer first shows
  // holding the draft, so nothing typed or tapped is kept over it.
  let restored;
  [app.host, restored] = await Promise.all([host, draft]);
  restoreDraft(restored);
  const thumbnails = drawThumbnails();
  app.host.frame();
  bind();
  watchPinches();
  prepareMeter();
  updates.watch(updateReady, lostUpdate);
  navigator.storage?.persist?.().catch(() => {});
  if (launch.action === "type") $("text").focus();
  await Promise.all([settings, renderMics(), device]);
  if (launch.action === "record") await toggleRecording(true);
  if (launch.shared) {
    const created = new Date();
    await queue.addText({id: mintId(created), text: launch.shared, hint: app.hint,
                         created: created.toISOString()});
    requestSync();
    say("Shared item queued");
  }
  await thumbnails;
  await upload({recent: false});
  await recent;
  listen();
  document.body.dataset.ready = "true";
}

start().catch((error) => say(`The app failed to start: ${error.message}`, "error"));
