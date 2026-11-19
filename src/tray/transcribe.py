"""Transcription: run the transcriber on a recording and write its transcript.

A job is one recording, named by its blob, whichever notes hold it, so the
same recording is transcribed once. One attempt per recording runs at a time,
held by a non-blocking flock on state/<hex>.lock. The transcript is written
beside the recording and never into a note's body. A failure marks the
recording's parts failed and schedules a retry by backoff, except an invalid
request (exit 2), which is permanent.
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

from .item import check_body, iso_time, parse_iso_time
from .store import HEX, utc_now

TIMEOUT = 30 * 60
BACKOFF = (60, 5 * 60, 30 * 60, 2 * 3600)
BACKOFF_LATER = 6 * 3600
INVALID_REQUEST = 2
RESULT_SCHEMA = "ai-transcribe-result/1"
RESULT_EXITS = {
    "succeeded": 0,
    "failed": 1,
    "refused": INVALID_REQUEST,
    "partial": 3,
    "unavailable": 4,
    "cancelled": 130,
}
PARAGRAPH_GAP = 2.0
STDERR_TAIL = 4096
RESCAN = 5 * 60


def backoff(attempts):
    """Seconds to wait before the next try, after this many failed attempts."""
    return BACKOFF[attempts - 1] if attempts <= len(BACKOFF) else BACKOFF_LATER


def nonnegative_number(value):
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and 0 <= value <= sys.float_info.max
    )


def transcript_text(utterances):
    """Join utterances, breaking paragraphs at measured silences over 2 s."""
    paragraphs, words, previous_end = [], [], None
    for text, start, end in utterances:
        if not text.strip():
            continue
        if (
            words
            and previous_end is not None
            and start is not None
            and start - previous_end > PARAGRAPH_GAP
        ):
            paragraphs.append(" ".join(words))
            words = []
        words.append(text.strip())
        previous_end = end
    if words:
        paragraphs.append(" ".join(words))
    return "\n\n".join(paragraphs) + "\n" if paragraphs else ""


def read_result(stdout):
    """Read the run envelope without retaining stdout in parse errors."""
    try:
        result = json.loads(stdout.decode("utf-8"))
    except (ValueError, RecursionError):
        raise ValueError("the transcriber returned no valid JSON result") from None
    if (
        not isinstance(result, dict)
        or result.get("schema") != RESULT_SCHEMA
        or result.get("operation") != "run"
    ):
        raise ValueError(f"the transcriber did not return a {RESULT_SCHEMA} run")
    status = result.get("status")
    if not isinstance(status, str) or status not in RESULT_EXITS:
        raise ValueError("the transcriber returned an invalid run status")
    return result


def read_transcript(result):
    """Read a complete projection and its observed attribution and cost."""
    text = result.get("text")
    segments = result.get("segments")
    if text is not None and not isinstance(text, str):
        raise ValueError("the transcriber returned invalid text")
    if segments is not None and not isinstance(segments, list):
        raise ValueError("the transcriber returned invalid segments")
    if text is None and segments is None:
        raise ValueError("the transcriber returned no text or segments")

    utterances = []
    for segment in segments or ():
        if not isinstance(segment, dict):
            raise TypeError("the transcriber returned an invalid segment")
        words = segment.get("text")
        if not isinstance(words, str):
            raise TypeError("the transcriber returned a segment without text")
        start, end = segment.get("start"), segment.get("end")
        untimed = start is None and end is None
        if not untimed and not (
            nonnegative_number(start) and nonnegative_number(end) and start <= end
        ):
            raise ValueError("the transcriber returned invalid segment bounds")
        utterances.append((words, start, end))

    timed = any(words.strip() and start is not None for words, start, _ in utterances)
    joined = transcript_text(utterances)
    if text is not None and (not timed or not joined):
        text = text.strip()
        joined = text + "\n" if text else joined

    account = {key: result.get(key) for key in ("route", "reported_model")}
    if any(
        value is not None
        and (not isinstance(value, str) or not value.strip() or not value.isprintable())
        for value in account.values()
    ):
        raise ValueError("the transcriber returned invalid route or model attribution")
    cost = result.get("cost")
    if cost is not None and not isinstance(cost, dict):
        raise ValueError("the transcriber returned an invalid cost")
    account["cost"] = {
        key: (cost or {}).get(key) for key in ("estimated_usd", "reported_usd")
    }
    if any(
        value is not None and not nonnegative_number(value)
        for value in account["cost"].values()
    ):
        raise ValueError("the transcriber returned an invalid USD amount")
    return joined, account


def is_due(state, entry, now):
    """Whether a scheduled pass takes a recording: a part holding it is
    pending, or failed with a retry time that has come."""
    if state == "pending":
        return True
    next_at = (entry or {}).get("next_at")
    return state == "failed" and next_at is not None and parse_iso_time(next_at) <= now


def recordings(items):
    """The audio parts' blobs of items, each once, in order, with the
    transcript state their parts give it: pending when any part is."""
    found = {}
    for item in items:
        for part in item.parts:
            if part.kind == "audio" and found.get(part.hex) != "pending":
                found[part.hex] = part.transcript
    return found


@dataclass(frozen=True)
class Result:
    blob: str  # the hex digest
    outcome: str  # done, failed, skipped or cancelled
    exit: int | None = None

    def line(self):
        suffix = "" if self.exit is None else f" exit {self.exit}"
        return f"sha256:{self.blob} {self.outcome}{suffix}"

    def row(self):
        return {
            "blob": f"sha256:{self.blob}",
            "outcome": self.outcome,
            "exit": self.exit,
        }


class Transcriber:
    """Runs the transcriber program, one recording per attempt."""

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

    def attempt(self, hex, scheduled=False, force=False):
        """Transcribe one recording. A scheduled attempt runs only when it is
        due; an explicit one runs on a pending or failed recording at once,
        and on a done one only with force. Another attempt holding the
        recording's lock gives skipped."""
        if not HEX.fullmatch(hex):
            raise ValueError(f"invalid blob digest {hex!r}")
        with self.store.locked():
            pass
        fd = os.open(
            self.store.path("state", f"{hex}.lock"),
            os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC,
            0o600,
        )
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return Result(hex, "skipped")
            state = self.store.transcript_state(hex)
            if scheduled:
                runnable = is_due(state, self.store.retry(hex), self.clock())
            else:
                runnable = state in ("pending", "failed") or force
            if not runnable:
                return Result(hex, "skipped")
            return self._run(hex)
        finally:
            os.close(fd)

    def _run(self, hex):
        audio = self.store.blob_path(hex)
        if audio is None:
            return self._fail(hex, None, "the recording is missing", retry=False)
        argv = [
            self.program,
            "run",
            str(audio),
            "--setup",
            "notes",
            "--caller-tag",
            "tray",
            "--json",
        ]
        with self._guard:
            if self._cancelled:
                return Result(hex, "cancelled")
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
                return self._fail(hex, None, f"cannot run {self.program}: {reason}")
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
            return Result(hex, "cancelled")
        tail = stderr[-STDERR_TAIL:].decode("utf-8", "replace")
        if timed_out:
            reason = f"timed out after {self.timeout} s"
            return self._fail(hex, None, f"{reason}\n{tail}" if tail else reason)
        code = process.returncode
        try:
            result = read_result(stdout)
            status = result["status"]
            if code != RESULT_EXITS[status]:
                raise ValueError(
                    f"transcriber status {status} does not match exit {code}"
                )
            if status != "succeeded":
                raise ValueError(f"transcriber status {status} (exit {code})")
            if result.get("partial", False) is not False:
                raise ValueError("the transcriber returned a partial or invalid result")
            text, account = read_transcript(result)
            check_body(text)
        except (TypeError, ValueError) as error:
            reason = f"{error}\n{tail}" if tail else str(error)
            return self._fail(hex, code, reason, retry=code != INVALID_REQUEST)
        self.store.set_transcript(hex, text, account=account)
        return Result(hex, "done", code)

    def _fail(self, hex, code, error, retry=True):
        previous = self.store.retry(hex) or {}
        attempts = previous.get("attempts", 0) + 1
        next_at = None
        if retry:
            next_at = iso_time(self.clock() + timedelta(seconds=backoff(attempts)))
        self.store.fail_transcript(
            hex,
            {
                "attempts": attempts,
                "next_at": next_at,
                "last_exit": code,
                "last_error": error[-STDERR_TAIL:],
            },
        )
        return Result(hex, "failed", code)


def kill_group(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def due_blobs(store, now, on_error=None):
    """The recordings a scheduled pass takes, in the order of their notes."""
    retries = store.retries()
    return [
        hex
        for hex, state in recordings(store.scan(on_error)).items()
        if is_due(state, retries.get(hex), now)
    ]


def log(message):
    print(f"tray: {message}", file=sys.stderr, flush=True)


class Worker:
    """The service's transcription thread. Each pass attempts every due
    recording,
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
        """Attempt every due recording; return the seconds until the next
        pass."""
        store = self.transcriber.store
        try:
            for hex in due_blobs(store, self.transcriber.clock(), self.log):
                if self.stopping:
                    return 0
                result = self.transcriber.attempt(hex, scheduled=True)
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
