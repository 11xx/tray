// Draws commands (phone/kit/kit.h) on 2D canvases whose backing stores are
// their CSS size times the device pixel ratio, so lines and text land on
// device pixels. A canvas shows one band of the commands' plane: a tile of
// the content, or the dock. Text is drawn a line at a time, as layout broke
// it, from a start and a baseline rounded to device pixels, with the font's
// box centred on the command's line box; a text too wide for its box is
// broken into the lines its command allows, the last cut with an ellipsis
// (cut). Icons are the vector paths of ICONS, and images
// the bitmaps the host hands over by handle, kept until it lets them go.
// What a clip marked as scrolling holds is drawn moved left by how far the
// page has scrolled it.
// It runs in the drawing worker (paint.js), on commands the host copies out
// of the module's memory, on the page itself once that worker has failed,
// and in the tests' node harness, which reads them in place.

export const RECT = 1, BORDER = 2, TEXT = 3, CLIP = 4, UNCLIP = 5, ICON = 6, IMAGE = 7;

/** The icons (kit_icon), by number: SVG path data on a 24-unit grid,
 *  stroked GRID_STROKE units wide with round ends and joins, never filled,
 *  so every icon at every size has the set's one weight. The viewfinder's
 *  controls draw the same paths as SVG. */
export const GRID = 24, GRID_STROKE = 2;
export const ICONS = {
  // Link: recordings join the note: a microphone whose head is a link of a
  // chain, in its cradle on its stem, with a second link hooked into it from
  // above. Each link is open at the end the other enters, and that end curls
  // inside the other, so no stroke crosses another.
  1: "M11.55 10.08A3.2 3.2 0 0 0 15.2 6.91V4.2A3.2 3.2 0 0 0 8.8 4.2V5.75" +
     "M12.45 7.37A3.2 3.2 0 0 0 8.8 10.53V13.25A3.2 3.2 0 0 0 15.2 13.25V11.7" +
     "M5.8 9.6V13.25A6.2 6.2 0 0 0 18.2 13.25V9.6M12 19.45V22.5",
  // Photo: a frame with hills and the sun.
  2: "M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z" +
     "M3 17l5-5 4 4 3-3 5 5M15.5 8.5a1.5 1.5 0 1 0 3 0a1.5 1.5 0 1 0-3 0",
  // Camera: a body with its lens.
  3: "M4 7h3l2-3h6l2 3h3a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1z" +
     "M8 13a4 4 0 1 0 8 0a4 4 0 1 0-8 0",
  // Remove: a cross.
  4: "M6 6l12 12M18 6L6 18",
  // A recording: the meter's bars.
  5: "M4 10v4M8 7v10M12 4v16M16 8v8M20 11v2",
  // Switch cameras: two arrows turning about.
  6: "M4 12a8 8 0 0 1 13.7-5.6L20 9M20 4v5h-5M20 12a8 8 0 0 1-13.7 5.6L4 15M4 20v-5h5",
  // A choice that opens downward: a chevron.
  7: "M6 9l6 6 6-6",
  // The mark's tray, empty: its sides and its rounded floor.
  8: "M2 8.4V13.93Q2 15.6 3.67 15.6H20.33Q22 15.6 22 13.93V8.4",
  // Add: a plus.
  9: "M12 5v14M5 12h14",
  // Discard draft: a bin under its lid and handle, two ribs down its side.
  10: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5",
};
const COMMAND = 48, HEADER = 16, WORDS = COMMAND / 4;
const LINE = 48, LINES_HEADER = 8; // a kit_line, and kit_lines' header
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

/** The dock's progress lines at ADDRESS in MEMORY (kit_lines'), each as
 *  {at, x, y, w, h, color, track, from, to, span, key}. */
export function readLines(memory, address) {
  const view = new DataView(memory.buffer);
  const lines = [];
  for (let i = 0, count = view.getUint32(address, true); i < count; i++) {
    const at = address + LINES_HEADER + LINE * i;
    const f = (o) => view.getFloat32(at + o, true), u = (o) => view.getUint32(at + o, true);
    lines.push({at: view.getFloat64(at, true), x: f(8), y: f(12), w: f(16), h: f(20), color: u(24), track: u(28),
                from: f(32), to: f(36), span: f(40), key: u(44)});
  }
  return lines;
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
          color: words[at + 5], radius: kind === TEXT || kind === ICON ? 0 : floats[at + 6],
          cut: kind === TEXT ? words[at + 6] : 0, icon: kind === ICON ? words[at + 6] : 0,
          scrolls: kind === CLIP ? words[at + 6] : 0,
          size: floats[at + 7], weight: words[at + 8], text: kind === TEXT ? text(words[at + 9], words[at + 10]) : "",
          image: kind === IMAGE ? words[at + 9] : 0, hash: words[at + 11]};
}

/** Command I of HEADER (readHeader) as {kind, x, y, w, h, color, radius,
 *  cut, icon, scrolls, size, weight, text, image, hash}, CUT the lines a text
 *  is cut to, or 0, and SCROLLS 1 for a clip that scrolls sideways. */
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

/** TEXT as drawn in WIDTH on at most LINES lines, MEASURE giving a
 *  string's width: each line but the last its longest start that fits,
 *  broken after its last space, or at a character where it has none; the
 *  last whole when it fits, else its longest start, at a character, that
 *  fits with an ellipsis after it. */
export function cut(text, lines, width, measure) {
  const room = width + 0.5;
  // The length of TEXT's longest start, at a character, within SPACE.
  const longest = (text, space) => {
    const starts = [];
    for (let i = 0; i <= text.length; i += text.codePointAt(i) > 0xffff ? 2 : 1) starts.push(i);
    let lo = 0, hi = starts.length - 1;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (measure(text.slice(0, starts[mid])) <= space) lo = mid;
      else hi = mid - 1;
    }
    return starts[lo];
  };
  const shown = [];
  while (shown.length < lines - 1 && measure(text) > room) {
    const fits = longest(text, room);
    const space = text.lastIndexOf(" ", fits);
    const at = space > 0 ? space : Math.max(fits, 1);
    shown.push(text.slice(0, at).trimEnd());
    text = text.slice(at).trimStart();
  }
  if (measure(text) > room) text = text.slice(0, longest(text, room - measure(ELLIPSIS))).trimEnd() + ELLIPSIS;
  shown.push(text);
  return shown;
}

/** A drawer of commands in the font family FAMILY, its images' bitmaps
 *  by handle in IMAGES. */
export function drawer(family, images = new Map()) {
  const contexts = new WeakMap();
  const paths = new Map();
  const pathOf = (icon) => {
    let path = paths.get(icon);
    if (path === undefined && ICONS[icon]) paths.set(icon, (path = new Path2D(ICONS[icon])));
    return path;
  };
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

  // TEXT in FONT as cut to WIDTH on LINES lines (cut). Kept, as a tile and
  // the dock draw the same lines again.
  const cuts = new Map();
  const cutTo = (text, font, width, lines) => {
    const key = `${font}|${width}|${lines}|${text}`;
    let shown = cuts.get(key);
    if (shown !== undefined) return shown;
    measurer.font = font;
    shown = cut(text, lines, width, (s) => measurer.measureText(s).width);
    if (cuts.size >= CUTS_KEPT) cuts.clear();
    cuts.set(key, shown);
    return shown;
  };

  /** Draws COMMANDS on CANVAS, which shows the band of their plane from y
   *  TOP that is WIDTH by HEIGHT, at DENSITY device pixels a CSS pixel, over
   *  BACKGROUND. The canvas is opaque. With DIRTY, {x, y, w, h} in the
   *  plane, only that part is drawn again, the rest left as it was. What a
   *  clip that scrolls holds is drawn SCROLL pixels to the left. */
  return function draw(canvas, commands, background, top, width, height, density, dirty = null, scroll = 0) {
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
    // How far the commands drawn now are moved left, by the scrolling clips
    // open, each clip's shift kept to be undone at its end.
    let shift = 0;
    const shifts = [];
    const away = (c) => dirty !== null && (c.x - shift > dirty.x + dirty.w || c.x - shift + c.w < dirty.x ||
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
          if (!c.cut) {
            ctx.fillText(c.text, grid(c.x), top + grid(c.y - top + c.h / 2 + dropOf(font)));
            break;
          }
          // Each line in its share of the box.
          const shown = cutTo(c.text, font, c.w, c.cut), line = c.h / c.cut;
          for (let i = 0; i < shown.length; i++) {
            ctx.fillText(shown[i], grid(c.x), top + grid(c.y - top + line * (i + 0.5) + dropOf(font)));
          }
          break;
        }
        case ICON: {
          const path = pathOf(c.icon);
          if (path === undefined) break;
          ctx.save();
          ctx.translate(c.x, c.y);
          ctx.scale(c.w / GRID, c.h / GRID);
          ctx.strokeStyle = css(c.color);
          ctx.lineWidth = GRID_STROKE;
          ctx.lineCap = "round";
          ctx.lineJoin = "round";
          ctx.stroke(path);
          ctx.restore();
          break;
        }
        case IMAGE: {
          const bitmap = images.get(c.image);
          const radius = Math.min(c.radius, c.w / 2, c.h / 2);
          ctx.save();
          ctx.beginPath();
          ctx.roundRect(c.x, c.y, c.w, c.h, radius);
          ctx.clip();
          if (bitmap === undefined) {
            ctx.fillStyle = css(c.color);
            ctx.fillRect(c.x, c.y, c.w, c.h);
          } else {
            // Cropped to fill the box, about its middle.
            const scale = Math.max(c.w / bitmap.width, c.h / bitmap.height);
            const sw = c.w / scale, sh = c.h / scale;
            ctx.drawImage(bitmap, (bitmap.width - sw) / 2, (bitmap.height - sh) / 2, sw, sh, c.x, c.y, c.w, c.h);
          }
          ctx.restore();
          break;
        }
        case CLIP:
          ctx.save();
          clips += 1;
          ctx.beginPath();
          ctx.rect(c.x, c.y, c.w, c.h);
          ctx.clip();
          shifts.push(shift);
          if (c.scrolls) {
            ctx.translate(-scroll, 0);
            shift += scroll;
          }
          break;
        case UNCLIP:
          if (clips > 0) {
            ctx.restore();
            clips -= 1;
            shift = shifts.pop();
          }
          break;
      }
    }
    fill();
    while (clips-- > 0) ctx.restore();
    ctx.restore();
  };
}

/** The dock is handed over in strips about STRIP pixels tall, whole device
 *  pixels at DENSITY (stripRows), counted up from its foot, the topmost
 *  holding what is left. */
export const STRIP = 64;
export const stripRows = (density) => Math.round(STRIP * density);

/** The drawing of the host's requests (paint.js tells their shape), in the
 *  font family FAMILY, on whichever thread runs it: the worker's, or the
 *  page's once the worker has failed. Its ANSWER(request) draws what the
 *  request asks for and returns {id, tiles: [{index, key, bitmap}], dock,
 *  error}: DOCK the dock's strips drawn, [{index, bitmap}], or null, ERROR
 *  the message of what failed, or null, the tiles drawn before it kept. A
 *  tile is drawn on one scratch canvas and handed over whole. The dock
 *  keeps a canvas of its own, so a request that changes part of it, as a
 *  recording's timer and meter or a hint label picked do, draws that part
 *  alone and hands over copies of the strips it lies in. IMAGES are the
 *  bitmaps the image commands name, by handle. */
export function painting(family, images = new Map()) {
  const draw = drawer(family, images);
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
    const look = `${sent.width} ${sent.density} ${sent.background} ${sent.height} ${sent.scroll ?? 0}`;
    const w = Math.round(sent.width * sent.density), h = Math.round(sent.height * sent.density);
    const fresh = dock.canvas.width !== w || dock.canvas.height !== h;
    const dirty = look === dock.look && !fresh ? changed(dock, commands, hashes) : null;
    // Forgotten until drawn, so a drawing that fails is drawn whole next time.
    dock.look = "";
    draw(dock.canvas, commands, sent.background, 0, sent.width, sent.height, sent.density, dirty, sent.scroll ?? 0);
    Object.assign(dock, {look, hashes, commands});
    const strips = [];
    if (w === 0 || h === 0) return strips;
    const tall = stripRows(sent.density);
    const from = dirty === null ? 0 : Math.floor(dirty.y * sent.density);
    const to = dirty === null ? h : Math.ceil((dirty.y + dirty.h) * sent.density);
    const out = dock.out.getContext("2d", {alpha: false});
    for (let index = 0, foot = h; foot > 0; index++, foot -= tall) {
      const top = Math.max(0, foot - tall);
      if (to <= top || from >= foot) continue;
      if (dock.out.width !== w || dock.out.height !== foot - top) {
        dock.out.width = w;
        dock.out.height = foot - top;
      }
      out.drawImage(dock.canvas, 0, top, w, foot - top, 0, 0, w, foot - top);
      strips.push({index, bitmap: dock.out.transferToImageBitmap()});
    }
    return strips;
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
