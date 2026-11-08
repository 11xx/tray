// The kit's browser host (phone/kit/kit.h): loads the screen module, feeds
// it the state, the clock, text measurement and the input level, and draws
// what it lays out.
//
// The content is drawn into tiles, canvases TILE pixels tall stacked inside
// a native scroller's content, beside the accessibility mirror and the
// native fields. The browser scrolls them all together on its compositor,
// with its own momentum, so a scroll lays nothing out, redraws no tile and
// writes no style, and what is drawn cannot drift from the native fields.
// The host keeps the scroll position and the viewport's size as their
// events report them, and never asks the page for its layout, which would
// make the browser lay it out before the frame does.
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

import {CLIP, UNCLIP, drawer, readCommand, readFrame, readHashes, readHeader, same} from "./draw.js";
import {FLAGS, STATE_SIZE, writeState} from "./state.js";
import {mirror} from "./tree.js";

const FAMILY = "Tray";
const FONT = {url: "/cantarell.woff2", weight: "100 800"};
const COLORS = ["paper", "slip", "ink", "quiet", "steel", "on-steel", "tally", "on-tally", "amber",
                "canary", "rule", "focus"];
export const TILE = 256, AHEAD = 256, KEEP = 512;
const MAX_CLIPS = 32; // clips open at once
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

/** Calls VISIT(c, first, last) for each of HEADER's commands, read in
 *  place from MEMORY, with the first and last tiles it draws in: a clip's
 *  commands only where the clip reaches, and each clip's end with it. */
function eachTile(memory, header, visit) {
  const words = new Uint32Array(memory.buffer, header.at, header.count * 12);
  const floats = new Float32Array(words.buffer, words.byteOffset, words.length);
  const clips = new Int32Array(2 * MAX_CLIPS);
  let depth = 0;
  for (let c = 0; c < header.count; c++) {
    const kind = words[c * 12], y = floats[c * 12 + 2], h = floats[c * 12 + 4];
    let first, last;
    if (kind === UNCLIP && depth > 0) {
      depth--;
      first = clips[depth * 2];
      last = clips[depth * 2 + 1];
    } else if (kind === UNCLIP) {
      first = 0;
      last = -1;
    } else {
      first = Math.max(0, Math.floor(y / TILE));
      last = Math.max(first, Math.ceil((y + h) / TILE) - 1);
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
    visit(c, first, last, words[c * 12 + 11]);
  }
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
  let viewed = false; // a view waits to be written
  let written = null; // the state as last written
  let writtenSize = 0;
  let mirrored = null; // the hash of the tree the mirror shows
  let docked = null; // where the module lays the dock out (kit_dock)
  let colors = "";
  let wanted = 0;
  let raf = null;
  let timer = null;
  // The last layout: its width, density and content's header, and each
  // tile's key, the same for tiles that draw the same. The content's
  // commands are read where the module left them,
  // which holds because the state is written only right before a layout.
  let laid = {width: 0, density: 0, header: {count: 0, height: 0, background: 0, generation: 0, at: 0},
              keys: [], blank: ""};
  const live = new Map(); // tile index -> {canvas, key}
  let drawn = {look: "", hashes: new Uint32Array(0), commands: []}; // what the dock's canvas shows
  let pressing = null; // the timer that draws a control pressed
  let pressed = false;
  let tallest = {width: 0, height: 0};
  let keyboard = false;

  // The viewport's width and height and the scroll position, as last
  // reported.
  let viewport = {width: document.documentElement.clientWidth, height: scroller.clientHeight};
  let scrolled = scroller.scrollTop;
  const width = () => viewport.width;
  const density = () => window.devicePixelRatio || 1;

  // Writes the state, and says whether it differs from what was written last.
  const write = () => {
    const flags = (view.flags ?? 0) | (dark.matches ? FLAGS.dark : 0) | (still.matches ? FLAGS.reducedMotion : 0);
    const size = writeState(memory, kit.kit_state(), {...view, flags});
    const now = new Uint32Array(memory.buffer, kit.kit_state(), Math.ceil(size / 4));
    let i = 0;
    if (written !== null && size === writtenSize) while (i < now.length && now[i] === written[i]) i++;
    if (i === now.length) return false;
    (written ??= new Uint32Array(STATE_SIZE / 4)).set(now);
    writtenSize = size;
    return true;
  };

  const mirrorTree = mirror(tree, (index) => {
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
    const top = scrolled, bottom = top + viewport.height;
    const count = Math.ceil(laid.header.height / TILE);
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
    const commands = [];
    eachTile(memory, laid.header, (c, first, last) => {
      if (first <= i && i <= last) commands.push(readCommand(memory, laid.header, c));
    });
    draw(tile.canvas, commands, laid.header.background, i * TILE, laid.width, TILE, laid.density);
    tile.key = key;
  }

  function layout() {
    const header = readHeader(memory, kit.kit_layout(width()));
    if (header.generation !== laid.header.generation || width() !== laid.width || density() !== laid.density) {
      laid = {width: width(), density: density(), header, ...tileKeys(header)};
      const height = `${header.height}px`;
      if (content.style.height !== height) content.style.height = height;
      // Where the browser will hold the scroll in content this tall.
      scrolled = Math.max(0, Math.min(scrolled, header.height - viewport.height));
      paint();
      placeTiles();
    }
    showTree();
  }

  // Each tile's key, from the width, the density, the background and the
  // hashes of the commands it draws.
  function tileKeys(header) {
    const count = Math.ceil(header.height / TILE);
    const a = new Uint32Array(count).fill(2166136261), b = new Uint32Array(count).fill(0x9e3779b9);
    const n = new Uint32Array(count);
    eachTile(memory, header, (c, first, last, hash) => {
      for (let i = first; i <= last && i < count; i++) {
        a[i] = Math.imul(a[i] ^ hash, 16777619);
        b[i] = Math.imul(b[i] ^ hash, 2246822519) ^ (b[i] >>> 15);
        n[i]++;
      }
    });
    const blank = `${width()} ${density()} ${header.background}`;
    const keys = Array.from(n, (drawn, i) => (drawn ? `${blank} ${a[i]}:${b[i]}:${drawn}` : blank));
    return {keys, blank};
  }

  // The part of the dock that differs between what WAS drawn and COMMANDS
  // with HASHES: the boxes of the commands that are new, and of those that
  // are gone; null for all of it when a clip is among them. A command the
  // same before and after is the same wherever it falls in the order, as
  // the dock does not reorder what it draws.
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

  // The mirror follows the tree when it changed: a layout that moves
  // nothing, or only what the canvases draw, leaves the DOM alone.
  function showTree() {
    const at = kit.kit_tree();
    const [count, hash] = new Uint32Array(memory.buffer, at, 2);
    const seen = `${count}:${hash}`;
    if (seen === mirrored) return;
    mirrored = seen;
    mirrorTree(memory, at);
  }

  // Draws the dock: laid out again, or as the layout this frame left it.
  function drawDock(laidOut) {
    const at = laidOut && docked !== null ? docked : (docked = kit.kit_dock());
    const header = readHeader(memory, at);
    const hashes = readHashes(memory, header);
    const look = `${laid.width} ${laid.density} ${header.background} ${header.height}`;
    if (look !== drawn.look || !same(hashes, drawn.hashes)) {
      const frame = readFrame(memory, at);
      const height = `${frame.height}px`;
      if (dock.style.height !== height) dock.style.height = height;
      const dirty = look === drawn.look ? changed(drawn, frame.commands, hashes) : null;
      draw(dock, frame.commands, frame.background, 0, laid.width, frame.height, laid.density, dirty);
      drawn = {look, hashes, commands: frame.commands};
    }
    const wake = kit.kit_wake();
    if (wake === 0) request(DOCK);
    else if (wake > 0) timer = setTimeout(() => request(DOCK), wake);
  }

  function frame() {
    raf = null;
    let parts = wanted;
    wanted = 0;
    if (viewed) {
      viewed = false;
      if (write()) parts |= CONTENT;
    }
    if (parts & (CONTENT | DOCK)) {
      const sample = level();
      if (sample !== null) kit.kit_level(sample);
    }
    if (parts & CONTENT) layout();
    else if (parts & TILES) placeTiles();
    if (parts & (CONTENT | DOCK)) drawDock((parts & CONTENT) !== 0);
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
    viewport = {width: document.documentElement.clientWidth, height: scroller.clientHeight};
    scrolled = scroller.scrollTop;
    checkKeyboard();
    if (width() !== laid.width || density() !== laid.density) request(CONTENT);
    else placeTiles();
  }

  scroller.addEventListener("scroll", () => {
    scrolled = scroller.scrollTop;
    placeTiles();
  }, {passive: true});
  window.addEventListener("resize", resized);
  window.visualViewport?.addEventListener("resize", resized);
  note.addEventListener("focus", checkKeyboard);
  note.addEventListener("blur", checkKeyboard);
  for (const query of [dark, still]) {
    query.addEventListener("change", () => {
      viewed = true;
      request(CONTENT);
    });
  }

  return {
    /** Shows VIEW, the state.js description of the screen. */
    update(next) {
      view = next;
      viewed = true;
      request(0);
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
