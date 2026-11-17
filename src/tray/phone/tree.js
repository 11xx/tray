// The module's accessibility tree (phone/kit/kit.h) as DOM nodes beside
// the canvases, which take no taps: one element per node, nested as the
// nodes are, placed where a canvas draws it, with a real role and its name
// as its own text, and invisible. The dock's node is fixed to the bottom of
// the viewport, over the content's nodes and the dock's drawing, with the
// dock's controls and the note field inside it. app.css stacks the layers. Controls
// are <button>s, a radio one with the radio role in its radiogroup, so
// focus, Enter, Space and a screen reader's activation are the browser's
// own, and each click activates its node. A radiogroup is one stop in the
// focus order, at its checked radio, and the arrow keys move along it,
// round its ends, choosing as they go. Each node
// keeps its element from layout to layout by its key, so focus stays on a
// control while the screen changes around it, and only what differs from
// the page is written. A list's items say their place in it and its length
// (aria-posinset, aria-setsize), so a list whose rows are built only near
// the viewport reads as the whole list. A control for keys and screen
// readers alone lets a pointer through to what lies under it. A group whose
// nodes scroll sideways (the hint labels' row) is a scroller of its own:
// its nodes lie in it as if unscrolled, the browser scrolls them under a
// finger with its own momentum, and the drawing follows its scroll.
//
// No node's own text can be selected. A selectable node's text is selected
// in its lines instead: an element for each text command the content draws
// in its box, at that command's place, in its size, weight and line height,
// holding that line's text alone, so the browser breaks no line of its own
// and each word lies over the glyphs drawn for it. The lines tile the
// node's box, so a selection's end dragged beside a line or below the last
// lands on that line: on the node's own name, which cannot be selected, the
// browser keeps the end the drag's previous frame left. They are made a few
// at a time while the page is idle, well before a long press can select.
// Screen readers hear the node's name and not its lines. Between the lines
// lies, unseen, the text that lies between them in the node's name, so a
// selection copies or shares as the text was written, its spaces and line
// breaks its own. While a node holds a selection it rises over the
// canvases, as a focused node does, so the selection shows.

const GROUP = 1, BUTTON = 2, TOGGLE = 3, HEADING = 4, LIST = 5, ITEM = 6, TEXT = 7, FIELD = 8, RADIOS = 9,
      RADIO = 10;
const PRESSED = 1, EXPANDED = 2, COLLAPSED = 4, DISABLED = 8, OVER = 16, UNTOUCHED = 32, SELECTABLE = 64,
      SCROLLS = 128;
const NODE = 48, HEADER = 8;
const DRAWN_TEXT = 3, COMMAND = 12; // a text command's kind (kit.h), and a command's words
const LINES_AT_ONCE = 8;
const TAGS = {[GROUP]: "div", [BUTTON]: "button", [TOGGLE]: "button", [HEADING]: "h2",
              [LIST]: "ul", [ITEM]: "li", [TEXT]: "p", [RADIOS]: "div", [RADIO]: "button"};

/** The tree header at ADDRESS in MEMORY as nodes: {role, flags, parent,
 *  key, x, y, w, h, name, position}. */
export function readTree(memory, address) {
  const view = new DataView(memory.buffer);
  const bytes = new Uint8Array(memory.buffer);
  const decoder = new TextDecoder();
  const count = view.getUint32(address, true);
  const nodes = [];
  for (let i = 0; i < count; i++) {
    const at = address + HEADER + NODE * i;
    const u = (o) => view.getUint32(at + o, true);
    const f = (o) => view.getFloat32(at + o, true);
    nodes.push({
      role: u(0), flags: u(4), parent: view.getInt32(at + 8, true), key: u(12),
      x: f(16), y: f(20), w: f(24), h: f(28), name: decoder.decode(bytes.subarray(u(32), u(32) + u(36))),
      position: u(44),
    });
  }
  return nodes;
}

const attribute = (e, key, value) => {
  if (value === null) {
    if (e.hasAttribute(key)) e.removeAttribute(key);
  } else if (e.getAttribute(key) !== value) {
    e.setAttribute(key, value);
  }
};

/** The lines of a selectable node whose box is X, Y, W by H, to be
 *  made: one over each of the COUNT text commands in WORDS (FLOATS over
 *  the same memory) whose middle lies in that box, its text read by
 *  TEXT(address, length), as [what lies before it, its style, whether it is
 *  cut, its text]. What lies before a line is what the node's name, SOURCE,
 *  holds between it and the line before, or without one a space within a
 *  paragraph and a line break between two. A line's box reaches the box's
 *  right, or ends where a cut line's drawing does, and down to the next
 *  line's top, or the last line's to the box's foot. */
function lineUp([x, y, w, h], words, floats, count, text, source) {
  const lines = [];
  let from = 0, below = null;
  for (let at = 0; at < count * COMMAND; at += COMMAND) {
    const cx = floats[at + 1], cy = floats[at + 2], cw = floats[at + 3], ch = floats[at + 4];
    const mx = cx + cw / 2, my = cy + ch / 2;
    if (words[at] !== DRAWN_TEXT || mx < x || mx > x + w || my < y || my > y + h) continue;
    const said = text(words[at + 9], words[at + 10]);
    const found = source.indexOf(said, from);
    const before = below === null ? "" : found > from ? source.slice(from, found)
      : Math.abs(cy - below) < 0.5 ? " " : "\n";
    from = found < 0 ? from : found + said.length;
    below = cy + ch;
    const cut = words[at + 6] !== 0;
    const type = `font-size:${floats[at + 7]}px;font-weight:${words[at + 8]};line-height:${ch}px`;
    lines.push([before, cx - x, cy - y, cut ? cw : w - (cx - x), ch, type, cut, said]);
  }
  return lines.map(([before, left, top, width, ch, type, cut, said], i) => {
    const height = Math.max(ch, (i + 1 < lines.length ? lines[i + 1][2] : h) - top);
    return [before, `left:${left}px;top:${top}px;width:${width}px;height:${height}px;${type}`, cut, said];
  });
}

/** A mirror inside ROOT, whose controls call ACTIVATE(key, held) with
 *  their node's key, HELD the milliseconds a pointer was down for the
 *  click or 0 for a key or a screen reader's, and PRESS(key, down, at) as
 *  a pointer goes down on them and comes up, AT the performance.now() of
 *  the event; the mirror's indexOf(key) is that node's index in the last
 *  tree shown, or undefined once it has gone, and its keyOf(element) the
 *  key of the node an element shows. FIELDS are the native fields, by
 *  kit_field: each takes its node's place and order, and is hidden, not
 *  removed, while its node is absent, so it keeps its value. SCROLLED(left)
 *  hears where a group that scrolls sideways is scrolled to as it moves. */
export function mirror(root, activate, press, fields, scrolled = () => {}) {
  const shown = new Map();
  const keys = new WeakMap(); // each element's key
  let indexOf = new Map();

  const element = (role, flags, nodeKey) => {
    const key = role * 2 ** 32 + nodeKey;
    let e = shown.get(key);
    if (e === undefined && role === FIELD) {
      e = fields[nodeKey];
      shown.set(key, e);
    } else if (e === undefined) {
      e = document.createElement(TAGS[role] ?? "div");
      e.className = `node${flags & OVER ? " dock" : ""}${flags & UNTOUCHED ? " untouched" : ""}` +
                    `${flags & SCROLLS ? " scrolls" : ""}`;
      if (flags & SCROLLS) e.addEventListener("scroll", () => scrolled(e.scrollLeft), {passive: true});
      if (role === GROUP) e.setAttribute("role", "group");
      if (role === RADIOS) e.setAttribute("role", "radiogroup");
      if (role === RADIO) e.setAttribute("role", "radio");
      if (role === BUTTON || role === TOGGLE || role === RADIO) {
        e.type = "button";
        // When the pointer behind the next click went down and came up: a
        // touch leaves the control as it comes up, before its click, and
        // a pointer that leaves while down, or is cancelled, makes none.
        let down = null, up = null;
        e.addEventListener("click", () => {
          const held = down === null ? 0 : (up ?? performance.now()) - down;
          down = up = null;
          activate(key, held);
        });
        e.addEventListener("pointerdown", () => {
          down = performance.now();
          up = null;
          press(key, true, down);
        });
        e.addEventListener("pointerup", () => {
          up = performance.now();
          press(key, false, up);
        });
        for (const end of ["pointercancel", "pointerleave"]) {
          e.addEventListener(end, () => {
            if (up === null) down = null;
            press(key, false, performance.now());
          });
        }
      }
      if (role === RADIO) e.addEventListener("keydown", (event) => {
        const step = {ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1}[event.key];
        if (step === undefined) return;
        event.preventDefault();
        const radios = [...e.parentElement.children].filter((radio) => radio.getAttribute("role") === "radio");
        const next = radios[(radios.indexOf(e) + step + radios.length) % radios.length];
        next.focus();
        next.click();
      });
      shown.set(key, e);
    }
    keys.set(e, key);
    return [key, e];
  };

  // What each element was last given: its node's hash (kit_node's), which
  // covers its role, flags and name, and its place. An unchanged node
  // costs no DOM read or write, and its name is not even read.
  const given = new WeakMap();
  const decoder = new TextDecoder();
  // Each selectable node's element, and its lines.
  const selectable = new Map();
  // The lines still to be made, by element: {lines, made, to}, TO lineUp's.
  const making = new Map();
  let asked = 0; // counts the times make was asked for; only the last runs

  // Makes at most LINES_AT_ONCE lines while the page is idle, and the next
  // as it is idle again, so no frame lays out a long note's lines all at
  // once: they are wanted only once a press has lasted long enough to
  // select. With FIRST, the first wait for an idle page starts after the
  // next frame, which shows a tree just changed and has enough to lay out.
  const later = (first) => {
    const ask = ++asked;
    const run = () => ask === asked && make();
    if (first) requestAnimationFrame(() => requestIdleCallback(run));
    else requestIdleCallback(run);
  };
  const make = () => {
    let left = LINES_AT_ONCE;
    for (const [e, job] of making) {
      for (; left > 0 && job.made < job.to.length; left--) {
        const [before, style, cut, said] = job.to[job.made++];
        const line = document.createElement("span");
        line.style.cssText = style;
        if (cut) line.className = "cut";
        line.textContent = said;
        job.lines.append(before, line);
      }
      if (job.made < job.to.length) break;
      job.lines.append("\n\n");
      making.delete(e);
    }
    if (making.size > 0) later(false);
  };

  document.addEventListener("selectionchange", () => {
    const selection = getSelection();
    const any = selection.rangeCount > 0 && !selection.isCollapsed;
    for (const [e, lines] of selectable) {
      const holds = any && selection.containsNode(lines, true);
      if (holds !== e.hasAttribute("data-selected")) e.toggleAttribute("data-selected", holds);
    }
  });

  /** Shows the tree at ADDRESS in MEMORY (kit_tree's), the selectable
   *  nodes' text drawn by the content's commands at CONTENT, readHeader's
   *  {at, count} of the layout that made the tree. */
  function show(memory, address, content = {at: 0, count: 0}) {
    const count = new Uint32Array(memory.buffer, address, 1)[0];
    const words = new Uint32Array(memory.buffer, address + HEADER, count * (NODE / 4));
    const ints = new Int32Array(words.buffer, words.byteOffset, words.length);
    const floats = new Float32Array(words.buffer, words.byteOffset, words.length);
    const elements = new Array(count);
    const seen = new Set();
    // The element last placed in each parent, so siblings keep the tree's order.
    const placed = new Map();
    // The selectable nodes whose lines are to be made: [element, box, name].
    const lining = [];
    let dropped = false;
    indexOf = new Map();
    for (let index = 0; index < count; index++) {
      const at = index * (NODE / 4);
      const [key, e] = element(words[at], words[at + 1], words[at + 3]);
      seen.add(key);
      indexOf.set(key, index);
      elements[index] = e;
    }
    // The elements gone go first, so those that stay keep their siblings
    // and are not moved: moving an element would take focus from it.
    for (const [key, e] of shown) {
      if (!seen.has(key)) {
        if (fields.includes(e)) e.hidden = true;
        else e.remove();
        shown.delete(key);
        given.delete(e);
        selectable.delete(e);
        making.delete(e);
        dropped ||= e.hasAttribute("data-selected");
      }
    }
    // The sibling before E, past the hidden fields, which keep their place.
    const before = (e) => {
      let sibling = e.previousElementSibling;
      while (sibling !== null && sibling.hidden && fields.includes(sibling)) sibling = sibling.previousElementSibling;
      return sibling;
    };
    for (let index = 0; index < count; index++) {
      const at = index * (NODE / 4);
      const role = words[at], flags = words[at + 1], parent = ints[at + 2], hash = words[at + 10];
      const position = words[at + 11];
      const e = elements[index];
      const outer = parent >= 0 ? parent * (NODE / 4) : -1;
      const left = floats[at + 4] - (outer >= 0 ? floats[outer + 4] : 0);
      const top = floats[at + 5] - (outer >= 0 ? floats[outer + 5] : 0);
      const width = floats[at + 6], height = floats[at + 7];
      let was = given.get(e);
      if (was === undefined) {
        was = {hash: null, left: NaN, top: NaN, width: NaN, height: NaN, size: null};
        given.set(e, was);
      }
      if (was.hash !== hash) {
        was.hash = hash;
        const name = decoder.decode(new Uint8Array(memory.buffer, words[at + 8], words[at + 9]));
        if (role === FIELD) {
          e.hidden = false;
        } else if (role === GROUP || role === LIST || role === RADIOS) {
          attribute(e, "aria-label", name);
        } else {
          const label = e.firstChild?.nodeType === Node.TEXT_NODE ? e.firstChild : null;
          if (label === null) e.prepend(name);
          else if (label.data !== name) label.data = name;
        }
        attribute(e, "aria-pressed", role === TOGGLE ? String((flags & PRESSED) !== 0) : null);
        attribute(e, "aria-checked", role === RADIO ? String((flags & PRESSED) !== 0) : null);
        attribute(e, "tabindex", role === RADIO && !(flags & PRESSED) ? "-1" : null);
        attribute(e, "aria-expanded", flags & EXPANDED ? "true" : flags & COLLAPSED ? "false" : null);
        attribute(e, "aria-disabled", flags & DISABLED ? "true" : null);
        attribute(e, "aria-posinset", role === ITEM && position > 0 ? String(position) : null);
        was.name = flags & SELECTABLE ? name : null;
        was.lined = false;
        if (!(flags & SELECTABLE) && selectable.has(e)) {
          selectable.get(e).remove();
          selectable.delete(e);
          making.delete(e);
          dropped ||= e.hasAttribute("data-selected");
        }
      }
      // An item's list length is its list's position.
      const size = role === ITEM && parent >= 0 && words[outer] === LIST ? words[outer + 11] : 0;
      if (was.size !== size) {
        was.size = size;
        attribute(e, "aria-setsize", size > 0 ? String(size) : null);
      }
      // Lines move with their node, and are made again only as its name or
      // its size changes.
      if (flags & SELECTABLE && !(was.lined && was.width === width && was.height === height)) {
        was.lined = true;
        lining.push([e, [floats[at + 4], floats[at + 5], width, height], was.name]);
      }
      if (was.left !== left || was.top !== top || was.width !== width || was.height !== height) {
        Object.assign(was, {left, top, width, height});
        const size = `width:${width}px;height:${height}px`;
        e.style.cssText = flags & OVER
          ? `position:fixed;left:0;bottom:0;${size}`
          : `left:${left}px;top:${top}px;${size}`;
      }
      const home = parent >= 0 ? elements[parent] : root;
      const previous = placed.get(home) ?? null;
      placed.set(home, e);
      if (e.parentElement !== home || before(e) !== previous) {
        home.insertBefore(e, previous ? previous.nextSibling : home.firstElementChild);
      }
    }
    if (lining.length > 0) {
      const drawn = new Uint32Array(memory.buffer, content.at, content.count * COMMAND);
      const places = new Float32Array(drawn.buffer, drawn.byteOffset, drawn.length);
      const text = (at, length) => decoder.decode(new Uint8Array(memory.buffer, at, length));
      for (const [e, box, name] of lining) {
        dropped ||= e.hasAttribute("data-selected");
        selectable.get(e)?.remove();
        const lines = document.createElement("span");
        lines.className = "lines";
        lines.setAttribute("aria-hidden", "true");
        selectable.set(e, e.appendChild(lines));
        making.set(e, {lines, made: 0, to: lineUp(box, drawn, places, content.count, text, name)});
      }
      later(true);
    }
    // A selection in lines taken away goes with them.
    if (dropped) getSelection().removeAllRanges();
  }

  show.indexOf = (key) => indexOf.get(key);
  show.keyOf = (e) => keys.get(e);
  return show;
}
