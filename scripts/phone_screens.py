"""Draw each of the phone app's screens in each appearance.

    uv run python scripts/phone_screens.py OUT_DIR [--scale 2]
        [--appearance light,dark,black] [--only NAME]...

runs the app against the real service, as the browser tests do
(tests/phone/conftest.py), in a headless Chromium-family browser emulating a
412 by 915 phone, and writes OUT_DIR/NAME-APPEARANCE.png for each screen and
appearance, SCALE device pixels to the CSS pixel, printing each file's path.
Each --only NAME draws that screen alone.

The appearances are those Settings keeps on the phone, in localStorage
before the page's first paint: light is Theme Light; dark is Theme Dark with
Dark style Standard; black is Theme Dark with Dark style Black.

Each screen starts from a service, a store and a browser profile of its
own. The store holds generic notes: texts, recordings with transcripts,
photos the script draws, and three hint labels, arc, karst and garden.
The page reads a clock the script holds still at 4:05 PM on Tuesday,
November 10, 2026, in UTC and the en-US locale, and moves only when a
screen moves it, so a recording's length is where each screen puts it. The
receipt's line and the hold's line run on the page's compositor, on the
browser's own clock, so a screen that shows one stops its run where the
held clock puts it. The screens:

- home: the pile at rest, six open notes under Today and Yesterday, one of
  them a recording still being transcribed;
- writing-a-note: the composer holding two lines of text and two photos
  from the picker, Link on by itself and garden picked;
- recording: a recording four seconds in, the record bar turned into Stop,
  the timer and the level meter;
- record-held-to-discard: a recording six seconds in with Record held
  down, the hold's line half run;
- just-sent: the receipt after a seven-second recording for arc, with
  Undo, its line a third run, and the recording on top of the pile;
- just-sent-a-note: the receipt after Send of a typed note for karst;
- a-draft-to-discard: the composer holding a line of text, a photo, a
  five-second recording and another photo, Link on by itself, Discard
  draft offered after Camera;
- a-draft-discarded: that draft discarded, the composer empty and Link
  off again, and the receipt with Undo, its line a third run;
- an-opened-note: a note of this phone's opened, its text, a recording
  with its transcript and a photo, scrolled to its foot, Archive, Discard
  and Close;
- handled-and-settings: Handled on, scrolled to the page's end, the
  handled notes lying flat over Settings;
- the-keyboard-open: three lines typed with the note field focused and the
  viewport shortened by a 300 px keyboard, as the keyboard leaves it;
- the-upload-queue: a note the service refused as too large, which Retry
  cannot send, with the notice saying so, a recording sending, and a note
  with two photos waiting its turn, over the pile;
- an-empty-tray-handled-off: no open notes, Handled off;
- an-empty-tray-handled-on: no open notes, Handled on, the handled notes
  by day;
- send-failed: a recording the service refused for the phone's login, at
  the top of the pile, with the notice and Retry;
- an-error-over-a-failed-note: send-failed, then "Garden" typed into Add's
  field and refused: the refusal holds the notice over the failed note's;
- the-failed-notice-back: that refusal no longer just said, the notice with
  Retry back over it;
- a-failed-note-opened: a note of text and two photos the service refused
  as too large, opened, scrolled to its foot: why it failed, Discard and
  Close;
- a-failed-note-discarded: that note discarded from its foot row, gone
  from the queue and its notice, and the receipt with Undo, its line a
  third run;
- offline: two notes sent with the service unreachable, waiting at the top
  of the pile, under the Offline notice;
- transcription-failed: an opened note whose first recording was not
  transcribed, and a row of a recording that was not;
- destinations-that-overflow: home with seven hint labels;
- hint-labels-with-add: home with garden picked, Add at the row's start;
- adding-a-hint-label: Add tapped and "mahaf" typed into its field, the
  keyboard open as in the-keyboard-open;
- adding-a-duplicate-hint-label: "Garden" typed into Add's field and
  refused, the notice saying garden is already a label;
- a-hint-label-removed: karst held past a tap and removed, the receipt
  with Undo, its line a third run;
- settings-with-a-theme-chosen: Settings at the page's end, under the
  appearance's own Theme;
- settings-following-the-system: Settings at the page's end with Theme
  System, the appearance the phone's own;
- a-note-with-several-recordings-and-photos: an opened note with three
  recordings and three photos, scrolled to its foot;
- a-note-from-another-device: an opened note another device sent, which
  says so where Discard would be, beside Archive;
- a-handled-note-with-restore: Handled on, a note this phone discarded
  opened, with Restore;
- an-open-note-with-archive: a short note of this phone's opened whole,
  Archive and Discard at the left of its foot and Close at the right;
- just-archived: that note archived from its foot row, gone from the open
  list, and the receipt with Undo, its line a third run;
- an-archived-note-with-unarchive: Handled on, an archived note opened
  among discarded and done ones, with Unarchive, and another archived one
  lying flat below;
- every-state-side-by-side: Handled on, the day's notes in each state,
  open, archived, filed, done and discarded, each edge beside the next;
- the-camera-viewfinder: the viewfinder after two photos;
- the-viewfinder-zoomed: the viewfinder with two fingers still on the
  field, having pinched the camera's zoom to 2.4x;
- the-viewfinder-held-sideways: the viewfinder after two photos with the
  phone held on its side, its right edge up, its glyphs and labels turned;
- the-viewfinder-shapes-open: the viewfinder with the photo's shapes open,
  4:3 chosen of the three the camera makes;
- the-viewfinder-lenses: the viewfinder after two photos on a phone with
  an ultrawide beside its main lens, its lens chips at 1x;
- the-viewfinder-pinched-to-the-ultrawide: that phone's viewfinder pinched
  in to 0.5x, the ultrawide showing;
- the-viewfinder-three-lenses: the viewfinder on a phone with an
  ultrawide, a main lens and a telephoto, at 1x;
- the-viewfinder-finding-lenses: the viewfinder opened the first time on
  that phone, saying so while it finds the lenses;
- a-photo-shown-whole: the opened note's photo tapped, shown whole at fit;
- a-photo-zoomed-in: that photo pinched to 2.5 times fit about its left
  part and dragged right, the fingers lifted and the photo at rest;
- the-instance-band: home on an instance labelled as a test copy;
- an-update-ready: a line typed with the note field focused and the
  keyboard open, as in the-keyboard-open, as the service names a new
  build: the update waits for the field, and the notice offers Update;
- refused-as-too-old: the app opened again on a build older than the
  service's min_client, with no newer build to take: the notice says an
  update is needed and offers Update, and the list waits for it.

A headless browser has no software keyboard and no camera, and the real
service refuses no small note, so some screens are drawn the closest way
the app allows. The keyboard is its effect on the page: the field focused
and the viewport shortened, so the-keyboard-open is 412 by 615 and shows
no keys. The camera is the browser's fake camera playing a still picture
the script draws, 480 by 640 as a phone's camera gives it in portrait; the
fake camera has no zoom and stills of one size, so in every viewfinder
screen the page sees the stand-in camera of tests/phone/stand_in.py, with
a zoom of 1 to 8 and stills of 4:3, 16:9 and 1:1, and in the lens screens
the inputs of its phone of 2019, or that phone with its telephoto listed,
each lens showing the same picture. Holding the phone on its
side is the motion sensor's reading, set through the DevTools protocol. A recording stays sending while the browser holds its
note's upload unanswered. A refused note, in the-upload-queue and
send-failed, is one whose upload failed and whose queue entry the script
then marks refused, with a reason the service gives. The service is
unreachable, for offline, once the proxy in front of it stops. Settings
following the system takes its dark and black from the phone's emulated
dark scheme, Theme being System.

Two runs at one revision write the same files, except where the
microphone's level reaches the screen: the level meter in recording and
record-held-to-discard follows a generated tone through the browser's
audio, and may differ by a pixel.
"""

import argparse
import base64
import hashlib
import json
import math
import shutil
import struct
import sys
import tempfile
import time
import zlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tests" / "phone"))
sys.path.insert(0, str(ROOT / "scripts"))

from conftest import Phone, control, find_browser
from phone_perf import HEIGHT, WIDTH, button
from phone_use import _tone
from stand_in import PHONE as PHONE_CAMERAS
from stand_in import TELEPHOTO, inputs_of
from stand_in import camera as stand_in_camera

from tray.config import defaults
from tray.media import MAX_BLOB
from tray.store import NOTE_SCHEMA

APPEARANCES = {
    # Theme, Dark style, and the phone's own scheme.
    "light": ("light", "standard", "light"),
    "dark": ("dark", "standard", "light"),
    "black": ("dark", "black", "light"),
}
# The page's clock, held still: what Date says, and what performance.now()
# says, as the page opens.
NOW = datetime(2026, 11, 10, 16, 5, tzinfo=UTC)
START_MS = 1000
HINTS = ["arc", "karst", "garden"]
KEYBOARD = 300
# Long enough that a screen is captured well inside them.
UNDO_SECONDS = 60
HOLD_MS = 5000
TAP_MS = 400
# The level meter's bucket, phone/ui/tray.c's BUCKET_MS.
BUCKET_MS = 80
OTHER_DEVICE = "5" * 32
# The build the service names once an-update-ready deploys it.
NEXT_VERSION = "2026.11.11"
# The build refused-as-too-old runs, older than its service's min_client.
REFUSED_VERSION = "2026.11.9"
SCROLLER = "document.getElementById('scroller')"

# Before the page's own scripts: performance.now() and Date read a clock
# that moves only by window.__clock.set(ms), and the appearance is kept.
CLOCK = """
(() => {
  const epoch = %(epoch)d - %(start)d;
  let held = %(start)d;
  window.__clock = {set(ms) { held = ms; }};
  performance.now = () => held;
  const Real = Date;
  window.Date = class extends Real {
    constructor(...args) { if (args.length) super(...args); else super(epoch + held); }
    static now() { return epoch + held; }
  };
  localStorage.setItem("tray.theme", %(theme)s);
  localStorage.setItem("tray.dark-style", %(style)s);
})();
"""


# Pictures


def _mix(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b, strict=True))


@dataclass
class Look:
    """A drawn photo's colours: sky from top to horizon, far and near
    hills, soil, furrow and leaf."""

    sky: tuple
    horizon: tuple
    far: tuple
    near: tuple
    soil: tuple
    furrow: tuple
    leaf: tuple
    sun: tuple = (250, 236, 190)


LOOKS = {
    "beds": Look(
        (120, 170, 214),
        (214, 226, 228),
        (128, 152, 140),
        (86, 120, 84),
        (112, 84, 60),
        (84, 62, 44),
        (92, 150, 70),
    ),
    "evening": Look(
        (70, 86, 140),
        (236, 170, 120),
        (96, 90, 112),
        (60, 70, 70),
        (92, 72, 58),
        (66, 52, 42),
        (120, 130, 60),
    ),
    "morning": Look(
        (150, 196, 226),
        (236, 232, 214),
        (150, 170, 150),
        (110, 140, 96),
        (140, 110, 80),
        (110, 86, 62),
        (70, 132, 80),
    ),
}


def picture(width, height, look, seed):
    """An RGB picture WIDTH by HEIGHT of a garden under a sky: hills, a
    sun, and rows of plants on furrowed soil, varied by SEED."""
    far = [
        height
        * (
            0.40
            + 0.05 * math.sin(5 * x / width + seed)
            + 0.02 * math.sin(17 * x / width + 2 * seed)
        )
        for x in range(width)
    ]
    near = [
        height
        * (
            0.52
            + 0.035 * math.sin(3 * x / width + 3 * seed)
            + 0.015 * math.sin(11 * x / width + seed)
        )
        for x in range(width)
    ]
    sun_x, sun_y, sun_r = (
        width * (0.25 + 0.5 * ((seed * 0.37) % 1)),
        height * 0.2,
        height * 0.07,
    )
    rows = []
    for y in range(height):
        t = y / height
        sky = _mix(look.sky, look.horizon, min(1.0, t / 0.5))
        ground_t = max(0.0, (t - 0.52) / 0.48)
        # Furrows run across, closer together toward the horizon.
        phase = (ground_t**0.5 * 9 + seed) % 1
        soil = (
            look.furrow
            if phase < 0.28
            else _mix(look.soil, look.furrow, ground_t * 0.3)
        )
        planted = 0.32 < phase < 0.5
        spacing = max(4, int(10 + 70 * ground_t))
        row = bytearray()
        for x in range(width):
            if y < far[x]:
                # The sun, its glow fading into the sky over its radius.
                glow = (math.hypot(x - sun_x, y - sun_y) - sun_r) / sun_r
                colour = _mix(look.sun, sky, min(1.0, max(0.0, glow)))
            elif y < near[x]:
                colour = _mix(look.far, look.horizon, 0.25 * (near[x] - y) / height * 4)
            elif t < 0.56:
                colour = look.near
            elif planted and (x + int(seed * 13)) % spacing < spacing * 0.55:
                colour = _mix(look.leaf, (40, 70, 40), (x % 7) / 14)
            else:
                colour = soil
            row += bytes(colour)
        rows.append(bytes(row))
    return rows


def png(width, height, rows):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\0" + row for row in rows)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def y4m(width, height, rows):
    """One frame of ROWS as a YUV4MPEG2 4:2:0 stream, which the browser's
    fake camera plays over and over."""
    luma, cb, cr = bytearray(), bytearray(), bytearray()
    for row in rows:
        for x in range(width):
            r, g, b = row[3 * x : 3 * x + 3]
            luma.append(round(16 + 0.257 * r + 0.504 * g + 0.098 * b))
    for y in range(0, height, 2):
        for x in range(0, width, 2):
            r, g, b = rows[y][3 * x : 3 * x + 3]
            cb.append(round(128 - 0.148 * r - 0.291 * g + 0.439 * b))
            cr.append(round(128 + 0.439 * r - 0.368 * g - 0.071 * b))
    head = f"YUV4MPEG2 W{width} H{height} F30:1 Ip A1:1 C420jpeg\nFRAME\n"
    return head.encode() + bytes(luma) + bytes(cb) + bytes(cr)


@dataclass
class Media:
    """The photos the store and the picker get, by name, each (bytes,
    width, height), and the fake camera's stream."""

    photos: dict
    camera: Path
    files: dict


def make_media(scratch):
    shapes = {
        "wide": (960, 720, "beds", 0.3),
        "tall": (600, 800, "evening", 1.1),
        "square": (720, 720, "morning", 2.4),
        "long": (1024, 576, "morning", 3.3),
        "rows": (800, 600, "beds", 4.2),
    }
    photos, files = {}, {}
    for name, (width, height, look, seed) in shapes.items():
        data = png(width, height, picture(width, height, LOOKS[look], seed))
        photos[name] = (data, width, height)
        files[name] = scratch / f"{name}.png"
        files[name].write_bytes(data)
    camera = scratch / "camera.y4m"
    camera.write_bytes(y4m(480, 640, picture(480, 640, LOOKS["beds"], 5.1)))
    return Media(photos, camera, files)


# The store


def at(days_ago, hour, minute):
    day = NOW - timedelta(days=days_ago)
    return day.replace(hour=hour, minute=minute, second=0)


@dataclass
class Rec:
    """A recording SECONDS long, transcribed to TRANSCRIPT, still being
    transcribed when it is None, or not transcribed when FAILED."""

    seconds: int
    transcript: str | None = None
    failed: bool = False


@dataclass
class Note:
    when: datetime
    text: str = ""
    source: str = "phone"
    hint: str | None = None
    recordings: list = field(default_factory=list)
    photos: list = field(default_factory=list)
    mine: bool = False
    other: bool = False
    state: str = "open"
    targets: tuple = ()
    note: str | None = None
    triaged: datetime | None = None


SEED_TRAYS = "Pick up the seed trays from the shed and ask about the frost cloth while I am there"
SUPPLIER = "call the seed supplier about the frost cloth, and ask whether they still stock the wide roll"
BEAN_POLES = "The bean poles, as they stand now"
FERNS = "the ferns at the north window need repotting"
PROJECTOR = "Ask whether the hall has a projector for Thursday"
TRANSCRIPT = (
    "The two poles on the south side are leaning where the soil is soft. "
    "They need a cross tie at the top before the wind picks up on Thursday."
)
WALK = (
    "Walked the beds this morning. The bean poles on the south side are leaning, "
    "two of them have pulled out of the ground where the soil is soft. "
    "They need a cross tie at the top and a stake driven in at each end before the wind "
    "picks up on Thursday. The netting on the brassicas is fine. "
    "Order more twine, the green kind, it lasts longer than the jute."
)

PILE = [
    Note(at(0, 15, 47), SEED_TRAYS, hint="garden", mine=True),
    Note(at(0, 15, 31), hint="arc", recordings=[Rec(42)], mine=True),
    Note(at(0, 14, 10), SUPPLIER, source="cli", hint="garden"),
    Note(
        at(0, 13, 2),
        BEAN_POLES,
        hint="garden",
        recordings=[Rec(18, TRANSCRIPT)],
        photos=["long"],
        mine=True,
    ),
    Note(at(1, 21, 33), FERNS, source="emacs", hint="karst"),
    Note(at(1, 12, 33), PROJECTOR, hint="arc", mine=True),
]

HANDLED = [
    Note(
        at(0, 15, 3),
        "the list view should remember its filter between visits",
        hint="arc",
        mine=True,
        state="filed",
        targets=("arc:tray:list-filter",),
        triaged=at(0, 15, 20),
    ),
    Note(
        at(0, 12, 53),
        "Call the plumber about the kitchen tap before Friday",
        recordings=[Rec(95, "Call the plumber about the kitchen tap before Friday.")],
        mine=True,
        state="done",
        note="added to the calendar for Thursday",
        triaged=at(0, 13, 30),
    ),
    Note(
        at(1, 13, 53),
        "look into whether the share sheet keeps the page title",
        source="cli",
        mine=True,
        state="discarded",
        note="the share target already sends it",
        triaged=at(1, 14, 0),
    ),
    Note(
        at(2, 10, 15),
        "Order more twine for the bean rows",
        hint="garden",
        mine=True,
        state="done",
        triaged=at(2, 11, 0),
    ),
]


def note_id(note, n):
    return f"{note.when:%Y%m%dT%H%M%SZ}-s{n:03d}"


def seed(phone, notes, media, device):
    """Writes NOTES to the phone's store, this phone's as DEVICE's."""
    store = phone.store
    for n, note in enumerate(notes):
        parts = []
        for k, rec in enumerate(note.recordings):
            audio = b"\x1aE\xdf\xa3 opus " + f"{note.when} {n} {k}".encode() * 64
            store.put_blob(audio, "audio/webm")
            hex = hashlib.sha256(audio).hexdigest()
            parts.append(
                {
                    "kind": "audio",
                    "blob": f"sha256:{hex}",
                    "type": "audio/webm",
                    "duration": rec.seconds,
                }
            )
            if rec.transcript is not None:
                store.set_transcript(hex, rec.transcript)
            elif rec.failed:
                store.fail_transcript(
                    hex,
                    {
                        "attempts": 3,
                        "next_at": None,
                        "last_exit": 1,
                        "last_error": "the transcriber exited with status 1",
                    },
                )
        for name in note.photos:
            data, width, height = media.photos[name]
            store.put_blob(data, "image/png")
            hex = hashlib.sha256(data).hexdigest()
            parts.append(
                {
                    "kind": "image",
                    "blob": f"sha256:{hex}",
                    "type": "image/png",
                    "width": width,
                    "height": height,
                }
            )
        manifest = {
            "schema": NOTE_SCHEMA,
            "created": f"{note.when:%Y-%m-%dT%H:%M:%SZ}",
            "source": note.source,
            "hint": note.hint,
            "text": note.text,
            "parts": parts,
        }
        if note.mine or note.other:
            manifest["device"] = device if note.mine else OTHER_DEVICE
        id = note_id(note, n)
        store.create(manifest, id=id)
        if note.state == "discarded":
            if note.note:
                store.triage(id, note=note.note)
            store.discard(id, device, now=note.triaged)
        elif note.state == "archived":
            store.archive(id, now=note.triaged)
        elif note.state != "open":
            store.triage(
                id, note.state, targets=note.targets, note=note.note, now=note.triaged
            )


# The page


class Screen:
    """One screen's page: the phone, its media, and the steps that bring
    the page to a state."""

    def __init__(self, phone, media, scale):
        self.phone = phone
        self.browser = phone.browser
        self.media = media
        self.scale = scale
        self.device = None

    def evaluate(self, source, timeout=30):
        return self.browser.evaluate(source, timeout=timeout)

    def wait(self, expression, what=None, timeout=20):
        return self.browser.wait_for(expression, timeout=timeout, what=what)

    def emulate(self, height=HEIGHT):
        self.browser.call(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": WIDTH,
                "height": height,
                "deviceScaleFactor": self.scale,
                "mobile": True,
            },
        )

    def scheme(self, value):
        self.browser.call(
            "Emulation.setEmulatedMedia",
            {
                "features": [
                    {"name": "prefers-color-scheme", "value": value},
                    {"name": "prefers-reduced-motion", "value": "no-preference"},
                ]
            },
        )

    def prepare(self, theme, style, scheme):
        browser = self.browser
        self.emulate()
        self.scheme(scheme)
        browser.call("Emulation.setTimezoneOverride", {"timezoneId": "UTC"})
        browser.call("Emulation.setLocaleOverride", {"locale": "en-US"})
        self.phone.inject(
            CLOCK
            % {
                "epoch": int(NOW.timestamp() * 1000),
                "start": START_MS,
                "theme": json.dumps(theme),
                "style": json.dumps(style),
            }
        )

    def open(self, notes=()):
        """Opens the page, which mints this phone's ID, and opens it again
        over NOTES."""
        self.phone.open()
        self.device = self.evaluate("import('/queue.js').then((q) => q.device())")
        seed(self.phone, notes, self.media, self.device)
        self.reload()

    def reload(self):
        self.browser.reload()
        time.sleep(0.5)

    # The clock

    def now(self):
        return self.evaluate("performance.now()")

    def set_clock(self, ms):
        self.evaluate(f"window.__clock.set({ms})")

    def advance(self, ms):
        self.set_clock(self.now() + ms)

    # Controls

    def press(self, name):
        """Activates the control whose name starts with NAME."""
        self.wait(f"!!{button(name)}", what=f"the control {name!r}")
        self.evaluate(f"{button(name)}.click()")

    def press_exactly(self, name):
        self.phone.press(name)

    def type(self, text):
        self.evaluate(
            f"""(() => {{ const field = document.getElementById('text');
                 field.value = {json.dumps(text)};
                 field.dispatchEvent(new Event('input', {{bubbles: true}})); }})()"""
        )
        time.sleep(0.3)

    def photos(self, *names):
        """Each photo NAMES chooses in the picker, as it joins the composer."""
        held = self.evaluate(
            "[...document.querySelectorAll('#tree button')]"
            ".filter((e) => e.textContent.startsWith('Remove photo')).length"
        )
        for n, name in enumerate(names, held + 1):
            self.phone.choose("#photo-input", [self.media.files[name]])
            self.wait(f"!!{button(f'Remove photo {n}')}", what=f"photo {n}")
        time.sleep(0.5)

    def start_recording(self):
        """Starts a recording, the clock held still: answers when it
        started, on the page's clock."""
        started = self.now()
        self.press("Start recording")
        self.wait("document.body.dataset.recording === 'true'", what="the recording")
        return started

    def stop_recording(self):
        self.press("Stop recording")
        self.wait(
            "document.body.dataset.recording === 'false'", what="the recording saved"
        )

    def record(self, seconds):
        """A recording SECONDS long on the page's clock."""
        started = self.start_recording()
        time.sleep(1)
        self.set_clock(started + seconds * 1000 + 200)
        self.stop_recording()

    def meter(self, started, seconds):
        """Moves the clock a bucket of the level meter at a time, as the
        browser's audio fills each, to SECONDS after STARTED."""
        steps = int(seconds * 1000 / BUCKET_MS)
        for step in range(1, steps + 1):
            self.set_clock(started + step * BUCKET_MS)
            time.sleep(BUCKET_MS / 1000)

    def receipt(self, share):
        """Waits for the receipt and runs its line SHARE of the Undo
        window."""
        self.wait(f"!!{control('Undo')}", what="the receipt")
        self.advance(share * UNDO_SECONDS * 1000)
        self.stop_lines(share)

    def stop_lines(self, share):
        """Stops each progress line's run SHARE of the way through, as the
        held clock has it."""
        self.wait("document.querySelector('#dock .line') !== null", what="a line")
        self.evaluate(
            "document.querySelectorAll('#dock .line > div').forEach((run) =>"
            " run.getAnimations().forEach((a) => {"
            f" a.pause(); a.currentTime = {share} * a.effect.getTiming().duration; }}))"
        )

    def receipt_gone(self):
        """Waits for the receipt, and for it to leave as its Undo window
        ends."""
        self.wait(f"!!{control('Undo')}", what="the receipt")
        self.wait(f"!{control('Undo')}", what="the receipt to leave", timeout=10)

    def queued(self):
        return self.evaluate(
            "import('/queue.js').then((q) => q.list()).then((es) =>"
            " es.map((e) => ({id: e.id, text: e.text, state: e.state, parts: e.parts.length})))"
        )

    def top_of(self, expression):
        """Where the element EXPRESSION lies in the scrolled content."""
        return self.evaluate(
            f"(() => {{ const e = {expression}; const s = {SCROLLER};"
            " return e.getBoundingClientRect().top - s.getBoundingClientRect().top"
            " + s.scrollTop; })()"
        )

    def scroll(self, top):
        self.evaluate(f"{SCROLLER}.scrollTo(0, {top})")
        time.sleep(0.6)

    def scroll_to_end(self):
        self.scroll(f"{SCROLLER}.scrollHeight")

    def open_note(self, name):
        """Opens the row whose first line starts with NAME, and waits for
        its body and photos."""
        self.press(name)
        self.wait(
            f"{button(name)}?.getAttribute('aria-expanded') === 'true'"
            " && ![...document.querySelectorAll('#tree p')]"
            ".some((e) => e.textContent === '(loading)')",
            what=f"{name!r} opened",
        )
        time.sleep(2)

    def show_foot(self):
        """Scrolls the opened note's foot, Close at its end, to just above
        the dock."""
        bottom = self.evaluate(
            f"(() => {{ const s = {SCROLLER}; const close ="
            " [...document.querySelectorAll('#tree button')]"
            ".filter((e) => e.textContent === 'Close').at(-1);"
            " return close.getBoundingClientRect().bottom"
            " - s.getBoundingClientRect().top + s.scrollTop; })()"
        )
        dock = self.evaluate(
            "document.getElementById('dock').getBoundingClientRect().top"
        )
        self.scroll(bottom - dock + 24)

    def handled(self):
        self.press("Show handled notes")
        self.wait(
            f"{button('Show handled notes')}.getAttribute('aria-pressed') === 'true'"
        )
        time.sleep(1.5)

    def settle(self):
        self.evaluate(
            "new Promise((done) => requestAnimationFrame(() =>"
            " requestAnimationFrame(() => setTimeout(() => done(true)))))"
        )
        time.sleep(0.6)

    def capture(self, path):
        self.settle()
        shot = self.browser.call("Page.captureScreenshot", {"format": "png"})
        path.write_bytes(base64.b64decode(shot["data"]))


# The screens


def home(s):
    s.open(PILE)


def writing_a_note(s):
    s.open(PILE)
    s.type("Tie the bean poles before Thursday\nand check the netting on the brassicas")
    s.photos("rows", "tall")
    s.press_exactly("garden")


def recording(s):
    s.open(PILE)
    started = s.start_recording()
    s.meter(started, 4.5)


def record_held_to_discard(s):
    s.open(PILE)
    started = s.start_recording()
    s.meter(started, 6.2)
    down = s.now()
    x, y = s.evaluate(
        f"(() => {{ const b = {button('Stop recording')}.getBoundingClientRect();"
        " return [b.x + b.width / 2, b.y + b.height / 2]; })()"
    )
    s.browser.call(
        "Input.dispatchMouseEvent",
        {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1},
    )
    # The hold shows a tap's length after the press, and discards
    # HOLD_MS after it, on the page's timers.
    time.sleep(TAP_MS / 1000 + 0.3)
    s.set_clock(down + TAP_MS + (HOLD_MS - TAP_MS) / 2)
    s.stop_lines(1 / 2)


def just_sent(s):
    s.open(PILE)
    s.press_exactly("arc")
    s.record(7)
    s.receipt(1 / 3)
    s.wait("import('/queue.js').then((q) => q.list()).then((es) => es.length === 0)")
    time.sleep(1)


def just_sent_a_note(s):
    s.open(PILE)
    s.type("Ask at the hardware shop whether they cut chain to length")
    s.press_exactly("karst")
    s.press_exactly("Send")
    s.receipt(1 / 3)
    s.wait("import('/queue.js').then((q) => q.list()).then((es) => es.length === 0)")
    time.sleep(1)


def a_draft_to_discard(s):
    s.open(PILE)
    s.type("Measure the shed door before ordering hinges")
    s.photos("rows")
    s.record(5)
    s.photos("tall")


def a_draft_discarded(s):
    a_draft_to_discard(s)
    s.press_exactly("Discard draft")
    s.receipt(1 / 3)


def an_opened_note(s):
    s.open(PILE)
    s.open_note(BEAN_POLES)
    s.show_foot()


def handled_and_settings(s):
    s.open(PILE + HANDLED)
    s.handled()
    s.scroll_to_end()


def the_keyboard_open(s):
    s.open(PILE)
    s.type(
        "Tie the bean poles before Thursday\nand check the netting\non the brassicas"
    )
    s.evaluate("document.getElementById('text').focus()")
    s.emulate(HEIGHT - KEYBOARD)
    s.wait("document.body.dataset.keyboard === 'up'", what="the keyboard")


def the_upload_queue(s):
    s.open(PILE)
    s.phone.proxy.fail_puts = True
    s.type(
        "Notes from the allotment meeting, pasted in whole, every rule and every plot number"
    )
    s.press_exactly("garden")
    s.press_exactly("Send")
    s.wait(
        "import('/queue.js').then((q) => q.list()).then((es) => es.length === 1"
        " && es[0].state === 'ready' && es[0].error)",
        what="the note waiting",
    )
    (refused,) = s.queued()
    s.evaluate(
        f"""import('/queue.js').then((q) => q.update({json.dumps(refused["id"])},
             {{state: 'refused', status: 413, error: 'the manifest exceeds 1 MiB'}}))"""
    )
    # Each note's manifest is held unanswered: the upload sending the
    # recording holds, and the note after it waits its turn.
    s.phone.proxy.fail_puts = False
    s.browser.call(
        "Fetch.enable",
        {"patterns": [{"urlPattern": "*/items/2026*", "requestStage": "Request"}]},
    )
    s.advance(2 * 60 * 1000)
    s.press_exactly("arc")
    s.record(31)
    s.press_exactly("arc")
    s.advance(2 * 60 * 1000)
    s.type("Measure the gap under the shed door")
    s.photos("square", "rows")
    s.press_exactly("Send")
    s.receipt_gone()
    s.wait(
        "[...document.querySelectorAll('#tree li, #tree p')].some((e) =>"
        " e.textContent.includes('sending'))",
        what="a note sending",
    )


def an_empty_tray_handled_off(s):
    s.open(HANDLED)


def an_empty_tray_handled_on(s):
    s.open(HANDLED)
    s.handled()


def send_failed(s):
    s.open(PILE)
    s.phone.proxy.fail_puts = True
    s.press_exactly("arc")
    s.record(7)
    s.wait(
        "import('/queue.js').then((q) => q.list()).then((es) => es.length === 1"
        " && es[0].state === 'ready' && es[0].error)",
        what="the recording waiting",
    )
    (entry,) = s.queued()
    s.evaluate(
        f"""import('/queue.js').then((q) => q.update({json.dumps(entry["id"])},
             {{state: 'refused', status: 403, error: 'a login from allowed_logins is required'}}))"""
    )
    # Retry shows once the receipt has left the notice's place.
    s.wait(f"!!{control('Retry')}", what="Retry", timeout=10)


def refuse_a_label_over_a_failed_note(s):
    """send-failed, then Add's field refusing "Garden" as already a label."""
    send_failed(s)
    open_hint_field(s, "Garden")
    s.evaluate(
        f"{HINT_FIELD}.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Enter'}}))"
    )
    s.wait(f"!{control('Retry')}", what="the refusal over the failed note")


def an_error_over_a_failed_note(s):
    refuse_a_label_over_a_failed_note(s)


def the_failed_notice_back(s):
    refuse_a_label_over_a_failed_note(s)
    # The page's timers run on the browser's own clock: the refusal is just
    # said for 8 s.
    s.wait(f"!!{control('Retry')}", what="Retry back", timeout=15)


REFUSED = "Plot plan for the spring beds, with the photos from the walk"


def a_failed_note_opened(s):
    s.open(PILE)
    s.phone.proxy.fail_puts = True
    s.type(REFUSED)
    s.photos("rows", "tall")
    s.press_exactly("garden")
    s.press_exactly("Send")
    s.wait(
        "import('/queue.js').then((q) => q.list()).then((es) => es.length === 1"
        " && es[0].state === 'ready' && es[0].error)",
        what="the note waiting",
    )
    (entry,) = s.queued()
    s.evaluate(
        f"""import('/queue.js').then((q) => q.update({json.dumps(entry["id"])},
             {{state: 'refused', status: 413,
               error: {json.dumps(f"a blob exceeds {MAX_BLOB // 2**20} MiB")}}}))"""
    )
    # The notice shows once the receipt has left its place.
    s.wait(
        "[...document.querySelectorAll('#tree p')].some((e) =>"
        " e.textContent.startsWith('1 note cannot be sent'))",
        what="the notice",
        timeout=10,
    )
    s.press(REFUSED)
    s.wait(f"!!{control('Discard this note')}", what="the note opened")
    time.sleep(2)
    s.show_foot()


def a_failed_note_discarded(s):
    a_failed_note_opened(s)
    # The page reads the Undo window from the service as it loads: the
    # discard's receipt stays for the whole of it.
    s.phone.server.phone_settings["undo_seconds"] = UNDO_SECONDS
    s.reload()
    s.press(REFUSED)
    s.press_exactly("Discard this note")
    s.receipt(1 / 3)


def offline(s):
    s.open(PILE)
    s.phone.proxy.stop()
    s.type("Bring the long ladder back from the barn")
    s.press_exactly("Send")
    s.advance(3 * 60 * 1000)
    s.type("Ask about the frost cloth at the farm shop")
    s.press_exactly("garden")
    s.press_exactly("Send")
    s.receipt_gone()
    s.wait(
        "[...document.querySelectorAll('#tree p')].some((e) =>"
        " e.textContent.startsWith('Offline'))",
        what="the Offline notice",
    )


FAILED = [
    Note(
        at(0, 15, 31),
        hint="arc",
        recordings=[
            Rec(42, failed=True),
            Rec(12, "And ask whether they deliver on Saturdays."),
        ],
        mine=True,
    ),
    Note(at(0, 14, 10), SUPPLIER, source="cli", hint="garden"),
    Note(at(1, 21, 10), hint="karst", recordings=[Rec(95, failed=True)], mine=True),
    Note(at(1, 9, 33), FERNS, source="emacs", hint="karst"),
    Note(at(1, 8, 12), PROJECTOR, hint="arc", mine=True),
]


def transcription_failed(s):
    s.open(FAILED)
    s.open_note("And ask whether they deliver")


def destinations_that_overflow(s):
    s.open(PILE)


def hint_labels_with_add(s):
    s.open(PILE)
    s.press_exactly("garden")


HINT_FIELD = "document.getElementById('hint')"


def open_hint_field(s, text):
    """Taps Add and types TEXT into the field it opens."""
    s.press_exactly("Add a label")
    s.wait(f"document.activeElement === {HINT_FIELD}", what="the field")
    s.evaluate(
        f"""(() => {{ const field = {HINT_FIELD}; field.value = {json.dumps(text)};
             field.dispatchEvent(new Event('input')); }})()"""
    )


def adding_a_hint_label(s):
    s.open(PILE)
    open_hint_field(s, "mahaf")
    s.emulate(HEIGHT - KEYBOARD)
    s.wait("document.body.dataset.keyboard === 'up'", what="the keyboard")


def adding_a_duplicate_hint_label(s):
    s.open(PILE)
    open_hint_field(s, "Garden")
    s.evaluate(
        f"{HINT_FIELD}.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Enter'}}))"
    )
    s.wait(
        "document.getElementById('status').textContent === 'garden is already a label'",
        what="the refusal",
    )
    s.emulate(HEIGHT - KEYBOARD)
    s.wait("document.body.dataset.keyboard === 'up'", what="the keyboard")


def a_hint_label_removed(s):
    s.open(PILE)
    x, y = s.evaluate(
        f"(() => {{ const b = {button('karst')}.getBoundingClientRect();"
        " return [b.x + b.width / 2, b.y + b.height / 2]; })()"
    )
    point = {"x": x, "y": y, "button": "left", "clickCount": 1}
    s.browser.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
    s.browser.call("Input.dispatchMouseEvent", {"type": "mousePressed", **point})
    # The label goes a tap's length after the press, on the page's timers.
    time.sleep(TAP_MS / 1000 + 0.4)
    s.browser.call("Input.dispatchMouseEvent", {"type": "mouseReleased", **point})
    s.receipt(1 / 3)


def settings_with_a_theme_chosen(s):
    s.open(PILE)
    s.scroll_to_end()


def settings_following_the_system(s):
    s.open(PILE)
    s.scroll_to_end()


SEVERAL = "Walked the whole plot with the new layout in mind"


def a_note_with_several_recordings_and_photos(s):
    many = Note(
        at(0, 15, 50),
        SEVERAL,
        hint="garden",
        recordings=[
            Rec(64, WALK),
            Rec(21, "The compost bins can go behind the shed, out of the wind."),
            Rec(9, "And the water butt by the gate."),
        ],
        photos=["wide", "tall", "square"],
        mine=True,
    )
    s.open([*PILE, many])
    s.open_note(SEVERAL)
    s.show_foot()


def a_note_from_another_device(s):
    s.open(
        [
            *PILE[:2],
            Note(at(0, 14, 10), SUPPLIER, hint="garden", other=True),
            *PILE[3:],
        ]
    )
    s.open_note(SUPPLIER)
    s.scroll(s.top_of(button(SUPPLIER)) - 48)


def a_handled_note_with_restore(s):
    s.open(PILE[:1] + HANDLED + PILE[4:])
    s.handled()
    name = "look into whether the share sheet"
    s.open_note(name)
    s.scroll(s.top_of(button(name)) - 160)


def an_open_note_with_archive(s):
    s.open(PILE)
    s.open_note(PROJECTOR)
    s.show_foot()


def just_archived(s):
    an_open_note_with_archive(s)
    s.press_exactly("Archive this note")
    s.receipt(1 / 3)


ASIDE = "a name for the shed, someday"


def an_archived_note_with_unarchive(s):
    aside = [
        Note(at(1, 9, 12), ASIDE, mine=True, state="archived", triaged=at(1, 9, 30)),
        Note(
            at(2, 8, 40),
            "the old fence posts, if a project ever wants them",
            source="emacs",
            state="archived",
            triaged=at(2, 9, 0),
        ),
    ]
    s.open(PILE[:1] + HANDLED + aside + PILE[4:])
    s.handled()
    s.open_note(ASIDE)
    s.scroll(s.top_of(button(ASIDE)) - 260)


def every_state_side_by_side(s):
    def handled(hour, minute, text, state, **rest):
        return Note(
            at(0, hour, minute),
            text,
            mine=True,
            state=state,
            triaged=at(0, 16, 0),
            **rest,
        )

    s.open(
        [
            PILE[0],
            handled(15, 40, ASIDE, "archived"),
            handled(
                15,
                5,
                "the list view should remember its filter",
                "filed",
                targets=("arc:tray:list-filter",),
            ),
            PILE[2],
            handled(13, 58, "Order more twine for the bean rows", "done"),
            handled(13, 40, "whether the share sheet keeps the title", "discarded"),
            handled(13, 20, "the old fence posts, if a project wants them", "archived"),
            PILE[3],
        ]
    )
    s.handled()


def viewfinder(s, sideways=False, model=None, still_ms=0, ready=None):
    """Opens the viewfinder on the stand-in camera, held on its side with
    SIDEWAYS, listing the inputs of MODEL with stills of STILL_MS where
    given, and waits for its picture and its zoom, or READY. The motion
    sensor's reading is set before the viewfinder listens to it, as a
    browser whose sensor appears later sends no reading."""
    s.phone.inject(
        stand_in_camera(
            zoom={"min": 1, "max": 8, "step": 0.1},
            shapes=("4:3", "16:9", "1:1"),
            front=True,
            inputs=inputs_of(model) if model else None,
            still_ms=still_ms,
        )
    )
    s.browser.call(
        "Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5}
    )
    s.open(PILE)
    if sideways:
        s.browser.call(
            "Emulation.setSensorOverrideEnabled",
            {"enabled": True, "type": "accelerometer", "metadata": {"available": True}},
        )
        s.browser.call(
            "Emulation.setSensorOverrideReadings",
            {
                "type": "accelerometer",
                "reading": {"xyz": {"x": 9.8, "y": 0.2, "z": 0.4}},
            },
        )
    s.press_exactly("Take a photo")
    s.wait(
        ready
        or "document.getElementById('viewfinder').readyState >= 2"
        " && !document.getElementById('camera-zoom').hidden"
        " && !document.getElementById('camera-shape').hidden"
        " && !document.getElementById('camera-switch').hidden",
        what="the camera",
    )
    if sideways:
        s.wait(
            "document.getElementById('camera').hasAttribute('data-sideways')",
            what="the viewfinder held sideways",
        )


def shoot(s, count):
    """Takes COUNT photos, and lets the focus go, as a tap leaves no ring."""
    for n in range(1, count + 1):
        s.evaluate("document.getElementById('shutter').click()")
        s.wait(f"!!{button(f'Remove photo {n}')}", what=f"photo {n}", timeout=30)
        time.sleep(0.3)
    s.evaluate("document.activeElement.blur()")
    time.sleep(0.5)


def the_camera_viewfinder(s):
    viewfinder(s)
    shoot(s, 2)


def the_viewfinder_zoomed(s):
    viewfinder(s)
    shoot(s, 1)
    frame = s.evaluate(
        "(() => { const r = document.getElementById('camera-frame')"
        ".getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()"
    )
    pinch(s.browser, *frame, 40, 96)
    s.wait(
        "document.getElementById('camera-zoom').textContent === '2.4x'",
        what="the zoom at 2.4x",
    )


def the_viewfinder_held_sideways(s):
    viewfinder(s, sideways=True)
    shoot(s, 2)


def the_viewfinder_shapes_open(s):
    viewfinder(s)
    s.evaluate("document.getElementById('camera-shape').click()")
    s.wait(
        "document.querySelectorAll('#camera-shapes [role=radio]').length === 3",
        what="the shapes",
        timeout=30,
    )
    s.evaluate("document.activeElement.blur()")


def chips_ready(count):
    """An expression for the viewfinder's picture with COUNT lens chips."""
    return (
        "document.getElementById('viewfinder').readyState >= 2"
        f" && document.querySelectorAll('#camera-chips button').length === {count}"
        " && !document.getElementById('camera-shape').hidden"
        " && !document.getElementById('camera-switch').hidden"
    )


def the_viewfinder_lenses(s):
    viewfinder(s, model=PHONE_CAMERAS, ready=chips_ready(2))
    shoot(s, 2)


def the_viewfinder_pinched_to_the_ultrawide(s):
    viewfinder(s, model=PHONE_CAMERAS, ready=chips_ready(2))
    shoot(s, 1)
    frame = s.evaluate(
        "(() => { const r = document.getElementById('camera-frame')"
        ".getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()"
    )
    pinch(s.browser, *frame, 160, 80)
    s.browser.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    s.wait(
        "document.getElementById('viewfinder').readyState >= 2"
        " && document.querySelector('#camera-chips [aria-checked=true]')"
        "?.textContent === '0.5x'"
        " && !document.querySelector('#camera-chips [data-live]')",
        what="the ultrawide at 0.5x",
        timeout=10,
    )
    time.sleep(0.5)


def the_viewfinder_three_lenses(s):
    viewfinder(s, model=TELEPHOTO, ready=chips_ready(3))
    s.evaluate("document.activeElement.blur()")
    time.sleep(0.5)


def the_viewfinder_finding_lenses(s):
    viewfinder(
        s,
        model=PHONE_CAMERAS,
        still_ms=60000,
        ready="!document.getElementById('camera-finding').hidden",
    )
    s.evaluate("document.activeElement.blur()")
    time.sleep(0.5)


def pinch(browser, x, y, start, end, steps=12):
    """Two fingers at X, Y, START pixels apart, moved apart to END and
    left down."""

    def points(gap):
        return [
            {"x": x - gap / 2, "y": y, "id": 0},
            {"x": x + gap / 2, "y": y, "id": 1},
        ]

    browser.call(
        "Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": points(start)}
    )
    for step in range(1, steps + 1):
        gap = start + (end - start) * step / steps
        browser.call(
            "Input.dispatchTouchEvent",
            {"type": "touchMove", "touchPoints": points(gap)},
        )


VIEWER_IMAGE = "document.getElementById('viewer-image')"


def photo_shown(s):
    """Opens the note with a photo, taps the photo, and waits for it to
    show whole, decoded and at rest."""
    s.browser.call(
        "Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5}
    )
    s.open(PILE)
    s.open_note(BEAN_POLES)
    s.press_exactly("Photo 1 of 1")
    s.wait(
        f"!document.getElementById('viewer').hidden && {VIEWER_IMAGE}.complete"
        f" && {VIEWER_IMAGE}.naturalWidth > 0"
        f" && getComputedStyle({VIEWER_IMAGE}).visibility === 'visible'",
        what="the photo shown whole",
    )
    at_rest(s)


def at_rest(s):
    time.sleep(0.2)
    s.wait(f"{VIEWER_IMAGE}.getAnimations().length === 0", what="the photo at rest")


def a_photo_shown_whole(s):
    photo_shown(s)
    s.evaluate("document.activeElement.blur()")


def a_photo_zoomed_in(s):
    photo_shown(s)
    s.evaluate("document.activeElement.blur()")
    send = s.browser.call
    pinch(s.browser, WIDTH / 3, HEIGHT / 2, 80, 200)
    send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    at_rest(s)
    send(
        "Input.dispatchTouchEvent",
        {"type": "touchStart", "touchPoints": [{"x": 150, "y": 450, "id": 0}]},
    )
    for step in range(1, 21):
        point = {"x": 150 + 4 * step, "y": 450 + 2 * step, "id": 0}
        send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [point]})
        time.sleep(1 / 30)
    time.sleep(0.2)
    send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    at_rest(s)


def the_instance_band(s):
    s.open(PILE)


def an_update_ready(s):
    s.open(PILE)
    s.type("Tie the bean poles before Thursday")
    s.evaluate("document.getElementById('text').focus()")
    s.emulate(HEIGHT - KEYBOARD)
    s.wait("document.body.dataset.keyboard === 'up'", what="the keyboard")
    s.wait("navigator.serviceWorker.controller !== null", what="the worker")
    s.phone.server.version = NEXT_VERSION
    # Coming back to the front, the page looks for a new build.
    s.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    s.wait("document.body.dataset.update === 'ready'", what="the update", timeout=30)


def refused_as_too_old(s):
    s.phone.server.version = REFUSED_VERSION
    s.open(PILE)
    s.phone.server.min_client = NEXT_VERSION
    s.reload()
    s.wait(
        "[...document.querySelectorAll('#tree p')]"
        ".some((e) => e.textContent.startsWith('Update needed'))",
        what="the refusal",
    )


@dataclass
class Design:
    name: str
    drive: object
    config: dict = field(default_factory=dict)
    system: bool = False


SCREENS = [
    Design("home", home),
    Design("writing-a-note", writing_a_note),
    Design("recording", recording),
    Design(
        "record-held-to-discard", record_held_to_discard, {"discard_hold_ms": HOLD_MS}
    ),
    Design("just-sent", just_sent),
    Design("just-sent-a-note", just_sent_a_note),
    Design("a-draft-to-discard", a_draft_to_discard),
    Design("a-draft-discarded", a_draft_discarded),
    Design("an-opened-note", an_opened_note),
    Design("handled-and-settings", handled_and_settings),
    Design("the-keyboard-open", the_keyboard_open),
    Design("the-upload-queue", the_upload_queue, {"undo_seconds": 2}),
    Design("an-empty-tray-handled-off", an_empty_tray_handled_off),
    Design("an-empty-tray-handled-on", an_empty_tray_handled_on),
    Design("send-failed", send_failed, {"undo_seconds": 2}),
    Design(
        "an-error-over-a-failed-note", an_error_over_a_failed_note, {"undo_seconds": 2}
    ),
    Design("the-failed-notice-back", the_failed_notice_back, {"undo_seconds": 2}),
    Design("a-failed-note-opened", a_failed_note_opened, {"undo_seconds": 2}),
    Design("a-failed-note-discarded", a_failed_note_discarded, {"undo_seconds": 2}),
    Design("offline", offline, {"undo_seconds": 2}),
    Design("transcription-failed", transcription_failed),
    Design(
        "destinations-that-overflow",
        destinations_that_overflow,
        {
            "hints": [
                "arc",
                "karst",
                "garden",
                "kitchen",
                "workshop",
                "reading",
                "errands",
            ]
        },
    ),
    Design("hint-labels-with-add", hint_labels_with_add),
    Design("adding-a-hint-label", adding_a_hint_label),
    Design("adding-a-duplicate-hint-label", adding_a_duplicate_hint_label),
    Design("a-hint-label-removed", a_hint_label_removed),
    Design("settings-with-a-theme-chosen", settings_with_a_theme_chosen),
    Design("settings-following-the-system", settings_following_the_system, system=True),
    Design(
        "a-note-with-several-recordings-and-photos",
        a_note_with_several_recordings_and_photos,
    ),
    Design("a-note-from-another-device", a_note_from_another_device),
    Design("a-handled-note-with-restore", a_handled_note_with_restore),
    Design("an-open-note-with-archive", an_open_note_with_archive),
    Design("just-archived", just_archived),
    Design("an-archived-note-with-unarchive", an_archived_note_with_unarchive),
    Design("every-state-side-by-side", every_state_side_by_side),
    Design("the-camera-viewfinder", the_camera_viewfinder),
    Design("the-viewfinder-zoomed", the_viewfinder_zoomed),
    Design("the-viewfinder-held-sideways", the_viewfinder_held_sideways),
    Design("the-viewfinder-shapes-open", the_viewfinder_shapes_open),
    Design("the-viewfinder-lenses", the_viewfinder_lenses),
    Design(
        "the-viewfinder-pinched-to-the-ultrawide",
        the_viewfinder_pinched_to_the_ultrawide,
    ),
    Design("the-viewfinder-three-lenses", the_viewfinder_three_lenses),
    Design("the-viewfinder-finding-lenses", the_viewfinder_finding_lenses),
    Design("a-photo-shown-whole", a_photo_shown_whole),
    Design("a-photo-zoomed-in", a_photo_zoomed_in),
    Design(
        "the-instance-band",
        the_instance_band,
        {"instance_label": "Test copy: notes here are not kept"},
    ),
    Design("an-update-ready", an_update_ready),
    Design("refused-as-too-old", refused_as_too_old),
]


def draw(design, appearance, out, scratch, tools, tone, media, scale):
    theme, style, scheme = APPEARANCES[appearance]
    if design.system:
        theme, scheme = "system", "light" if appearance == "light" else "dark"
    # Short, as the browser keeps a socket in its profile.
    tmp = scratch / f"{SCREENS.index(design):02d}-{appearance}"
    tmp.mkdir()
    config = {
        **defaults(),
        "hints": HINTS,
        "undo_seconds": UNDO_SECONDS,
        **design.config,
    }
    phone = Phone(
        tmp,
        tools,
        tone,
        config,
        [f"--use-file-for-fake-video-capture={media.camera}"],
    )
    try:
        s = Screen(phone, media, scale)
        s.prepare(theme, style, scheme)
        design.drive(s)
        path = out / f"{design.name}-{appearance}.png"
        s.capture(path)
        return path
    finally:
        phone.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--scale", type=float, default=2)
    parser.add_argument("--appearance", default="light,dark,black")
    parser.add_argument("--only", action="append", default=[], metavar="NAME")
    args = parser.parse_args()
    appearances = [a for a in args.appearance.split(",") if a]
    for appearance in appearances:
        if appearance not in APPEARANCES:
            parser.error(
                f"no appearance {appearance!r}; one of {', '.join(APPEARANCES)}"
            )
    names = {design.name for design in SCREENS}
    for name in args.only:
        if name not in names:
            parser.error(f"no screen {name!r}")
    browser = find_browser()
    if browser is None:
        sys.exit("no Chromium-family browser found ($CHROMIUM or helium-browser)")
    node = shutil.which("node")
    if node is None:
        sys.exit("node is not installed")
    args.out.mkdir(parents=True, exist_ok=True)
    failed = []
    with tempfile.TemporaryDirectory() as directory:
        scratch = Path(directory)
        media = make_media(scratch)
        tone = _tone(scratch)
        for design in SCREENS:
            if args.only and design.name not in args.only:
                continue
            for appearance in appearances:
                try:
                    path = draw(
                        design,
                        appearance,
                        args.out,
                        scratch,
                        (browser, node),
                        tone,
                        media,
                        args.scale,
                    )
                except (AssertionError, RuntimeError) as error:
                    failed.append(f"{design.name}-{appearance}")
                    print(f"{design.name}-{appearance}: {error}", file=sys.stderr)
                    continue
                print(path, flush=True)
    if failed:
        sys.exit(f"not drawn: {', '.join(failed)}")


if __name__ == "__main__":
    main()
