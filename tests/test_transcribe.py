import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from notes import digest, note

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


def test_the_transcript_is_built_from_utterance_records(store, make_stub):
    """The transcript is the stripped utterance texts joined by spaces, with
    a new paragraph where the silence between utterances exceeds 2 s; the
    region-attribution record and transcript.md's markup are not read.
    Rejects reading transcript.md or ignoring the record kind."""
    voice(store)
    stub = make_stub()
    result = transcriber(store, stub).attempt(blob())
    assert result.line() == f"sha256:{blob()} done exit 0"
    assert transcript(store) == "done"
    assert store.transcript_text(blob()) == FIXTURE_TEXT
    assert store.retries() == {}
    job = store.path("transcripts", blob(), "local")
    assert (next(job.iterdir()) / "transcript.md").is_file()


def test_without_a_printed_path_the_newest_segments_file_is_read(store, make_stub):
    """When the last stdout line names no job, the newest segments.jsonl under
    the output directory is read. Rejects failing a finished transcription."""
    voice(store)
    transcriber(store, make_stub(silent=True)).attempt(blob())
    assert store.transcript_text(blob()) == FIXTURE_TEXT


def test_a_transcript_never_touches_the_body(store, make_stub, tray, tmp_path):
    """A note's typed text keeps its exact bytes when its recording's
    transcript lands, while the transcript shows in tray show, both plain and
    --json, as the part's transcript_text and as the first line of a note
    with no text. Rejects a transcript written into the body, or one the
    reads never show."""
    store = Store(tmp_path / "ai" / "tray")
    voice(store, text="  my own words\r\nkept as typed\n\n")
    other = "20261108T120000Z-0009"
    voice(store, other)
    before = store.item_path(ID).read_bytes()
    stub = make_stub()
    for id in (ID, other):
        transcriber(store, stub).attempt(blob(id))
    after = store.item_path(ID).read_bytes()
    assert after.split(b"\n---\n", 1)[1] == before.split(b"\n---\n", 1)[1]
    assert store.get(ID).body == "  my own words\r\nkept as typed\n\n"
    shown = tray("show", ID, "--json")
    assert shown["text"] == "  my own words\r\nkept as typed\n\n"
    assert shown["first_line"] == "my own words"
    assert shown["parts"][0]["transcript_text"] == FIXTURE_TEXT
    assert tray("show", other, "--json")["first_line"] == FIXTURE_TEXT.split("\n")[0]
    plain = tray("show", ID).stdout
    assert plain.startswith(after.decode().replace("\r\n", "\n"))
    assert "transcript done" in plain
    assert "  Remember to file the tray note. It goes to the arc journal." in plain
    assert "voice           Remember to file the tray note." in tray("list").stdout


def test_two_notes_holding_one_recording_share_its_transcript(store, make_stub):
    """The same recording in two notes is transcribed once: one run, one
    transcript, and both notes' parts done; a third note holding it later is
    done at once. Rejects transcribing per note."""
    data = recording(ID)
    note(store, "first", audio=[data], id=ID)
    note(store, "second", audio=[data], id="20261108T120000Z-0002")
    stub = make_stub()
    worker = transcriber(store, stub)
    assert [worker.attempt(blob(), scheduled=True).outcome for _ in range(2)] == [
        "done",
        "skipped",
    ]
    assert runs(stub) == 1
    assert {transcript(store, id) for id in (ID, "20261108T120000Z-0002")} == {"done"}
    note(store, "third", audio=[data], id="20261108T120000Z-0003")
    assert transcript(store, "20261108T120000Z-0003") == "done"
    assert sorted(path.name for path in store.path("transcripts").iterdir()) == [
        blob(),
        f"{blob()}.txt",
    ]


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


def test_an_empty_transcript_is_done(store, tmp_path):
    """A job with no utterances still marks the transcript done, with an
    empty transcript. Rejects retrying silence forever."""
    voice(store)
    program = tmp_path / "silent-transcriber"
    program.write_text(
        "#!/bin/sh\n"
        'job="$3/local/job"; mkdir -p "$job"\n'
        'echo \'{"kind": "region-attribution"}\' > "$job/segments.jsonl"\n'
        'echo "$job/transcript.md"\n'
    )
    program.chmod(0o755)
    transcriber(store, program).attempt(blob())
    assert (transcript(store), store.transcript_text(blob())) == ("done", "")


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


def test_failed_then_done_removes_the_retry_entry(store, make_stub):
    """A success after a failure removes the recording's retry entry and the
    part's transcribe key turns null. Rejects stale retry state."""
    voice(store)
    transcriber(store, make_stub(exit=1, name="failing")).attempt(blob())
    described = store.describe(store.get(ID))["parts"][0]["transcribe"]
    assert described["attempts"] == 1 and described["last_exit"] == 1
    assert list(described) == ["attempts", "next_at", "last_exit", "last_error"]
    state = json.loads(store.path("state", f"{blob()}.json").read_text())
    assert state["schema"] == "tray-transcribe-state/2"
    transcriber(store, make_stub()).attempt(blob())
    assert store.retries() == {}
    assert store.describe(store.get(ID))["parts"][0]["transcribe"] is None
    assert not store.path("state", f"{blob()}.json").exists()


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
    early.attempt(blob("20261108T120000Z-0002"))
    early.attempt(blob())
    early.attempt(blob())  # next_at is NOW + 5 min
    clock[0] = NOW + timedelta(minutes=2)
    worker = Worker(
        Transcriber(store, str(stub), clock=lambda: clock[0]), log=lambda _: None
    )
    worker.start()
    try:
        wait_for(lambda: runs(stub) == 2)
        wait_for(lambda: transcript(store, "20261108T120000Z-0002") == "done")
        assert transcript(store, "20261108T120000Z-0001") == "done"
        assert transcript(store) == "failed"
        voice(store, "20261108T120000Z-0004")
        worker.wake()
        wait_for(lambda: transcript(store, "20261108T120000Z-0004") == "done")
        assert runs(stub) == 3
    finally:
        worker.stop()
    assert not worker.thread.is_alive()
