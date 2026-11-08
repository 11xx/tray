// The kit's browser host (phone/kit/kit.h): loads the screen module, feeds
// it the state, the clock, text measurement and the input level, and draws
// its frames.
//
// The canvas is fixed to the viewport, its backing store the viewport's
// size times the device pixel ratio. Over it lies a transparent native
// scroller whose content is as tall as the module's: scrolling is the
// browser's own, with its momentum, and each scroll draws a frame at the new
// offset. The accessibility mirror, with the native fields in their places
// among its nodes, lies inside that content, in content coordinates, so it
// moves with it natively.
//
// Frames are drawn only when something changed or kit_wake asks for one:
// at rest nothing redraws.

import {drawer, readFrame} from "./draw.js";
import {writeState, FLAGS} from "./state.js";
import {mirror, readTree} from "./tree.js";

const FAMILY = "Tray";
const FONT = {url: "/cantarell.woff2", weight: "100 800"};
const COLORS = ["paper", "slip", "ink", "quiet", "steel", "on-steel", "tally", "on-tally", "amber",
                "canary", "rule", "focus"];

/** Loads the typeface; the platform's faces stand in when it cannot load. */
async function loadFont() {
  try {
    const face = new FontFace(FAMILY, `url(${FONT.url})`, {weight: FONT.weight});
    document.fonts.add(await face.load());
  } catch {
    // Offline before the font was ever cached.
  }
}

/** Starts the host. ELEMENTS: {canvas, scroller, content, tree, fields: [the
 *  note textarea, the microphone select]}. ON_ACTION(action) carries out
 *  what an activation names; LEVEL() gives the meter's level, 0 to 1, or
 *  null when not recording. */
export async function startHost({canvas, scroller, content, tree, fields}, onAction, level) {
  await loadFont();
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
  const source = await fetch("/tray.wasm");
  const {instance} = await WebAssembly.instantiate(await source.arrayBuffer(), imports);
  const kit = instance.exports;
  memory = kit.memory;

  const draw = drawer(canvas, family);
  const dark = matchMedia("(prefers-color-scheme: dark)");
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  let view = {};
  let scheduled = null;
  let colors = "";

  const viewport = () => ({
    width: document.documentElement.clientWidth,
    height: window.visualViewport?.height ?? window.innerHeight,
  });

  const write = () => {
    const flags = (view.flags ?? 0) | (dark.matches ? FLAGS.dark : 0) | (still.matches ? FLAGS.reducedMotion : 0);
    writeState(memory, kit.kit_state(), {...view, flags});
  };

  const show = mirror(tree, (index) => {
    const action = kit.kit_activate(index);
    request();
    if (action !== 0) onAction(action);
  }, (event, down) => {
    const box = content.getBoundingClientRect();
    if (kit.kit_pointer(event.clientX - box.left, event.clientY - box.top, down ? 1 : 0)) request();
  }, fields);

  // A native field draws over the canvas, so the part of it a layer the
  // canvas draws over the content would cover is cut away, taps and all.
  const cut = (element, address, cover) => {
    const [, y, , h] = new Float32Array(memory.buffer, address, 4);
    const hidden = Math.max(0, Math.min(h, y - scroller.scrollTop + h - cover));
    const clip = hidden > 0 ? `inset(0 0 ${hidden}px 0)` : "";
    if (element.style.clipPath !== clip) element.style.clipPath = clip;
  };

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

  function frame() {
    scheduled = null;
    const {width, height} = viewport();
    const sample = level();
    if (sample !== null) kit.kit_level(sample);
    const result = readFrame(memory, kit.kit_frame(width, height, scroller.scrollTop));
    content.style.height = `${result.contentHeight}px`;
    draw(result, width, height, window.devicePixelRatio || 1);
    show(readTree(memory, kit.kit_tree()));
    fields.forEach((element, i) => cut(element, kit.kit_field_rect(i), result.cover));
    paint();
    const wake = kit.kit_wake();
    if (wake === 0) request();
    else if (wake > 0) scheduled = {timer: setTimeout(request, wake)};
  }

  function request() {
    if (scheduled?.timer !== undefined) clearTimeout(scheduled.timer);
    if (scheduled?.raf === undefined) scheduled = {raf: requestAnimationFrame(frame)};
  }

  scroller.addEventListener("scroll", request, {passive: true});
  window.addEventListener("resize", request);
  window.visualViewport?.addEventListener("resize", request);
  for (const query of [dark, still]) {
    query.addEventListener("change", () => {
      write();
      request();
    });
  }

  return {
    /** Shows VIEW, the state.js description of the screen. */
    update(next) {
      view = next;
      write();
      request();
    },
    /** Draws a frame now. */
    frame,
    /** The layout error code, 0 when none. */
    error: () => kit.kit_error(),
  };
}
