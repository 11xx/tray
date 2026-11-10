// The photo worker: decodes, orients, scales and encodes photos, and makes
// their thumbnails, off the page's main thread. One photo is worked on at a
// time, so a dozen picked at once hold one decoded photo in memory, not a
// dozen.
//
// The page sends {id, file, keep, thumb}, {id, held, thumb} or {id, url,
// thumb, whole}: FILE a photo to make a part of, kept as it is with KEEP
// when it is of a type the service takes, else encoded as JPEG at QUALITY
// with its longer side at most LONGEST; HELD a part's photo, or URL the
// address of one, of which only the thumbnail is wanted; THUMB the
// thumbnail's side in pixels, and with WHOLE its longer side. The answer is {id, part, thumb,
// error}: PART {blob, type, sha256, size, width, height} for a FILE, THUMB
// an ImageBitmap of the decoded photo, a square cropped from its middle,
// or with WHOLE all of it, ERROR what failed, or null.
//
// Decoding applies the orientation the photo records, so what is encoded
// stands upright, and encoding writes only pixels: no EXIF, so no place or
// camera, survives it. QUALITY 0.85 keeps a phone photo of a page or a
// whiteboard sharp at the edges of its writing, where JPEG's artefacts
// show first, at about a quarter of the bytes of the camera's own file.

const LONGEST = 2560;
const QUALITY = 0.85;
const KEPT = new Set(["image/jpeg", "image/png", "image/webp"]);

async function hex(blob) {
  const digest = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// A square of BITMAP's middle, SIDE pixels across.
function thumbnail(bitmap, side) {
  const crop = Math.min(bitmap.width, bitmap.height);
  return createImageBitmap(bitmap, (bitmap.width - crop) / 2, (bitmap.height - crop) / 2, crop, crop,
                           {resizeWidth: side, resizeHeight: side, resizeQuality: "medium"});
}

// All of BITMAP, at most SIDE pixels on its longer side.
function whole(bitmap, side) {
  const scale = Math.min(1, side / Math.max(bitmap.width, bitmap.height));
  return createImageBitmap(bitmap, {resizeWidth: Math.max(1, Math.round(bitmap.width * scale)),
                                    resizeHeight: Math.max(1, Math.round(bitmap.height * scale)),
                                    resizeQuality: "medium"});
}

// BITMAP as a JPEG at most LONGEST pixels on its longer side.
async function encoded(bitmap) {
  const scale = Math.min(1, LONGEST / Math.max(bitmap.width, bitmap.height));
  const width = Math.max(1, Math.round(bitmap.width * scale));
  const height = Math.max(1, Math.round(bitmap.height * scale));
  const canvas = new OffscreenCanvas(width, height);
  const context = canvas.getContext("2d", {alpha: false});
  context.fillStyle = "#ffffff"; // a transparent PNG's ground
  context.fillRect(0, 0, width, height);
  context.imageSmoothingQuality = "high";
  context.drawImage(bitmap, 0, 0, width, height);
  const blob = await canvas.convertToBlob({type: "image/jpeg", quality: QUALITY});
  return {blob, width, height};
}

async function work({id, file, held, url, keep, thumb, whole: all}) {
  const source = file ?? held ?? (await fetched(url));
  const bitmap = await createImageBitmap(source, {imageOrientation: "from-image"});
  try {
    const small = await (all ? whole : thumbnail)(bitmap, thumb);
    if (!file) return {id, part: null, thumb: small, error: null};
    const made = keep && KEPT.has(source.type)
      ? {blob: source, width: bitmap.width, height: bitmap.height}
      : await encoded(bitmap);
    const {blob, width, height} = made;
    const part = {blob, type: blob.type, sha256: await hex(blob), size: blob.size, width, height};
    return {id, part, thumb: small, error: null};
  } finally {
    bitmap.close();
  }
}

async function fetched(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.blob();
}

let turn = Promise.resolve();

self.onmessage = ({data}) => {
  turn = turn.then(async () => {
    let answer;
    try {
      answer = await work(data);
    } catch (failure) {
      answer = {id: data.id, part: null, thumb: null, error: String(failure?.message ?? failure)};
    }
    self.postMessage(answer, answer.thumb ? [answer.thumb] : []);
  });
};
