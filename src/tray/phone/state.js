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
  openBefore: 512,
  showHandled: 1024,
};
export const QUEUE_STATES = {recording: 0, ready: 1, conflict: 2, refused: 3};
const TRANSCRIPT = {pending: 1, failed: 2};
const BODY_STATES = {shown: 0, loading: 1, failed: 2};
const BODY_CUT = 3;

export const RECENT = 128; // the most rows of the recent list's window
export const BODY = 16384;
const DESTINATIONS = 8, QUEUE = 24, POOL = 98304;
const AT = {
  flags: 0, picked: 4, started: 8, bitrate: 16, destinationCount: 20, destinations: 24,
  status: 88, statusError: 96, queueCount: 100, queue: 104, recentCount: 1256, expanded: 1260,
  recent: 1264, body: 10480, stamp: 10488, bodyState: 10496, recentFirst: 10500, recentTotal: 10504,
  recentBefore: 10508, recentAfter: 10512, pool: 10520,
};
const QUEUE_ROW = 48, RECENT_ROW = 72;
export const STATE_SIZE = AT.pool + POOL;
// The most of one long text the pool takes, in bytes: more than a line or
// two of the screen shows, and few enough that every row fits.
const LONG = 160;
// The most of the expanded row's targets and of its note, each, within
// its BODY allowance; its body takes the rest of the allowance.
const WHOLE = 2048;
const RECENT_FREE = new Set(["text", "targets", "note"]);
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
 *  {flags, picked, started, bitrate, destinations, status, statusError,
 *   queue: [{what, when, hint, error, voice, state, duration}],
 *   recent: [{id, text, when, source, duration, hint, state, targets,
 *             note, transcript}], the recent list's window,
 *   recentFirst, the list's row it starts at, recentTotal, the list's rows
 *   in all, and recentBefore and recentAfter, the heights of the rows
 *   before and after it, which default to the window being the list,
 *   expanded, the window's row shown whole or -1, and for it body, stamp
 *   and bodyState ("shown", "loading" or "failed")}. Every short detail is
 *  written first. The expanded row's targets and note, up to WHOLE bytes
 *  each, and its body take the next BODY bytes; a body cut there is shown
 *  as cut. Free text (a row's words, error, targets and note) is cut to
 *  LONG bytes and written last, so it is free text the pool cuts short
 *  when it fills. Answers how many bytes of the block it wrote; the rest
 *  of the pool is not read. */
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
  data.setInt32(AT.picked, view.picked ?? -1, true);
  data.setFloat64(AT.started, view.started ?? 0, true);
  data.setUint32(AT.bitrate, view.bitrate ?? 0, true);
  const destinations = (view.destinations ?? []).slice(0, DESTINATIONS);
  data.setUint32(AT.destinationCount, destinations.length, true);
  destinations.forEach((name, i) => text(AT.destinations + 8 * i, name));
  text(AT.status, view.status);
  data.setUint32(AT.statusError, view.statusError ? 1 : 0, true);
  const queue = (view.queue ?? []).slice(0, QUEUE);
  data.setUint32(AT.queueCount, queue.length, true);
  queue.forEach((row, i) => {
    const at = AT.queue + QUEUE_ROW * i;
    long(at, row.what);
    text(at + 8, row.when);
    text(at + 16, row.hint);
    long(at + 24, row.error);
    data.setUint32(at + 32, row.voice ? 1 : 0, true);
    data.setUint32(at + 36, QUEUE_STATES[row.state] ?? QUEUE_STATES.ready, true);
    data.setInt32(at + 40, row.duration ?? -1, true);
  });
  const recent = (view.recent ?? []).slice(0, RECENT);
  const expanded = view.expanded ?? -1;
  const shown = expanded >= 0 && expanded < recent.length ? expanded : -1;
  const whole = [];
  data.setUint32(AT.recentCount, recent.length, true);
  data.setInt32(AT.expanded, shown, true);
  data.setUint32(AT.recentFirst, view.recentFirst ?? 0, true);
  data.setUint32(AT.recentTotal, view.recentTotal ?? recent.length, true);
  data.setFloat32(AT.recentBefore, view.recentBefore ?? 0, true);
  data.setFloat32(AT.recentAfter, view.recentAfter ?? 0, true);
  recent.forEach((row, i) => {
    const at = AT.recent + RECENT_ROW * i;
    ["text", "when", "source", "duration", "hint", "state", "targets", "note"].forEach((key, k) => {
      if (i === shown && RECENT_WHOLE.has(key)) whole.push([at + 8 * k, row[key]]);
      else (RECENT_FREE.has(key) ? long : text)(at + 8 * k, row[key]);
    });
    data.setUint32(at + 64, TRANSCRIPT[row.transcript] ?? 0, true);
    data.setUint32(at + 68, itemHash(row.id), true);
  });
  text(AT.stamp, shown >= 0 ? view.stamp : "");
  const allowance = used + BODY;
  for (const [offset, value] of whole) put(offset, value, WHOLE);
  const body = shown >= 0 ? String(view.body ?? "") : "";
  const read = put(AT.body, body, Math.max(0, allowance - used));
  let bodyState = BODY_STATES[view.bodyState] ?? BODY_STATES.shown;
  if (bodyState === BODY_STATES.shown && read < body.length) bodyState = BODY_CUT;
  data.setUint32(AT.bodyState, bodyState, true);
  for (const [offset, value] of free) put(offset, value, LONG);
  return AT.pool + used;
}
