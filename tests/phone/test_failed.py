"""Failed captures: which of them Retry can send, why each failed in the
app's voice, the notice that offers Retry or says they cannot be sent, and
the failed slip that opens like a note with Discard, under node with stub
imports and in the page against the real service."""

import json
import re
import subprocess
from pathlib import Path

from conftest import control, mirrored_text
from test_kit import WIDTH, inside, node_named, run, state, texts_in

PHONE = Path(__file__).parents[2] / "src" / "tray" / "phone"
LOADED = 32  # kit_flags
BUTTON, ITEM, TEXT_ROLE = 2, 6, 7  # kit_role
EXPANDED, COLLAPSED = 2, 4  # kit_node_flags
RECT, TEXT = 1, 3  # kit_command_kind
TALLY = 6  # kit_color
TOO_LARGE = "The note is too large for the service."

# Every refusal the service gives, with its own message, and those that
# reach the phone from something between it and the service, with the
# uploader's stand-in for a message.
REFUSALS = [
    (400, "the manifest is not JSON in UTF-8"),
    (400, "the body exceeds 256 KiB"),
    (400, "a part's blob must be sha256:<lowercase hex>"),
    (400, "Content-Length must be one decimal number"),
    (401, "HTTP 401"),
    (403, "a login from allowed_logins is required"),
    (404, "PUT takes /blobs/<hex> or /items/<ID> with a valid ID"),
    (405, "HEAD takes /blobs/<hex>"),
    (407, "HTTP 407"),
    (408, "HTTP 408"),
    (409, "item 20261110T160500Z-abcd already exists with a different manifest"),
    (411, "Content-Length is required"),
    (413, "the manifest exceeds 1 MiB"),
    (413, "a blob exceeds 64 MiB"),
    (415, "the Content-Type is not an allowed blob type"),
    (415, "the bytes are not image/jpeg"),
    (418, "HTTP 418"),
    (429, "HTTP 429"),
]

# upload.js's queue opens IndexedDB only when asked, but names a key range
# as it loads.
JUDGE = """
globalThis.IDBKeyRange = {bound: () => null};
const {curable, reason} = await import(%s);
const cases = JSON.parse(%s);
process.stdout.write(JSON.stringify(cases.map((entry) => [reason(entry), curable(entry)])));
process.exit(0);
"""


def judged(node, entries):
    """[reason, curable] of each queue entry in ENTRIES, by upload.js."""
    script = JUDGE % (
        json.dumps((PHONE / "upload.js").as_uri()),
        json.dumps(json.dumps(entries)),
    )
    done = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return json.loads(done.stdout)


def refused(status, error):
    if status == 409:
        return {"state": "conflict", "status": status, "error": error}
    return {"state": "refused", "status": status, "error": error}


def test_each_refusal_reads_as_a_sentence_in_the_apps_voice(node):
    """Why a capture failed reads as a sentence, a capital to a full stop,
    without the service's terms: no manifest, blob, MiB or KiB, no status
    code, no HTTP and no header names; a note too large, whichever limit it
    passed, reads "The note is too large for the service." Rejects the
    service's own message shown as the reason."""
    reasons = [said for said, _ in judged(node, [refused(*r) for r in REFUSALS])]
    for (status, error), said in zip(REFUSALS, reasons, strict=True):
        assert re.fullmatch(r"[A-Z][^\n]*\.", said), (status, said)
        assert not re.search(
            r"manifest|blob|MiB|KiB|HTTP|Content-|sha256|\b\d{3}\b|[–—]",
            said,
        ), (status, error, said)
    by = dict(zip(REFUSALS, reasons, strict=True))
    assert by[(413, "a blob exceeds 64 MiB")] == TOO_LARGE
    assert by[(413, "the manifest exceeds 1 MiB")] == TOO_LARGE
    assert by[(400, "the body exceeds 256 KiB")] == TOO_LARGE
    assert by[(418, "HTTP 418")] == "The service refused the note."


def test_a_reason_no_sentence_covers_keeps_the_services_words(node):
    """A refusal with a status no sentence covers keeps the service's own
    message, made a sentence; so does a refused note that recorded no
    status. Rejects a made-up reason where the service said why."""
    [teapot, unknown] = judged(
        node,
        [
            {"state": "refused", "status": 418, "error": "the pot is short"},
            {"state": "refused", "error": "refused once"},
        ],
    )
    assert teapot[0] == "The pot is short."
    assert unknown[0] == "Refused once."


def test_retry_cures_every_refusal_but_one_of_the_note_itself(node):
    """Retry may send a note refused for its login, its timing or by
    something between the phone and the service, and a refused note with
    no status recorded; not one the service refused for what it is,
    malformed (400), under another note's ID (409), too large (413) or of
    a type it does not take (415). Rejects a Retry offered for a note that
    would be refused again, and one withheld from a note that may yet go."""
    verdicts = judged(node, [refused(*r) for r in REFUSALS])
    for (status, _), (_, cure) in zip(REFUSALS, verdicts, strict=True):
        assert cure == (status not in (400, 409, 413, 415)), status
    [(_, legacy)] = judged(node, [{"state": "refused", "error": "refused once"}])
    assert legacy


def notice_of(frame):
    return [
        n["name"]
        for n in frame["tree"]
        if n["role"] == TEXT_ROLE and "sent" in n["name"]
    ]


def test_the_notice_drops_retry_exactly_while_no_failed_note_can_go(node):
    """While every failed capture is one the service refused for good, the
    notice has no Retry and says "1 note cannot be sent" over "Open it to
    discard it", or the plural; while any may yet go, it keeps Retry and
    says how many were not sent. Rejects Retry over notes it cannot send,
    and Retry withheld while one may go."""
    gone = {"what": "x", "when": "4:12 PM", "state": "refused", "error": TOO_LARGE}
    may = {**gone, "state": "failed", "error": "The service is busy."}
    one, two, cured, mixed = run(
        node,
        [
            step
            for queue in ([gone], [gone, gone], [may], [gone, may])
            for step in ({"state": state(flags=LOADED, queue=queue)}, {"layout": WIDTH})
        ],
    )
    assert notice_of(one) == ["1 note cannot be sent. Open it to discard it"]
    assert notice_of(two) == ["2 notes cannot be sent. Open them to discard them"]
    assert notice_of(cured) == ["1 note not sent. Tap Retry to send it"]
    assert notice_of(mixed) == ["2 notes not sent. Tap Retry to send them"]
    for frame, retry in ((one, False), (two, False), (cured, True), (mixed, True)):
        assert bool([n for n in frame["tree"] if n["name"] == "Retry"]) == retry
    assert "Open it to discard it" in texts_in(one["dock"]["commands"])


FAILED = {
    "what": "Ask the surveyor",
    "when": "4:12 PM",
    "hint": "garden",
    "state": "refused",
    "error": TOO_LARGE,
    "photos": 1,
}


def test_a_failed_slip_has_no_button_and_opens_to_why_and_discard(node):
    """A failed slip carries no button and no reason: the whole slip is the
    collapsed control that opens it. Opened, it lies across the screen with
    a 6 px tally edge, its text, its meta line ending in "failed", the
    reason as selectable text a screen reader hears, drawn in bold tally
    under the meta line, and its foot row with Discard at the left and
    Close at the right, Discard named for the note. Rejects a Discard pill
    on the row, a reason line on the slip, and an opened note without
    Discard or the reason."""
    folded, shown = run(
        node,
        [
            {"state": state(flags=LOADED, queue=[FAILED])},
            {"layout": WIDTH},
            {
                "state": state(
                    flags=LOADED,
                    queue=[FAILED],
                    entry=0,
                    body="Ask the surveyor about the boundary stones",
                    stamp="Tue, Nov 10, 4:12 PM",
                )
            },
            {"layout": WIDTH},
        ],
    )
    [item] = [n for n in folded["tree"] if n["role"] == ITEM]
    assert item["name"] == "Ask the surveyor, 4:12 PM, for garden, failed"
    controls = [n for n in folded["tree"] if n["parent"] == folded["tree"].index(item)]
    assert [(n["role"], n["name"], n["flags"]) for n in controls] == [
        (BUTTON, "Ask the surveyor", COLLAPSED)
    ]
    assert not [n for n in folded["tree"] if n["name"].startswith("Discard")]
    assert TOO_LARGE not in texts_in(folded["content"]["commands"])
    assert item["h"] == 72

    head = node_named(shown, "Ask the surveyor", role=BUTTON)
    assert head["flags"] & EXPANDED and head["x"] == 20
    tally = shown["palette"][TALLY]
    assert [
        c
        for c in shown["content"]["commands"]
        if c["kind"] == RECT and c["w"] == 6 and c["x"] == 0 and c["color"] == tally
    ]
    why = node_named(shown, TOO_LARGE)
    assert why["role"] == TEXT_ROLE
    [drawn] = [
        c
        for c in shown["content"]["commands"]
        if c["kind"] == TEXT and c["text"] == TOO_LARGE
    ]
    assert (drawn["color"], drawn["weight"]) == (tally, 700)
    [word] = [
        c
        for c in shown["content"]["commands"]
        if c["kind"] == TEXT and c["text"] == "failed"
    ]
    assert word["color"] == tally and drawn["y"] > word["y"]
    discard, close = (node_named(shown, n) for n in ("Discard this note", "Close"))
    assert discard["role"] == BUTTON and close["role"] == BUTTON
    assert discard["x"] < close["x"] and discard["y"] == close["y"]
    assert discard["y"] > drawn["y"]
    assert inside(drawn, {"x": 20, "y": 0, "w": WIDTH - 40, "h": 1e6})


def test_a_waiting_slip_shows_no_reason(node):
    """A capture only waiting, offline or between attempts, shows its state
    word alone, on a slip no taller than a sent note's, whatever its last
    attempt said. Rejects a reason line on every waiting slip."""
    waiting = {
        "what": "Bring the ladder",
        "when": "4:08 PM",
        "state": "ready",
        "error": "the service is unreachable",
    }
    [frame] = run(
        node, [{"state": state(flags=LOADED | 64, queue=[waiting])}, {"layout": WIDTH}]
    )
    texts = texts_in(frame["content"]["commands"])
    assert "waiting" in texts
    assert not [t for t in texts if "unreachable" in t]
    [item] = [n for n in frame["tree"] if n["role"] == ITEM]
    assert item["h"] == 72 and "unreachable" not in item["name"]


# In the page

OPEN_FAILED = (
    "[...document.querySelectorAll('#tree button')]"
    ".find((e) => e.textContent.startsWith('Too long for the service'))"
)


def test_discard_on_an_opened_failed_note_takes_it_out_of_the_queue(phone):
    """A note the service refuses for what it is, text past its limit,
    fails for good: the notice says it cannot be sent and offers no Retry,
    the slip opens to why, in the app's words, and Discard there takes the
    note out of the queue, the notice with it. Rejects a refused note with
    no way out but a pill on its row, and the service's message as the
    reason."""
    p = phone()
    p.open()
    p.browser.evaluate(
        "(() => { const field = document.getElementById('text');"
        " field.value = 'Too long for the service ' + 'word '.repeat(60000);"
        " field.dispatchEvent(new Event('input', {bubbles: true})); })()"
    )
    p.press("Send")
    p.browser.wait_for(
        f"{mirrored_text()}.includes('1 note cannot be sent. Open it to discard it')",
        what="the notice",
    )
    assert not p.browser.evaluate(f"!!{control('Retry')}")
    [entry] = p.queue()
    assert entry["state"] == "refused"
    p.browser.evaluate(f"{OPEN_FAILED}.click()")
    p.browser.wait_for(f"!!{control('Discard this note')}", what="the note opened")
    assert p.browser.evaluate(f"{mirrored_text()}.includes({json.dumps(TOO_LARGE)})")
    assert not p.browser.evaluate(f"{mirrored_text()}.some((t) => t?.includes('KiB'))")
    p.press("Discard this note")
    p.browser.wait_for(
        "import('/queue.js').then((q) => q.list()).then((es) => es.length === 0)",
        what="the queue emptied",
    )
    p.browser.wait_for(
        f"!{mirrored_text()}.some((t) => t?.includes('cannot be sent'))",
        what="the notice to leave",
    )
    assert p.items() == []


def test_a_note_the_store_cannot_take_yet_waits_and_goes_once_it_can(phone):
    """A note sent while the service's store is another version stays
    ready with the service's message, not refused, and goes on the next
    attempt once the store is back. Rejects the service's own fault read
    as a refusal of the note, which Retry could never cure."""
    p = phone()
    p.open()
    version = p.store.root / "version"
    p.note("held")
    version.write_text("tray-store/3\n")
    p.browser.evaluate("document.getElementById('text').value = 'buy oat milk'")
    p.press("Send")
    p.browser.wait_for(
        "import('/queue.js').then((q) => q.list()).then((es) => es.length === 1 && es[0].error)",
        what="the failed upload",
    )
    [entry] = p.queue()
    assert (entry["state"], entry["error"]) == ("ready", "the store is unavailable")

    version.write_text("tray-store/2\n")
    p.browser.evaluate("window.dispatchEvent(new Event('online'))")
    p.wait_items(2)
    p.browser.wait_for(
        "import('/queue.js').then((q) => q.list()).then((es) => es.length === 0)",
        what="the queue emptied",
    )
    assert sorted(item.body for item in p.items()) == ["buy oat milk", "held"]
