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
  cameras shows.

Every still is a JPEG whose left half is blue and right half red, small so
it encodes quickly. getPhotoCapabilities() answers a 4032 by 3024 sensor's
size ranges, the main camera of a phone of 2019, and getPhotoSettings() its
fill light at "auto".
"""

import json

SCRIPT = """
(() => {
  const ZOOM = %(zoom)s, SHAPES = %(shapes)s, PORTRAIT = %(portrait)s, FRONT = %(front)s;
  window.__zooms = [];
  window.__shots = [];
  if (ZOOM) {
    const proto = MediaStreamTrack.prototype;
    const {getCapabilities, getSettings, applyConstraints} = proto;
    const held = new WeakMap();
    proto.getCapabilities = function () {
      const caps = getCapabilities.call(this);
      return this.kind === "video" ? {...caps, zoom: ZOOM} : caps;
    };
    proto.getSettings = function () {
      const settings = getSettings.call(this);
      return this.kind === "video" ? {...settings, zoom: held.get(this) ?? ZOOM.min} : settings;
    };
    proto.applyConstraints = async function (constraints) {
      const asked = (constraints?.advanced ?? []).find((set) => "zoom" in set)?.zoom ?? constraints?.zoom;
      if (asked === undefined) return applyConstraints.call(this, constraints);
      window.__zooms.push(asked);
      held.set(this, asked);
    };
  }
  if (FRONT) {
    const media = navigator.mediaDevices;
    const enumerate = media.enumerateDevices.bind(media);
    media.enumerateDevices = async () => [
      ...(await enumerate()), {deviceId: "front", kind: "videoinput", label: "Front", groupId: ""},
    ];
  }
  const near = (ratio, w, h) => Math.abs(ratio - w / h) < 0.02;
  ImageCapture.prototype.getPhotoCapabilities = async () => ({
    imageWidth: {min: 160, max: 4032, step: 1}, imageHeight: {min: 120, max: 3024, step: 1},
    fillLightMode: ["off", "auto", "flash"], redEyeReduction: "controllable",
  });
  ImageCapture.prototype.getPhotoSettings = async () => ({fillLightMode: "auto", imageWidth: 4032, imageHeight: 3024});
  ImageCapture.prototype.takePhoto = async (settings = {}) => {
    window.__shots.push(settings);
    const w = settings.imageWidth, h = settings.imageHeight;
    const ratio = w && h ? Math.max(w, h) / Math.min(w, h) : 4 / 3;
    let [long, short] = [400, 300];
    if (SHAPES.includes("16:9") && near(ratio, 16, 9)) [long, short] = [480, 270];
    if (SHAPES.includes("1:1") && near(ratio, 1, 1)) [long, short] = [300, 300];
    const [width, height] = PORTRAIT ? [short, long] : [long, short];
    const canvas = new OffscreenCanvas(width, height), context = canvas.getContext("2d");
    context.fillStyle = "#0000ff"; context.fillRect(0, 0, width / 2, height);
    context.fillStyle = "#ff0000"; context.fillRect(width / 2, 0, width - width / 2, height);
    return canvas.convertToBlob({type: "image/jpeg", quality: 0.9});
  };
})();
"""


def camera(zoom=None, shapes=("4:3",), portrait=False, front=False):
    """The stand-in camera's script: ZOOM {min, max, step} or None, the
    still SHAPES it makes, PORTRAIT stills, and a FRONT camera listed."""
    return SCRIPT % {
        "zoom": json.dumps(zoom),
        "shapes": json.dumps(list(shapes)),
        "portrait": json.dumps(portrait),
        "front": json.dumps(front),
    }
