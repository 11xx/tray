// Draining the queue: each ready entry is PUT to /items/<ID>, and leaves the
// queue only on a 200 or 201 whose receipt carries the entry's own SHA-256.
// One drain runs at a time across the page and the service worker, under
// the Web Lock "tray-upload", so an entry is never sent twice at once.

import {VOICE_TYPE, list, remove, update} from "./queue.js";

const LOCK = "tray-upload";

function request(entry) {
  const voice = entry.kind === "voice";
  const headers = {
    "Content-Type": voice ? VOICE_TYPE : "text/plain;charset=utf-8",
    "Tray-SHA256": entry.sha256,
    "Tray-Created": entry.created,
    "Tray-Source": voice ? "phone-voice" : "phone-text",
  };
  if (entry.hint) headers["Tray-Hint"] = encodeURIComponent(entry.hint);
  if (voice && entry.duration !== null) headers["Tray-Duration"] = String(entry.duration);
  const body = voice ? entry.blob : new Blob([entry.text]);
  return {method: "PUT", headers, body, cache: "no-store"};
}

async function message(response) {
  const answer = await response.json().catch(() => null);
  return answer?.error ?? `HTTP ${response.status}`;
}

// Sends one entry and records what became of it; true when it may still go.
async function send(entry) {
  let response;
  try {
    response = await fetch(`/items/${encodeURIComponent(entry.id)}`, request(entry));
  } catch {
    await update(entry.id, {error: "the service is unreachable"});
    return true;
  }
  if (response.status === 200 || response.status === 201) {
    const receipt = await response.json().catch(() => null);
    if (receipt?.sha256 === entry.sha256) {
      await remove(entry.id);
      return false;
    }
    await update(entry.id, {error: "the receipt does not match what was sent"});
    return true;
  }
  if (response.status === 409) {
    await update(entry.id, {state: "conflict", error: await message(response)});
    return false;
  }
  if (response.status >= 400 && response.status < 500) {
    await update(entry.id, {state: "refused", error: await message(response)});
    return false;
  }
  await update(entry.id, {error: await message(response)});
  return true;
}

/** Uploads every ready entry. Resolves to the number still waiting for a
 *  later attempt: unreachable, a 5xx, or a receipt that does not match. */
export function drain() {
  return navigator.locks.request(LOCK, async () => {
    let waiting = 0;
    for (const entry of await list()) {
      if (entry.state === "ready" && (await send(entry))) waiting += 1;
    }
    return waiting;
  });
}
