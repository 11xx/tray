"""A camera with the features the headless browser's fake camera lacks.

The fake camera has no zoom, one fixed size, and an ImageCapture that
answers with that size whatever is asked. `camera` gives a script to run
before the page's own (Phone.inject) that adds what a phone camera has, as
Chrome on Android reports it:

- ZOOM, {min, max, step} or None: the video track's `zoom` capability and
  setting, and applyConstraints taking it, each value asked for kept in
  window.__zooms;
- SHAPES, the still shapes takePhoto() makes, of "4:3", "16:9" and "1:1":
  asked for a size of one of them, it answers a photo of that shape, else
  one of its whole frame, 4:3; every PhotoSettings it is given is kept in
  window.__shots;
- PORTRAIT: its stills stand upright, 3 by 4, as a phone held upright with
  the screen in portrait takes them, rather than 4 by 3;
- FRONT: a front camera listed beside it, as a phone has, so Switch
  cameras shows;
- INPUTS: the phone's video inputs, in place of the fake camera's one, as
  `inputs_of` makes them. Each is listed with its label and, through
  getCapabilities(), the side it faces; getUserMedia opens the one asked
  for by device ID, or a side's default by facingMode, each time on the
  fake camera's picture, and keeps its ID in window.__opened. Its track
  says its device ID, side and zoom, and its stills record its focal
  lengths in their EXIF: FocalLength (0x920a) and FocalLengthIn35mmFilm
  (0xa405), where it has them. Each still's input is kept in
  window.__shotBy, beside window.__shots, and window.__list(inputs) lists
  others from then on, as a phone's browser that comes to reach more of
  its cameras does.
- STILL_MS: how long each still takes.

Every still is a JPEG whose left half is blue and right half red, small so
it encodes quickly. getPhotoCapabilities() answers a 4032 by 3024 sensor's
size ranges, down to 160 by 120, the main camera of a phone of 2019, and
getPhotoSettings() its fill light at "auto".
"""

import hashlib
import json

SCRIPT = """
(() => {
  const ZOOM = %(zoom)s, SHAPES = %(shapes)s, PORTRAIT = %(portrait)s, FRONT = %(front)s;
  let INPUTS = %(inputs)s;
  const STILL_MS = %(still_ms)s;
  window.__zooms = [];
  window.__shots = [];
  window.__shotBy = [];
  window.__opened = [];
  window.__list = (inputs) => { INPUTS = inputs; };
  const media = navigator.mediaDevices;
  const proto = MediaStreamTrack.prototype;
  const {getCapabilities, getSettings, applyConstraints} = proto;
  const inputOf = new WeakMap();
  const zoomOf = (track) => {
    const input = inputOf.get(track);
    return input && "zoom" in input ? input.zoom : ZOOM;
  };
  const held = new WeakMap();
  proto.getCapabilities = function () {
    const caps = getCapabilities.call(this);
    if (this.kind !== "video") return caps;
    const input = inputOf.get(this), zoom = zoomOf(this);
    return {...caps, ...(zoom ? {zoom} : {}),
            ...(input ? {deviceId: input.id, facingMode: [input.facing]} : {})};
  };
  proto.getSettings = function () {
    const settings = getSettings.call(this);
    if (this.kind !== "video") return settings;
    const input = inputOf.get(this), zoom = zoomOf(this);
    return {...settings, ...(zoom ? {zoom: held.get(this) ?? zoom.min} : {}),
            ...(input ? {deviceId: input.id, facingMode: input.facing} : {})};
  };
  proto.applyConstraints = async function (constraints) {
    const asked = (constraints?.advanced ?? []).find((set) => "zoom" in set)?.zoom ?? constraints?.zoom;
    if (asked === undefined || !zoomOf(this)) return applyConstraints.call(this, constraints);
    window.__zooms.push(asked);
    held.set(this, asked);
  };
  const enumerate = media.enumerateDevices.bind(media);
  media.enumerateDevices = async () => {
    const devices = await enumerate();
    if (INPUTS) {
      return [
        ...devices.filter((d) => d.kind !== "videoinput"),
        ...INPUTS.map((input) => ({
          deviceId: input.id, kind: "videoinput", label: input.label, groupId: "",
          getCapabilities: () => ({deviceId: input.id, facingMode: [input.facing]}),
        })),
      ];
    }
    return FRONT ? [...devices, {deviceId: "front", kind: "videoinput", label: "Front", groupId: ""}] : devices;
  };
  const getUserMedia = media.getUserMedia.bind(media);
  media.getUserMedia = async (constraints) => {
    const video = constraints?.video;
    if (!INPUTS || !video) return getUserMedia(constraints);
    const {deviceId, facingMode, ...rest} = video === true ? {} : video;
    const id = deviceId?.exact ?? deviceId;
    const side = facingMode?.ideal ?? facingMode ?? "environment";
    const input = id !== undefined ? INPUTS.find((each) => each.id === id)
      : INPUTS.find((each) => each.default && each.facing === side) ?? INPUTS.find((each) => each.default);
    if (!input) throw new DOMException("No camera has that device ID", "OverconstrainedError");
    const stream = await getUserMedia({...constraints, video: Object.keys(rest).length ? rest : true});
    for (const track of stream.getVideoTracks()) inputOf.set(track, input);
    window.__opened.push(input.id);
    return stream;
  };
  // An APP1 segment of EXIF recording focal length MM and its 35 mm
  // equivalent EQ, little-endian.
  const exif = (mm, eq) => {
    const entries = [...(mm ? [[0x920a, 5]] : []), ...(eq ? [[0xa405, 3]] : [])];
    const ifd = 26, rational = ifd + 2 + entries.length * 12 + 4;
    const tiff = new DataView(new ArrayBuffer(rational + 8));
    tiff.setUint16(0, 0x4949);
    tiff.setUint16(2, 42, true);
    tiff.setUint32(4, 8, true);
    tiff.setUint16(8, 1, true);
    tiff.setUint16(10, 0x8769, true);
    tiff.setUint16(12, 4, true);
    tiff.setUint32(14, 1, true);
    tiff.setUint32(18, ifd, true);
    tiff.setUint16(ifd, entries.length, true);
    entries.forEach(([tag, type], n) => {
      const at = ifd + 2 + n * 12;
      tiff.setUint16(at, tag, true);
      tiff.setUint16(at + 2, type, true);
      tiff.setUint32(at + 4, 1, true);
      if (type === 5) tiff.setUint32(at + 8, rational, true);
      else tiff.setUint16(at + 8, eq, true);
    });
    tiff.setUint32(rational, Math.round(mm * 100), true);
    tiff.setUint32(rational + 4, 100, true);
    const head = new DataView(new ArrayBuffer(10));
    head.setUint16(0, 0xffe1);
    head.setUint16(2, 8 + tiff.byteLength);
    head.setUint32(4, 0x45786966);
    return [head, tiff];
  };
  const near = (ratio, w, h) => Math.abs(ratio - w / h) < 0.02;
  ImageCapture.prototype.getPhotoCapabilities = async () => ({
    imageWidth: {min: 160, max: 4032, step: 1}, imageHeight: {min: 120, max: 3024, step: 1},
    fillLightMode: ["off", "auto", "flash"], redEyeReduction: "controllable",
  });
  ImageCapture.prototype.getPhotoSettings = async () => ({fillLightMode: "auto", imageWidth: 4032, imageHeight: 3024});
  ImageCapture.prototype.takePhoto = async function (settings = {}) {
    const input = inputOf.get(this.track);
    window.__shots.push(settings);
    window.__shotBy.push(input?.id ?? null);
    if (STILL_MS) await new Promise((done) => setTimeout(done, STILL_MS));
    const w = settings.imageWidth, h = settings.imageHeight;
    const ratio = w && h ? Math.max(w, h) / Math.min(w, h) : 4 / 3;
    let [long, short] = [400, 300];
    if (SHAPES.includes("16:9") && near(ratio, 16, 9)) [long, short] = [480, 270];
    if (SHAPES.includes("1:1") && near(ratio, 1, 1)) [long, short] = [300, 300];
    const [width, height] = PORTRAIT ? [short, long] : [long, short];
    const canvas = new OffscreenCanvas(width, height), context = canvas.getContext("2d");
    context.fillStyle = "#0000ff"; context.fillRect(0, 0, width / 2, height);
    context.fillStyle = "#ff0000"; context.fillRect(width / 2, 0, width - width / 2, height);
    const jpeg = await canvas.convertToBlob({type: "image/jpeg", quality: 0.9});
    if (!input?.mm && !input?.eq) return jpeg;
    return new Blob([jpeg.slice(0, 2), ...exif(input.mm, input.eq), jpeg.slice(2)], {type: "image/jpeg"});
  };
})();
"""

# A phone of 2019 as Chrome lists its cameras: on the back the ultrawide,
# 1.8 mm, 13 mm equivalent, and the main lens, 4.3 mm, 26 mm; on the front
# one 3.25 mm lens, listed whole at 25 mm and cropped at 31 mm. Its 2x
# telephoto is hidden from the browser. Front first, and on each side the
# camera facingMode opens first, as Chrome lists them: on the back that is
# the ultrawide.
PHONE = [
    {
        "label": "camera 1, facing front",
        "facing": "user",
        "mm": 3.25,
        "eq": 25,
        "default": True,
    },
    {"label": "camera 3, facing front", "facing": "user", "mm": 3.25, "eq": 31},
    {
        "label": "camera 2, facing back",
        "facing": "environment",
        "mm": 1.8,
        "eq": 13,
        "default": True,
    },
    {"label": "camera 0, facing back", "facing": "environment", "mm": 4.3, "eq": 26},
]
# The same phone with its telephoto listed: 6 mm, 52 mm equivalent.
TELEPHOTO = [
    *PHONE,
    {"label": "camera 4, facing back", "facing": "environment", "mm": 6, "eq": 52},
]


def inputs_of(model, seed="", zoom=None):
    """MODEL's inputs, each with a device ID made from SEED and its label,
    opaque as Chrome's are, and ZOOM where given."""
    made = []
    for each in model:
        digest = hashlib.sha256(f"{seed}{each['label']}".encode()).hexdigest()
        made.append({**each, "id": digest, **({"zoom": zoom} if zoom else {})})
    return made


def camera(
    zoom=None, shapes=("4:3",), portrait=False, front=False, inputs=None, still_ms=0
):
    """The stand-in camera's script: ZOOM {min, max, step} or None, the
    still SHAPES it makes, PORTRAIT stills, a FRONT camera listed, the
    phone's video INPUTS in place of the fake camera's, and STILL_MS a
    still."""
    return SCRIPT % {
        "zoom": json.dumps(zoom),
        "shapes": json.dumps(list(shapes)),
        "portrait": json.dumps(portrait),
        "front": json.dumps(front),
        "inputs": json.dumps(inputs),
        "still_ms": json.dumps(still_ms),
    }
