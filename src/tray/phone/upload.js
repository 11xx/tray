// Draining the queue: each ready entry's recording, if any, is PUT to
// /blobs/<hex> first, then its note's manifest to /items/<ID>. The entry
// leaves the queue only on a 200 or 201 whose receipt carries the digest of
// the manifest sent. One drain runs at a time across the page and the
// service worker, under the Web Lock "tray-upload", so an entry is never
// sent twice at once.

import {list, remove, sha256, update, VOICE_TYPE} from "./queue.js";

const LOCK = "tray-upload";
const NOTE_SCHEMA = "tray-note/1";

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

function manifest(entry) {
  const voice = entry.kind === "voice";
  return {
    schema: NOTE_SCHEMA,
    created: entry.created,
    source: "phone",
    hint: entry.hint ?? null,
    text: voice ? "" : entry.text,
    parts: voice
      ? [{kind: "audio", blob: `sha256:${entry.sha256}`, type: VOICE_TYPE.split(";")[0],
          duration: entry.duration}]
      : [],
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

// Sends one entry and records what became of it; true when it may still go.
async function send(entry) {
  const body = canonical(manifest(entry));
  const digest = `sha256:${await sha256(new Blob([body]))}`;
  try {
    if (entry.kind === "voice") {
      const response = await fetch(`/blobs/${entry.sha256}`, {
        method: "PUT", headers: {"Content-Type": VOICE_TYPE}, body: entry.blob, cache: "no-store",
      });
      if (response.status !== 200 && response.status !== 201) return refused(entry, response);
    }
    const response = await fetch(`/items/${encodeURIComponent(entry.id)}`, {
      method: "PUT", headers: {"Content-Type": "application/json"}, body, cache: "no-store",
    });
    if (response.status !== 200 && response.status !== 201) return refused(entry, response);
    const receipt = await response.json().catch(() => null);
    if (receipt?.digest === digest) {
      await remove(entry.id);
      return false;
    }
    await update(entry.id, {error: "the receipt does not match what was sent"});
    return true;
  } catch {
    await update(entry.id, {error: "the service is unreachable"});
    return true;
  }
}

/** Uploads every ready entry. Resolves to the number still waiting for a
 *  later attempt: unreachable, a 5xx, a blob the service lacks, or a
 *  receipt that does not match. */
export function drain() {
  return navigator.locks.request(LOCK, async () => {
    let waiting = 0;
    for (const entry of await list()) {
      if (entry.state === "ready" && (await send(entry))) waiting += 1;
    }
    return waiting;
  });
}
