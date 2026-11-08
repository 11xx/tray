// The upload queue in IndexedDB, shared by the page and the service worker.
//
// An entry is one capture waiting for its receipt:
//   {id, kind: "voice" | "text", blob | text, hint, created, duration,
//    sha256, state, error}
// with state one of
//   recording  chunks are still arriving in the chunks store;
//   ready      waiting to upload (error holds the last failed attempt);
//   conflict   the service holds a different body under this ID;
//   refused    the service refused it (error holds why).
// A recording's chunks are written as they arrive, so a page that dies
// mid-recording leaves what it recorded; finish() assembles them into the
// entry's Blob.

const DB = "tray";
const ENTRIES = "entries";
const CHUNKS = "chunks";
export const VOICE_TYPE = "audio/webm;codecs=opus";
// Every change to the queue is announced here, so each open page and the
// service worker see the others' changes.
export const CHANNEL = "tray";

let opened = null;
const channel = new BroadcastChannel(CHANNEL);

function db() {
  opened ??= new Promise((resolve, reject) => {
    const request = indexedDB.open(DB, 1);
    request.onupgradeneeded = () => {
      request.result.createObjectStore(ENTRIES, {keyPath: "id"});
      request.result.createObjectStore(CHUNKS, {keyPath: ["id", "seq"]});
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  return opened;
}

const done = (request) => new Promise((resolve, reject) => {
  request.onsuccess = () => resolve(request.result);
  request.onerror = () => reject(request.error);
});

// Runs WORK(stores...) in one transaction over NAMES and resolves to its
// result once the transaction commits.
async function transact(names, mode, work) {
  const tx = (await db()).transaction(names, mode);
  const committed = new Promise((resolve, reject) => {
    tx.oncomplete = resolve;
    tx.onerror = () => reject(tx.error);
    tx.onabort = () => reject(tx.error ?? new Error("transaction aborted"));
  });
  const result = await work(...names.map((name) => tx.objectStore(name)));
  await committed;
  return result;
}

const chunkRange = (id) => IDBKeyRange.bound([id, 0], [id, Infinity]);

function changed() {
  channel.postMessage({type: "queue"});
}

/** The lowercase hex SHA-256 of a Blob. */
export async function sha256(blob) {
  const digest = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** Every entry, oldest first. */
export async function list() {
  return transact([ENTRIES], "readonly", (entries) => done(entries.getAll()));
}

export async function get(id) {
  return transact([ENTRIES], "readonly", (entries) => done(entries.get(id)));
}

export async function remove(id) {
  await transact([ENTRIES, CHUNKS], "readwrite", (entries, chunks) => {
    entries.delete(id);
    chunks.delete(chunkRange(id));
  });
  changed();
}

/** Applies CHANGES to the entry ID, if it is still queued. */
export async function update(id, changes) {
  await transact([ENTRIES], "readwrite", async (entries) => {
    const entry = await done(entries.get(id));
    if (entry) entries.put({...entry, ...changes});
  });
  changed();
}

/** Queues typed or shared TEXT, ready to upload. */
export async function addText({id, text, hint, created}) {
  const sha = await sha256(new Blob([text]));
  await transact([ENTRIES], "readwrite", (entries) => {
    entries.add({id, kind: "text", text, hint, created, duration: null, sha256: sha,
                 state: "ready", error: null});
  });
  changed();
}

/** Opens a voice entry whose chunks are about to arrive. */
export async function beginVoice({id, hint, created}) {
  await transact([ENTRIES], "readwrite", (entries) => {
    entries.add({id, kind: "voice", blob: null, hint, created, duration: null, sha256: null,
                 state: "recording", error: null});
  });
  changed();
}

/** Stores one recorded chunk of the voice entry ID. */
export async function addChunk(id, seq, blob) {
  await transact([CHUNKS], "readwrite", (chunks) => {
    chunks.put({id, seq, blob, at: Date.now()});
  });
}

/** Assembles the voice entry ID from its chunks and marks it ready. DURATION
 *  is whole seconds; when it is null, as for a recording its page did not
 *  live to stop, it is the time from creation to the last chunk. An entry
 *  with no audio at all is dropped. */
export async function finish(id, duration = null) {
  const parts = await transact([CHUNKS], "readonly", (chunks) => done(chunks.getAll(chunkRange(id))));
  if (parts.length === 0 || parts.every((part) => part.blob.size === 0)) {
    await remove(id);
    return null;
  }
  const blob = new Blob(parts.map((part) => part.blob), {type: VOICE_TYPE});
  const sha = await sha256(blob);
  let finished = null;
  await transact([ENTRIES, CHUNKS], "readwrite", async (entries, chunks) => {
    const entry = await done(entries.get(id));
    if (!entry || entry.state !== "recording") return;
    const elapsed = (parts.at(-1).at - Date.parse(entry.created)) / 1000;
    finished = {...entry, blob, sha256: sha, state: "ready",
                duration: duration ?? Math.max(0, Math.round(elapsed))};
    entries.put(finished);
    chunks.delete(chunkRange(id));
  });
  changed();
  return finished;
}

/** The name of the Web Lock a page holds while it records ID. */
export const recordingLock = (id) => `tray-recording:${id}`;

/** Finishes every recording no page is still making, keeping what a page
 *  that died mid-recording had written. */
export async function recover() {
  for (const entry of await list()) {
    if (entry.state !== "recording") continue;
    await navigator.locks.request(recordingLock(entry.id), {ifAvailable: true}, async (lock) => {
      if (lock) await finish(entry.id);
    });
  }
}
