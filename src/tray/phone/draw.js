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

/** The commands of the frame header at ADDRESS in MEMORY: {height,
 *  background, commands: [{kind, x, y, w, h, color, radius, size, weight,
 *  text}]}. */
export function readFrame(memory, address) {
  const view = new DataView(memory.buffer);
  const bytes = new Uint8Array(memory.buffer);
  const count = view.getUint32(address, true);
  const commands = [];
  for (let i = 0; i < count; i++) {
    const at = address + HEADER + COMMAND * i;
    const f = (o) => view.getFloat32(at + o, true);
    const u = (o) => view.getUint32(at + o, true);
    const kind = u(0);
    commands.push({
      kind, x: f(4), y: f(8), w: f(12), h: f(16), color: u(20), radius: f(24), size: f(28),
      weight: u(32),
      text: kind === TEXT ? decoder.decode(bytes.subarray(u(36), u(36) + u(40))) : "",
    });
  }
  return {
    height: view.getFloat32(address + 4, true),
    background: view.getUint32(address + 8, true),
    commands,
  };
}

/** A string that is the same for commands C that draw the same. */
export const keyOf = (c) => `${c.kind} ${c.x} ${c.y} ${c.w} ${c.h} ${c.color} ${c.radius} ${c.size} ${c.weight} ${c.text}`;

/** Whether command lists A and B draw the same. */
export function same(a, b) {
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) {
    const p = a[i], q = b[i];
    if (p.kind !== q.kind || p.x !== q.x || p.y !== q.y || p.w !== q.w || p.h !== q.h
        || p.color !== q.color || p.radius !== q.radius || p.size !== q.size
        || p.weight !== q.weight || p.text !== q.text) return false;
  }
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
   *  BACKGROUND. The canvas is opaque. */
  return function draw(canvas, commands, background, top, width, height, density) {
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
    ctx.fillStyle = css(background);
    ctx.fillRect(0, 0, width, height);
    ctx.translate(0, -top);
    let clips = 0;
    for (const c of commands) {
      switch (c.kind) {
        case RECT:
          ctx.fillStyle = css(c.color);
          ctx.beginPath();
          ctx.roundRect(c.x, c.y, c.w, c.h, Math.min(c.radius, c.w / 2, c.h / 2));
          ctx.fill();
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
    while (clips-- > 0) ctx.restore();
  };
}
