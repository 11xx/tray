// Draws a frame's commands (phone/kit/kit.h) on a 2D canvas whose backing
// store is the viewport's size times the device pixel ratio, so lines and
// text land on device pixels. Text is drawn a line at a time, as layout
// broke it, from a start and a baseline rounded to device pixels, with the
// font's box centred on the command's line box.

export const RECT = 1, BORDER = 2, TEXT = 3, CLIP = 4, UNCLIP = 5;
const COMMAND = 48, HEADER = 16;

export const css = (rgba) =>
  `rgba(${rgba >>> 24},${(rgba >>> 16) & 255},${(rgba >>> 8) & 255},${(rgba & 255) / 255})`;

/** The commands of the frame header at ADDRESS in MEMORY:
 *  {contentHeight, background, cover, commands: [{kind, x, y, w, h, color,
 *  radius, size, weight, text}]}. */
export function readFrame(memory, address) {
  const view = new DataView(memory.buffer);
  const bytes = new Uint8Array(memory.buffer);
  const decoder = new TextDecoder();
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
    contentHeight: view.getFloat32(address + 4, true),
    background: view.getUint32(address + 8, true),
    cover: view.getFloat32(address + 12, true),
    commands,
  };
}

/** A drawer for CANVAS in the font family FAMILY. */
export function drawer(canvas, family) {
  const ctx = canvas.getContext("2d");
  const drops = new Map();
  // How far below the middle of its line a font's baseline sits, with the
  // font's ascent and descent centred on the line.
  const dropOf = (font) => {
    let drop = drops.get(font);
    if (drop === undefined) {
      const m = ctx.measureText("Hg");
      drop = (m.fontBoundingBoxAscent - m.fontBoundingBoxDescent) / 2;
      drops.set(font, drop);
    }
    return drop;
  };

  return function draw(frame, width, height, density) {
    const w = Math.round(width * density), h = Math.round(height * density);
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    const grid = (v) => Math.round(v * density) / density;
    ctx.setTransform(density, 0, 0, density, 0, 0);
    ctx.fillStyle = css(frame.background);
    ctx.fillRect(0, 0, width, height);
    let clips = 0;
    for (const c of frame.commands) {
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
          ctx.fillText(c.text, grid(c.x), grid(c.y + c.h / 2 + dropOf(font)));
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
