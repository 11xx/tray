// Draws commands (phone/kit/kit.h) on 2D canvases whose backing stores are
// their CSS size times the device pixel ratio, so lines and text land on
// device pixels. A canvas shows one band of the commands' plane: a tile of
// the content, or the dock. Text is drawn a line at a time, as layout broke
// it, from a start and a baseline rounded to device pixels, with the font's
// box centred on the command's line box.

export const RECT = 1, BORDER = 2, TEXT = 3, CLIP = 4, UNCLIP = 5;
const COMMAND = 48, HEADER = 16;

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
  const words = new Uint32Array(memory.buffer, header.at, header.count * (COMMAND / 4));
  const hashes = new Uint32Array(header.count);
  for (let i = 0; i < header.count; i++) hashes[i] = words[i * (COMMAND / 4) + 11];
  return hashes;
}

/** Command I of HEADER (readHeader) as {kind, x, y, w, h, color, radius,
 *  size, weight, text}. */
export function readCommand(memory, header, i) {
  const view = new DataView(memory.buffer, header.at + COMMAND * i, COMMAND);
  const f = (o) => view.getFloat32(o, true);
  const u = (o) => view.getUint32(o, true);
  const kind = u(0);
  const text = kind === TEXT ? decoder.decode(new Uint8Array(memory.buffer, u(36), u(40))) : "";
  return {kind, x: f(4), y: f(8), w: f(12), h: f(16), color: u(20), radius: f(24), size: f(28),
          weight: u(32), text};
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
          ctx.fillText(c.text, grid(c.x), top + grid(c.y - top + c.h / 2 + dropOf(font)));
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
