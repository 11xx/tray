import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from notes import digest, note

from tray.config import load
from tray.store import Store
from tray.transcribe import Transcriber, Worker, read_transcript

ID = "20261108T120000Z-v01c"
NOW = datetime(2026, 11, 8, 12, 0, 0, tzinfo=UTC)
FIXTURE_TEXT = (
    "Remember to file the tray note. It goes to the arc journal.\n\n"
    "A second thought after a pause.\n"
)


ACCOUNT = {
    "route": "fixture:script",
    "reported_model": None,
    "cost": {"estimated_usd": 0, "reported_usd": 0},
}


def envelope(**fields):
    return json.dumps(
        {
            "schema": "ai-transcribe-result/1",
            "operation": "run",
            "status": "succeeded",
            **fields,
        }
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


def recording(id):
    return b"\x1aE\xdf\xa3 webm " + id.encode()


def blob(id=ID):
    """The hex digest of the recording voice(store, id) stores."""
    return digest(recording(id))


def voice(store, id=ID, text=""):
    note(store, text, audio=[recording(id)], source="phone", id=id)


def transcript(store, id=ID):
    return store.get(id).parts[0].transcript


def transcriber(store, program, **kwargs):
    return Transcriber(store, str(program), clock=lambda: NOW, **kwargs)


def test_the_transcript_is_built_from_the_structured_notes_result(store, real_notes):
    """The configured program receives the notes argv. Timed segment text
    retains pauses over 2 s. Rejects the export protocol and flat prose."""
    real_notes.voice(store)
    assert real_notes.cli(store) == f"sha256:{real_notes.blob()} done exit 0"
    assert transcript(store) == "done"
    assert store.transcript_text(real_notes.blob()) == FIXTURE_TEXT
    assert store.retries() == {}
    assert not store.path("transcripts", real_notes.blob()).exists()


def test_a_transcript_never_touches_the_body(store, real_notes, tray, tmp_path):
    """A note's typed text keeps its exact bytes when its recording's
    transcript lands, while the transcript shows in tray show, both plain and
    --json, as the part's transcript_text and as the first line of a note
    with no text. Rejects a transcript written into the body, or one the
    reads never show."""
    store = Store(tmp_path / "ai" / "tray")
    real_notes.voice(store, text="  my own words\r\nkept as typed\n\n")
    other = "20261108T120000Z-0009"
    real_notes.voice(store, other)
    before = store.item_path(ID).read_bytes()
    stub = real_notes.program
    for id in (ID, other):
        transcriber(store, stub).attempt(real_notes.blob(id))
    after = store.item_path(ID).read_bytes()
    assert after.split(b"\n---\n", 1)[1] == before.split(b"\n---\n", 1)[1]
    assert store.get(ID).body == "  my own words\r\nkept as typed\n\n"
    shown = tray("show", ID, "--json")
    assert shown["text"] == "  my own words\r\nkept as typed\n\n"
    assert shown["first_line"] == "my own words"
    assert shown["parts"][0]["transcript_text"] == FIXTURE_TEXT
    assert shown["parts"][0]["transcript_account"] == ACCOUNT
    assert tray("show", other, "--json")["first_line"] == FIXTURE_TEXT.split("\n")[0]
    plain = tray("show", ID).stdout
    assert plain.startswith(after.decode().replace("\r\n", "\n"))
    assert "transcript done" in plain
    assert "  Remember to file the tray note. It goes to the arc journal." in plain
    assert "voice           Remember to file the tray note." in tray("list").stdout


def test_two_notes_holding_one_recording_share_its_transcript(
    store, real_notes, monkeypatch
):
    """The same recording in two notes is transcribed once: one run, one
    transcript, and both notes' parts done; a third note holding it later is
    done at once. Rejects transcribing per note."""
    data = real_notes.recording(ID)
    note(store, "first", audio=[data], id=ID)
    note(store, "second", audio=[data], id="20261108T120000Z-0002")
    monkeypatch.setenv(
        "PATH", str(real_notes.program.parent) + os.pathsep + os.environ["PATH"]
    )
    worker = transcriber(store, load()["transcriber"])
    assert [
        worker.attempt(real_notes.blob(), scheduled=True).outcome for _ in range(2)
    ] == [
        "done",
        "skipped",
    ]
    (receipt,) = real_notes.calls()
    assert receipt["caller_tag"] == "tray" and receipt["setup"] == "notes"
    assert receipt["cloud_posts"] == 0 and receipt["route"] == "fixture:script"
    assert {transcript(store, id) for id in (ID, "20261108T120000Z-0002")} == {"done"}
    note(store, "third", audio=[data], id="20261108T120000Z-0003")
    assert transcript(store, "20261108T120000Z-0003") == "done"
    reopened = Store(store.root)
    for id in (ID, "20261108T120000Z-0002", "20261108T120000Z-0003"):
        part = reopened.describe(reopened.get(id), local=False)["parts"][0]
        assert part["transcript_text"] == FIXTURE_TEXT
        assert part["transcript_account"] == ACCOUNT
    assert [path.name for path in store.path("transcripts").iterdir()] == [
        f"{real_notes.blob()}.json"
    ]


def test_transcript_text_edges():
    """A gap of exactly 2 s stays within a paragraph and blank segments do
    not affect gap detection. Untimed speech does not imply a measured gap."""
    segments = [
        {"text": " a ", "start": 0, "end": 1},
        {"text": "  ", "start": 1, "end": 9},
        {"text": "b", "start": 3.0, "end": 4},
        {"text": "c", "start": 6.01, "end": 7},
        {"text": "d", "start": None, "end": None},
        {"text": "e", "start": 100, "end": 101},
    ]
    assert read_transcript({"segments": segments})[0] == "a b\n\nc d e\n"


@pytest.mark.parametrize(
    ("reading", "expected"),
    [
        ([{"text": "Untimed."}], "Untimed.\n"),
        ([], ""),
    ],
)
def test_untimed_and_empty_transcripts_are_done(store, real_notes, reading, expected):
    """A valid reading can have no timing or no utterances. Rejects retrying
    silence or requiring timestamps from a text-only route."""
    real_notes.voice(store)
    real_notes.reading(reading)
    assert (
        transcriber(store, real_notes.program).attempt(real_notes.blob()).outcome
        == "done"
    )
    assert (transcript(store), store.transcript_text(real_notes.blob())) == (
        "done",
        expected,
    )


@pytest.mark.parametrize(
    ("stdout", "exit", "reason"),
    [
        ("", 0, "no valid JSON"),
        ("private input" * 500, 0, "no valid JSON"),
        (envelope(schema="unknown", text="private input"), 0, "did not return"),
        (envelope(operation="plan", text="private input"), 0, "did not return"),
        (envelope(), 0, "no text or segments"),
        (
            envelope(segments=[{"text": "private input", "start": 1}]),
            0,
            "segment bounds",
        ),
        (
            envelope(text="private input", cost={"reported_usd": True}),
            0,
            "invalid USD amount",
        ),
        (envelope(status="refused", text="private input"), 0, "does not match"),
        (envelope(text="private input"), 1, "does not match"),
        (envelope(status="partial", text="private input"), 3, "partial (exit 3)"),
        (
            envelope(status="cancelled", text="private input"),
            130,
            "cancelled (exit 130)",
        ),
    ],
)
def test_invalid_or_incomplete_results_do_not_publish(
    store, make_stub, stdout, exit, reason
):
    """Only a complete exit-zero run can publish. Rejects accepting partial
    speech or a mismatched exit, and copying stdout into the retry entry."""
    voice(store)
    job = transcriber(store, make_stub(exit=exit, stdout=stdout))
    assert job.attempt(blob()).outcome == "failed"
    assert store.transcript_text(blob()) is None and transcript(store) == "failed"
    retry = store.retry(blob())
    assert retry["last_exit"] == exit and retry["next_at"] is not None
    assert reason in retry["last_error"]
    assert "private input" not in retry["last_error"]


def test_invalid_input_fails_for_good_and_other_failures_back_off(store, make_stub):
    """Exit 2 leaves failed with no next_at; exit 4 schedules 1 min, a second
    failure 5 min, and later ones climb to every 6 h. Rejects retrying
    invalid input forever and a flat schedule."""
    invalid = "20261108T120000Z-0002"
    voice(store, invalid)
    result = transcriber(store, make_stub(exit=2)).attempt(blob(invalid))
    assert result.line() == f"sha256:{blob(invalid)} failed exit 2"
    assert transcript(store, invalid) == "failed"
    entry = store.retries()[blob(invalid)]
    assert (entry["attempts"], entry["next_at"], entry["last_exit"]) == (1, None, 2)
    assert "failing with exit 2" in entry["last_error"]

    voice(store)
    unavailable = transcriber(store, make_stub(exit=4))
    steps = []
    for _ in range(6):
        assert unavailable.attempt(blob()).outcome == "failed"
        entry = store.retries()[blob()]
        steps.append(datetime.fromisoformat(entry["next_at"]) - NOW)
    minutes = [int(step.total_seconds() // 60) for step in steps]
    assert minutes == [1, 5, 30, 120, 360, 360]
    assert (entry["attempts"], entry["last_exit"]) == (6, 4)
    assert transcript(store) == "failed"
    assert store.transcript_text(blob()) is None


def test_failed_then_done_removes_the_retry_entry(store, make_stub, real_notes):
    """A success after a failure removes the recording's retry entry and the
    part's transcribe key turns null. Rejects stale retry state."""
    real_notes.voice(store)
    transcriber(store, make_stub(exit=1, name="failing")).attempt(real_notes.blob())
    described = store.describe(store.get(ID))["parts"][0]["transcribe"]
    assert described["attempts"] == 1 and described["last_exit"] == 1
    assert list(described) == ["attempts", "next_at", "last_exit", "last_error"]
    state = json.loads(store.path("state", f"{real_notes.blob()}.json").read_text())
    assert state["schema"] == "tray-transcribe-state/2"
    transcriber(store, real_notes.program).attempt(real_notes.blob())
    assert store.retries() == {}
    assert store.describe(store.get(ID))["parts"][0]["transcribe"] is None
    assert not store.path("state", f"{real_notes.blob()}.json").exists()


def test_the_worker_takes_pending_and_due_items_and_wakes(
    tmp_path, make_stub, real_notes
):
    """At start the worker attempts pending items and failed items whose
    next_at is due, not failed ones scheduled later; a wake makes it take new
    audio. Rejects a worker that waits for the next upload or ignores the
    schedule."""
    store = Store(tmp_path / "data")
    stub = real_notes.program
    clock = [NOW]
    for id in ("20261108T120000Z-0001", "20261108T120000Z-0002", ID):
        real_notes.voice(store, id)
    early = Transcriber(store, str(make_stub(exit=4, name="down")), clock=lambda: NOW)
    early.attempt(real_notes.blob("20261108T120000Z-0002"))
    early.attempt(real_notes.blob())
    early.attempt(real_notes.blob())  # next_at is NOW + 5 min
    clock[0] = NOW + timedelta(minutes=2)
    worker = Worker(
        Transcriber(store, str(stub), clock=lambda: clock[0]), log=lambda _: None
    )
    worker.start()
    try:
        wait_for(lambda: len(real_notes.calls()) == 2)
        wait_for(lambda: transcript(store, "20261108T120000Z-0002") == "done")
        assert transcript(store, "20261108T120000Z-0001") == "done"
        assert transcript(store) == "failed"
        real_notes.voice(store, "20261108T120000Z-0004")
        worker.wake()
        wait_for(lambda: transcript(store, "20261108T120000Z-0004") == "done")
        assert len(real_notes.calls()) == 3
    finally:
        worker.stop()
    assert not worker.thread.is_alive()


def test_replacing_a_legacy_transcript_keeps_the_previous_account_until_success(
    store, make_stub, real_notes
):
    """A forced failure leaves the saved text and account together. Its
    retry replaces both for all notes, including when legacy exports exist."""
    real_notes.voice(store, text="Keep my words")
    export = store.path("transcripts", real_notes.blob())
    export.mkdir()
    (export / "segments.jsonl").write_text('{"kind":"utterance","text":"outdated"}')
    store.path("transcripts", f"{real_notes.blob()}.txt").write_text("legacy text\n")
    other = "20261108T120000Z-0002"
    note(store, "", audio=[real_notes.recording(ID)], id=other)

    def current(id=ID):
        reopened = Store(store.root)
        part = reopened.describe(reopened.get(id))["parts"][0]
        return part["transcript"], part["transcript_text"], part["transcript_account"]

    assert current() == current(other) == ("done", "legacy text\n", None)
    charged = transcriber(store, real_notes.program)
    assert charged.attempt(real_notes.blob()).outcome == "skipped"
    assert charged.attempt(real_notes.blob(), force=True).outcome == "done"
    assert current() == current(other) == ("done", FIXTURE_TEXT, ACCOUNT)

    failing = transcriber(store, make_stub(exit=3, name="partial"))
    assert failing.attempt(real_notes.blob(), force=True).outcome == "failed"
    assert current() == current(other) == ("failed", FIXTURE_TEXT, ACCOUNT)
    assert charged.attempt(real_notes.blob(), scheduled=True).outcome == "skipped"
    real_notes.reading([{"text": "A new reading."}])
    replacement = Transcriber(
        store,
        str(real_notes.program),
        clock=lambda: NOW + timedelta(minutes=1),
    )
    assert replacement.attempt(real_notes.blob(), scheduled=True).outcome == "done"
    account = ACCOUNT
    assert current() == current(other) == ("done", "A new reading.\n", account)
    assert store.get(ID).body == "Keep my words" and store.get(other).body == ""
    assert store.retries() == {}

    for id in (ID, other):
        store.triage(id, state="done", now=NOW - timedelta(days=31))
    assert store.purge(30, now=NOW)["purged"] == [other, ID]
    assert store.blob_path(real_notes.blob()) is None and not export.exists()
    assert current() == current(other) == ("done", "A new reading.\n", account)


def test_retry_cleanup_interrupted_after_publish_uses_the_published_pair(
    tmp_path, tray, make_stub, real_notes, monkeypatch
):
    """Reopening after publication but before retry and note-header cleanup
    exposes the complete new transcript once and never reruns a stale retry."""
    store = Store(tmp_path / "ai" / "tray")
    real_notes.voice(store)
    assert (
        transcriber(store, make_stub(exit=1)).attempt(real_notes.blob()).outcome
        == "failed"
    )
    stub = real_notes.program

    def interrupt(*args):
        raise OSError("interrupted after transcript publication")

    with monkeypatch.context() as patch:
        patch.setattr(store, "_set_retry", interrupt)
        with pytest.raises(OSError, match="interrupted after transcript publication"):
            transcriber(store, stub).attempt(real_notes.blob())

    reopened = Store(store.root)
    item = reopened.get(ID)
    part = reopened.describe(item)["parts"][0]
    assert item.parts[0].transcript == part["transcript"] == "done"
    assert (part["transcript_text"], part["transcript_account"]) == (
        FIXTURE_TEXT,
        ACCOUNT,
    )
    assert part["transcribe"] is None and reopened.retries() == {}
    assert '"transcript": "failed"' in reopened.item_path(ID).read_text()
    shown = tray("show", ID).stdout
    assert '"transcript": "done"' in shown
    assert '"transcript": "failed"' not in shown
    assert transcriber(reopened, stub).attempt(real_notes.blob()).outcome == "skipped"
    assert len(real_notes.calls()) == 1


def test_lock_cancellation_and_timeout_keep_the_attempt_boundaries(store, make_stub):
    """A competing attempt skips while the recording is locked. Cancellation
    leaves it pending and a timeout records a retry without partial output."""
    voice(store)
    stub = make_stub(sleep=20)
    job = transcriber(store, stub)
    with ThreadPoolExecutor() as pool:
        future = pool.submit(job.attempt, blob())
        try:
            wait_for(lambda: runs(stub) == 1)
            assert transcriber(store, stub).attempt(blob()).outcome == "skipped"
        finally:
            job.cancel()
        assert future.result().outcome == "cancelled"

    assert transcript(store) == "pending" and store.retry(blob()) is None
    timed = transcriber(store, stub, timeout=0.05)
    assert timed.attempt(blob()).outcome == "failed"
    retry = store.retry(blob())
    assert retry["last_exit"] is None
    assert retry["last_error"].startswith("timed out")
    assert datetime.fromisoformat(retry["next_at"]) == NOW + timedelta(minutes=1)


def test_incompatible_real_result_schema_reaches_tray_rejection(
    store, real_notes, tmp_path
):
    real_notes.voice(store)
    program = tmp_path / "result-schema-fault"
    program.write_text(f"""#!{sys.executable}
import json
import os
import subprocess
import sys
child = subprocess.run([{str(real_notes.program)!r}, *sys.argv[1:]],
                       stdout=subprocess.PIPE, check=True, timeout=30)
result = json.loads(child.stdout)
assert result["schema"] == "ai-transcribe-result/1"
result["schema"] = "ai-transcribe-result/2"
print(json.dumps(result))
""")
    program.chmod(0o700)
    hex = real_notes.blob()
    assert real_notes.cli(store, program=program) == f"sha256:{hex} failed exit 0"
    assert "did not return" in store.retry(hex)["last_error"]
    assert store.transcript_text(hex) is None
    assert len(real_notes.calls()) == 1
