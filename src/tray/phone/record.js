// Recording: choosing the microphone, MediaRecorder into the queue, the level
// meter and the screen wake lock.
//
// Dictation has nothing playing to cancel, and echo cancellation opens the
// microphone on the call path, so it is off. Chrome on Android names its
// audio inputs by route rather than by microphone: "Speakerphone" is the
// phone's own microphone, "Headset earpiece" the same microphone held to
// the ear, and "Default" whatever the call path prefers, a connected
// Bluetooth headset included, which may be out of earshot. The settings
// offer one choice per microphone, named for what it is: the phone's own,
// the default, asked for by its device ID, then any Bluetooth headset,
// wired headset or USB microphone attached. "Default" and "Headset
// earpiece" are not offered. Other browsers' inputs keep the names they
// are given. A choice saved in the settings wins while it is offered;
// otherwise the phone's own microphone is used, or the browser's default
// input where there is none.

import {VOICE_TYPE, addChunk, beginVoice, finish, recordingLock, remove} from "./queue.js";

const MIC_KEY = "tray.mic";
const PHONE_MIC = /^speakerphone$/i;
// Chrome on Android's route names, by lower-case label: the choice each
// becomes, or null for one not offered.
const ROUTES = {
  "speakerphone": {name: "Phone microphone", kind: "phone"},
  "bluetooth headset": {name: "Bluetooth headset", kind: "bluetooth"},
  "wired headset": {name: "Wired headset", kind: "wired"},
  "usb audio": {name: "USB microphone", kind: "usb"},
  "default": null,
  "headset earpiece": null,
};
/** The choice that stands for the phone's own microphone, saved as "". */
export const PHONE_CHOICE = {deviceId: "", name: "Phone microphone", kind: "phone"};
// MediaRecorder hands over a chunk each TIMESLICE ms; a hidden page may get
// several at once, seconds apart, which is not a failure.
const TIMESLICE = 1000;

export const savedMic = () => localStorage.getItem(MIC_KEY) ?? "";

export function saveMic(deviceId) {
  if (deviceId) localStorage.setItem(MIC_KEY, deviceId);
  else localStorage.removeItem(MIC_KEY);
}

/** The audio inputs. Their labels are empty until the microphone
 *  permission is granted; LABELLED asks for it first when they are. */
export async function inputs({labelled = false} = {}) {
  const list = async () => (await navigator.mediaDevices.enumerateDevices())
    .filter((device) => device.kind === "audioinput");
  let mics = await list();
  if (labelled && mics.some((mic) => !mic.label)) {
    const stream = await navigator.mediaDevices.getUserMedia({audio: {echoCancellation: false}});
    stream.getTracks().forEach((track) => track.stop());
    mics = await list();
  }
  return mics;
}

/** The microphones offered besides PHONE_CHOICE, as {deviceId, name,
 *  kind}, one per name, from the audio INPUTS. */
export function choices(inputs) {
  const offered = new Map();
  for (const {deviceId, label} of inputs) {
    if (!deviceId || !label) continue;
    const key = label.toLowerCase();
    const route = key in ROUTES ? ROUTES[key] : {name: label, kind: "other"};
    if (!route || route.kind === "phone" || offered.has(route.name)) continue;
    offered.set(route.name, {deviceId, ...route});
  }
  return [...offered.values()];
}

/** The choice in use among the INPUTS: the saved one while it is offered,
 *  else PHONE_CHOICE. */
export function chosenMic(inputs) {
  const saved = savedMic();
  return choices(inputs).find((choice) => saved && choice.deviceId === saved) ?? PHONE_CHOICE;
}

/** The getUserMedia audio constraints for dictation. */
export async function micConstraints() {
  const constraints = {channelCount: 1, echoCancellation: false, noiseSuppression: true,
                       autoGainControl: true};
  const mics = await inputs({labelled: true});
  const choice = chosenMic(mics);
  const chosen = choice.deviceId ? choice : mics.find((mic) => PHONE_MIC.test(mic.label));
  if (chosen) constraints.deviceId = {exact: chosen.deviceId};
  return constraints;
}

// The screen wake lock is dropped whenever the page is hidden and not given
// back, so a recording asks for it again each time the page is visible.
class ScreenLock {
  sentinel = null;

  async hold() {
    if (!("wakeLock" in navigator) || document.visibilityState !== "visible") return;
    const previous = this.sentinel;
    try {
      this.sentinel = await navigator.wakeLock.request("screen");
    } catch {
      return;
    }
    if (previous && !previous.released) await previous.release().catch(() => {});
  }

  async release() {
    const sentinel = this.sentinel;
    this.sentinel = null;
    if (sentinel && !sentinel.released) await sentinel.release().catch(() => {});
  }
}

// The meter's audio context, made once and suspended while no recording
// runs: made as a recording starts, it would hold that task up for longer
// than a frame on a phone.
let meterAudio = null;

const makeMeterAudio = () => {
  if (meterAudio === null || meterAudio.state === "closed") {
    meterAudio = new AudioContext();
    meterAudio.suspend().catch(() => {});
  }
  return meterAudio;
};

/** Makes the meter's audio context ahead of the first recording, in a task
 *  of its own once the page is idle. */
export function prepareMeter() {
  if (typeof AudioContext === "undefined" || typeof MediaRecorder === "undefined") return;
  const make = () => {
    try {
      makeMeterAudio();
    } catch {
      // The meter makes it when a recording starts, or does without.
    }
  };
  if (typeof requestIdleCallback === "function") requestIdleCallback(make);
  else setTimeout(make);
}

/** One voice capture, its chunks written to the queue as they arrive, for
 *  a voice note of its own or a part of the draft. */
export class Recording {
  #recorder;
  #stream;
  #audio = null;
  #source = null;
  #analyser = null;
  #samples = null;
  #writes = Promise.resolve();
  #seq = 0;
  #started = 0;
  #screen = new ScreenLock();
  #unlock = null;
  #onVisible = () => {
    if (document.visibilityState === "visible") this.#screen.hold();
  };

  constructor(id) {
    this.id = id;
  }

  /** Starts recording {id, hint, created} at BITRATE: a voice note, or
   *  with INTO "draft" a part of the note being composed. */
  static async start({id, hint, created, bitrate, into = null}) {
    const recording = new Recording(id);
    const stream = await navigator.mediaDevices.getUserMedia({audio: await micConstraints()});
    try {
      await recording.#begin(stream, {id, hint, created, bitrate, into});
    } catch (error) {
      stream.getTracks().forEach((track) => track.stop());
      await recording.#release();
      await remove(id).catch(() => {});
      throw error;
    }
    return recording;
  }

  async #begin(stream, {id, hint, created, bitrate, into}) {
    this.#stream = stream;
    await beginVoice({id, hint, created, into});
    // Held until the entry is finished, so recover() leaves it alone.
    await new Promise((held) => {
      navigator.locks.request(recordingLock(id), () => {
        held();
        return new Promise((unlock) => { this.#unlock = unlock; });
      });
    });
    this.#recorder = new MediaRecorder(stream, {mimeType: VOICE_TYPE, audioBitsPerSecond: bitrate});
    this.#recorder.addEventListener("dataavailable", ({data}) => {
      if (data.size === 0) return;
      const seq = this.#seq++;
      this.#writes = this.#writes.then(() => addChunk(id, seq, data));
    });
    this.#recorder.start(TIMESLICE);
    this.#started = performance.now();
    // The meter's audio graph is set up in a task of its own: with the
    // recorder's, in one, it would hold a frame up.
    await new Promise((next) => setTimeout(next));
    if (this.#recorder.state !== "inactive") this.#meter(stream);
    document.addEventListener("visibilitychange", this.#onVisible);
    await this.#screen.hold();
  }

  #meter(stream) {
    try {
      this.#audio = makeMeterAudio();
      this.#analyser = this.#audio.createAnalyser();
      this.#analyser.fftSize = 2048;
      this.#samples = new Float32Array(this.#analyser.fftSize);
      this.#source = this.#audio.createMediaStreamSource(stream);
      this.#source.connect(this.#analyser);
      this.#audio.resume().catch(() => {});
    } catch {
      this.#analyser = null;
    }
  }

  get bitrate() {
    return this.#recorder.audioBitsPerSecond;
  }

  /** Milliseconds since recording started, in real time. */
  elapsed() {
    return performance.now() - this.#started;
  }

  /** The input level now, the RMS of the last analyser frame, 0 to 1. */
  level() {
    if (!this.#analyser) return 0;
    this.#analyser.getFloatTimeDomainData(this.#samples);
    // Indexed, as an iterator would allocate for each sample, every frame.
    const samples = this.#samples;
    let sum = 0;
    for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
    return Math.sqrt(sum / samples.length);
  }

  /** Stops recording and resolves to the finished queue entry or draft
   *  part, or null when nothing was recorded; INTO "draft" makes a voice
   *  note begun on its own a part of the draft instead. */
  async stop(into = null) {
    const duration = Math.round(this.elapsed() / 1000);
    await this.#end();
    try {
      await this.#writes;
      return await finish(this.id, duration, into);
    } finally {
      await this.#release();
    }
  }

  /** Stops recording and keeps nothing of it: its chunks, and its queue
   *  entry or draft part, are deleted. */
  async cancel() {
    await this.#end();
    try {
      await this.#writes;
      await remove(this.id);
    } finally {
      await this.#release();
    }
  }

  async #end() {
    // A recorder whose input went away has stopped on its own.
    if (this.#recorder.state !== "inactive") {
      const stopped = new Promise((resolve) => {
        this.#recorder.addEventListener("stop", resolve, {once: true});
      });
      this.#recorder.stop();
      await stopped;
    }
    this.#stream.getTracks().forEach((track) => track.stop());
    document.removeEventListener("visibilitychange", this.#onVisible);
    this.#source?.disconnect();
    await this.#audio?.suspend().catch(() => {});
    await this.#screen.release();
  }

  async #release() {
    this.#unlock?.();
    this.#unlock = null;
  }
}
