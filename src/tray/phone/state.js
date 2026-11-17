// Writes what the screen shows into the module's state block, the flat
// layout phone/kit/kit.h defines (struct tray_state): numbers at fixed
// offsets and text as UTF-8 in the block's pool, each named by its offset
// and length. It runs in the page and in the tests' node harness alike.

export const FLAGS = {
  dark: 1,
  reducedMotion: 2,
  recording: 4,
  saving: 8,
  hasNote: 16,
  recentLoaded: 32,
  offline: 64,
  more: 128,
  loadingOlder: 256,
  typing: 512,
  showHandled: 1024,
  undo: 2048,
  holding: 4096,
  black: 8192,
  keyboard: 16384,
  adding: 32768,
  update: 65536,
  refused: 131072,
  updating: 262144,
  justSaid: 524288,
};
export const MODES = {linked: 1, originals: 2, into: 4, themeLight: 8, themeDark: 16, styleBlack: 32};

/** The appearance, "light", "dark" or "black", for THEME ("system", "light"
 *  or "dark", anything else taken for "system"), STYLE ("standard" or
 *  "black") and whether the phone is dark: dark when the theme is, or it
 *  follows a dark phone, and then black when the style is. index.html
 *  resolves it the same way before the page's first paint. */
export function appearance(theme, style, phoneDark) {
  const dark = theme === "dark" || (theme !== "light" && phoneDark);
  return !dark ? "light" : style === "black" ? "black" : "dark";
}

/** FLAGS for the appearance LOOK. */
export const appearanceFlags = (look) => (look === "light" ? 0 : FLAGS.dark | (look === "black" ? FLAGS.black : 0));
// The kind of microphone chosen in the settings, by record.js's kind.
export const MICROPHONES = {phone: 0, bluetooth: 1, wired: 2, usb: 3, other: 4};
// A queue entry's state (kit_queue_state): failed, when Retry may yet send
// it, and refused, when the service refused the note itself.
export const QUEUE_STATES = {recording: 0, ready: 1, failed: 2, refused: 3, sending: 4};
// A recent row's marks (kit_row_marks): it heads its day, and that heading
// follows a row.
export const ROW_MARKS = {day: 1, afterRow: 2};
const PART_KINDS = {audio: 1, image: 2};
const TRANSCRIPT = {pending: 1, failed: 2};
const BODY_STATES = {shown: 0, loading: 1, failed: 2};
const OFFERS = {discard: 1, restore: 2, elsewhere: 3, unarchive: 4};
const BODY_CUT = 3;

export const RECENT = 128; // the most rows of the recent list's window
export const BODY = 16384;
export const ATTACHMENTS = 16; // the most parts the composer shows
const DESTINATIONS = 16, QUEUE = 24, RECORDINGS = 8, PHOTOS = 16, POOL = 98304;
const AT = {
  flags: 0, picked: 4, started: 8, bitrate: 16, destinationCount: 20, destinations: 24,
  status: 152, statusError: 160, queueCount: 164, queue: 168, recentCount: 1320, expanded: 1324,
  recent: 1328, body: 13616, stamp: 13624, bodyState: 13632, recentFirst: 13636, recentTotal: 13640,
  recentBefore: 13644, recentAfter: 13648, modes: 13652, attachmentCount: 13656, attachments: 13660,
  recordingCount: 13916, recordings: 13920, photoCount: 14048, photos: 14052, microphone: 14116,
  offer: 14120, holdAt: 14124, holdFor: 14128, openCount: 14132, version: 14136, label: 14144,
  photoShapes: 14152, receipt: 14184, receiptMeta: 14192, undoAt: 14200, undoFor: 14208, entry: 14212,
  pool: 14216,
};
const QUEUE_ROW = 48, RECENT_ROW = 96, ATTACHMENT = 16, RECORDING = 16;
export const STATE_SIZE = AT.pool + POOL;
// The most of one long text the pool takes, in bytes: more than a line or
// two of the screen shows, and few enough that every row fits.
const LONG = 160;
// The most of the expanded row's targets and of its note, each, within
// its BODY allowance; its body takes the rest of the allowance.
const WHOLE = 2048;
const RECENT_FREE = new Set(["text", "targets", "note"]);
// A photo's height over its width, as the state holds it: in 1024ths,
// within these, so the shape of a panorama or a long screenshot is cut to
// one a column can hold.
const SHAPE_LEAST = 1 / 4, SHAPE_MOST = 4;
const RECENT_WHOLE = new Set(["targets", "note"]);

const encoder = new TextEncoder();

// Texts as UTF-8, kept: a render writes the same texts again, most of them.
const encoded = new Map();
const KEPT = 4096;

function bytesOf(text) {
  let bytes = encoded.get(text);
  if (bytes === undefined) {
    if (encoded.size >= KEPT) encoded.clear();
    bytes = encoder.encode(text);
    encoded.set(text, bytes);
  }
  return bytes;
}

/** A nonzero 32-bit hash of an item's ID, or 0 for none. */
function itemHash(id) {
  if (!id) return 0;
  let h = 2166136261;
  for (let i = 0; i < id.length; i++) h = Math.imul(h ^ id.charCodeAt(i), 16777619);
  return (h >>> 0) || 1;
}

/** Writes VIEW into the state block at ADDRESS of MEMORY. VIEW holds
 *  {flags, modes, picked, started, bitrate, destinations, the hint labels,
 *   status, statusError, version, the line naming the service's version, label, the instance's
 *   label, openCount, the service's count of open notes,
 *   holdAt and holdFor, while Record is held to discard: when, in ms after
 *   started, the hold shows, and how long from then until it discards,
 *   receipt and receiptMeta, while Undo is offered: what it would undo,
 *   "Note sent", and what that held and where it went, "0:07, for arc",
 *   with undoAt, when it was offered, in ms on now_ms's clock, and undoFor,
 *   how long from then it lasts,
 *   queue: [{what, when, hint, error, recordings, photos, state,
 *            duration}], where voice: true stands for one recording, and
 *   ERROR is why a failed entry failed,
 *   entry, the failed queue entry shown whole or -1,
 *   attachments: [{kind: "audio" | "image", image, duration}], the
 *   composer's parts, IMAGE a thumbnail's handle,
 *   recent: [{id, text, when, source, duration, hint, state, targets,
 *             note, day, transcript, recordings, photos, marks}], the recent
 *   list's window, MARKS its ROW_MARKS,
 *   recentFirst, the list's row it starts at, recentTotal, the list's rows
 *   in all, and recentBefore and recentAfter, the heights of the rows
 *   before and after it, which default to the window being the list,
 *   expanded, the window's row shown whole or -1, and for it, or for the
 *   entry shown whole, body, stamp,
 *   bodyState ("shown", "loading" or "failed"), recordings: [{transcript,
 *   duration, state}] and photos, its thumbnails' handles, 0 for one not
 *   held yet, with shapes, each photo's height over its width, or 0 for
 *   one not known, and offer, what it offers to change: "discard",
 *   "restore", "unarchive", or none, "elsewhere" for an open note another
 *   device sent; an open note, "discard" or "elsewhere", offers Archive
 *   too}. Every short detail is written first. The opened note's
 *  targets and note, up to WHOLE bytes each, then its body and its
 *  transcripts take the next BODY bytes; a text cut there is shown as
 *  cut. Free text (a row's words, error, targets and note) is cut to LONG
 *  bytes and written last, so it is free text the pool cuts short when it
 *  fills. Answers how many bytes of the block it wrote; the rest of the
 *  pool is not read. */
export function writeState(memory, address, view) {
  const data = new DataView(memory.buffer, address, STATE_SIZE);
  const pool = new Uint8Array(memory.buffer, address + AT.pool, POOL);
  let used = 0;
  const free = [];
  // Writes VALUE's text, at most ROOM bytes of it, and answers how much of
  // the text that was, in UTF-16 code units.
  const put = (offset, value, room) => {
    const text = String(value ?? "");
    const bytes = bytesOf(text);
    let read = text.length, written = bytes.length;
    if (written <= room && used + written <= POOL) {
      pool.set(bytes, used);
    } else {
      ({read, written} = encoder.encodeInto(text, pool.subarray(used, used + room)));
    }
    data.setUint32(offset, used, true);
    data.setUint32(offset + 4, written, true);
    used += written;
    return read;
  };
  const text = (offset, value) => put(offset, value, POOL);
  const long = (offset, value) => free.push([offset, value]);
  data.setUint32(AT.flags, view.flags ?? 0, true);
  data.setUint32(AT.modes, view.modes ?? 0, true);
  data.setUint32(AT.microphone, view.microphone ?? 0, true);
  data.setInt32(AT.picked, view.picked ?? -1, true);
  data.setFloat64(AT.started, view.started ?? 0, true);
  data.setUint32(AT.bitrate, view.bitrate ?? 0, true);
  data.setUint32(AT.holdAt, view.holdAt ?? 0, true);
  data.setUint32(AT.holdFor, view.holdFor ?? 0, true);
  data.setFloat64(AT.undoAt, view.undoAt ?? 0, true);
  data.setUint32(AT.undoFor, view.undoFor ?? 0, true);
  const destinations = (view.destinations ?? []).slice(0, DESTINATIONS);
  data.setUint32(AT.destinationCount, destinations.length, true);
  destinations.forEach((name, i) => text(AT.destinations + 8 * i, name));
  text(AT.status, view.status);
  text(AT.version, view.version);
  text(AT.label, view.label);
  text(AT.receipt, view.receipt);
  text(AT.receiptMeta, view.receiptMeta);
  data.setUint32(AT.openCount, view.openCount ?? 0, true);
  data.setUint32(AT.statusError, view.statusError ? 1 : 0, true);
  const queue = (view.queue ?? []).slice(0, QUEUE);
  const entry = view.entry ?? -1;
  data.setUint32(AT.queueCount, queue.length, true);
  data.setInt32(AT.entry, entry >= 0 && entry < queue.length ? entry : -1, true);
  queue.forEach((row, i) => {
    const at = AT.queue + QUEUE_ROW * i;
    long(at, row.what);
    text(at + 8, row.when);
    text(at + 16, row.hint);
    long(at + 24, row.error);
    data.setUint32(at + 32, row.recordings ?? (row.voice ? 1 : 0), true);
    data.setUint32(at + 36, QUEUE_STATES[row.state] ?? QUEUE_STATES.ready, true);
    data.setInt32(at + 40, row.duration ?? -1, true);
    data.setUint32(at + 44, row.photos ?? 0, true);
  });
  const attachments = (view.attachments ?? []).slice(0, ATTACHMENTS);
  data.setUint32(AT.attachmentCount, attachments.length, true);
  attachments.forEach((part, i) => {
    const at = AT.attachments + ATTACHMENT * i;
    data.setUint32(at, PART_KINDS[part.kind] ?? 0, true);
    data.setUint32(at + 4, part.image ?? 0, true);
    data.setInt32(at + 8, part.duration ?? -1, true);
    data.setUint32(at + 12, 0, true);
  });
  const recent = (view.recent ?? []).slice(0, RECENT);
  const expanded = view.expanded ?? -1;
  const shown = expanded >= 0 && expanded < recent.length ? expanded : -1;
  // A note is opened: the expanded row, or the entry shown whole.
  const opened = shown >= 0 || (entry >= 0 && entry < queue.length);
  const whole = [];
  data.setUint32(AT.recentCount, recent.length, true);
  data.setInt32(AT.expanded, shown, true);
  data.setUint32(AT.recentFirst, view.recentFirst ?? 0, true);
  data.setUint32(AT.recentTotal, view.recentTotal ?? recent.length, true);
  data.setFloat32(AT.recentBefore, view.recentBefore ?? 0, true);
  data.setFloat32(AT.recentAfter, view.recentAfter ?? 0, true);
  recent.forEach((row, i) => {
    const at = AT.recent + RECENT_ROW * i;
    ["text", "when", "source", "duration", "hint", "state", "targets", "note", "day"].forEach((key, k) => {
      if (i === shown && RECENT_WHOLE.has(key)) whole.push([at + 8 * k, row[key]]);
      else (RECENT_FREE.has(key) ? long : text)(at + 8 * k, row[key]);
    });
    data.setUint32(at + 72, TRANSCRIPT[row.transcript] ?? 0, true);
    data.setUint32(at + 76, itemHash(row.id), true);
    data.setUint32(at + 80, row.recordings ?? 0, true);
    data.setUint32(at + 84, row.photos ?? 0, true);
    data.setUint32(at + 88, row.marks ?? 0, true);
    data.setUint32(at + 92, 0, true);
  });
  text(AT.stamp, opened ? view.stamp : "");
  data.setUint32(AT.offer, shown >= 0 ? OFFERS[view.offer] ?? 0 : 0, true);
  const recordings = opened ? (view.recordings ?? []).slice(0, RECORDINGS) : [];
  const photos = opened ? (view.photos ?? []).slice(0, PHOTOS) : [];
  data.setUint32(AT.recordingCount, recordings.length, true);
  data.setUint32(AT.photoCount, photos.length, true);
  photos.forEach((handle, i) => {
    data.setUint32(AT.photos + 4 * i, handle ?? 0, true);
    const shape = view.shapes?.[i];
    const held = shape > 0 ? Math.min(SHAPE_MOST, Math.max(SHAPE_LEAST, shape)) : 0;
    data.setUint16(AT.photoShapes + 2 * i, Math.round(held * 1024), true);
  });
  const allowance = used + BODY;
  for (const [offset, value] of whole) put(offset, value, WHOLE);
  // The body, then each transcript, in the allowance's room; one cut short
  // leaves the rest empty, and the whole shown as cut.
  let cut = false;
  const room = (offset, value) => {
    const whole = String(value ?? "");
    const read = put(offset, cut ? "" : whole, Math.max(0, allowance - used));
    if (!cut && read < whole.length) cut = true;
  };
  room(AT.body, opened ? view.body : "");
  recordings.forEach((recording, i) => {
    const at = AT.recordings + RECORDING * i;
    room(at, recording.transcript);
    data.setInt32(at + 8, recording.duration ?? -1, true);
    data.setUint32(at + 12, TRANSCRIPT[recording.state] ?? 0, true);
  });
  let bodyState = BODY_STATES[view.bodyState] ?? BODY_STATES.shown;
  if (bodyState === BODY_STATES.shown && cut) bodyState = BODY_CUT;
  data.setUint32(AT.bodyState, bodyState, true);
  for (const [offset, value] of free) put(offset, value, LONG);
  return AT.pool + used;
}
