import json
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tray.store import Store
from tray.transcribe import Transcriber, Worker, transcript_text

ID = "20261108T120000Z-v01c"
NOW = datetime(2026, 11, 8, 12, 0, 0, tzinfo=UTC)
FIXTURE_TEXT = (
    "Remember to file the tray note. It goes to the arc journal.\n\n"
    "A second thought after a pause.\n"
)


def runs(stub):
    count = Path(f"{stub}.count")
    return len(count.read_text().splitlines()) if count.exists() else 0


def wait_for(condition, seconds=10):
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("timed out waiting")
        time.sleep(0.02)


def voice(store, id=ID):
    store.create("phone-voice", audio=b"\x1aE\xdf\xa3 webm " + id.encode(), id=id)


def transcriber(store, program, **kwargs):
    return Transcriber(store, str(program), clock=lambda: NOW, **kwargs)


def test_the_body_is_built_from_utterance_records(store, make_stub):
    """The body is the stripped utterance texts joined by spaces, with a new
    paragraph where the silence between utterances exceeds 2 s; the
    region-attribution record and transcript.md's markup are not read.
    Rejects reading transcript.md or ignoring the record kind."""
    voice(store)
    stub = make_stub()
    assert transcriber(store, stub).attempt(ID).line() == f"{ID} done exit 0"
    item = store.get(ID)
    assert (item.transcript, item.body) == ("done", FIXTURE_TEXT)
    assert store.retries() == {}
    job = store.path("audio", f"{ID}.transcript", "local")
    assert (next(job.iterdir()) / "transcript.md").is_file()


def test_without_a_printed_path_the_newest_segments_file_is_read(store, make_stub):
    """When the last stdout line names no job, the newest segments.jsonl under
    the output directory is read. Rejects failing a finished transcription."""
    voice(store)
    transcriber(store, make_stub(silent=True)).attempt(ID)
    assert store.get(ID).body == FIXTURE_TEXT


def test_transcript_text_edges():
    """Blank utterances are skipped, gaps of exactly 2 s stay in one
    paragraph, and no utterances give an empty body. Rejects spurious breaks."""
    rows = [
        {"kind": "utterance", "text": " a ", "start": 0, "end": 1},
        {"kind": "utterance", "text": "  ", "start": 1, "end": 9},
        {"kind": "utterance", "text": "b", "start": 3.0, "end": 4},
        {"kind": "coverage", "text": "not speech", "start": 4, "end": 5},
        {"kind": "utterance", "text": "c", "start": 6.01, "end": 7},
    ]
    assert transcript_text(json.dumps(row) for row in rows) == "a b\n\nc\n"
    assert transcript_text(['{"kind": "region-attribution"}', ""]) == ""
    with pytest.raises(ValueError, match="line 1"):
        transcript_text(['{"kind": "utterance", "text": "x"}'])


def test_an_empty_transcript_is_done_with_an_empty_body(store, tmp_path):
    """A job with no utterances still marks the transcript done. Rejects
    retrying silence forever."""
    voice(store)
    program = tmp_path / "silent-transcriber"
    program.write_text(
        "#!/bin/sh\n"
        'job="$3/local/job"; mkdir -p "$job"\n'
        'echo \'{"kind": "region-attribution"}\' > "$job/segments.jsonl"\n'
        'echo "$job/transcript.md"\n'
    )
    program.chmod(0o755)
    transcriber(store, program).attempt(ID)
    assert (store.get(ID).transcript, store.get(ID).body) == ("done", "")


def test_invalid_input_fails_for_good_and_other_failures_back_off(store, make_stub):
    """Exit 2 leaves failed with no next_at; exit 4 schedules 1 min, a second
    failure 5 min, and later ones climb to every 6 h. Rejects retrying
    invalid input forever and a flat schedule."""
    voice(store, "20261108T120000Z-0002")
    result = transcriber(store, make_stub(exit=2)).attempt("20261108T120000Z-0002")
    assert result.line() == "20261108T120000Z-0002 failed exit 2"
    assert store.get("20261108T120000Z-0002").transcript == "failed"
    entry = store.retries()["20261108T120000Z-0002"]
    assert (entry["attempts"], entry["next_at"], entry["last_exit"]) == (1, None, 2)
    assert "failing with exit 2" in entry["last_error"]

    voice(store)
    unavailable = transcriber(store, make_stub(exit=4))
    steps = []
    for _ in range(6):
        assert unavailable.attempt(ID).outcome == "failed"
        entry = store.retries()[ID]
        steps.append(datetime.fromisoformat(entry["next_at"]) - NOW)
    minutes = [int(step.total_seconds() // 60) for step in steps]
    assert minutes == [1, 5, 30, 120, 360, 360]
    assert (entry["attempts"], entry["last_exit"]) == (6, 4)
    assert store.get(ID).transcript == "failed"
    assert store.get(ID).body == ""


def test_a_missing_program_and_a_timeout_are_retried(store, make_stub, tmp_path):
    """A transcriber that is not installed, or that runs past the timeout,
    counts as a retryable failure. Rejects a crash or a permanent failure."""
    voice(store)
    missing = transcriber(store, tmp_path / "no-such-transcriber")
    assert missing.attempt(ID).line() == f"{ID} failed"
    entry = store.retries()[ID]
    assert entry["next_at"] is not None and entry["last_exit"] is None
    assert "cannot run" in entry["last_error"]

    slow = transcriber(store, make_stub(sleep=30), timeout=0.5)
    started = time.monotonic()
    assert slow.attempt(ID).outcome == "failed"
    assert time.monotonic() - started < 10
    entry = store.retries()[ID]
    assert entry["attempts"] == 2 and entry["last_error"].startswith("timed out")
    assert datetime.fromisoformat(entry["next_at"]) - NOW == timedelta(minutes=5)


def test_set_transcript_never_overwrites_a_non_empty_body(store):
    """set_transcript fills only an empty or whitespace body, marks the
    transcript done and leaves every other property alone. Rejects clobbering
    a person's edit."""
    voice(store)
    store.triage(ID, note="kept", now=NOW)
    path = store.item_path(ID)
    path.write_bytes(path.read_bytes() + b"typed by hand\n")
    before = store.get(ID)
    after = store.set_transcript(ID, "machine words\n")
    assert after.body == "typed by hand\n"
    assert after == type(before)(**{**vars(before), "transcript": "done"})

    other = "20261108T120000Z-0003"
    voice(store, other)
    path = store.item_path(other)
    path.write_bytes(path.read_bytes() + b"  \n\t\n")
    assert store.set_transcript(other, "machine words\n").body == "machine words\n"


def test_failed_then_done_removes_the_retry_entry(store, make_stub):
    """A success after a failure removes the item's retry entry and show
    --json's transcribe key turns null. Rejects stale retry state."""
    voice(store)
    transcriber(store, make_stub(exit=1, name="failing")).attempt(ID)
    described = store.describe(store.get(ID))["transcribe"]
    assert described["attempts"] == 1 and described["last_exit"] == 1
    assert list(described) == ["attempts", "next_at", "last_exit", "last_error"]
    transcriber(store, make_stub()).attempt(ID)
    assert store.retries() == {}
    assert store.describe(store.get(ID))["transcribe"] is None
    state = json.loads(store.path("state", "transcribe.json").read_text())
    assert state == {"schema": "tray-transcribe-state/1", "items": {}}


def test_the_worker_takes_pending_and_due_items_and_wakes(tmp_path, make_stub):
    """At start the worker attempts pending items and failed items whose
    next_at is due, not failed ones scheduled later; a wake makes it take new
    audio. Rejects a worker that waits for the next upload or ignores the
    schedule."""
    store = Store(tmp_path / "data")
    stub = make_stub()
    clock = [NOW]
    for id in ("20261108T120000Z-0001", "20261108T120000Z-0002", ID):
        voice(store, id)
    early = Transcriber(store, str(make_stub(exit=4, name="down")), clock=lambda: NOW)
    early.attempt("20261108T120000Z-0002")
    early.attempt(ID)
    early.attempt(ID)  # next_at is NOW + 5 min
    clock[0] = NOW + timedelta(minutes=2)
    worker = Worker(
        Transcriber(store, str(stub), clock=lambda: clock[0]), log=lambda _: None
    )
    worker.start()
    try:
        wait_for(lambda: runs(stub) == 2)
        wait_for(lambda: store.get("20261108T120000Z-0002").transcript == "done")
        assert store.get("20261108T120000Z-0001").transcript == "done"
        assert store.get(ID).transcript == "failed"
        voice(store, "20261108T120000Z-0004")
        worker.wake()
        wait_for(lambda: store.get("20261108T120000Z-0004").transcript == "done")
        assert runs(stub) == 3
    finally:
        worker.stop()
    assert not worker.thread.is_alive()


def test_the_worker_takes_a_retry_scheduled_elsewhere(tmp_path, make_stub):
    """A retry that tray transcribe scheduled in another process while the
    worker was idle is taken once due, without a wake. Rejects a worker that
    sleeps until the next upload."""
    store = Store(tmp_path / "data")
    voice(store)
    transcriber(store, make_stub(exit=2, name="invalid")).attempt(ID)
    stub = make_stub()
    clock = [NOW]
    worker = Worker(
        Transcriber(store, str(stub), clock=lambda: clock[0]),
        log=lambda _: None,
        rescan=0.1,
    )
    worker.start()
    try:
        time.sleep(0.3)
        transcriber(store, make_stub(exit=4, name="down")).attempt(ID)
        next_at = datetime.fromisoformat(store.retries()[ID]["next_at"])
        time.sleep(0.3)
        assert store.get(ID).transcript == "failed" and runs(stub) == 0
        clock[0] = next_at
        wait_for(lambda: store.get(ID).transcript == "done")
    finally:
        worker.stop()
    assert runs(stub) == 1


def test_stopping_the_worker_kills_a_run_past_the_grace(tmp_path, make_stub):
    """stop() waits the grace period, then kills the running transcriber and
    records nothing, so the item is attempted again on the next start.
    Rejects a stop that hangs on a stuck transcriber."""
    store = Store(tmp_path / "data")
    stub = make_stub(sleep=60)
    voice(store)
    worker = Worker(Transcriber(store, str(stub)), log=lambda _: None)
    worker.start()
    wait_for(lambda: runs(stub) == 1)
    started = time.monotonic()
    worker.stop(grace=0.5)
    assert time.monotonic() - started < 10
    assert store.get(ID).transcript == "pending" and store.retries() == {}


def test_the_worker_and_the_cli_racing_run_the_transcriber_once(
    tmp_path, make_stub, env, tray
):
    """While the worker transcribes an item, tray transcribe ID skips it, and
    while the CLI transcribes one, a worker attempt skips it; each item is run
    once. Rejects a missing per-item lock."""
    stub = make_stub(sleep=1.5)
    config = tmp_path / "config" / "tray" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(f"transcriber = {json.dumps(str(stub))}\n")
    store = Store(tmp_path / "ai" / "tray")
    voice(store)

    worker = Worker(Transcriber(store, str(stub)), log=lambda _: None)
    worker.start()
    try:
        wait_for(lambda: runs(stub) == 1)
        assert tray("transcribe", ID).stdout == f"{ID} skipped\n"
        wait_for(lambda: store.get(ID).transcript == "done")
    finally:
        worker.stop()
    refused = tray("transcribe", ID, check=False)
    assert refused.returncode == 1 and "--force" in refused.stderr
    assert runs(stub) == 1

    other = "20261108T120000Z-0005"
    voice(store, other)
    cli = subprocess.Popen(
        [sys.executable, "-m", "tray", "transcribe", other],
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        wait_for(lambda: runs(stub) == 2)
        assert Transcriber(store, str(stub)).attempt(other, scheduled=True).outcome == (
            "skipped"
        )
    finally:
        stdout, _ = cli.communicate(timeout=30)
    assert stdout == f"{other} done exit 0\n"
    assert runs(stub) == 2


def test_tray_transcribe_without_an_id_takes_due_items(tmp_path, make_stub, tray):
    """tray transcribe attempts every pending item and prints one line each;
    a done item needs --force, and a text item is refused. Rejects a CLI that
    reruns finished work unasked."""
    stub = make_stub()
    config = tmp_path / "config" / "tray" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(f"transcriber = {json.dumps(str(stub))}\n")
    store = Store(tmp_path / "ai" / "tray")
    voice(store)
    voice(store, "20261108T120000Z-0006")
    store.create("cli", body_text="typed", id="20261108T120000Z-0007")
    assert tray("transcribe").stdout == (
        f"20261108T120000Z-0006 done exit 0\n{ID} done exit 0\n"
    )
    assert tray("transcribe", "--json") == {
        "schema": "tray-transcribe/1",
        "results": [],
    }
    forced = tray("transcribe", ID, "--force", "--json")["results"]
    assert forced == [{"id": ID, "outcome": "done", "exit": 0}]
    assert runs(stub) == 3
    typed = tray("transcribe", "20261108T120000Z-0007", check=False)
    assert typed.returncode == 1 and "no audio" in typed.stderr
