// The zoom of a photo shown whole (photos.js's viewer), as a phone's
// gallery has it. The photo is laid out at its own size and placed by a
// transform alone, so a pinch, a drag and their settling write no layout
// and paint nothing: the compositor scales the photo's own pixels.
//
// Where the photo stands is its zoom, a multiple of fit, the size at which
// it lies whole in the viewer, and the offset of its middle from the
// viewer's. A pinch scales it about the point between the fingers; past
// the most it goes on, ever more slowly, and below fit freely. A drag moves
// it while it is larger than fit, held inside its edges, and a fling goes
// on a little after the finger leaves. Let go, the photo springs back to
// within fit and the most, inside its edges. A double tap zooms in about
// the tap to DOUBLE times fit, and a double tap while zoomed returns to
// fit. With reduced motion, the photo jumps where it would spring or glide.
//
// The gesture is read from the touches on the screen, wherever they
// began, so a pinch that opened the viewer from an opened note goes on
// scaling the photo. The photo is decoded off the main thread before it
// shows; until then the gesture moves where it will show.

// A double tap at fit zooms to this many times fit: far enough to read
// detail, near enough that the photo's place stays plain.
const DOUBLE = 2.5;
// The most zoom: each of the photo's own pixels PIXEL device pixels
// across, near enough to see them, as any further only blurs them; and
// never less than LEAST_MOST times fit, so a small photo still zooms past
// DOUBLE.
const PIXEL = 2, LEAST_MOST = 3;
// A pinch shrinks the photo to no less than this share of fit.
const LEAST = 0.25;
// Past the most, a pinch goes this power of the way further.
const PAST = 0.35;
// A tap moves no further than TAP_MOVE pixels and lasts no longer than
// TAP_MS; a second within DOUBLE_MS and DOUBLE_REACH pixels of the first
// makes a double tap.
const TAP_MOVE = 10, TAP_MS = 250, DOUBLE_MS = 300, DOUBLE_REACH = 40;
// How long the photo springs back, and the spring's damping ratio: a
// settle that overshoots by a hair.
const SPRING_MS = 380, DAMPING = 0.8;
// A fling glides FLING_MS, starting at the drag's speed over its last
// SAMPLE_MS and slowing as a thing slid across a table does: GLIDE, how
// soon it slows.
const FLING_MS = 420, SAMPLE_MS = 100, GLIDE = 4;
// A fling slower than this, in pixels a millisecond, stops where it is.
const LEAST_FLING = 0.1;

// A CSS linear() easing through FN(u) at STEPS even steps of u from 0 to 1.
const curve = (fn, steps = 32) =>
  `linear(${Array.from({length: steps + 1}, (_, i) => +fn(i / steps).toFixed(4)).join(", ")})`;

// A damped spring from 0 to 1 settling within the time it is given.
const SPRING = curve((u) => {
  const omega = 6.5 / DAMPING, damped = omega * Math.sqrt(1 - DAMPING * DAMPING);
  return u === 1 ? 1 : 1 - Math.exp(-DAMPING * omega * u) *
    (Math.cos(damped * u) + (DAMPING * omega / damped) * Math.sin(damped * u));
});
// Slowing away, at its start as fast as the fling.
const GLIDING = curve((u) => (1 - Math.exp(-GLIDE * u)) / (1 - Math.exp(-GLIDE)));

const middle = ([a, b]) => ({x: (a.clientX + b.clientX) / 2, y: (a.clientY + b.clientY) / 2});
const apart = ([a, b]) => Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY) || 1;

/** The zoom of IMAGE, an <img> inside the full-screen element VIEWER,
 *  whose buttons take their own taps. */
export function zoomer(viewer, image) {
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  let shown = false;
  let ready = false;
  let view = {w: 1, h: 1}; // the viewer's size
  let own = {w: 1, h: 1}; // the photo's own size, in pixels
  let fit = {w: 1, h: 1}; // the photo's size at fit
  let most = LEAST_MOST;
  let zoom = 1, x = 0, y = 0; // the zoom, and the offset of the photo's middle
  let grip = null; // the touches the gesture follows from: {pinch, at, apart, zoom, raw, x, y, last, samples}
  let tap = null; // a touch that may be a tap: {x, y, time}
  let tapped = null; // the last tap: {x, y, time}
  let running = null; // the animation settling the photo
  let opened = 0; // counts the photos shown, so a late decode is dropped

  const fitFor = (wide, tall) => {
    const scale = Math.min(view.w / wide, view.h / tall);
    return {w: wide * scale, h: tall * scale};
  };
  const transform = (z, ox, oy) => {
    const w = fit.w * z, h = fit.h * z;
    return `translate(${view.w / 2 + ox - w / 2}px, ${view.h / 2 + oy - h / 2}px) scale(${w / own.w})`;
  };
  const place = () => {
    if (ready) image.style.transform = transform(zoom, x, y);
  };
  // The offset nearest OX, OY that holds the photo at zoom Z inside its
  // edges: centred along a side it does not fill.
  const held = (z, ox, oy) => {
    const reachX = Math.max(0, (fit.w * z - view.w) / 2), reachY = Math.max(0, (fit.h * z - view.h) / 2);
    return [Math.min(reachX, Math.max(-reachX, ox)), Math.min(reachY, Math.max(-reachY, oy))];
  };
  // A pinch's zoom for RAW, the zoom the fingers alone make, and back.
  const band = (raw) => (raw > most ? most * (raw / most) ** PAST : Math.max(LEAST, raw));
  const unband = (z) => (z > most ? most * (z / most) ** (1 / PAST) : z);
  // The offset that keeps the point at AT where it is as the zoom goes
  // from FROM to TO, from offset OX, OY.
  const about = (at, from, to, ox, oy) => [
    at.x + (view.w / 2 + ox - at.x) * (to / from) - view.w / 2,
    at.y + (view.h / 2 + oy - at.y) * (to / from) - view.h / 2,
  ];

  // Stops the settling where it has the photo now.
  const halt = () => {
    if (running === null) return;
    const now = new DOMMatrixReadOnly(getComputedStyle(image).transform);
    running.cancel();
    running = null;
    const w = now.a * own.w, h = now.a * own.h;
    zoom = w / fit.w;
    x = now.e + w / 2 - view.w / 2;
    y = now.f + h / 2 - view.h / 2;
    place();
  };
  // Moves the photo to zoom Z at offset OX, OY over MS with EASING, or at
  // once with reduced motion.
  const settle = (z, ox, oy, ms, easing) => {
    const from = transform(zoom, x, y);
    [zoom, x, y] = [z, ox, oy];
    place();
    if (!ready || still.matches) return;
    const run = image.animate([{transform: from}, {transform: transform(z, ox, oy)}], {duration: ms, easing});
    running = run;
    run.finished.then(() => running === run && (running = null), () => {});
  };
  // The photo back within fit and the most, inside its edges, the zoom
  // kept about AT.
  const springBack = (at) => {
    const z = Math.min(most, Math.max(1, zoom));
    const [ox, oy] = held(z, ...(z === 1 ? [0, 0] : about(at, zoom, z, x, y)));
    if (z !== zoom || ox !== x || oy !== y) settle(z, ox, oy, SPRING_MS, SPRING);
  };
  const doubleTap = (at) => {
    if (zoom > 1.01) {
      settle(1, 0, 0, SPRING_MS, SPRING);
      return;
    }
    const z = Math.min(most, DOUBLE);
    settle(z, ...held(z, ...about(at, zoom, z, x, y)), SPRING_MS, SPRING);
  };
  const fling = (samples, at) => {
    const last = samples.at(-1), first = samples.find((s) => s.time >= last.time - SAMPLE_MS) ?? last;
    const ms = last.time - first.time;
    const vx = ms > 0 ? (last.x - first.x) / ms : 0, vy = ms > 0 ? (last.y - first.y) / ms : 0;
    if (Math.hypot(vx, vy) < LEAST_FLING || still.matches || zoom <= 1) {
      springBack(at);
      return;
    }
    // The distance at which a glide starting at the fling's speed stops.
    const reach = FLING_MS * (1 - Math.exp(-GLIDE)) / GLIDE;
    settle(zoom, ...held(zoom, x + vx * reach, y + vy * reach), FLING_MS, GLIDING);
  };

  // Takes hold of TOUCHES, the first two on the screen, as they are now.
  const take = (touches, time) => {
    if (touches.length >= 2) {
      grip = {pinch: true, at: middle(touches), apart: apart(touches), zoom, raw: unband(zoom), x, y};
    } else if (touches.length === 1) {
      const [{clientX, clientY}] = touches;
      grip = {pinch: false, at: {x: clientX, y: clientY}, x, y, samples: [{x, y, time}]};
    }
  };
  const follow = (touches, time) => {
    if (grip === null) return;
    if (grip.pinch && touches.length >= 2) {
      const at = middle(touches);
      const z = band(grip.raw * apart(touches) / grip.apart);
      [x, y] = about(grip.at, grip.zoom, z, grip.x, grip.y);
      x += at.x - grip.at.x;
      y += at.y - grip.at.y;
      zoom = z;
      grip.last = at;
      place();
    } else if (!grip.pinch && touches.length === 1) {
      const [{clientX, clientY}] = touches;
      const dx = clientX - grip.at.x, dy = clientY - grip.at.y;
      if (tap !== null && Math.hypot(dx, dy) > TAP_MOVE) tap = null;
      if (zoom <= 1) return;
      [x, y] = held(zoom, grip.x + dx, grip.y + dy);
      // Held at an edge, the photo moves back as soon as the finger does.
      grip.x = x - dx;
      grip.y = y - dy;
      grip.samples.push({x, y, time});
      if (grip.samples.length > 16) grip.samples.shift();
      place();
    }
  };
  const lifted = (event) => {
    const time = event.timeStamp;
    const [{clientX, clientY}] = event.changedTouches;
    const at = {x: clientX, y: clientY};
    if (tap !== null && time - tap.time <= TAP_MS) {
      if (tapped !== null && time - tapped.time <= DOUBLE_MS &&
          Math.hypot(at.x - tapped.x, at.y - tapped.y) <= DOUBLE_REACH) {
        tapped = null;
        doubleTap(at);
        return;
      }
      tapped = {...at, time};
    } else {
      tapped = null;
    }
    if (grip.pinch) springBack(grip.last ?? grip.at);
    else fling(grip.samples, at);
  };

  const onTouch = (event) => {
    if (!shown) return;
    const touches = [...event.touches].slice(0, 2);
    if (event.type === "touchmove") {
      follow(touches, event.timeStamp);
      return;
    }
    if (event.type === "touchstart") {
      // A control's touch is its own.
      if (event.touches.length === 1 && event.target.closest?.("button")) {
        grip = tap = null;
        return;
      }
      halt();
      tap = event.touches.length === 1
        ? {x: touches[0].clientX, y: touches[0].clientY, time: event.timeStamp} : null;
      take(touches, event.timeStamp);
      return;
    }
    // A touch lifted, or taken by the browser.
    if (touches.length > 0) {
      tap = null;
      take(touches, event.timeStamp);
    } else {
      if (grip !== null && event.type === "touchend") lifted(event);
      else if (grip !== null) springBack({x: view.w / 2, y: view.h / 2});
      grip = tap = null;
    }
  };
  const measure = () => {
    view = {w: viewer.clientWidth || 1, h: viewer.clientHeight || 1};
    fit = fitFor(own.w, own.h);
  };
  const resized = () => {
    halt();
    measure();
    most = Math.max(LEAST_MOST, (PIXEL * own.w) / (devicePixelRatio * fit.w));
    zoom = Math.min(most, Math.max(1, zoom));
    [x, y] = held(zoom, x, y);
    place();
  };
  const events = ["touchstart", "touchmove", "touchend", "touchcancel"];

  return {
    /** Shows the photo at URL at fit or, with FROM, as a pinch over it
     *  has it: FROM's RECT, where the photo lay as the pinch began, its
     *  fingers' middle AT and how far APART they were, and TOUCHES, the
     *  touches on the screen now. */
    show(url, from = null) {
      const showing = ++opened;
      if (!shown) {
        for (const kind of events) document.addEventListener(kind, onTouch, {passive: true});
        addEventListener("resize", resized, {passive: true});
      }
      shown = true;
      ready = false;
      running?.cancel();
      running = null;
      grip = tap = tapped = null;
      image.removeAttribute("data-shown");
      image.style.transform = "";
      own = from ? {w: from.rect.width, h: from.rect.height} : {w: 1, h: 1};
      measure();
      [zoom, x, y] = [1, 0, 0];
      if (from !== null) {
        const {rect, at} = from;
        zoom = rect.width / fit.w;
        x = rect.left + rect.width / 2 - view.w / 2;
        y = rect.top + rect.height / 2 - view.h / 2;
        grip = {pinch: true, at, apart: from.apart, zoom, raw: zoom, x, y};
        follow([...from.touches].slice(0, 2), performance.now());
      }
      image.src = url;
      image.decode().catch(() => {}).then(() => {
        if (showing !== opened || !shown) return;
        if (image.naturalWidth > 0) {
          own = {w: image.naturalWidth, h: image.naturalHeight};
          resized();
        }
        ready = true;
        place();
        image.setAttribute("data-shown", "");
        if (grip === null) springBack({x: view.w / 2, y: view.h / 2});
      });
    },
    /** Lets the photo go. */
    hide() {
      shown = false;
      ready = false;
      opened += 1;
      running?.cancel();
      running = null;
      grip = tap = tapped = null;
      for (const kind of events) document.removeEventListener(kind, onTouch);
      removeEventListener("resize", resized);
      image.removeAttribute("data-shown");
      image.style.transform = "";
    },
  };
}
