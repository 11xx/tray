"""The phone composer: Link, photos from the picker and the camera, photo
encoding, the draft kept across a reload, and notes made of parts
uploaded part by part, in a headless browser against the real service."""

import base64
import hashlib
import json
import threading

LINK = "Link recordings to this note"
RECORDING = "document.body.dataset.recording"

# A JPEG drawn by the browser, W by H: its left half red and its right half
# blue, or with SHADE, a flat colour of that shade.
PAINT = """
(async (w, h, shade) => {
  const canvas = new OffscreenCanvas(w, h), context = canvas.getContext('2d');
  if (shade === null) {
    context.fillStyle = '#ff0000'; context.fillRect(0, 0, w / 2, h);
    context.fillStyle = '#0000ff'; context.fillRect(w / 2, 0, w - w / 2, h);
  } else {
    context.fillStyle = `rgb(${shade}, 120, 80)`; context.fillRect(0, 0, w, h);
  }
  const blob = await canvas.convertToBlob({type: 'image/jpeg', quality: 0.9});
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let text = '';
  for (const byte of bytes) text += String.fromCharCode(byte);
  return btoa(text);
})(W, H, SHADE)
"""


def painted(phone, w, h, shade=None):
    expression = PAINT.replace("W, H, SHADE", f"{w}, {h}, {json.dumps(shade)}")
    return base64.b64decode(phone.browser.evaluate(expression, timeout=60))


def photos(phone, tmp_path, count, w=640, h=480):
    """COUNT distinct JPEG files."""
    paths = []
    for n in range(count):
        path = tmp_path / f"photo-{n}.jpg"
        path.write_bytes(painted(phone, w, h, shade=40 + 60 * n))
        paths.append(path)
    return paths


def removes(phone, kind):
    """An expression for how many remove controls of KIND the mirror has."""
    return (
        "[...document.querySelectorAll('#tree button')]"
        f".filter((e) => e.textContent.startsWith('Remove {kind}')).length"
    )


def type_note(phone, text):
    phone.browser.evaluate(
        f"""(() => {{ const field = document.getElementById('text');
                     field.value = {json.dumps(text)};
                     field.dispatchEvent(new Event('input')); }})()"""
    )


def queue_empty(phone):
    phone.browser.wait_for(
        "import('/queue.js').then((q) => q.list()).then((es) => es.length === 0)",
        what="the queue to empty",
    )


# Keeps every stream getUserMedia gives, and reports two cameras.
STREAMS = """
window.__streams = [];
const media = navigator.mediaDevices;
const getUserMedia = media.getUserMedia.bind(media);
media.getUserMedia = async (constraints) => {
  const stream = await getUserMedia(constraints);
  window.__streams.push(stream);
  return stream;
};
const enumerate = media.enumerateDevices.bind(media);
media.enumerateDevices = async () => {
  const devices = await enumerate();
  return [...devices, {deviceId: 'second', kind: 'videoinput', label: 'Front', groupId: ''}];
};
window.__visibility = 'visible';
Object.defineProperty(Document.prototype, 'visibilityState',
                      {get: () => window.__visibility, configurable: true});
"""
LIVE_VIDEO = (
    "window.__streams.flatMap((s) => s.getVideoTracks())"
    ".filter((t) => t.readyState === 'live').length"
)


def test_sending_the_draft_takes_only_the_parts_the_note_names(phone):
    """The draft sent as a note naming one of its two finished parts takes
    that part alone out of the draft; the other stays, where loadDraft, and
    so the composer after a reload, finds it. Rejects a send that deletes a
    finished part the note does not hold."""
    p = phone()
    p.open()
    left = p.browser.evaluate(
        """import('/queue.js').then(async (q) => {
             const part = (id) => ({id, kind: 'image', type: 'image/jpeg', blob: new Blob([id]),
                                    sha256: id, size: 1, width: 1, height: 1});
             await q.addDraftPart(part('taken'));
             await q.addDraftPart(part('left'));
             await q.sendDraft({id: 'sent', text: '', hint: null, created: new Date().toISOString(),
                                parts: ['taken']});
             const [entry] = (await q.list()).filter((e) => e.id === 'sent');
             await q.remove('sent');
             return [entry.parts.map((x) => x.sha256), (await q.loadDraft()).parts.map((x) => x.id)];
           })"""
    )
    assert left == [["taken"], ["left"]]


# The stored draft's text, read from the page.
STORED = "import('/queue.js').then((q) => q.loadDraft()).then((d) => d.text)"
FIELD = "document.getElementById('text')"


def test_typing_while_the_service_is_silent_keeps_the_stored_draft(phone):
    """Text typed into the note field while the page starts, the service
    not yet answering its settings, joins the stored draft's text, in the
    field and in the draft, past the wait before typing is stored. Rejects
    a composer that shows before the draft is restored, its first keystroke
    stored over the draft's text."""
    p = phone()
    p.open()
    p.browser.evaluate(
        "import('/queue.js').then((q) => q.saveDraft({text: 'kept draft', linked: false}))"
    )
    answer = threading.Event()
    p.proxy.before = lambda method, path: (
        path.startswith("/settings") and answer.wait(10)
    )
    p.browser.evaluate("window.__left = true")
    p.browser.call("Page.reload", {})
    p.browser.wait_for(
        f"window.__left !== true && !{FIELD}.hidden", what="the note field"
    )
    p.browser.evaluate(f"{FIELD}.focus()")
    p.browser.call("Input.insertText", {"text": "!"})
    p.browser.wait_for(
        f"{STORED}.then((text) => text === {FIELD}.value)", what="the typing stored"
    )
    answer.set()
    p.browser.wait_for("document.body.dataset.ready === 'true'", what="the page")
    assert p.browser.evaluate(f"{FIELD}.value") == "kept draft!"
    assert p.browser.evaluate(STORED) == "kept draft!"


def test_photos_from_the_picker_join_and_send_as_one_note(phone, tmp_path):
    """Images chosen in the picker join the composer; one removed is not
    sent; Send makes one note of the text and the others, each part's
    stored bytes those of the blob the page uploaded. Rejects photos sent
    as notes of their own, a removed photo sent, and bytes changed on the
    way."""
    p = phone()
    p.open()
    paths = photos(p, tmp_path, 3)
    p.choose("#photo-input", paths)
    p.browser.wait_for(f"{removes(p, 'photo')} === 3", what="three photos")
    p.press("Remove photo 2")
    p.browser.wait_for(f"{removes(p, 'photo')} === 2", what="two photos")
    type_note(p, "the meter, before and after")
    p.press("Send")
    [item] = p.wait_items(1)
    queue_empty(p)
    assert item.body == "the meter, before and after"
    assert [part.kind for part in item.parts] == ["image", "image"]
    uploaded = {hex for hex, status in p.proxy.blob_puts() if status == 201}
    assert {part.hex for part in item.parts} == uploaded
    for part in item.parts:
        stored = p.store.blob_path(part.hex).read_bytes()
        assert hashlib.sha256(stored).hexdigest() == part.hex
        assert part.type == "image/jpeg" and (part.width, part.height) == (640, 480)
    assert len(p.proxy.blob_puts()) == 2
