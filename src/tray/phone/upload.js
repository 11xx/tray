// Draining the queue: for each ready note, each part's blob goes up first,
// HEAD /blobs/<hex> telling which the service already holds so only the
// others are PUT, then its manifest to /items/<ID>. A manifest answered 422
// names the blobs the service still lacks, which are PUT before it is sent
// again. The entry leaves the queue only on a 200 or 201 whose receipt
// carries the digest of the manifest sent. One drain runs at a time across
// the page and the service worker, under the Web Lock "tray-upload", so a
// note is never sent twice at once. A manifest that went out without an
// answer marks its entry posted: the service may hold the note.
//
// A note names the device that queued it, as tray-note/2; an entry that
// names no device goes as tray-note/1, which has none, so a repeat of it
// matches what the service holds.
//
// Each request names, in Tray-Client, the build of the page or the worker
// that makes it (nameBuild). The service never refuses an upload for its
// build, so a capture queued by an older build still lands.
//
// A request the service has not answered in time is given up, and its
// entry waits for the next attempt as when the service is unreachable
// (bounded).

import {list, remove, sha256, update} from "./queue.js";

const LOCK = "tray-upload";
const CLIENT_HEADER = "Tray-Client";
// The headers that name the build making the requests.
let client = {};

/** Names BUILD, the version of the page or the worker running this, on
 *  every request to the service from here on: a request with no name is
 *  one the client gate never refuses. */
export function nameBuild(build) {
  client = build ? {[CLIENT_HEADER]: build} : {};
}

/** The headers that name the build to the service. */
export const clientHeaders = () => client;
const NOTE_SCHEMA = "tray-note/2", UNNAMED_SCHEMA = "tray-note/1";

/** A JSON value as the service's canonical text: keys sorted, no
 *  whitespace, and every character outside printable ASCII escaped. Its
 *  SHA-256 is the digest the service records for a manifest. */
export function canonical(value) {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value !== null && typeof value === "object") {
    const keys = Object.keys(value).sort();
    return `{${keys.map((key) => `${canonical(key)}:${canonical(value[key])}`).join(",")}}`;
  }
  return JSON.stringify(value).replace(/[\u007f-￿]/g,
    (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, "0")}`);
}

// A part as the manifest names it: a recording with its length, a photo
// with its size.
function spec(part) {
  const spec = {kind: part.kind, blob: `sha256:${part.sha256}`, type: part.type.split(";")[0]};
  if (part.kind === "audio" && part.duration != null) spec.duration = part.duration;
  if (part.kind === "image" && part.width && part.height) Object.assign(spec, {width: part.width, height: part.height});
  return spec;
}

function manifest(entry) {
  return {
    schema: entry.device ? NOTE_SCHEMA : UNNAMED_SCHEMA,
    created: entry.created,
    source: "phone",
    ...(entry.device ? {device: entry.device} : {}),
    hint: entry.hint ?? null,
    text: entry.text ?? "",
    parts: entry.parts.map(spec),
  };
}

async function message(response) {
  const answer = await response.json().catch(() => null);
  return answer?.error ?? `HTTP ${response.status}`;
}

// Records what a refused answer makes of the entry, its status with the
// service's message; true when it may still go.
async function refused(entry, response) {
  const {status} = response;
  if (status === 409) {
    await update(entry.id, {state: "conflict", status, error: await message(response)});
    return false;
  }
  if (status >= 400 && status < 500 && status !== 422) {
    await update(entry.id, {state: "refused", status, error: await message(response)});
    return false;
  }
  await update(entry.id, {error: await message(response)});
  return true;
}

// Which failed notes Retry can cure. Retry sends the same blobs and the
// same manifest again, so a refusal of the note itself is answered the same
// way every time: 400, its manifest or a blob malformed or its text too
// long; 409, another note under its ID; 413, a blob or the manifest too
// large; 415, a blob not of a type the service takes. Every other refusal
// concerns something that may change between attempts: the login (401,
// 403, 407), the time or the rate (408, 429), or a refusal the service
// itself never gives this app's requests (404, 405, 411), so something
// between the phone and the service gave it. A refused note that recorded
// no status may be either, and is taken to be curable.
const FOR_GOOD = new Set([400, 409, 413, 415]);

/** Whether ENTRY failed: the service refused it, and it goes again only by
 *  Retry. */
export const failed = (entry) => entry.state === "conflict" || entry.state === "refused";

/** Whether Retry may yet send the failed ENTRY. */
export const curable = (entry) => entry.state === "refused" && !FOR_GOOD.has(entry.status);

const TOO_LARGE = "The note is too large for the service.";
const REASONS = {
  401: "The service did not accept this phone's login.",
  403: "The service did not accept this phone's login.",
  404: "The service at this address does not take notes.",
  405: "The service at this address does not take notes.",
  407: "The service did not accept this phone's login.",
  408: "The service did not answer in time.",
  409: "The service holds a different note under the same ID.",
  411: "The service could not read this note.",
  413: TOO_LARGE,
  415: "The service does not take this kind of recording or photo.",
  429: "The service is busy.",
};

/** Why the failed ENTRY failed, as a sentence: by its status, a 400 for a
 *  text past the service's limit as too large; else, for a status no
 *  sentence covers, the service's own message, or that the service
 *  refused the note when it gave none. */
export function reason(entry) {
  const status = entry.state === "conflict" ? 409 : entry.status;
  const said = entry.error ?? "";
  if (status === 400) return /exceeds/.test(said) ? TOO_LARGE : "The service could not read this note.";
  if (REASONS[status]) return REASONS[status];
  if (!said || /^HTTP \d+$/.test(said)) return "The service refused the note.";
  const sentence = said[0].toUpperCase() + said.slice(1);
  return /[.!?]$/.test(sentence) ? sentence : `${sentence}.`;
}

const ok = (response) => response.status === 200 || response.status === 201;

// A request, its answer read included, may take PROMPT ms and a second
// more for every PACE bytes it carries. PROMPT is under the default Undo
// window of 8 s, so a capture whose upload meets a silent address has its
// receipt say kept while it shows. fetch reports no upload progress, and a
// service worker has no XMLHttpRequest, so the bound grows with the body:
// PACE, 32 kbit/s, is slower than mobile data on a weak signal, so an
// upload still moving is never cut off.
const PROMPT = 5000, PACE = 4096;

// fetch PATH with INIT, the build named, past the HTTP cache, given up
// once it outlasts its bound for SIZE bytes sent.
function bounded(path, init, size = 0) {
  return fetch(path, {
    ...init, headers: {...client, ...init.headers}, cache: "no-store",
    signal: AbortSignal.timeout(PROMPT + Math.ceil(size / PACE) * 1000),
  });
}

// PUTs PART's blob; the answer, or null when it went up.
async function put(part) {
  const response = await bounded(`/blobs/${part.sha256}`, {
    method: "PUT", headers: {"Content-Type": part.type}, body: part.blob,
  }, part.blob.size);
  return ok(response) ? null : response;
}

// Uploads the blobs of PARTS the service does not hold; the answer that
// refused one, or null when all are held.
async function upload(parts) {
  for (const part of parts) {
    const held = await bounded(`/blobs/${part.sha256}`, {method: "HEAD"});
    if (held.status === 200) continue;
    const failed = await put(part);
    if (failed) return failed;
  }
  return null;
}

// Sends one entry and records what became of it; true when it may still go.
async function send(entry) {
  const body = canonical(manifest(entry));
  const digest = `sha256:${await sha256(new Blob([body]))}`;
  let posted = false;
  const sendManifest = async () => {
    posted = true;
    // canonical text is ASCII, a byte to a character.
    const response = await bounded(`/items/${encodeURIComponent(entry.id)}`, {
      method: "PUT", headers: {"Content-Type": "application/json"}, body,
    }, body.length);
    posted = false;
    return response;
  };
  try {
    const failed = await upload(entry.parts);
    if (failed) return refused(entry, failed);
    let response = await sendManifest();
    if (response.status === 422) {
      // Blobs the service lost or purged since the HEADs: put them again.
      const {missing = []} = (await response.clone().json().catch(() => null)) ?? {};
      const lacking = entry.parts.filter((part) => missing.includes(`sha256:${part.sha256}`));
      for (const part of lacking) {
        const again = await put(part);
        if (again) return refused(entry, again);
      }
      if (lacking.length > 0) response = await sendManifest();
    }
    if (!ok(response)) return refused(entry, response);
    const receipt = await response.json().catch(() => null);
    if (receipt?.digest === digest) {
      await remove(entry.id);
      return false;
    }
    await update(entry.id, {error: "the receipt does not match what was sent", posted: true});
    return true;
  } catch {
    await update(entry.id, {error: "the service is unreachable", ...(posted ? {posted} : {})});
    return true;
  }
}

/** Runs WORK while no drain runs, and none starts until it is done. */
export function exclusive(work) {
  return navigator.locks.request(LOCK, work);
}

/** Uploads every ready entry, telling SENDING(id) the ID of each as it
 *  goes, and null once done. Resolves to the number still waiting for a
 *  later attempt: unreachable, a 5xx, a blob the service lacks, or a
 *  receipt that does not match. */
export function drain(sending = () => {}) {
  return navigator.locks.request(LOCK, async () => {
    let waiting = 0;
    try {
      for (const entry of await list()) {
        if (entry.state !== "ready") continue;
        sending(entry.id);
        if (await send(entry)) waiting += 1;
      }
    } finally {
      sending(null);
    }
    return waiting;
  });
}
