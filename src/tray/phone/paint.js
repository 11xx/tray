// The drawing worker: draws the content's tiles and the dock off the page's
// main thread, and answers each of the host's requests with the bitmaps it
// drew, which the host shows in the same task as everything else the
// request's layout changed, so the canvases and the page never show two
// different layouts at once.
//
// The host sends, in order on one channel:
//   {font: {family, url, weight}}, once, before anything is drawn;
//   {id, content, tiles, dock}, a request: CONTENT, when present, the
//     content's commands from now on ({copyCommands' fields, background,
//     width, density, tile}); TILES, [{index, key}], the tiles to draw from
//     them; DOCK, when present, the dock's commands ({copyCommands' fields,
//     hashes, background, height, width, density}).
// It answers each request with {id, tiles: [{index, key, bitmap}], dock},
// DOCK the dock's bitmap or null.
//
// A tile is drawn on one scratch canvas and handed over whole. The dock
// keeps a canvas of its own, so a frame that changes part of it, as a
// recording's timer and meter do, draws that part alone and hands over a
// copy.

import {CLIP, UNCLIP, copiedCommands, drawer, eachTile} from "./draw.js";

let draw = null;
let ready = null;
let content = null; // the content's commands, as the last request that sent them
const tile = new OffscreenCanvas(1, 1);
const dock = {canvas: new OffscreenCanvas(1, 1), out: new OffscreenCanvas(1, 1),
              look: "", hashes: new Uint32Array(0), commands: []};

async function loadFont({family, url, weight}) {
  try {
    const face = new FontFace(family, `url(${url})`, {weight});
    self.fonts.add(await face.load());
  } catch {
    // Offline before the font was ever cached: the platform's faces stand in.
  }
  draw = drawer(`${family}, sans-serif`);
}

// The part of the dock that differs between what WAS drawn and COMMANDS
// with HASHES: the boxes of the commands that are new, and of those that
// are gone; null for all of it when a clip is among them. A command the
// same before and after is the same wherever it falls in the order, as the
// dock does not reorder what it draws.
function changed(was, commands, hashes) {
  const before = new Map();
  was.hashes.forEach((hash, i) => before.set(hash, [...(before.get(hash) ?? []), was.commands[i]]));
  const boxes = [];
  hashes.forEach((hash, i) => {
    const same = before.get(hash);
    if (same?.length) same.pop();
    else boxes.push(commands[i]);
  });
  for (const gone of before.values()) boxes.push(...gone);
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const c of boxes) {
    if (c.kind === CLIP || c.kind === UNCLIP) return null;
    x0 = Math.min(x0, c.x);
    y0 = Math.min(y0, c.y);
    x1 = Math.max(x1, c.x + c.w);
    y1 = Math.max(y1, c.y + c.h);
  }
  return x1 > x0 ? {x: x0, y: y0, w: x1 - x0, h: y1 - y0} : {x: 0, y: 0, w: 0, h: 0};
}

function drawTile(index) {
  const {commands, background, width, density} = content;
  const height = content.tile;
  const shown = [];
  eachTile(commands.words, commands.count, height, (c, first, last) => {
    if (first <= index && index <= last) shown.push(commands.at(c));
  });
  draw(tile, shown, background, index * height, width, height, density);
  return tile.transferToImageBitmap();
}

function drawDock(sent) {
  const list = copiedCommands(sent);
  const commands = Array.from({length: list.count}, (_, i) => list.at(i));
  const hashes = new Uint32Array(sent.hashes);
  const look = `${sent.width} ${sent.density} ${sent.background} ${sent.height}`;
  const w = Math.round(sent.width * sent.density), h = Math.round(sent.height * sent.density);
  const fresh = dock.canvas.width !== w || dock.canvas.height !== h;
  const dirty = look === dock.look && !fresh ? changed(dock, commands, hashes) : null;
  draw(dock.canvas, commands, sent.background, 0, sent.width, sent.height, sent.density, dirty);
  Object.assign(dock, {look, hashes, commands});
  if (dock.out.width !== w || dock.out.height !== h) {
    dock.out.width = w;
    dock.out.height = h;
  }
  if (w === 0 || h === 0) return null;
  dock.out.getContext("2d", {alpha: false}).drawImage(dock.canvas, 0, 0);
  return dock.out.transferToImageBitmap();
}

self.onmessage = async ({data}) => {
  if (data.font) {
    ready = loadFont(data.font);
    return;
  }
  await ready;
  if (data.content) content = {...data.content, commands: copiedCommands(data.content)};
  const tiles = (data.tiles ?? []).map(({index, key}) => ({index, key, bitmap: drawTile(index)}));
  const bitmap = data.dock ? drawDock(data.dock) : null;
  const moved = tiles.map((t) => t.bitmap);
  if (bitmap) moved.push(bitmap);
  self.postMessage({id: data.id, tiles, dock: bitmap}, moved);
};
