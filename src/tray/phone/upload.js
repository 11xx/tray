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

import {list, remove, sha256, update} from "./queue.js";

const LOCK = "tray-upload";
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
function named(part) {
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
    parts: entry.parts.map(named),
  };
}

async function message(response) {
  const answer = await response.json().catch(() => null);
  return answer?.error ?? `HTTP ${response.status}`;
}

// Records what a refused answer makes of the entry; true when it may still go.
async function refused(entry, response) {
  if (response.status === 409) {
    await update(entry.id, {state: "conflict", error: await message(response)});
    return false;
  }
  if (response.status >= 400 && response.status < 500 && response.status !== 422) {
    await update(entry.id, {state: "refused", error: await message(response)});
    return false;
  }
  await update(entry.id, {error: await message(response)});
  return true;
}

const ok = (response) => response.status === 200 || response.status === 201;

// PUTs PART's blob; the answer, or null when it went up.
async function put(part) {
  const response = await fetch(`/blobs/${part.sha256}`, {
    method: "PUT", headers: {"Content-Type": part.type}, body: part.blob, cache: "no-store",
  });
  return ok(response) ? null : response;
}

// Uploads the blobs of PARTS the service does not hold; the answer that
// refused one, or null when all are held.
async function upload(parts) {
  for (const part of parts) {
    const held = await fetch(`/blobs/${part.sha256}`, {method: "HEAD", cache: "no-store"});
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
    const response = await fetch(`/items/${encodeURIComponent(entry.id)}`, {
      method: "PUT", headers: {"Content-Type": "application/json"}, body, cache: "no-store",
    });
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
