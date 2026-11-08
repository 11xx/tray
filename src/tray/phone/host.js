// The kit's browser host (phone/kit/kit.h): loads the screen module, feeds
// it the state, the clock, text measurement and the input level, and draws
// what it lays out.
//
// The content is drawn into tiles, canvases TILE pixels tall stacked inside
// a native scroller's content, beside the accessibility mirror and the
// native fields. The browser scrolls them all together on its compositor,
// with its own momentum, so a scroll lays nothing out, redraws no tile and
// writes no style, and what is drawn cannot drift from the native fields.
// Only tiles within AHEAD of the viewport are drawn: those in view at once,
// the rest as they come near, one a display frame, the nearest first, so a
// fast fling does not draw several in one frame. Those further than KEEP
// give up their backing stores, so the tiles hold at
// most ceil((viewport height + 2 KEEP) / TILE) + 1 tiles' worth of pixels
// however long the content is. A tile is drawn again only when the
// commands it shows change.
//
// The dock is drawn on a canvas of its own, fixed to the bottom of the
// viewport over the content, under the dock's mirror node, which takes its
// taps. While a recording runs it alone redraws, at most once a display
// frame. While the software keyboard is up for the note field the dock and
// its controls are hidden: typing needs the room, and the field is brought
// into view above the keyboard.
//
// Nothing is laid out or drawn at rest. Layout runs when the state, the
// width or the theme changes, or a control is pressed or activated.

import {CLIP, UNCLIP, drawer, keyOf, readFrame, same} from "./draw.js";
import {FLAGS, STATE_SIZE, writeState} from "./state.js";
import {mirror, readTree} from "./tree.js";

const FAMILY = "Tray";
const FONT = {url: "/cantarell.woff2", weight: "100 800"};
const COLORS = ["paper", "slip", "ink", "quiet", "steel", "on-steel", "tally", "on-tally", "amber",
                "canary", "rule", "focus"];
export const TILE = 256, AHEAD = 256, KEEP = 512;
// The keyboard is up when the visual viewport is less than this share of
// the tallest it has been at this width.
const KEYBOARD = 0.8;
const CONTENT = 1, DOCK = 2, TILES = 4; // kit_press's answer, and the parts to draw
// How long a pointer rests on a control before it is drawn pressed: a touch
// that starts a scroll is cancelled sooner, and so costs no layout.
const PRESS_DELAY = 100;

/** Loads the typeface; the platform's faces stand in when it cannot load. */
async function loadFont() {
  try {
    const face = new FontFace(FAMILY, `url(${FONT.url})`, {weight: FONT.weight});
    document.fonts.add(await face.load());
  } catch {
    // Offline before the font was ever cached.
  }
}

/** The commands that draw in each tile, in their order: a clip's commands
 *  only where the clip reaches, and each clip's end with it. */
function tileCommands(commands) {
  const tiles = [];
  const clips = [];
  for (const c of commands) {
    let first, last;
    if (c.kind === UNCLIP) {
      [first, last] = clips.pop() ?? [0, -1];
    } else {
      first = Math.max(0, Math.floor(c.y / TILE));
      last = Math.max(first, Math.ceil((c.y + c.h) / TILE) - 1);
      const inside = clips.at(-1);
      if (inside) [first, last] = [Math.max(first, inside[0]), Math.min(last, inside[1])];
      if (c.kind === CLIP) clips.push([first, last]);
    }
    for (let i = first; i <= last; i++) (tiles[i] ??= []).push(c);
  }
  return tiles;
}

/** Starts the host. ELEMENTS: {tiles, the content's tile layer; dock, the
 *  dock's canvas; scroller; content, the scroller's content; tree, the
 *  mirror's root; fields: [the note textarea, the microphone select]}.
 *  ON_ACTION(action) carries out what an activation names; LEVEL() gives
 *  the meter's level, 0 to 1, or null when not recording. */
export async function startHost({tiles, dock, scroller, content, tree, fields}, onAction, level) {
  const family = `${FAMILY}, sans-serif`;
  const measurer = new OffscreenCanvas(1, 1).getContext("2d");
  const decoder = new TextDecoder();
  let memory = null;
  const text = (address, length) => decoder.decode(new Uint8Array(memory.buffer, address, length));
  const imports = {
    kit: {
      measure_text(address, length, size, weight) {
        measurer.font = `${weight} ${size}px ${family}`;
        return measurer.measureText(text(address, length)).width;
      },
      line_height(size) {
        measurer.font = `400 ${size}px ${family}`;
        const m = measurer.measureText("Hg");
        return m.fontBoundingBoxAscent + m.fontBoundingBoxDescent;
      },
      now_ms: () => performance.now(),
    },
  };
  // The module compiles as it downloads, while the font loads; a response
  // that cannot stream, as a wrong content type, is taken whole.
  const streamed = WebAssembly.instantiateStreaming(fetch("/tray.wasm"), imports)
    .catch(async () => {
      const response = await fetch("/tray.wasm");
      return WebAssembly.instantiate(await response.arrayBuffer(), imports);
    });
  const [{instance}] = await Promise.all([streamed, loadFont()]);
  const kit = instance.exports;
  memory = kit.memory;

  const draw = drawer(family);
  const dark = matchMedia("(prefers-color-scheme: dark)");
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  const note = fields[0];
  let view = {};
  let written = null;
  let colors = "";
  let wanted = 0;
  let raf = null;
  let timer = null;
  // The last layout: its width, density, content, and each tile's commands
  // and a key that is the same for tiles that draw the same.
  let laid = {width: 0, density: 0, height: 0, background: 0, tiles: [], keys: [], blank: ""};
  const live = new Map(); // tile index -> {canvas, key}
  let drawn = {look: "", commands: []}; // what the dock's canvas shows
  let pressing = null; // the timer that draws a control pressed
  let pressed = false;
  let tallest = {width: 0, height: 0};
  let keyboard = false;

  const width = () => document.documentElement.clientWidth;
  const density = () => window.devicePixelRatio || 1;

  // Writes the state, and says whether it differs from what was written last.
  const write = () => {
    const flags = (view.flags ?? 0) | (dark.matches ? FLAGS.dark : 0) | (still.matches ? FLAGS.reducedMotion : 0);
    writeState(memory, kit.kit_state(), {...view, flags});
    const now = new Uint32Array(memory.buffer, kit.kit_state(), STATE_SIZE / 4);
    if (written !== null && now.every((word, i) => word === written[i])) return false;
    written = now.slice();
    return true;
  };

  const show = mirror(tree, (index) => {
    const action = kit.kit_activate(index);
    request(CONTENT);
    if (action !== 0) onAction(action);
  }, (index, down) => {
    const press = (on) => {
      pressed = on;
      const shown = kit.kit_press(index, on ? 1 : 0);
      if (shown !== 0) request(shown & CONTENT ? CONTENT : DOCK);
    };
    clearTimeout(pressing);
    pressing = null;
    if (down) pressing = setTimeout(() => press(true), PRESS_DELAY);
    else if (pressed) press(false);
  }, fields);

  const paint = () => {
    const palette = new Uint32Array(memory.buffer, kit.kit_palette(), COLORS.length);
    const key = palette.join(",");
    if (key === colors) return;
    colors = key;
    COLORS.forEach((name, i) => {
      const c = palette[i];
      document.documentElement.style.setProperty(
        `--${name}`, `rgb(${c >>> 24} ${(c >>> 16) & 255} ${(c >>> 8) & 255})`);
    });
  };

  // Draws the tiles in view that do not show what they should, and the
  // nearest such tile near it, and lets the far ones go.
  function placeTiles() {
    const top = scroller.scrollTop, bottom = top + scroller.clientHeight;
    const count = Math.ceil(laid.height / TILE);
    for (const [i, tile] of live) {
      if (i >= count || (i + 1) * TILE < top - KEEP || i * TILE > bottom + KEEP) {
        tile.canvas.width = tile.canvas.height = 0;
        tile.canvas.remove();
        live.delete(i);
      }
    }
    const first = Math.max(0, Math.floor((top - AHEAD) / TILE));
    const last = Math.min(count - 1, Math.floor((bottom + AHEAD) / TILE));
    const key = (i) => laid.keys[i] ?? laid.blank;
    const away = (i) => Math.max(0, top - (i + 1) * TILE, i * TILE - bottom);
    const stale = [];
    for (let i = first; i <= last; i++) {
      if (live.get(i)?.key !== key(i)) stale.push(i);
    }
    stale.sort((a, b) => away(a) - away(b));
    const now = stale.filter((i, n) => n === 0 || away(i) === 0);
    now.forEach((i) => drawTile(i, key(i)));
    if (stale.length > now.length) request(TILES);
  }

  function drawTile(i, key) {
    let tile = live.get(i);
    if (tile === undefined) {
      const canvas = document.createElement("canvas");
      canvas.style.cssText = `top:${i * TILE}px;height:${TILE}px`;
      tiles.append(canvas);
      tile = {canvas, key: ""};
      live.set(i, tile);
    }
    draw(tile.canvas, laid.tiles[i] ?? [], laid.background, i * TILE, laid.width, TILE, laid.density);
    tile.key = key;
  }

  function layout() {
    const frame = readFrame(memory, kit.kit_layout(width()));
    const commands = tileCommands(frame.commands);
    const blank = `${width()} ${density()} ${frame.background}`;
    laid = {
      width: width(),
      density: density(),
      height: frame.height,
      background: frame.background,
      tiles: commands,
      keys: Array.from(commands, (list) => `${blank}\n${(list ?? []).map(keyOf).join("\n")}`),
      blank,
    };
    const height = `${frame.height}px`;
    if (content.style.height !== height) content.style.height = height;
    show(readTree(memory, kit.kit_tree()));
    paint();
    placeTiles();
  }

  function drawDock() {
    const sample = level();
    if (sample !== null) kit.kit_level(sample);
    const frame = readFrame(memory, kit.kit_dock());
    const look = `${laid.width} ${laid.density} ${frame.background} ${frame.height}`;
    if (look !== drawn.look || !same(frame.commands, drawn.commands)) {
      drawn = {look, commands: frame.commands};
      const height = `${frame.height}px`;
      if (dock.style.height !== height) dock.style.height = height;
      draw(dock, frame.commands, frame.background, 0, laid.width, frame.height, laid.density);
    }
    const wake = kit.kit_wake();
    if (wake === 0) request(DOCK);
    else if (wake > 0) timer = setTimeout(() => request(DOCK), wake);
  }

  function frame() {
    raf = null;
    const parts = wanted;
    wanted = 0;
    if (parts & CONTENT) layout();
    else if (parts & TILES) placeTiles();
    if (parts & (CONTENT | DOCK)) drawDock();
  }

  function request(parts) {
    wanted |= parts;
    if (parts & (CONTENT | DOCK)) {
      clearTimeout(timer);
      timer = null;
    }
    raf ??= requestAnimationFrame(frame);
  }

  // The keyboard is up while the note field has focus and the visual
  // viewport is well short of its height without it.
  function checkKeyboard() {
    const height = window.visualViewport?.height ?? window.innerHeight;
    if (tallest.width !== width()) tallest = {width: width(), height: 0};
    tallest.height = Math.max(tallest.height, height);
    const up = document.activeElement === note && height < tallest.height * KEYBOARD;
    if (up === keyboard) return;
    keyboard = up;
    if (up) {
      document.body.dataset.keyboard = "up";
      // The field, and the caret in it, above the keyboard.
      note.scrollIntoView({block: "nearest"});
    } else {
      delete document.body.dataset.keyboard;
    }
  }

  function resized() {
    checkKeyboard();
    if (width() !== laid.width || density() !== laid.density) request(CONTENT);
    else placeTiles();
  }

  scroller.addEventListener("scroll", placeTiles, {passive: true});
  window.addEventListener("resize", resized);
  window.visualViewport?.addEventListener("resize", resized);
  note.addEventListener("focus", checkKeyboard);
  note.addEventListener("blur", checkKeyboard);
  for (const query of [dark, still]) {
    query.addEventListener("change", () => {
      write();
      request(CONTENT);
    });
  }

  return {
    /** Shows VIEW, the state.js description of the screen. */
    update(next) {
      view = next;
      if (write()) request(CONTENT);
    },
    /** Lays out and draws now. */
    frame() {
      cancelAnimationFrame(raf);
      wanted |= CONTENT;
      frame();
    },
    /** The layout error code, 0 when none. */
    error: () => kit.kit_error(),
  };
}
