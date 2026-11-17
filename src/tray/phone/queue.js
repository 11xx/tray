// The upload queue, the composer's draft and this device's ID in
// IndexedDB, shared by the page and the service worker.
//
// An entry is one note waiting for its receipt:
//   {id, text, hint, created, device, parts, state, status, error, posted}
// each part {kind: "audio" | "image", type, blob, sha256, size, duration,
// width, height}, with state one of
//   recording  a recording's chunks are still arriving in the chunks store;
//   ready      waiting to upload (error holds the last failed attempt);
//   conflict   the service holds a different note under this ID;
//   refused    the service refused it (status holds the answer's status,
//              and error the service's message).
// device is this device's ID when the entry was queued, and posted is true
// once its manifest went out without an answer, so the service may hold it.
// A recording's chunks are written as they arrive, so a page that dies
// mid-recording leaves what it recorded; finish() assembles them into its
// part's Blob.
//
// The draft is the note being composed: its text and Link, under the key
// "note", and each part under "part:<id>", in the order they joined. A
// recording made into the draft is one of its parts, state "recording"
// until finished, so a killed app loses neither what was typed nor what
// was recorded or picked.
//
// The device's ID is minted once, 128 random bits in hex, and kept in the
// draft's store under "device". Every entry carries it, so a note names
// the device that queued it whichever page or worker uploads it; clearing
// the site's data clears it with the queue.

const DB = "tray";
const ENTRIES = "entries";
const CHUNKS = "chunks";
const DRAFT = "draft";
const NOTE = "note";
const DEVICE = "device";
export const VOICE_TYPE = "audio/webm;codecs=opus";
// Every change to the queue is announced here, so each open page and the
// service worker see the others' changes.
export const CHANNEL = "tray";

let opened = null;
const channel = new BroadcastChannel(CHANNEL);

function db() {
  opened ??= new Promise((resolve, reject) => {
    const request = indexedDB.open(DB, 2);
    request.onupgradeneeded = () => {
      const names = request.result.objectStoreNames;
      if (!names.contains(ENTRIES)) request.result.createObjectStore(ENTRIES, {keyPath: "id"});
      if (!names.contains(CHUNKS)) request.result.createObjectStore(CHUNKS, {keyPath: ["id", "seq"]});
      if (!names.contains(DRAFT)) request.result.createObjectStore(DRAFT, {keyPath: "key"});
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
const partKey = (id) => `part:${id}`;
const PARTS = IDBKeyRange.bound("part:", "part;", false, true);

function changed() {
  channel.postMessage({type: "queue"});
}

// This device's ID from the draft's store DRAFT, minted there the first
// time, inside the caller's transaction.
async function deviceIn(draft) {
  const held = await done(draft.get(DEVICE));
  if (held) return held.id;
  const id = [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, "0")).join("");
  draft.put({key: DEVICE, id});
  return id;
}

/** This device's ID, minted the first time it is asked for. */
export function device() {
  return transact([DRAFT], "readwrite", deviceIn);
}

/** The lowercase hex SHA-256 of a Blob. */
export async function sha256(blob) {
  const digest = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** ENTRY as a note with parts: an entry stored as a voice or text capture
 *  is read as the note it stands for. */
function asNote(entry) {
  if (!entry || entry.parts) return entry;
  const voice = entry.kind === "voice";
  const parts = voice && entry.blob
    ? [{kind: "audio", type: VOICE_TYPE, blob: entry.blob, sha256: entry.sha256, size: entry.blob.size,
        duration: entry.duration}]
    : [];
  return {id: entry.id, text: voice ? "" : entry.text, hint: entry.hint, created: entry.created, parts,
          state: entry.state, error: entry.error};
}

/** Every entry, oldest first. */
export async function list() {
  return (await transact([ENTRIES], "readonly", (entries) => done(entries.getAll()))).map(asNote);
}

export async function get(id) {
  return asNote(await transact([ENTRIES], "readonly", (entries) => done(entries.get(id))));
}

/** Takes the entry ID out of the queue, or the recording ID out of the
 *  draft, with any chunks it left. */
export async function remove(id) {
  await transact([ENTRIES, CHUNKS, DRAFT], "readwrite", (entries, chunks, draft) => {
    entries.delete(id);
    chunks.delete(chunkRange(id));
    draft.delete(partKey(id));
  });
  changed();
}

/** Takes the entry ID out of the queue, as remove() does, and answers it
 *  as it was stored, its parts' blobs included, or null when it was not
 *  queued. putBack() gives it back. */
export async function take(id) {
  const taken = await transact([ENTRIES, CHUNKS], "readwrite", async (entries, chunks) => {
    const entry = await done(entries.get(id));
    entries.delete(id);
    chunks.delete(chunkRange(id));
    return entry ?? null;
  });
  changed();
  return taken;
}

/** Puts ENTRY, as take() answered it, back in the queue as it was: its
 *  state, why it failed, and its place, the queue being in ID order. */
export async function putBack(entry) {
  await transact([ENTRIES], "readwrite", (entries) => {
    entries.add(entry);
  });
  changed();
}

/** Applies CHANGES to the entry ID, if it is still queued. */
export async function update(id, changes) {
  await transact([ENTRIES], "readwrite", async (entries) => {
    const entry = asNote(await done(entries.get(id)));
    if (entry) entries.put({...entry, ...changes});
  });
  changed();
}

/** Queues the note {id, text, hint, created, parts}, ready to upload. */
export async function addNote({id, text = "", hint = null, created, parts = []}) {
  await transact([ENTRIES, DRAFT], "readwrite", async (entries, draft) => {
    entries.add({id, text, hint, created, device: await deviceIn(draft), parts, state: "ready", error: null});
  });
  changed();
}

/** Queues typed or shared TEXT, ready to upload. */
export function addText({id, text, hint, created}) {
  return addNote({id, text, hint, created});
}

/** Opens a recording whose chunks are about to arrive: a voice note of its
 *  own, or, INTO the draft, a part of the note being composed. */
export async function beginVoice({id, hint, created, into = null}) {
  if (into === "draft") {
    await transact([DRAFT], "readwrite", (draft) => {
      draft.put({key: partKey(id), id, kind: "audio", type: VOICE_TYPE, state: "recording", created,
                 at: Date.now()});
    });
    return;
  }
  await transact([ENTRIES, DRAFT], "readwrite", async (entries, draft) => {
    entries.add({id, text: "", hint, created, device: await deviceIn(draft), parts: [], state: "recording",
                 error: null});
  });
  changed();
}

/** Stores one recorded chunk of the recording ID. */
export async function addChunk(id, seq, blob) {
  await transact([CHUNKS], "readwrite", (chunks) => {
    chunks.put({id, seq, blob, at: Date.now()});
  });
}

/** Assembles the recording ID from its chunks: its voice note becomes
 *  ready, or its draft part is finished; INTO "draft" makes its voice note
 *  a finished draft part instead, in the same transaction, so no upload
 *  ever sees it ready. DURATION is whole seconds; when it is null, as for
 *  a recording its page did not live to stop, it is the time from its
 *  start to the last chunk. A recording with no audio at all is dropped.
 *  Answers the finished entry or draft part, or null. */
export async function finish(id, duration = null, into = null) {
  const chunks = await transact([CHUNKS], "readonly", (store) => done(store.getAll(chunkRange(id))));
  const empty = chunks.length === 0 || chunks.every((chunk) => chunk.blob.size === 0);
  const blob = empty ? null : new Blob(chunks.map((chunk) => chunk.blob), {type: VOICE_TYPE});
  const sha = blob ? await sha256(blob) : null;
  let finished = null;
  await transact([ENTRIES, CHUNKS, DRAFT], "readwrite", async (entries, store, draft) => {
    const elapsed = (created) => Math.max(0, Math.round((chunks.at(-1).at - Date.parse(created)) / 1000));
    const entry = await done(entries.get(id));
    const held = entry ? null : await done(draft.get(partKey(id)));
    if (entry?.state === "recording") {
      if (empty) entries.delete(id);
      else if (into === "draft") {
        entries.delete(id);
        finished = {key: partKey(id), id, kind: "audio", type: VOICE_TYPE, blob, sha256: sha, size: blob.size,
                    state: "ready", created: entry.created, at: Date.now(),
                    duration: duration ?? elapsed(entry.created)};
        draft.put(finished);
      } else {
        const part = {kind: "audio", type: VOICE_TYPE, blob, sha256: sha, size: blob.size,
                      duration: duration ?? elapsed(entry.created)};
        finished = {...entry, parts: [part], state: "ready"};
        entries.put(finished);
      }
    } else if (held?.state === "recording") {
      if (empty) draft.delete(partKey(id));
      else {
        finished = {...held, blob, sha256: sha, size: blob.size, state: "ready",
                    duration: duration ?? elapsed(held.created)};
        draft.put(finished);
      }
    }
    store.delete(chunkRange(id));
  });
  changed();
  return finished;
}

/** The name of the Web Lock a page holds while it records ID. */
export const recordingLock = (id) => `tray-recording:${id}`;

/** Finishes every recording no page is still making, keeping what a page
 *  that died mid-recording had written, whether a voice note or a part of
 *  the draft. */
export async function recover() {
  const draft = await draftParts();
  const recording = [...(await list()), ...draft].filter((held) => held.state === "recording");
  for (const {id} of recording) {
    await navigator.locks.request(recordingLock(id), {ifAvailable: true}, async (lock) => {
      if (lock) await finish(id);
    });
  }
}

// The draft

async function draftParts() {
  const parts = await transact([DRAFT], "readonly", (draft) => done(draft.getAll(PARTS)));
  return parts.sort((a, b) => a.at - b.at);
}

/** The draft: {text, linked, chosen, parts}, its finished parts in the
 *  order they joined, LINKED Link as set by hand while the draft held
 *  nothing and CHOSEN as set by hand for the draft, or null. */
export async function loadDraft() {
  const note = await transact([DRAFT], "readonly", (draft) => done(draft.get(NOTE)));
  const parts = (await draftParts()).filter((part) => part.state !== "recording");
  return {text: note?.text ?? "", linked: note?.linked ?? false, chosen: note?.chosen ?? null, parts};
}

/** Keeps the draft's TEXT, LINKED and CHOSEN (loadDraft's). */
export async function saveDraft({text, linked, chosen = null}) {
  await transact([DRAFT], "readwrite", (draft) => draft.put({key: NOTE, text, linked, chosen}));
}

/** Adds PART, {id, kind, type, blob, sha256, size, duration, width,
 *  height}, to the draft. */
export async function addDraftPart(part) {
  await transact([DRAFT], "readwrite", (draft) => draft.put({...part, key: partKey(part.id), state: "ready",
                                                                at: part.at ?? Date.now()}));
}

/** Takes the part ID out of the draft. */
export async function removeDraftPart(id) {
  await transact([DRAFT], "readwrite", (draft) => draft.delete(partKey(id)));
}

/** Queues the draft as the note {id, hint, created} with TEXT and the
 *  draft's finished parts whose IDs are PARTS, in that order, taking them
 *  and the text out of the draft, Link left LINKED, in one transaction: the
 *  note is queued and its parts gone from the draft together, or neither.
 *  Every part the note does not name stays in the draft, a recording still
 *  being made into it included. */
export async function sendDraft({id, text, hint, created, parts: ids, linked = false}) {
  await transact([ENTRIES, DRAFT], "readwrite", async (entries, draft) => {
    const held = new Map((await done(draft.getAll(PARTS))).map((part) => [part.id, part]));
    const taken = ids.map((partId) => held.get(partId)).filter((part) => part?.state === "ready");
    const parts = taken.map(({kind, type, blob, sha256: sha, size, duration, width, height}) =>
      ({kind, type, blob, sha256: sha, size, duration, width, height}));
    entries.add({id, text, hint, created, device: await deviceIn(draft), parts, state: "ready", error: null});
    for (const part of taken) draft.delete(part.key);
    draft.put({key: NOTE, text: "", linked, chosen: null});
  });
  changed();
}

/** Empties the draft of its text and of the finished parts whose IDs are
 *  PARTS, Link left LINKED, in one transaction. Every part it does not
 *  name stays, a recording still being made into the draft included. */
export async function emptyDraft({parts: ids, linked = false}) {
  await transact([DRAFT], "readwrite", (draft) => {
    for (const id of ids) draft.delete(partKey(id));
    draft.put({key: NOTE, text: "", linked, chosen: null});
  });
}

/** Brings a note back to the draft: the draft's text becomes TEXT, with
 *  LINKED and CHOSEN (loadDraft's), and PARTS, {id, kind, type, blob, sha256, size, duration,
 *  width, height, at}, join it; with REMOVE, the entry of that ID leaves
 *  the queue, in the same transaction, so the note is in the queue or in
 *  the draft, never neither. */
export async function returnToDraft({remove: id = null, text, linked, chosen = null, parts}) {
  await transact([ENTRIES, CHUNKS, DRAFT], "readwrite", (entries, chunks, draft) => {
    if (id !== null) {
      entries.delete(id);
      chunks.delete(chunkRange(id));
    }
    draft.put({key: NOTE, text, linked, chosen});
    for (const part of parts) draft.put({...part, key: partKey(part.id), state: "ready"});
  });
  changed();
}
