// Draws commands (phone/kit/kit.h) on 2D canvases whose backing stores are
// their CSS size times the device pixel ratio, so lines and text land on
// device pixels. A canvas shows one band of the commands' plane: a tile of
// the content, or the dock. Text is drawn a line at a time, as layout broke
// it, from a start and a baseline rounded to device pixels, with the font's
// box centred on the command's line box; a line too wide for its box is cut
// there with an ellipsis. It runs in the drawing worker (paint.js), on
// commands the host copies out of the module's memory, on the page itself
// once that worker has failed, and in the tests' node harness, which reads
// them in place.

export const RECT = 1, BORDER = 2, TEXT = 3, CLIP = 4, UNCLIP = 5;
const COMMAND = 48, HEADER = 16, WORDS = COMMAND / 4;
const MAX_CLIPS = 32; // clips open at once
const ELLIPSIS = "\u2026";
const CUTS_KEPT = 1024; // lines kept cut, at most

// Colours as CSS, kept: a recording redraws the dock every frame.
const styles = new Map();
export const css = (rgba) => {
  let style = styles.get(rgba);
  if (style === undefined) {
    style = `rgba(${rgba >>> 24},${(rgba >>> 16) & 255},${(rgba >>> 8) & 255},${(rgba & 255) / 255})`;
    styles.set(rgba, style);
  }
  return style;
};

const decoder = new TextDecoder();

/** The frame header at ADDRESS in MEMORY, its commands left in place:
 *  {count, height, background, generation, at}, at the address of the
 *  first command. The commands, and the text they name, stay valid until
 *  the module's next layout of that part or the host's next write of the
 *  state. */
export function readHeader(memory, address) {
  const view = new DataView(memory.buffer);
  return {
    count: view.getUint32(address, true),
    height: view.getFloat32(address + 4, true),
    background: view.getUint32(address + 8, true),
    generation: view.getUint32(address + 12, true),
    at: address + HEADER,
  };
}

/** The hashes of HEADER's commands (kit_command's hash), in order. */
export function readHashes(memory, header) {
  const words = new Uint32Array(memory.buffer, header.at, header.count * WORDS);
  const hashes = new Uint32Array(header.count);
  for (let i = 0; i < header.count; i++) hashes[i] = words[i * WORDS + 11];
  return hashes;
}

// Command I of the commands in WORDS, its text's bytes read by TEXT(address, length).
function command(words, floats, i, text) {
  const at = i * WORDS;
  const kind = words[at];
  return {kind, x: floats[at + 1], y: floats[at + 2], w: floats[at + 3], h: floats[at + 4],
          color: words[at + 5], radius: kind === TEXT ? 0 : floats[at + 6], cut: kind === TEXT && words[at + 6] !== 0,
          size: floats[at + 7], weight: words[at + 8], text: kind === TEXT ? text(words[at + 9], words[at + 10]) : ""};
}

/** Command I of HEADER (readHeader) as {kind, x, y, w, h, color, radius,
 *  cut, size, weight, text}. */
export function readCommand(memory, header, i) {
  const words = new Uint32Array(memory.buffer, header.at + COMMAND * i, WORDS);
  const floats = new Float32Array(words.buffer, words.byteOffset, WORDS);
  return command(words, floats, 0, (at, length) => decoder.decode(new Uint8Array(memory.buffer, at, length)));
}

/** HEADER's commands (readHeader), with the text they name, copied out of
 *  MEMORY so they can be sent on: {count, words, text}, WORDS the
 *  commands' bytes and TEXT their texts' bytes one after another, each
 *  text command naming its own by its offset in TEXT. The module's texts lie
 *  far apart, its literals far from what a layout wrote, so each is
 *  copied alone. */
export function copyCommands(memory, header) {
  const words = new Uint32Array(memory.buffer, header.at, header.count * WORDS).slice();
  let size = 0;
  for (let at = 0; at < words.length; at += WORDS) {
    if (words[at] === TEXT) size += words[at + 10];
  }
  const text = new Uint8Array(size), bytes = new Uint8Array(memory.buffer);
  let used = 0;
  for (let at = 0; at < words.length; at += WORDS) {
    if (words[at] !== TEXT) continue;
    const from = words[at + 9], length = words[at + 10];
    text.set(bytes.subarray(from, from + length), used);
    words[at + 9] = used;
    used += length;
  }
  return {count: header.count, words: words.buffer, text: text.buffer};
}

/** The commands of COPY (copyCommands): {count, at(i)}, AT answering
 *  command I as readCommand does. */
export function copiedCommands(copy) {
  const words = new Uint32Array(copy.words), floats = new Float32Array(copy.words);
  const bytes = new Uint8Array(copy.text);
  const text = (at, length) => decoder.decode(bytes.subarray(at, at + length));
  return {count: copy.count, words, at: (i) => command(words, floats, i, text)};
}

/** Calls VISIT(c, first, last, hash) for each of the COUNT commands in
 *  WORDS, with the first and last of the TILE-tall bands of their plane it
 *  draws in: a clip's commands only where the clip reaches, and each
 *  clip's end with it. */
export function eachTile(words, count, tile, visit) {
  const floats = new Float32Array(words.buffer, words.byteOffset, count * WORDS);
  const clips = new Int32Array(2 * MAX_CLIPS);
  let depth = 0;
  for (let c = 0; c < count; c++) {
    const kind = words[c * WORDS], y = floats[c * WORDS + 2], h = floats[c * WORDS + 4];
    let first, last;
    if (kind === UNCLIP && depth > 0) {
      depth--;
      first = clips[depth * 2];
      last = clips[depth * 2 + 1];
    } else if (kind === UNCLIP) {
      first = 0;
      last = -1;
    } else {
      first = Math.max(0, Math.floor(y / tile));
      last = Math.max(first, Math.ceil((y + h) / tile) - 1);
      if (depth > 0) {
        first = Math.max(first, clips[depth * 2 - 2]);
        last = Math.min(last, clips[depth * 2 - 1]);
      }
      if (kind === CLIP && depth < MAX_CLIPS) {
        clips[depth * 2] = first;
        clips[depth * 2 + 1] = last;
        depth++;
      }
    }
    visit(c, first, last, words[c * WORDS + 11]);
  }
}

/** The commands of the frame header at ADDRESS in MEMORY: {height,
 *  background, commands: [readCommand's]}. */
export function readFrame(memory, address) {
  const header = readHeader(memory, address);
  const commands = [];
  for (let i = 0; i < header.count; i++) commands.push(readCommand(memory, header, i));
  return {height: header.height, background: header.background, commands};
}

/** Whether the hash lists A and B (readHashes) are the same. */
export function same(a, b) {
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
  return true;
}

/** A drawer of commands in the font family FAMILY. */
export function drawer(family) {
  const contexts = new WeakMap();
  const drops = new Map();
  const measurer = new OffscreenCanvas(1, 1).getContext("2d");
  // How far below the middle of its line a font's baseline sits, with the
  // font's ascent and descent centred on the line.
  const dropOf = (font) => {
    let drop = drops.get(font);
    if (drop === undefined) {
      measurer.font = font;
      const m = measurer.measureText("Hg");
      drop = (m.fontBoundingBoxAscent - m.fontBoundingBoxDescent) / 2;
      drops.set(font, drop);
    }
    return drop;
  };

  // TEXT in FONT as drawn in WIDTH: whole when it fits, else its longest
  // start, at a character, that fits with an ellipsis after it. Kept, as a
  // tile and the dock draw the same lines again.
  const cuts = new Map();
  const cutTo = (text, font, width) => {
    const key = `${font}|${width}|${text}`;
    let shown = cuts.get(key);
    if (shown !== undefined) return shown;
    measurer.font = font;
    const measure = (s) => measurer.measureText(s).width;
    shown = text;
    if (measure(text) > width + 0.5) {
      const room = width + 0.5 - measure(ELLIPSIS);
      const starts = [];
      for (let i = 0; i < text.length; i += text.codePointAt(i) > 0xffff ? 2 : 1) starts.push(i);
      let lo = 0, hi = starts.length - 1;
      while (lo < hi) {
        const mid = (lo + hi + 1) >> 1;
        if (measure(text.slice(0, starts[mid])) <= room) lo = mid;
        else hi = mid - 1;
      }
      shown = text.slice(0, starts[lo]).trimEnd() + ELLIPSIS;
    }
    if (cuts.size >= CUTS_KEPT) cuts.clear();
    cuts.set(key, shown);
    return shown;
  };

  /** Draws COMMANDS on CANVAS, which shows the band of their plane from y
   *  TOP that is WIDTH by HEIGHT, at DENSITY device pixels a CSS pixel, over
   *  BACKGROUND. The canvas is opaque. With DIRTY, {x, y, w, h} in the
   *  plane, only that part is drawn again, the rest left as it was. */
  return function draw(canvas, commands, background, top, width, height, density, dirty = null) {
    const w = Math.round(width * density), h = Math.round(height * density);
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    let ctx = contexts.get(canvas);
    if (ctx === undefined) {
      ctx = canvas.getContext("2d", {alpha: false});
      contexts.set(canvas, ctx);
    }
    const grid = (v) => Math.round(v * density) / density;
    ctx.setTransform(density, 0, 0, density, 0, 0);
    ctx.save();
    ctx.fillStyle = css(background);
    if (dirty === null) {
      ctx.fillRect(0, 0, width, height);
      ctx.translate(0, -top);
    } else {
      ctx.translate(0, -top);
      // Whole device pixels, so the edge of what is drawn again blends
      // with nothing left from before.
      const x = Math.floor(dirty.x * density) / density, y = Math.floor(dirty.y * density) / density;
      dirty = {x, y, w: Math.ceil((dirty.x + dirty.w) * density) / density - x,
               h: Math.ceil((dirty.y + dirty.h) * density) / density - y};
      ctx.beginPath();
      ctx.rect(dirty.x, dirty.y, dirty.w, dirty.h);
      ctx.clip();
      ctx.fillRect(dirty.x, dirty.y, dirty.w, dirty.h);
    }
    const away = (c) => dirty !== null && (c.x > dirty.x + dirty.w || c.x + c.w < dirty.x ||
                                           c.y > dirty.y + dirty.h || c.y + c.h < dirty.y);
    // Opaque rects of one colour in a row fill as one path.
    let filling = null;
    const fill = () => {
      if (filling !== null) ctx.fill();
      filling = null;
    };
    let clips = 0;
    for (const c of commands) {
      if (c.kind !== RECT) fill();
      if (c.kind !== CLIP && c.kind !== UNCLIP && away(c)) continue;
      switch (c.kind) {
        case RECT:
          if (filling !== c.color || (c.color & 255) !== 255) {
            fill();
            ctx.fillStyle = css(c.color);
            ctx.beginPath();
            filling = c.color;
          }
          ctx.roundRect(c.x, c.y, c.w, c.h, Math.min(c.radius, c.w / 2, c.h / 2));
          break;
        case BORDER: {
          const half = c.size / 2;
          ctx.strokeStyle = css(c.color);
          ctx.lineWidth = c.size;
          ctx.beginPath();
          ctx.roundRect(c.x + half, c.y + half, c.w - c.size, c.h - c.size,
                        Math.max(0, Math.min(c.radius - half, c.w / 2, c.h / 2)));
          ctx.stroke();
          break;
        }
        case TEXT: {
          const font = `${c.weight} ${c.size}px ${family}`;
          ctx.font = font;
          ctx.fillStyle = css(c.color);
          ctx.textBaseline = "alphabetic";
          ctx.fillText(c.cut ? cutTo(c.text, font, c.w) : c.text, grid(c.x), top + grid(c.y - top + c.h / 2 + dropOf(font)));
          break;
        }
        case CLIP:
          ctx.save();
          clips += 1;
          ctx.beginPath();
          ctx.rect(c.x, c.y, c.w, c.h);
          ctx.clip();
          break;
        case UNCLIP:
          if (clips > 0) {
            ctx.restore();
            clips -= 1;
          }
          break;
      }
    }
    fill();
    while (clips-- > 0) ctx.restore();
    ctx.restore();
  };
}

/** The drawing of the host's requests (paint.js tells their shape), in the
 *  font family FAMILY, on whichever thread runs it: the worker's, or the
 *  page's once the worker has failed. Its ANSWER(request) draws what the
 *  request asks for and returns {id, tiles: [{index, key, bitmap}], dock,
 *  error}: DOCK the dock's bitmap or null, ERROR the message of what failed,
 *  or null, the tiles drawn before it kept. A tile is drawn on one scratch
 *  canvas and handed over whole. The dock keeps a canvas of its own, so a
 *  request that changes part of it, as a recording's timer and meter do,
 *  draws that part alone and hands over a copy. */
export function painting(family) {
  const draw = drawer(family);
  let content = null; // the content's commands, as the last request that sent them
  const tile = new OffscreenCanvas(1, 1);
  const dock = {canvas: new OffscreenCanvas(1, 1), out: new OffscreenCanvas(1, 1),
                look: "", hashes: new Uint32Array(0), commands: []};

  // The part of the dock that differs between what WAS drawn and COMMANDS
  // with HASHES: the boxes of the commands that are new, and of those that
  // are gone; null for all of it when a clip is among them. A command the
  // same before and after is the same wherever it falls in the order, as the
  // dock does not reorder what it draws.
  const changed = (was, commands, hashes) => {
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
  };

  const drawTile = (index) => {
    const {commands, background, width, density} = content;
    const height = content.tile;
    const shown = [];
    eachTile(commands.words, commands.count, height, (c, first, last) => {
      if (first <= index && index <= last) shown.push(commands.at(c));
    });
    draw(tile, shown, background, index * height, width, height, density);
    return tile.transferToImageBitmap();
  };

  const drawDock = (sent) => {
    const list = copiedCommands(sent);
    const commands = Array.from({length: list.count}, (_, i) => list.at(i));
    const hashes = new Uint32Array(sent.hashes);
    const look = `${sent.width} ${sent.density} ${sent.background} ${sent.height}`;
    const w = Math.round(sent.width * sent.density), h = Math.round(sent.height * sent.density);
    const fresh = dock.canvas.width !== w || dock.canvas.height !== h;
    const dirty = look === dock.look && !fresh ? changed(dock, commands, hashes) : null;
    // Forgotten until drawn, so a drawing that fails is drawn whole next time.
    dock.look = "";
    draw(dock.canvas, commands, sent.background, 0, sent.width, sent.height, sent.density, dirty);
    Object.assign(dock, {look, hashes, commands});
    if (dock.out.width !== w || dock.out.height !== h) {
      dock.out.width = w;
      dock.out.height = h;
    }
    if (w === 0 || h === 0) return null;
    dock.out.getContext("2d", {alpha: false}).drawImage(dock.canvas, 0, 0);
    return dock.out.transferToImageBitmap();
  };

  return {
    answer(request) {
      const tiles = [];
      let dockBitmap = null, error = null;
      try {
        if (request.content) content = {...request.content, commands: copiedCommands(request.content)};
        for (const {index, key} of request.tiles ?? []) tiles.push({index, key, bitmap: drawTile(index)});
        if (request.dock) dockBitmap = drawDock(request.dock);
      } catch (failure) {
        error = String(failure?.message ?? failure);
      }
      return {id: request.id, tiles, dock: dockBitmap, error};
    },
  };
}
