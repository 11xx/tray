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
};
export const QUEUE_STATES = {recording: 0, ready: 1, conflict: 2, refused: 3};
const TRANSCRIPT = {pending: 1, failed: 2};

const DESTINATIONS = 8, QUEUE = 24, RECENT = 20, POOL = 24576;
const AT = {
  flags: 0, picked: 4, started: 8, bitrate: 16, destinationCount: 20, destinations: 24,
  status: 88, statusError: 96, queueCount: 100, queue: 104, recentCount: 1256, recent: 1264,
  pool: 2704,
};
const QUEUE_ROW = 48, RECENT_ROW = 72;
export const STATE_SIZE = AT.pool + POOL;
// The most of one long text the pool takes, in bytes: more than a line or
// two of the screen shows, and few enough that a full page of rows fits.
const LONG = 160;
const RECENT_FREE = new Set(["text", "targets", "note"]);

const encoder = new TextEncoder();

/** Writes VIEW into the state block at ADDRESS of MEMORY. VIEW holds
 *  {flags, picked, started, bitrate, destinations, status, statusError,
 *   queue: [{what, when, hint, error, voice, state, duration}],
 *   recent: [{text, when, source, duration, hint, state, targets, note,
 *             transcript}]}. Free text (a row's words, error, targets and
 *  note) is cut to LONG bytes and written after every short detail, so it
 *  is free text the pool cuts short when it fills. */
export function writeState(memory, address, view) {
  const data = new DataView(memory.buffer, address, STATE_SIZE);
  const pool = new Uint8Array(memory.buffer, address + AT.pool, POOL);
  let used = 0;
  const free = [];
  const put = (offset, value, room) => {
    const {written} = encoder.encodeInto(String(value ?? ""), pool.subarray(used, used + room));
    data.setUint32(offset, used, true);
    data.setUint32(offset + 4, written, true);
    used += written;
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
  data.setUint32(AT.recentCount, recent.length, true);
  recent.forEach((row, i) => {
    const at = AT.recent + RECENT_ROW * i;
    ["text", "when", "source", "duration", "hint", "state", "targets", "note"]
      .forEach((key, k) => (RECENT_FREE.has(key) ? long : text)(at + 8 * k, row[key]));
    data.setUint32(at + 64, TRANSCRIPT[row.transcript] ?? 0, true);
  });
  for (const [offset, value] of free) put(offset, value, LONG);
}
