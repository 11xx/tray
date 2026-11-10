"""The phone composer: Link, photos from the picker and the camera, photo
encoding, the draft kept across a reload, and notes made of parts
uploaded part by part, in a headless browser against the real service."""

import base64
import hashlib
import json
import struct
import time

from conftest import control
from test_frames import RESET, frames, open_phone

ONLINE = "window.dispatchEvent(new Event('online'))"
LINK = "Link recordings to this note"
PRESSED = f"{control(LINK)}?.getAttribute('aria-pressed')"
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


def exif(orientation=6):
    """An APP1 segment of EXIF, little-endian, with ORIENTATION and a GPS
    latitude of 52 deg 31' N."""
    entry = struct.Struct("<HHII")
    ifd0 = (
        struct.pack("<H", 2)
        + entry.pack(0x0112, 3, 1, orientation)
        + entry.pack(0x8825, 4, 1, 38)
        + struct.pack("<I", 0)
    )
    gps = (
        struct.pack("<H", 2)
        + entry.pack(0x0001, 2, 2, int.from_bytes(b"N\0\0\0", "little"))
        + entry.pack(0x0002, 5, 3, 68)
        + struct.pack("<I", 0)
    )
    latitude = struct.pack("<6I", 52, 1, 31, 1, 0, 1)
    tiff = b"II*\0" + struct.pack("<I", 8) + ifd0 + gps + latitude
    payload = b"Exif\0\0" + tiff
    return b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload


def segments(data):
    """A JPEG's header segments as (marker, bytes), up to its scan, and its
    frame's (width, height)."""
    assert data[:2] == b"\xff\xd8"
    found, size, at = [], None, 2
    while at < len(data):
        assert data[at] == 0xFF
        marker = data[at + 1]
        if marker in (0xD9, 0xDA):
            break
        (length,) = struct.unpack(">H", data[at + 2 : at + 4])
        body = data[at + 4 : at + 2 + length]
        found.append((marker, body))
        if marker in (0xC0, 0xC1, 0xC2):
            height, width = struct.unpack(">HH", body[1:5])
            size = (width, height)
        at += 2 + length
    return found, size


def has_exif(data):
    found, _ = segments(data)
    return any(marker == 0xE1 and body.startswith(b"Exif") for marker, body in found)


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


def record_into_note(phone, seconds):
    phone.press("Start recording into the note")
    phone.browser.wait_for(f"{RECORDING} === 'true'")
    time.sleep(seconds)
    phone.press("Stop recording into the note")
    phone.browser.wait_for(f"{RECORDING} === 'false'")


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


def test_link_holds_a_recording_for_the_note_and_returns_after_send(phone):
    """With Link turned on by hand, the dock records into the note, and a
    stopped recording joins the composer with nothing uploaded; Send then
    makes one note of the text and the recording, and Link is as it was set
    by hand before the note, on. Turned off by hand, a recording uploads at
    once as a note of its own. Rejects a linked recording sent alone, a
    note split in two, and Link that forgets the hand's choice."""
    p = phone()
    p.open()
    assert p.browser.evaluate(PRESSED) == "false"
    p.press(LINK)
    p.browser.wait_for(f"{PRESSED} === 'true'", what="Link on")
    record_into_note(p, 1.5)
    p.browser.wait_for(f"{removes(p, 'recording')} === 1", what="the held recording")
    time.sleep(0.5)
    assert p.proxy.puts == [] and p.items() == []

    type_note(p, "the boiler, as discussed")
    p.press("Send")
    [item] = p.wait_items(1)
    assert item.body == "the boiler, as discussed"
    [part] = item.parts
    assert part.kind == "audio" and part.duration in (1, 2)
    time.sleep(0.3)
    assert p.browser.evaluate(PRESSED) == "true"
    assert p.browser.evaluate(f"{removes(p, 'recording')}") == 0

    p.press(LINK)
    p.browser.wait_for(f"{PRESSED} === 'false'", what="Link off by hand")
    p.record(1.2)
    items = p.wait_items(2)
    [voice] = [i for i in items if i.id != item.id]
    assert voice.body == "" and [x.kind for x in voice.parts] == ["audio"]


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


def test_a_photo_is_stored_upright_scaled_and_without_exif(phone, tmp_path):
    """A 4000 by 3000 JPEG whose EXIF turns it a quarter and gives a GPS
    latitude is stored upright, 1920 by 2560, with no EXIF; with Keep
    original photos on, the same file is stored byte for byte. Rejects a
    photo stored sideways, at full size, or with its location."""
    p = phone()
    p.open()
    plain = painted(p, 4000, 3000)
    rotated = plain[:2] + exif(6) + plain[2:]
    assert has_exif(rotated)
    fixture = tmp_path / "rotated.jpg"
    fixture.write_bytes(rotated)

    p.choose("#photo-input", [fixture])
    p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the photo", timeout=60)
    p.press("Send")
    [item] = p.wait_items(1)
    [part] = item.parts
    stored = p.store.blob_path(part.hex).read_bytes()
    assert not has_exif(stored)
    assert segments(stored)[1] == (1920, 2560)
    assert (part.width, part.height) == (1920, 2560)
    # Its top is the red the stored file's left edge was, its bottom blue.
    top, bottom = p.browser.evaluate(
        f"""(async () => {{
              const blob = await (await fetch('/blobs/{part.hex}')).blob();
              const bitmap = await createImageBitmap(blob, {{imageOrientation: 'none'}});
              const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
              const context = canvas.getContext('2d');
              context.drawImage(bitmap, 0, 0);
              const at = (y) => [...context.getImageData(bitmap.width / 2, y, 1, 1).data.slice(0, 3)];
              return [at(bitmap.height * 0.1), at(bitmap.height * 0.9)];
            }})()"""
    )
    assert top[0] > 200 and top[2] < 60, top
    assert bottom[2] > 200 and bottom[0] < 60, bottom
    print(f"encoded: {len(rotated)} bytes in, {len(stored)} bytes stored")

    p.press("Original")
    p.browser.wait_for(f"{control('Original')}.getAttribute('aria-checked') === 'true'")
    p.choose("#photo-input", [fixture])
    p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the original", timeout=60)
    p.press("Send")
    items = p.wait_items(2)
    [kept] = [i for i in items if i.id != item.id]
    [original] = kept.parts
    assert p.store.blob_path(original.hex).read_bytes() == rotated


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


def test_the_viewfinder_adds_a_photo_and_releases_the_camera(phone):
    """With the fake camera, the viewfinder's shutter adds a photo to the
    composer, and closing the viewfinder, or hiding the page, stops its
    camera track. Rejects a shutter that adds nothing and a camera left
    running."""
    p = phone()
    p.inject(STREAMS)
    p.open()
    p.press("Take a photo")
    p.browser.wait_for(
        "document.getElementById('viewfinder').readyState >= 2", what="the picture"
    )
    assert p.browser.evaluate(LIVE_VIDEO) == 1
    p.click("#shutter")
    p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the photo taken")
    p.click("#camera-done")
    p.browser.wait_for("document.getElementById('camera').hidden")
    assert p.browser.evaluate(LIVE_VIDEO) == 0

    p.press("Take a photo")
    p.browser.wait_for(f"{LIVE_VIDEO} === 1", what="the camera again")
    p.browser.evaluate(
        "window.__visibility = 'hidden';"
        "document.dispatchEvent(new Event('visibilitychange'))"
    )
    assert p.browser.evaluate(LIVE_VIDEO) == 0
    p.browser.evaluate(
        "window.__visibility = 'visible';"
        "document.dispatchEvent(new Event('visibilitychange'))"
    )
    p.browser.wait_for(f"{LIVE_VIDEO} === 1", what="the camera on return")
    p.click("#camera-done")
    p.browser.wait_for(f"{LIVE_VIDEO} === 0")


def test_the_draft_survives_a_reload(phone, tmp_path):
    """Text typed, a recording held with Link turned on by hand and a photo
    chosen are all in the composer after a reload, Link still on, and Send
    then sends them as one note. Rejects a draft held in memory alone."""
    p = phone()
    p.open()
    p.press(LINK)
    type_note(p, "kept across a reload")
    p.choose("#photo-input", photos(p, tmp_path, 1))
    p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the photo")
    record_into_note(p, 1.2)
    p.browser.wait_for(
        "import('/queue.js').then((q) => q.loadDraft()).then((d) =>"
        " d.text === 'kept across a reload' && d.parts.length === 2 && d.linked)",
        what="the draft stored",
    )
    p.browser.reload()
    p.browser.wait_for(
        f"{removes(p, 'photo')} === 1 && {removes(p, 'recording')} === 1",
        what="the parts after the reload",
    )
    assert p.browser.evaluate("document.getElementById('text').value") == (
        "kept across a reload"
    )
    assert p.browser.evaluate(PRESSED) == "true"
    p.press("Send")
    [item] = p.wait_items(1)
    assert item.body == "kept across a reload"
    assert sorted(part.kind for part in item.parts) == ["audio", "image"]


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


def test_a_failed_blob_is_put_again_without_the_one_before_it(phone, tmp_path):
    """A note whose second photo's PUT fails stays queued; once that blob
    can go, the retry PUTs it alone, its first photo being held already.
    Rejects a retry that sends every blob again."""
    p = phone()
    p.open()
    p.choose("#photo-input", photos(p, tmp_path, 2))
    p.browser.wait_for(f"{removes(p, 'photo')} === 2", what="two photos")
    hexes = p.browser.evaluate(
        "import('/queue.js').then((q) => q.loadDraft())"
        ".then((d) => d.parts.map((part) => part.sha256))"
    )
    first, second = hexes
    p.proxy.fail_paths = {f"/blobs/{second}"}
    p.press("Send")
    p.browser.wait_for(
        "import('/queue.js').then((q) => q.list()).then((es) => es.length === 1 && es[0].error)",
        what="the failed upload",
    )
    assert p.items() == []
    p.proxy.fail_paths = set()
    p.browser.evaluate(ONLINE)
    [item] = p.wait_items(1)
    queue_empty(p)
    assert [part.hex for part in item.parts] == [first, second]
    attempts = [hex for hex, _ in p.proxy.blob_puts()] + [
        path.removeprefix("/blobs/") for path in p.proxy.refused
    ]
    # The page's drain and the service worker's may each have tried the
    # second while it failed; the first went up once all the same.
    assert attempts.count(first) == 1 and attempts.count(second) >= 2
    assert [status for hex, status in p.proxy.blob_puts() if hex == second] == [201]


def test_a_note_composed_offline_uploads_once(phone, tmp_path):
    """With the service unreachable, a note of text and a photo is queued;
    when it is back and the page hears `online` it uploads exactly once,
    and later attempts send nothing more. Rejects a lost note and a double
    upload."""
    p = phone()
    p.open()
    p.proxy.stop()
    type_note(p, "written on the train")
    p.choose("#photo-input", photos(p, tmp_path, 1))
    p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the photo")
    p.press("Send")
    [id] = p.browser.wait_for(
        "import('/queue.js').then((q) => q.list())"
        ".then((es) => es.length === 1 && es[0].error ? [es[0].id] : null)",
        what="the queued note",
    )
    p.proxy.start()
    p.browser.evaluate(ONLINE)
    [item] = p.wait_items(1)
    assert item.id == id and len(item.parts) == 1
    queue_empty(p)
    p.browser.evaluate(ONLINE)
    time.sleep(1)
    assert [put["status"] for put in p.proxy.puts_to(id)] == [201]
    assert len(p.proxy.blob_puts()) == 1


def ax_controls(phone):
    nodes = phone.browser.call("Accessibility.getFullAXTree")["nodes"]
    shown = [n for n in nodes if not n.get("ignored")]
    return {
        n.get("name", {}).get("value", ""): (
            n["role"]["value"],
            {
                prop["name"]: prop["value"].get("value")
                for prop in n.get("properties", [])
            },
        )
        for n in shown
        if n.get("role", {}).get("value") in ("button", "toggleButton")
    }


def test_the_composer_and_the_viewfinder_controls_have_roles_and_names(phone, tmp_path):
    """Link is a toggle that says whether it is pressed; Photo, Camera,
    each part's remove, and the viewfinder's Done, Take photo, Switch
    cameras and the photo's shape are buttons with names, in a modal dialog named Camera that keeps Tab
    inside it. Rejects icon controls a screen reader cannot name, a Link
    that hides its state, and focus that leaves the viewfinder for the
    page it covers."""
    p = phone()
    p.inject(STREAMS)
    p.open()
    p.choose("#photo-input", photos(p, tmp_path, 1))
    p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the photo")
    p.browser.wait_for(f"{PRESSED} === 'true'", what="Link on with the photo")
    record_into_note(p, 1)
    p.browser.wait_for(f"{removes(p, 'recording')} === 1", what="the recording")
    controls = ax_controls(p)
    _, properties = controls[LINK]
    assert properties.get("pressed") == "true", controls[LINK]
    for name in ("Add photos", "Take a photo", "Remove photo 1", "Send"):
        assert name in controls, (name, sorted(controls))
    assert [n for n in controls if n.startswith("Remove recording 1, 0:0")], controls
    p.press(LINK)
    p.browser.wait_for(f"{PRESSED} === 'false'")
    assert ax_controls(p)[LINK][1].get("pressed") == "false"

    p.press("Take a photo")
    p.browser.wait_for(
        "!document.getElementById('camera-switch').hidden"
        " && !document.getElementById('camera-shape').hidden",
        what="Switch and the photo's shape",
    )
    controls = ax_controls(p)
    for name in ("Done", "Take photo", "Switch cameras"):
        assert controls.get(name, ("",))[0] == "button", (name, sorted(controls))
    shape = [n for n in controls if n.startswith("Photo shape, ")]
    assert [controls[n][0] for n in shape] == ["button"], sorted(controls)
    nodes = p.browser.call("Accessibility.getFullAXTree")["nodes"]
    [dialog] = [n for n in nodes if n.get("role", {}).get("value") == "dialog"]
    assert dialog["name"]["value"] == "Camera"
    properties = {x["name"]: x["value"].get("value") for x in dialog["properties"]}
    assert properties.get("modal") is True
    # Tab from the last control comes back to the first, not to the page.
    p.browser.evaluate("document.getElementById('shutter').focus()")
    p.browser.call(
        "Input.dispatchKeyEvent",
        {"type": "keyDown", "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9},
    )
    assert p.browser.evaluate("document.activeElement.id") == "camera-shape"


PREVIEW_LONGEST = 1920  # the viewfinder's picture, at most, on its longer side


def test_the_viewfinder_asks_for_a_picture_near_the_screen_s_size(phone):
    """The viewfinder's track is at most 1920 pixels on its longer side and
    is the camera's own picture, not one cropped and scaled to a size the
    page forced. Rejects asking for the camera's largest picture, which a
    phone answers with a scaled stream it may not show at all."""
    p = phone()
    p.inject(STREAMS)
    p.open()
    p.press("Take a photo")
    p.browser.wait_for(f"{LIVE_VIDEO} === 1", what="the camera")
    settings = p.browser.evaluate(
        "window.__streams.at(-1).getVideoTracks()[0].getSettings()"
    )
    print("preview settings:", settings)
    assert max(settings["width"], settings["height"]) <= PREVIEW_LONGEST, settings
    assert settings.get("resizeMode", "none") == "none", settings


def test_back_closes_the_viewfinder_and_releases_the_camera(phone):
    """Back closes the viewfinder and stops its camera track, and Done
    takes the viewfinder's step out of the history as Back does, leaving
    the page where it was. Rejects a viewfinder Back walks past, which
    sends the installed app away with the camera to start again on its
    return."""
    p = phone()
    p.inject(STREAMS)
    p.open()
    steps = p.browser.evaluate("history.length")
    p.press("Take a photo")
    p.browser.wait_for(f"{LIVE_VIDEO} === 1", what="the camera")
    p.browser.evaluate("history.back()")
    p.browser.wait_for(
        "document.getElementById('camera').hidden", what="the viewfinder closed"
    )
    assert p.browser.evaluate(LIVE_VIDEO) == 0
    p.press("Take a photo")
    p.browser.wait_for(f"{LIVE_VIDEO} === 1", what="the camera again")
    p.click("#camera-done")
    p.browser.wait_for("document.getElementById('camera').hidden")
    assert p.browser.evaluate(LIVE_VIDEO) == 0
    p.browser.wait_for("history.state === null", what="the step taken out")
    assert p.browser.evaluate("history.length") == steps + 1


def test_switch_while_the_camera_starts_takes_the_other_camera(phone):
    """Switch pressed before the camera has started opens the other camera
    once it has. Rejects a Switch that the start in flight swallows."""
    p = phone()
    p.inject(
        STREAMS
        + """
        window.__asked = [];
        const ask = navigator.mediaDevices.getUserMedia;
        navigator.mediaDevices.getUserMedia = async (constraints) => {
          window.__asked.push(constraints.video.facingMode.ideal);
          await new Promise((done) => setTimeout(done, 300));
          return ask(constraints);
        };
        """
    )
    p.open()
    p.press("Take a photo")
    p.browser.wait_for("window.__asked.length === 1", what="the camera asked for")
    p.browser.evaluate(
        "(() => { const b = document.getElementById('camera-switch');"
        " b.hidden = false; b.click(); })()"
    )
    p.browser.wait_for(f"{LIVE_VIDEO} === 1 && window.__asked.length === 2")
    assert p.browser.evaluate("window.__asked") == ["environment", "user"]
    time.sleep(0.5)
    assert p.browser.evaluate(LIVE_VIDEO) == 1


def test_the_notice_says_only_what_the_screen_does_not_show(phone, tmp_path):
    """News the screen already shows, Link turned on and a photo added, is
    announced through the live region but not drawn in the notice above the
    dock; the receipt after Send is both, what was sent over what it held,
    with Undo drawn beside it.
    Rejects a notice that repeats what the composer shows, and a live
    region that loses what the notice leaves out."""
    p = open_phone(phone)
    status = "document.getElementById('status').textContent"
    drawn = "window.__probe.texts.map((t) => t.text)"
    p.browser.evaluate(RESET)
    p.press(LINK)
    p.browser.wait_for(f"{status} === 'Recordings now join this note'", what="Link")
    p.choose("#photo-input", photos(p, tmp_path, 1))
    p.browser.wait_for(f"{status} === 'Photo added'", what="the photo")
    frames(p, 4)
    time.sleep(0.3)
    texts = p.browser.evaluate(drawn)
    assert "Recordings now join this note" not in texts
    assert "Photo added" not in texts

    type_note(p, "said and shown")
    p.press("Send")
    p.browser.wait_for(f"{status} === 'Note sent. 1 photo'", what="the Undo offer")
    p.browser.wait_for(
        f"{drawn}.includes('Note sent') && {drawn}.includes('1 photo')"
        f" && {drawn}.includes('Undo')",
        what="the Undo offer drawn",
    )
