// The kit's browser host (phone/kit/kit.h): loads the screen module, feeds
// it the state, the clock, text measurement and the input level, lays out
// what it shows, and has the drawing worker (paint.js) draw it.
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
// the rest as they come near, one a request, the nearest first, so a fast
// fling does not draw several at once. Those further than KEEP are hidden,
// and the tiles that come near take their canvases, bitmap and all, which
// costs less than giving a bitmap up; so the tiles hold at most
// ceil((viewport height + 2 KEEP) / TILE) + 1 tiles' worth of pixels
// however long the content is. A tile is drawn again only when the
// commands it shows change.
//
// The dock is drawn in a layer of its own, fixed to the bottom of the
// viewport over the content, under the dock's mirror node, which takes its
// taps and holds the dock's fields over the drawing. The layer is a stack of
// canvases about STRIP pixels tall from its foot up, and a change shows in the
// strips it lies in alone, so a hint label picked or a recording's timer,
// which redraws at most once a display frame, hands over a strip or two
// however tall the note box has grown. The dock's progress lines, the
// receipt's and the hold's, are elements over its strips, placed where the
// module lays each out (kit_lines) in the task that shows the dock's layout,
// and each run is a transform animation the page's compositor plays, linear
// over the line's time, seeked to where the line stands as it is placed, so
// a line placed again goes on from there. A line runs without a layout of
// the dock; the app's own timers, not the animation, say when it ends. Its hint labels' row
// scrolls sideways as its mirror group does, natively: a scroll draws the
// dock again from its last layout, the row moved by the scroll, and lays
// nothing out. While the software keyboard is up for the note field, or
// the field that adds a hint label, the
// dock rides on it, whole, the viewport shrinking under the page, and the
// module draws its foot for a screen without the system bar. The keyboard
// counts as up until the viewport grows back, wherever the focus has gone
// meanwhile, so the dock does not change under a finger as the keyboard
// leaves. The module draws the note box's focus edge while the field has
// the focus.
//
// The worker draws on canvases of its own and answers each request with
// bitmaps, which the host shows on bitmap canvases. A request's layout
// reaches the page only with its answer: the mirror, the native fields'
// places, the content's height and the palette change in the task that
// shows its bitmaps, so the page shows each layout whole, the drawn gap
// and the native field in it together. One request is in flight at a
// time; a layout waits for the answer before it lays out again, and a tap
// waits for it too, so it acts on the tree the mirror then shows. A worker
// that fails, by an answer that says so, by not loading, stopping or not
// answering within ANSWER_WAIT, is answered for: the request's layout shows
// without new bitmaps, and the page draws on its own from then on (draw.js's
// painting), saying so once.
//
// The recent list may be any length: the state block holds its window,
// the rows within REACH of the viewport, above and below, and the room the
// rest take (kit.h). A row's height is reckoned from what it shows, its
// text's lines measured as the module measures them, its day's heading and
// whether it is handled, until a layout lays it out, and taken from the
// layout from then on, so the host places every row without laying it
// out. A scroll that stays clear of the window's edges by half the reach
// does nothing more than a scroll does;
// one that comes nearer moves the window, which lays out only the rows it
// brings in and moves the rest. The window follows focus as it follows
// the scroll: the browser brings a focused row into view, keyboard focus
// and a screen reader's alike, and the window holds the rows a reach
// beyond it.
//
// Images, a photo's thumbnail, reach the drawing as bitmaps the app hands
// over by handle ahead of the state that names them, moved to the worker,
// which keeps each until the app lets it go: a copy would cost the page's
// main thread a frame. A page drawing on its own keeps the images handed
// over since; those it handed the lost worker draw as empty tiles.
//
// A textarea follows its content where the module asks it to (scene_fit):
// the host measures the content's height whenever the text or the field's
// width has changed since it last did, and lays out again only when the
// module answers that the field's height changes, so a keystroke that
// keeps the text's line count lays nothing out.
//
// The appearance, light, dark or black (state.js's appearance), follows the
// view's theme and dark style and, while the theme is System, the phone's
// own: a change to the choice, or to the phone's while it is followed,
// lays out again in the new palette.
//
// Nothing is laid out or drawn at rest. Layout runs when the state, the
// width or the appearance changes, a control is pressed or activated, a
// field's content changes its height, a field typed into takes or loses
// the focus, or the keyboard comes or goes.

import {copyCommands, css, eachTile, painting, readHashes, readHeader, readLines, same, stripRows} from "./draw.js";
import {FLAGS, RECENT, ROW_MARKS, STATE_SIZE, appearance, appearanceFlags, writeState} from "./state.js";
import {mirror} from "./tree.js";

const FAMILY = "Tray";
const FONT = {url: "/cantarell.woff2", weight: "100 800"};
const COLORS = ["paper", "slip", "ink", "quiet", "steel", "on-steel", "tally", "on-tally", "amber",
                "canary", "rule", "focus", "selection", "on-amber"];
export const TILE = 256, AHEAD = 256, KEEP = 512;
// The keyboard is up when the visual viewport is less than this share of
// the tallest it has been at this width.
const KEYBOARD = 0.8;
// kit_press's answer, and the parts to draw: SCROLL the dock moved by its
// row's scroll, from its last layout.
const CONTENT = 1, DOCK = 2, TILES = 4, SCROLL = 8;
// How long a pointer rests on a control before it is drawn pressed: a touch
// that starts a scroll is cancelled sooner, and so costs no layout.
const PRESS_DELAY = 100;
// The recent window reaches this far past the viewport, above and below:
// two viewports, and no less than REACH_LEAST.
const REACH_LEAST = 1200;
// A recent row's parts as tray.c lays them out: a row's padding above and
// below, a line of its text, its meta line with the gap above it, the line
// where a handled row went, the gap under a slip, a day's heading and the
// more it lies from a row before it, and the margins its text lies within.
// A row's text is in BODY, regular.
const ROW = {pad: 12, line: 24, meta: 4 + 20, went: 2 + 20, gap: 2, day: 28, dayGap: 10, margins: 40,
             font: "400 17px"};
// Rows' heights kept from layouts, at most.
const HEIGHTS_KEPT = 4096;
const NO_ROW = 0xffffffff;
// How long the worker may take to answer before the host takes it for gone.
const ANSWER_WAIT = 5000;

/** Loads the typeface; the platform's faces stand in when it cannot load. */
async function loadFont() {
  try {
    const face = new FontFace(FAMILY, `url(${FONT.url})`, {weight: FONT.weight});
    document.fonts.add(await face.load());
  } catch {
    // Offline before the font was ever cached.
  }
}

/** Starts the host. ELEMENTS: {tiles, the content's tile layer; dock, the
 *  dock's layer; scroller; content, the scroller's content; tree, the
 *  mirror's root; fields: [the note textarea, the microphone select, the
 *  hint label input]}.
 *  ON_ACTION(action, first, held) carries out what an activation names,
 *  FIRST the recent list's row its window starts at and HELD how long a
 *  pointer was down for it, 0 for a key or a screen reader; LEVEL() gives
 *  the meter's level, 0 to 1, or null when not recording;
 *  ON_TROUBLE(message) says, once, that the drawing worker failed and the
 *  page draws instead; ON_PRESS(action, down, at) tells that a pointer went
 *  down on a control or came up, AT the event's performance.now(), ACTION()
 *  naming the control's action, 0 once it has gone: asked only when
 *  wanted, a scroll's touches cost the module nothing. */
export async function startHost({tiles, dock, scroller, content, tree, fields}, onAction, level,
                                onTrouble = () => {}, onPress = () => {}) {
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
  const painter = new Worker(new URL("./paint.js", import.meta.url), {type: "module"});
  painter.postMessage({font: {family: FAMILY, url: new URL(FONT.url, location.href).href, weight: FONT.weight}});
  // A worker that fails to load, stops, or sends what cannot be read is
  // lost, and the page draws instead (lose, once the host has started).
  let lost = null;
  let lose = (why) => (lost ??= why);
  painter.addEventListener("error", (event) => {
    event.preventDefault();
    lose(event.message || "the drawing worker failed to load or stopped");
  });
  painter.addEventListener("messageerror", () => lose("an answer from the drawing worker could not be read"));
  const [{instance}] = await Promise.all([streamed, loadFont()]);
  const kit = instance.exports;
  memory = kit.memory;
  const dark = matchMedia("(prefers-color-scheme: dark)");
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  const note = fields[0];
  // The fields a person types into, which bring the keyboard up.
  const typed = fields.filter((field) => field.localName !== "select");
  let view = {};
  let viewed = false; // a view waits to be written
  let written = null; // the state as last written
  let writtenSize = 0;
  let mirrored = null; // the hash of the tree the mirror shows
  let docked = null; // where the module lays the dock out (kit_dock)
  let colors = "";
  let look = document.documentElement.dataset.appearance ?? "light"; // the appearance last written
  const themeColor = document.querySelector('meta[name="theme-color"]');
  let wanted = 0;
  let raf = null;
  let timer = null;
  // The last layout: its width, density and content's header, and each
  // tile's key, the same for tiles that draw the same. The content's
  // commands are read where the module left them,
  // which holds because the state is written only right before a layout.
  let laid = {width: 0, density: 0, header: {count: 0, height: 0, background: 0, generation: 0, at: 0},
              keys: [], blank: ""};
  const live = new Map(); // tile index -> {canvas, renderer, key}
  const spare = []; // tiles gone far, hidden, for the next tile to come near
  let drawn = {look: "", hashes: new Uint32Array(0)}; // what the dock's strips show, or are to
  let dockScroll = 0; // how far the dock's hint labels' row is scrolled
  // The dock's progress lines shown, by key: {element, style, color, line,
  // animation}, LINE the kit_line its run was started for.
  const runs = new Map();
  let ran = ""; // the progress lines last placed, and the dock's height they were placed in
  // The request being assembled, and the one the worker is drawing:
  // {id, content, tiles, dock, shown: what to change in the page with its
  // answer}.
  let assembling = null;
  let inFlight = null;
  let waited = null; // the timer that takes a worker that does not answer for gone
  // The page's own drawing once the worker is lost, and whether the next
  // layout sends the content again, as a new painter has none of it.
  let local = null;
  let resend = false;
  let requests = 0;
  // Updates given, the last a layout took in, and the last the page shows,
  // with the promises waiting on one.
  let given = 0, taken = 0, showing = 0;
  const waiting = [];
  const shownUpTo = (update) => {
    showing = Math.max(showing, update);
    for (let i = waiting.length - 1; i >= 0; i--) {
      if (waiting[i].update <= showing) waiting.splice(i, 1)[0].done();
    }
  };
  const strips = []; // the dock's strips, from its foot up: {canvas, renderer}
  let snapped = null; // how far the dock's layer is moved down (snapDock)
  const images = new Map(); // handle -> the bitmap, while the page draws on its own
  const handed = new Set(); // the handles the worker holds
  let pressing = null; // the timer that draws a control pressed
  let pressed = false;
  let tallest = {width: 0, height: 0};
  let keyboard = false;
  const measured = fields.map(() => null); // each textarea's value and width when last measured

  // The viewport's width and height and the scroll position, as last
  // reported.
  let viewport = {width: document.documentElement.clientWidth, height: scroller.clientHeight};
  let scrolled = scroller.scrollTop;
  const width = () => viewport.width;
  const density = () => window.devicePixelRatio || 1;

  // Where the recent list's first row would start, as the last layout laid
  // it out, and each row's height as a layout laid it out, by what the row
  // shows (heightKey), at the width the heights were laid out at.
  let listTop = 0;
  const heights = new Map();
  let heightsWidth = 0;
  // Lines of a row's text, by the text, at linedWidth.
  const lined = new Map();
  let linedWidth = 0;
  // Where each row lies, for the list, the opened row, the day and the
  // width it was placed at, and the heights layouts have learnt (learnt
  // counts their changes): {tops, the top of each row and the list's end;
  // used, the height each row was placed by; marks; keys}.
  let placed = {items: null};
  let learnt = 0;
  // The window as last written: {first, count, before}.
  let windowed = {first: 0, count: 0, before: 0};
  const reach = () => Math.max(2 * viewport.height, REACH_LEAST);

  // ROW's text on one line or two, as tray.c's slip_text decides.
  const linesOf = (row) => {
    if (!row.text) return 1;
    if (linedWidth !== width() || lined.size >= HEIGHTS_KEPT) {
      lined.clear();
      linedWidth = width();
    }
    let lines = lined.get(row.text);
    if (lines === undefined) {
      measurer.font = `${ROW.font} ${family}`;
      lines = measurer.measureText(row.text).width > width() - ROW.margins ? 2 : 1;
      lined.set(row.text, lines);
    }
    return lines;
  };
  const heightKey = (row, marks, open) => `${row.id} ${marks} ${open ? 1 : 0} ${row.text}`;
  // The rows' places: from the heights layouts have learnt, else reckoned.
  const placement = () => {
    const items = view.recent ?? [], expanded = view.expanded ?? -1;
    if (placed.items === items && placed.expanded === expanded && placed.width === width() &&
        placed.today === view.today && placed.learnt === learnt) {
      return placed;
    }
    if (heightsWidth !== width()) {
      heights.clear();
      heightsWidth = width();
    }
    const rowOf = view.row ?? ((item) => item);
    const total = items.length;
    const tops = new Float64Array(total + 1), used = new Float64Array(total), marks = new Uint8Array(total);
    const keys = new Array(total);
    let day = null, top = 0;
    for (let i = 0; i < total; i++) {
      const row = rowOf(items[i]);
      const mark = row.day !== day ? ROW_MARKS.day | (i > 0 ? ROW_MARKS.afterRow : 0) : 0;
      const open = row.state === "open";
      keys[i] = heightKey(row, mark, i === expanded);
      used[i] = heights.get(keys[i]) ?? (mark ? ROW.day + (mark & ROW_MARKS.afterRow ? ROW.dayGap : 0) : 0) +
        2 * ROW.pad + ROW.line * linesOf(row) + ROW.meta + (open ? ROW.gap : row.targets || row.note ? ROW.went : 0);
      marks[i] = mark;
      tops[i] = top;
      top += used[i];
      day = row.day;
    }
    tops[total] = top;
    placed = {items, expanded, width: width(), today: view.today, learnt, tops, used, marks, keys};
    return placed;
  };
  // The row at Y from the list's top.
  const rowAt = (y) => {
    const {tops} = placement();
    let low = 0, high = tops.length - 2;
    while (low < high) {
      const middle = (low + high + 1) >> 1;
      if (tops[middle] <= y) low = middle;
      else high = middle - 1;
    }
    return low;
  };
  // The rows of TOTAL within MARGIN of the viewport, at most RECENT of
  // them, around the viewport's middle when more would be.
  const windowFor = (total, margin) => {
    if (total === 0) return {first: 0, count: 0};
    const clamp = (i) => Math.max(0, Math.min(total - 1, i));
    const top = scrolled - listTop;
    let first = clamp(rowAt(top - margin));
    let last = clamp(rowAt(top + viewport.height + margin));
    if (last - first + 1 > RECENT) {
      first = clamp(rowAt(top + viewport.height / 2) - RECENT / 2);
      last = Math.min(total - 1, first + RECENT - 1);
    }
    return {first, count: last - first + 1};
  };
  // Whether the window holds every row within half the reach of the
  // viewport, and so need not move.
  const holds = () => {
    const total = (view.recent ?? []).length;
    if (total === 0 || windowed.first + windowed.count > total) return total === windowed.count;
    const near = windowFor(total, reach() / 2);
    return near.first >= windowed.first && near.first + near.count <= windowed.first + windowed.count;
  };

  // VIEW with its recent list cut to the window.
  const windowView = () => {
    const items = view.recent ?? [];
    const total = items.length, expanded = view.expanded ?? -1;
    const {tops, marks} = placement();
    const at = holds() ? windowed : windowFor(total, reach());
    const end = at.first + at.count;
    const before = tops[at.first];
    windowed = {first: at.first, count: at.count, before};
    const rowOf = view.row ?? ((row) => row);
    return {
      recent: items.slice(at.first, end).map((item, k) => ({...rowOf(item), marks: marks[at.first + k]})),
      recentFirst: at.first,
      recentTotal: total,
      recentBefore: before,
      recentAfter: tops[total] - tops[end],
      expanded: expanded >= at.first && expanded < end ? expanded - at.first : -1,
    };
  };

  // The rows' heights and place from the last layout. Answers whether a
  // row is not as tall as the window was placed by, and whether the list
  // starts elsewhere.
  const measureRows = () => {
    const at = kit.kit_sections();
    const [count] = new Uint32Array(memory.buffer, at, 1);
    const floats = new Float32Array(memory.buffer, at + 8, count * 4);
    const words = new Uint32Array(memory.buffer, at + 8, count * 4);
    const was = listTop;
    const {used, keys} = placed;
    let first = true, resized = false;
    for (let i = 0; i < count; i++) {
      const row = words[i * 4 + 2];
      if (row === NO_ROW) continue;
      if (first) listTop = floats[i * 4] - windowed.before;
      first = false;
      const index = row + windowed.first, height = floats[i * 4 + 1];
      if (keys === undefined || index >= keys.length) continue;
      if (heights.size >= HEIGHTS_KEPT) heights.clear();
      heights.set(keys[index], height);
      if (used[index] !== height) resized = true;
    }
    if (resized) learnt += 1;
    return {resized, moved: listTop !== was};
  };

  // Writes the state, and says whether it differs from what was written last.
  const write = () => {
    const shown = windowView();
    look = appearance(view.theme, view.darkStyle, dark.matches);
    const flags = (view.flags ?? 0) | appearanceFlags(look) | (still.matches ? FLAGS.reducedMotion : 0) |
      (document.activeElement === note ? FLAGS.typing : 0) | (keyboard ? FLAGS.keyboard : 0);
    const size = writeState(memory, kit.kit_state(), {...view, ...shown, flags});
    const now = new Uint32Array(memory.buffer, kit.kit_state(), Math.ceil(size / 4));
    let i = 0;
    if (written !== null && size === writtenSize) while (i < now.length && now[i] === written[i]) i++;
    if (i === now.length) return false;
    (written ??= new Uint32Array(STATE_SIZE / 4)).set(now);
    writtenSize = size;
    return true;
  };

  // Activations and presses wait while a request is in flight: the module
  // holds the tree its layout made, and the mirror still the tree before
  // it, so an index read from the mirror would name another node. They run
  // in order once the answer shows the new tree, each finding its node by
  // its key; one whose node has gone is dropped.
  const held = [];
  const whenShown = (run) => (inFlight === null ? run() : held.push(run));
  const activate = (key, held) => {
    const index = mirrorTree.indexOf(key);
    if (index === undefined) return;
    const action = kit.kit_activate(index);
    request(CONTENT);
    if (action !== 0) onAction(action, windowed.first, held);
  };
  const press = (key, on) => {
    const index = mirrorTree.indexOf(key);
    if (on && index === undefined) return;
    pressed = on;
    const shown = kit.kit_press(index ?? -1, on ? 1 : 0);
    if (shown !== 0) request(shown & CONTENT ? CONTENT : DOCK);
  };
  const mirrorTree = mirror(tree, (key, held) => whenShown(() => activate(key, held)), (key, down, at) => {
    whenShown(() => {
      const index = mirrorTree.indexOf(key);
      onPress(() => (index === undefined ? 0 : kit.kit_action(index)), down, at);
    });
    clearTimeout(pressing);
    pressing = null;
    if (down) pressing = setTimeout(() => whenShown(() => press(key, true)), PRESS_DELAY);
    else whenShown(() => pressed && press(key, false));
  }, fields, (left) => {
    dockScroll = left;
    request(SCROLL);
  });

  // The page takes the palette of the layout it shows: the custom
  // properties the mirror, the fields and the camera are drawn with, the
  // root's data-appearance, which sets their color-scheme, and the browser's
  // theme colour, the palette's paper.
  const paint = () => {
    const palette = new Uint32Array(memory.buffer, kit.kit_palette(), COLORS.length);
    const key = palette.join(",");
    if (key === colors) return;
    colors = key;
    const root = document.documentElement;
    COLORS.forEach((name, i) => {
      const c = palette[i];
      root.style.setProperty(`--${name}`, `rgb(${c >>> 24} ${(c >>> 16) & 255} ${(c >>> 8) & 255} / ${(c & 255) / 255})`);
    });
    root.dataset.appearance = look;
    themeColor.content = `#${(palette[0] >>> 8).toString(16).padStart(6, "0")}`;
  };

  // The request this frame or event adds to.
  const assemble = () => (assembling ??= {id: ++requests, tiles: [], shown: []});

  // Asks for the tiles in view that do not show what they should, and the
  // nearest such tile near it, and lets the far ones go.
  function placeTiles() {
    const top = scrolled, bottom = top + viewport.height;
    const count = Math.ceil(laid.header.height / TILE);
    for (const [i, tile] of live) {
      if (i >= count || (i + 1) * TILE < top - KEEP || i * TILE > bottom + KEEP) {
        tile.canvas.style.visibility = "hidden";
        spare.push(tile);
        live.delete(i);
      }
    }
    const first = Math.max(0, Math.floor((top - AHEAD) / TILE));
    const last = Math.min(count - 1, Math.floor((bottom + AHEAD) / TILE));
    const key = (i) => laid.keys[i] ?? laid.blank;
    const away = (i) => Math.max(0, top - (i + 1) * TILE, i * TILE - bottom);
    const asked = new Set(assembling?.tiles.map((t) => t.index));
    const stale = [];
    for (let i = first; i <= last; i++) {
      if (live.get(i)?.key !== key(i) && !asked.has(i)) stale.push(i);
    }
    stale.sort((a, b) => away(a) - away(b));
    const now = stale.filter((i, n) => n === 0 || away(i) === 0);
    if (now.length > 0) assemble().tiles.push(...now.map((index) => ({index, key: key(index)})));
    if (stale.length > now.length) wanted |= TILES;
  }

  // Shows tile I's BITMAP, drawn for KEY, unless it has gone far meanwhile.
  function showTile(i, key, bitmap) {
    const top = scrolled, bottom = top + viewport.height;
    if ((i + 1) * TILE < top - KEEP || i * TILE > bottom + KEEP) {
      bitmap.close();
      return;
    }
    let tile = live.get(i);
    if (tile === undefined) {
      tile = spare.pop();
      if (tile === undefined) {
        const canvas = document.createElement("canvas");
        canvas.style.height = `${TILE}px`;
        tiles.append(canvas);
        tile = {canvas, renderer: canvas.getContext("bitmaprenderer"), key: ""};
      }
      tile.canvas.style.top = `${i * TILE}px`;
      tile.canvas.style.visibility = "";
      live.set(i, tile);
    }
    if (tile.canvas.width !== bitmap.width || tile.canvas.height !== bitmap.height) {
      tile.canvas.width = bitmap.width;
      tile.canvas.height = bitmap.height;
    }
    tile.renderer.transferFromImageBitmap(bitmap);
    tile.key = key;
  }

  // Shows the dock's strip I, BITMAP, drawn at DENSITY.
  function showStrip(i, bitmap, density) {
    let strip = strips[i];
    if (strip === undefined) {
      const canvas = document.createElement("canvas");
      dock.append(canvas);
      strip = strips[i] = {canvas, renderer: canvas.getContext("bitmaprenderer")};
    }
    const bottom = `${(i * stripRows(density)) / density}px`, tall = `${bitmap.height / density}px`;
    if (strip.canvas.style.bottom !== bottom) strip.canvas.style.bottom = bottom;
    if (strip.canvas.style.height !== tall) strip.canvas.style.height = tall;
    if (strip.canvas.width !== bitmap.width || strip.canvas.height !== bitmap.height) {
      strip.canvas.width = bitmap.width;
      strip.canvas.height = bitmap.height;
    }
    strip.renderer.transferFromImageBitmap(bitmap);
  }

  function layout() {
    const header = readHeader(memory, kit.kit_layout(width()));
    // Rows taller or shorter than the window was placed by: place it again.
    // Rows that only moved, as under a field that grew, move the window
    // only when it no longer holds the rows near the viewport.
    const {resized, moved} = measureRows();
    if (resized || (moved && !holds())) {
      viewed = true;
      wanted |= CONTENT;
    }
    const request = assemble();
    const update = taken;
    request.shown.push(() => shownUpTo(update));
    if (resend || header.generation !== laid.header.generation || width() !== laid.width ||
        density() !== laid.density) {
      resend = false;
      laid = {width: width(), density: density(), header, ...tileKeys(header)};
      request.content = {...copyCommands(memory, header), background: header.background,
                         width: laid.width, density: laid.density, tile: TILE};
      // Where the browser will hold the scroll in content this tall.
      scrolled = Math.max(0, Math.min(scrolled, header.height - viewport.height));
      const height = `${header.height}px`;
      request.shown.push(() => {
        if (content.style.height !== height) content.style.height = height;
        paint();
      });
      placeTiles();
    }
    request.shown.push(showTree);
  }

  // Each tile's key, from the width, the density, the background and the
  // hashes of the commands it draws.
  function tileKeys(header) {
    const count = Math.ceil(header.height / TILE);
    const a = new Uint32Array(count).fill(2166136261), b = new Uint32Array(count).fill(0x9e3779b9);
    const n = new Uint32Array(count);
    const words = new Uint32Array(memory.buffer, header.at, header.count * 12);
    eachTile(words, header.count, TILE, (c, first, last, hash) => {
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

  // The mirror follows the tree when it changed: a layout that moves
  // nothing, or only what the canvases draw, leaves the DOM alone.
  function showTree() {
    const at = kit.kit_tree();
    const [count, hash] = new Uint32Array(memory.buffer, at, 2);
    const seen = `${count}:${hash}`;
    if (seen === mirrored) return;
    mirrored = seen;
    mirrorTree(memory, at, laid.header);
  }

  // Tells the module each shown textarea's content height, where its text
  // or its width changed since it was last measured. Content that overflows
  // the field is its scrollHeight. Content that fits is too, read with the
  // field's own height set to none, as a field's height holds its
  // scrollHeight up, and put back before anything paints; text that only
  // grew at its end and still fits needs no reading, as it cannot have
  // changed the field's height, and no text is 0, which the module holds
  // at the field's least. Answers whether a field's height changes.
  function fitFields() {
    let changed = false;
    fields.forEach((field, i) => {
      if (field.localName !== "textarea" || field.hidden) return;
      const was = measured[i], value = field.value, wide = field.style.width;
      if (was !== null && was.value === value && was.wide === wide) return;
      measured[i] = {value, wide};
      let content = value === "" ? 0 : field.scrollHeight;
      if (content > 0 && content <= field.clientHeight) {
        if (was !== null && was.wide === wide && value.startsWith(was.value)) return;
        const height = field.style.height;
        field.style.height = "0";
        content = field.scrollHeight;
        field.style.height = height;
      }
      if (kit.kit_field_content(i, content)) changed = true;
    });
    return changed;
  }

  // Asks for the dock to be drawn: laid out again, or as the last layout
  // left it, its row moved by its scroll; and for its progress lines to be
  // placed with it.
  function drawDock(laidOut) {
    const at = laidOut && docked !== null ? docked : (docked = kit.kit_dock());
    const header = readHeader(memory, at);
    const hashes = readHashes(memory, header);
    const look = `${laid.width} ${laid.density} ${header.background} ${header.height} ${dockScroll}`;
    if (look !== drawn.look || !same(hashes, drawn.hashes)) {
      assemble().dock = {...copyCommands(memory, header), hashes: hashes.slice().buffer,
                         background: header.background, height: header.height,
                         width: laid.width, density: laid.density, scroll: dockScroll};
      drawn = {look, hashes};
    }
    // The drawing's top lies its height in whole device pixels above the
    // layer's foot.
    const tall = Math.round(header.height * laid.density) / laid.density;
    const lines = readLines(memory, kit.kit_lines());
    const placing = `${tall} ${JSON.stringify(lines)}`;
    if (placing !== ran) {
      ran = placing;
      assemble().shown.push(() => placeLines(lines, tall));
    }
    const wake = kit.kit_wake();
    if (wake === 0) request(DOCK);
    else if (wake > 0) timer = setTimeout(() => request(DOCK), wake);
  }

  // Places the dock's progress lines LINES (readLines) over its drawing,
  // TALL high, each a track holding its run, and starts a line's run where
  // it stands now when the run is new or changed; a line gone goes.
  function placeLines(lines, tall) {
    const kept = new Set();
    for (const line of lines) {
      kept.add(line.key);
      let shown = runs.get(line.key);
      if (shown === undefined) {
        const element = document.createElement("div");
        element.className = "line";
        element.append(document.createElement("div"));
        dock.append(element);
        shown = {element, style: "", color: "", line: null, animation: null};
        runs.set(line.key, shown);
      }
      const run = shown.element.firstElementChild;
      const style = `left:${line.x}px;bottom:${tall - line.y - line.h}px;width:${line.w}px;height:${line.h}px;` +
        `background:${css(line.track)}`;
      if (shown.style !== style) shown.element.style.cssText = shown.style = style;
      if (shown.color !== css(line.color)) run.style.background = shown.color = css(line.color);
      const was = shown.line;
      // The clock the run starts from is read afresh for each state written,
      // so a start a millisecond apart is the same run.
      if (was !== null && was.from === line.from && was.to === line.to && was.span === line.span &&
          Math.abs(was.at - line.at) < 1) continue;
      shown.line = line;
      shown.animation?.cancel();
      shown.animation = null;
      run.style.transform = `scaleX(${line.from})`;
      if (line.span > 0) {
        shown.animation = run.animate([{transform: `scaleX(${line.from})`}, {transform: `scaleX(${line.to})`}],
                                      {duration: line.span, easing: "linear", fill: "forwards"});
        shown.animation.currentTime = Math.min(line.span, Math.max(0, performance.now() - line.at));
      }
    }
    for (const [key, shown] of runs) {
      if (kept.has(key)) continue;
      shown.animation?.cancel();
      shown.element.remove();
      runs.delete(key);
    }
  }

  // Sends the request assembled, or, when it draws nothing, shows its
  // layout now.
  function send() {
    const request = assembling;
    assembling = null;
    if (request === null) return;
    if (!request.content && request.tiles.length === 0 && !request.dock) {
      request.shown.forEach((show) => show());
      return;
    }
    inFlight = request;
    const {id, content: sent, tiles: asked, dock: docking} = request;
    if (local !== null) {
      // Drawn in a task of its own, as the worker would.
      setTimeout(() => answered(local.answer({id, content: sent, tiles: asked, dock: docking})));
      return;
    }
    const moved = [sent?.words, sent?.text, docking?.words, docking?.text, docking?.hashes].filter(Boolean);
    painter.postMessage({id, content: sent, tiles: asked, dock: docking}, moved);
    waited = setTimeout(() => lose("the drawing worker did not answer"), ANSWER_WAIT);
  }

  // Draws on the page from now on, the worker lost for WHY: the request in
  // flight, if any, is answered with no bitmaps, so its layout shows, and
  // the next layout draws everything again.
  function drawHere(why) {
    if (local !== null) return;
    painter.terminate();
    local = painting(family, images);
    resend = true;
    drawn = {look: "", hashes: new Uint32Array(0)};
    onTrouble(`Drawing on the page: ${why}`);
    viewed = true;
    wanted |= CONTENT | DOCK;
    if (inFlight !== null) answered({id: inFlight.id, tiles: [], dock: null, error: null});
    else raf ??= requestAnimationFrame(frame);
  }

  // An answer to the request in flight, from the worker or the page: its
  // bitmaps, and the layout they show, together. One that says drawing
  // failed shows what it drew, and the page draws from then on.
  function answered(data) {
    const request = inFlight;
    if (request === null || data.id !== request.id) {
      for (const {bitmap} of data.tiles) bitmap.close();
      for (const {bitmap} of data.dock ?? []) bitmap.close();
      return;
    }
    inFlight = null;
    clearTimeout(waited);
    for (const {index, key, bitmap} of data.tiles) showTile(index, key, bitmap);
    if (data.dock) {
      const height = `${request.dock.height}px`;
      if (dock.style.height !== height) dock.style.height = height;
      if (snapped === null) snapDock();
      const {height: tall, density} = request.dock;
      for (const {index, bitmap} of data.dock) showStrip(index, bitmap, density);
      const count = Math.ceil(Math.round(tall * density) / stripRows(density));
      strips.forEach((strip, i) => {
        strip.canvas.hidden = i >= count;
      });
    }
    request.shown.forEach((show) => show());
    // A field shown, or given another width, is measured at its place.
    if (fitFields()) wanted |= CONTENT;
    for (const run of held.splice(0)) run();
    if (data.error !== null) drawHere(`drawing failed (${data.error})`);
    if (wanted !== 0 || viewed) raf ??= requestAnimationFrame(frame);
  }

  painter.onmessage = ({data}) => answered(data);
  lose = (why) => {
    lost ??= why;
    drawHere(lost);
  };
  if (lost !== null) lose(lost);

  function frame() {
    raf = null;
    // A layout while the worker draws the last would change the mirror
    // before its bitmaps show: the answer runs this again.
    if (inFlight !== null) return;
    let parts = wanted;
    wanted = 0;
    if (fitFields()) parts |= CONTENT;
    if (viewed) {
      viewed = false;
      taken = given;
      if (write()) parts |= CONTENT;
      else shownUpTo(taken);
    }
    if (parts & (CONTENT | DOCK)) {
      const sample = level();
      if (sample !== null) kit.kit_level(sample);
    }
    if (parts & CONTENT) layout();
    else if (parts & TILES) placeTiles();
    if (parts & (CONTENT | DOCK)) drawDock((parts & CONTENT) !== 0);
    else if (parts & SCROLL) drawDock(true);
    send();
  }

  function request(parts) {
    wanted |= parts;
    if (parts & (CONTENT | DOCK | SCROLL)) {
      clearTimeout(timer);
      timer = null;
    }
    if (inFlight === null) raf ??= requestAnimationFrame(frame);
  }

  // The keyboard comes up as a field typed into takes focus and the visual
  // viewport falls well short of its height without it, and is up until
  // the viewport grows back, wherever the focus has gone meanwhile.
  function checkKeyboard() {
    const height = window.visualViewport?.height ?? window.innerHeight;
    if (tallest.width !== width()) tallest = {width: width(), height: 0};
    tallest.height = Math.max(tallest.height, height);
    const up = height < tallest.height * KEYBOARD && (keyboard || typed.includes(document.activeElement));
    if (up === keyboard) return;
    keyboard = up;
    if (up) document.body.dataset.keyboard = "up";
    else delete document.body.dataset.keyboard;
    restate();
  }

  // Writes the state again for what the host adds to it, and lays out.
  function restate() {
    viewed = true;
    request(CONTENT);
  }

  // Asks for the tiles a scroll or a resize brought near, now, or once the
  // request in flight is answered.
  function retile() {
    if (inFlight !== null) {
      wanted |= TILES;
      return;
    }
    placeTiles();
    send();
    if (wanted !== 0 || viewed) raf ??= requestAnimationFrame(frame);
  }

  // Moves the dock's layer down from the viewport's foot to the next whole
  // device pixel, if it falls between two, so its strips meet on device
  // pixels and none shows the page through its edge.
  function snapDock() {
    const ratio = window.devicePixelRatio;
    const foot = (dock.getBoundingClientRect().bottom - (snapped ?? 0)) * ratio;
    const down = (Math.ceil(foot - 0.01) - foot) / ratio;
    if (down === snapped) return;
    snapped = down;
    dock.style.transform = down > 0 ? `translateY(${down}px)` : "";
  }

  function resized() {
    snapDock();
    viewport = {width: document.documentElement.clientWidth, height: scroller.clientHeight};
    scrolled = scroller.scrollTop;
    checkKeyboard();
    if (width() !== laid.width || density() !== laid.density) request(CONTENT);
    else retile();
  }

  scroller.addEventListener("scroll", () => {
    scrolled = scroller.scrollTop;
    if (!holds()) {
      viewed = true;
      wanted |= CONTENT;
    }
    retile();
  }, {passive: true});
  window.addEventListener("resize", resized);
  window.visualViewport?.addEventListener("resize", resized);
  for (const field of typed) {
    field.addEventListener("focus", () => {
      checkKeyboard();
      restate();
    });
    field.addEventListener("blur", restate);
  }
  for (const field of fields) field.addEventListener("input", () => request(0));
  for (const query of [dark, still]) {
    query.addEventListener("change", restate);
  }

  return {
    /** Shows VIEW, the state.js description of the screen, with theme and
     *  darkStyle, the Theme and Dark style chosen (state.js's appearance). */
    update(next) {
      view = next;
      viewed = true;
      given += 1;
      request(0);
    },
    /** Resolves once the page shows the last update given, laid out and
     *  drawn. */
    shown() {
      const update = given;
      return update <= showing ? Promise.resolve() : new Promise((done) => waiting.push({update, done}));
    },
    /** Lays out and draws now. */
    frame() {
      cancelAnimationFrame(raf);
      raf = null;
      wanted |= CONTENT;
      frame();
    },
    /** The layout error code, 0 when none. */
    error: () => kit.kit_error(),
    /** Hands over BITMAP, which the state may name by HANDLE from now on. */
    addImage(handle, bitmap) {
      if (local !== null) {
        images.set(handle, bitmap);
        return;
      }
      handed.add(handle);
      painter.postMessage({images: [[handle, bitmap]]}, [bitmap]);
    },
    /** Resolves to {action, first}: the action of the control the
     *  mirror's ELEMENT shows, 0 for none, and the recent list's row its
     *  window starts at, as ON_ACTION has them, once the page shows the
     *  tree the module holds. */
    actionOf(element) {
      return new Promise((done) => whenShown(() => {
        const index = mirrorTree.indexOf(mirrorTree.keyOf(element));
        done({action: index === undefined ? 0 : kit.kit_action(index), first: windowed.first});
      }));
    },
    /** Lets the image HANDLE go: no state names it any more. */
    forgetImage(handle) {
      images.get(handle)?.close();
      images.delete(handle);
      if (handed.delete(handle) && local === null) painter.postMessage({forget: [handle]});
    },
  };
}
