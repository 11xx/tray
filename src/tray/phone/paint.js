// The drawing worker: draws the content's tiles and the dock off the page's
// main thread, and answers each of the host's requests with the bitmaps it
// drew, which the host shows in the same task as everything else the
// request's layout changed, so the canvases and the page never show two
// different layouts at once.
//
// The host sends, in order on one channel:
//   {font: {family, url, weight}}, once, before anything is drawn;
//   {images: [[handle, bitmap]]}, bitmaps the image commands name from
//     then on, sent ahead of any request that draws them;
//   {forget: [handle]}, images no command names any more;
//   {id, content, tiles, dock}, a request: CONTENT, when present, the
//     content's commands from now on ({copyCommands' fields, background,
//     width, density, tile}); TILES, [{index, key}], the tiles to draw from
//     them; DOCK, when present, the dock's commands ({copyCommands' fields,
//     hashes, background, height, width, density, scroll}, SCROLL how far
//     the destinations' row is scrolled).
// It answers each request, whatever fails, with {id, tiles: [{index, key,
// bitmap}], dock, error} (draw.js's painting): DOCK the dock's strips drawn,
// [{index, bitmap}], or null, ERROR what failed, or null.

import {painting} from "./draw.js";

let paint = null;
let ready = null;
const images = new Map();

async function loadFont({family, url, weight}) {
  try {
    const face = new FontFace(family, `url(${url})`, {weight});
    self.fonts.add(await face.load());
  } catch {
    // Offline before the font was ever cached: the platform's faces stand in.
  }
  paint = painting(`${family}, sans-serif`, images);
}

self.onmessage = async ({data}) => {
  if (data.font) {
    ready = loadFont(data.font);
    return;
  }
  if (data.images) {
    for (const [handle, bitmap] of data.images) images.set(handle, bitmap);
    return;
  }
  await ready;
  if (data.forget) {
    for (const handle of data.forget) {
      images.get(handle)?.close();
      images.delete(handle);
    }
    return;
  }
  const answer = paint.answer(data);
  const moved = answer.tiles.map((t) => t.bitmap);
  for (const strip of answer.dock ?? []) moved.push(strip.bitmap);
  try {
    self.postMessage(answer, moved);
  } catch (failure) {
    self.postMessage({id: data.id, tiles: [], dock: null, error: String(failure?.message ?? failure)});
  }
};
