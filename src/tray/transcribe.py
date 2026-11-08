"""Transcription: run the transcriber on an item's audio and fill its body.

One attempt per item at a time, held by a non-blocking flock on
audio/<ID>.transcribe.lock. A transcript fills only an empty body. A failure
marks the transcript failed and schedules a retry by backoff, except an
invalid request (exit 2), which is permanent.
"""

import fcntl
import json
import os
import signal
import subprocess
import sys
import threading
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from .item import check_id, iso_time, parse_iso_time
from .store import utc_now

TIMEOUT = 30 * 60
BACKOFF = (60, 5 * 60, 30 * 60, 2 * 3600)
BACKOFF_LATER = 6 * 3600
INVALID_REQUEST = 2
PARAGRAPH_GAP = 2.0
STDERR_TAIL = 4096
RESCAN = 5 * 60


def backoff(attempts):
    """Seconds to wait before the next try, after this many failed attempts."""
    return BACKOFF[attempts - 1] if attempts <= len(BACKOFF) else BACKOFF_LATER


def is_number(value):
    return isinstance(value, int | float) and not isinstance(value, bool)


def transcript_text(lines):
    """The body built from segments.jsonl lines: the stripped texts of the
    utterance records in order, joined by single spaces, with a paragraph
    break where the silence between two utterances exceeds PARAGRAPH_GAP
    seconds. Records of other kinds are skipped."""
    paragraphs, words, previous_end = [], [], None
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError as error:
            raise ValueError(f"segments.jsonl line {number}: {error}") from None
        if not isinstance(record, dict) or record.get("kind") != "utterance":
            continue
        text, start, end = record.get("text"), record.get("start"), record.get("end")
        if not (isinstance(text, str) and is_number(start) and is_number(end)):
            raise ValueError(
                f"segments.jsonl line {number}: an utterance needs text, start and end"
            )
        if not text.strip():
            continue
        if words and start - previous_end > PARAGRAPH_GAP:
            paragraphs.append(" ".join(words))
            words = []
        words.append(text.strip())
        previous_end = end
    if words:
        paragraphs.append(" ".join(words))
    return "\n\n".join(paragraphs) + "\n" if paragraphs else ""


def find_segments(stdout, output_dir):
    """segments.jsonl of the job whose transcript.md path the transcriber
    printed last, or else the newest one under output_dir."""
    lines = [line.strip() for line in stdout.splitlines() if line.strip()]
    if lines:
        printed = Path(lines[-1]).parent / "segments.jsonl"
        if printed.is_file():
            return printed
    found = sorted(output_dir.rglob("segments.jsonl"), key=lambda p: p.stat().st_mtime)
    if not found:
        raise ValueError("the transcriber wrote no segments.jsonl")
    return found[-1]


def is_due(item, retries, now):
    """Whether a scheduled pass takes the item: its transcript is pending, or
    failed with a retry time that has come."""
    if item.transcript == "pending":
        return True
    next_at = (retries.get(item.id) or {}).get("next_at")
    return (
        item.transcript == "failed"
        and next_at is not None
        and (parse_iso_time(next_at) <= now)
    )


@dataclass(frozen=True)
class Result:
    id: str
    outcome: str  # done, failed, skipped or cancelled
    exit: int | None = None

    def line(self):
        suffix = "" if self.exit is None else f" exit {self.exit}"
        return f"{self.id} {self.outcome}{suffix}"


class Transcriber:
    """Runs the transcriber program, one item per attempt."""

    def __init__(self, store, program, timeout=TIMEOUT, clock=utc_now):
        self.store = store
        self.program = program
        self.timeout = timeout
        self.clock = clock
        self._guard = threading.Lock()
        self._process = None
        self._cancelled = False

    def cancel(self):
        """Kill the running transcriber, if any, and make later attempts
        return cancelled without running. A cancelled attempt records nothing."""
        with self._guard:
            self._cancelled = True
            if self._process is not None:
                kill_group(self._process)

    def attempt(self, id, scheduled=False, force=False):
        """Transcribe one item. A scheduled attempt runs only when the item is
        due; an explicit one runs on a pending or failed item at once, and on
        a done item only with force. Another attempt holding the item's lock,
        or the item changing under it, gives skipped."""
        check_id(id)
        item = self.store.get(id)
        if not scheduled:
            self._check_explicit(item, force)
        fd = os.open(
            self.store.path("audio", f"{id}.transcribe.lock"),
            os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC,
            0o600,
        )
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return Result(id, "skipped")
            item = self.store.get(id)
            if scheduled:
                runnable = is_due(item, self.store.retries(), self.clock())
            else:
                runnable = item.transcript in ("pending", "failed") or (
                    force and item.transcript == "done"
                )
            if not runnable:
                return Result(id, "skipped")
            return self._run(id)
        finally:
            os.close(fd)

    def _check_explicit(self, item, force):
        if item.transcript == "none":
            raise ValueError(f"item {item.id} has no audio to transcribe")
        if item.transcript == "done" and not force:
            raise ValueError(
                f"item {item.id} is already transcribed; --force runs it again"
            )

    def _run(self, id):
        audio = self.store.path("audio", f"{id}.webm")
        if not audio.is_file():
            return self._fail(id, None, "the audio file is missing", retry=False)
        output = self.store.path("audio", f"{id}.transcript")
        output.mkdir(mode=0o700, exist_ok=True)
        argv = [self.program, str(audio), "--output-dir", str(output)]
        with self._guard:
            if self._cancelled:
                return Result(id, "cancelled")
            try:
                process = subprocess.Popen(
                    argv,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    start_new_session=True,
                )
            except OSError as error:
                reason = error.strerror or str(error)
                return self._fail(id, None, f"cannot run {self.program}: {reason}")
            self._process = process
        timed_out = False
        try:
            stdout, stderr = process.communicate(timeout=self.timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            kill_group(process)
            stdout, stderr = process.communicate()
        except BaseException:
            kill_group(process)
            process.wait()
            raise
        finally:
            with self._guard:
                self._process = None
        if self._cancelled:
            return Result(id, "cancelled")
        tail = stderr[-STDERR_TAIL:].decode("utf-8", "replace")
        if timed_out:
            reason = f"timed out after {self.timeout} s"
            return self._fail(id, None, f"{reason}\n{tail}" if tail else reason)
        code = process.returncode
        if code != 0:
            reason = tail or f"exit {code}"
            return self._fail(id, code, reason, retry=code != INVALID_REQUEST)
        try:
            segments = find_segments(stdout.decode("utf-8", "replace"), output)
            text = transcript_text(segments.read_text("utf-8").splitlines())
            self.store.set_transcript(id, text)
        except (OSError, ValueError) as error:
            return self._fail(id, code, str(error))
        return Result(id, "done", code)

    def _fail(self, id, code, error, retry=True):
        previous = self.store.retries().get(id) or {}
        attempts = previous.get("attempts", 0) + 1
        next_at = None
        if retry:
            next_at = iso_time(self.clock() + timedelta(seconds=backoff(attempts)))
        self.store.fail_transcript(
            id,
            {
                "attempts": attempts,
                "next_at": next_at,
                "last_exit": code,
                "last_error": error,
            },
        )
        return Result(id, "failed", code)


def kill_group(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def due_ids(store, now, on_error=None):
    retries = store.retries()
    return [item.id for item in store.scan(on_error) if is_due(item, retries, now)]


def log(message):
    print(f"tray: {message}", file=sys.stderr, flush=True)


class Worker:
    """The service's transcription thread. Each pass attempts every due item,
    one at a time; it then sleeps until woken, until the next retry time, or
    at most rescan seconds, so retries scheduled by `tray transcribe` in
    another process are taken too."""

    def __init__(self, transcriber, log=log, rescan=RESCAN):
        self.transcriber = transcriber
        self.log = log
        self.rescan = rescan
        self.condition = threading.Condition()
        self.woken = True
        self.stopping = False
        self.thread = threading.Thread(target=self._run, name="tray-transcribe")

    def start(self):
        self.thread.start()

    def wake(self):
        with self.condition:
            self.woken = True
            self.condition.notify()

    def stop(self, grace=10):
        """Stop after the running attempt, killing it once grace seconds pass."""
        with self.condition:
            self.stopping = True
            self.condition.notify()
        self.thread.join(grace)
        if self.thread.is_alive():
            self.transcriber.cancel()
            self.thread.join()

    def _run(self):
        delay = None
        while True:
            with self.condition:
                if not self.woken and not self.stopping:
                    self.condition.wait(delay)
                if self.stopping:
                    return
                self.woken = False
            delay = self._pass()

    def _pass(self):
        """Attempt every due item; return the seconds until the next pass."""
        store = self.transcriber.store
        try:
            for id in due_ids(store, self.transcriber.clock(), self.log):
                if self.stopping:
                    return 0
                result = self.transcriber.attempt(id, scheduled=True)
                self.log(f"transcribe {result.line()}")
            now = self.transcriber.clock()
            waits = [
                (parse_iso_time(entry["next_at"]) - now).total_seconds()
                for entry in store.retries().values()
                if entry.get("next_at")
            ]
            future = [wait for wait in waits if wait > 0]
            return min([*future, self.rescan])
        except (OSError, ValueError) as error:
            self.log(f"transcription pass failed: {error}")
            return self.rescan
