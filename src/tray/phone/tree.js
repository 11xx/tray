// The module's accessibility tree (phone/kit/kit.h) as DOM nodes under the
// canvases, which take no taps: one element per node, nested as the nodes
// are, placed where a canvas draws it, with a real role and its name as its
// own text, and invisible. The dock's node is fixed to the bottom of the
// viewport, over the content's nodes and under the dock's canvas, with the
// dock's controls inside it. app.css stacks the layers. Controls
// are <button>s, so focus, Enter, Space and a screen reader's activation
// are the browser's own, and each click activates its node. Each node
// keeps its element from layout to layout by its key, so focus stays on a
// control while the screen changes around it, and only what differs from
// the page is written. A list's items say their place in it and its length
// (aria-posinset, aria-setsize), so a list whose rows are built only near
// the viewport reads as the whole list.

const GROUP = 1, BUTTON = 2, TOGGLE = 3, HEADING = 4, LIST = 5, ITEM = 6, TEXT = 7, FIELD = 8;
const PRESSED = 1, EXPANDED = 2, COLLAPSED = 4, DISABLED = 8, OVER = 16;
const NODE = 48, HEADER = 8;
const TAGS = {[GROUP]: "div", [BUTTON]: "button", [TOGGLE]: "button", [HEADING]: "h2",
              [LIST]: "ul", [ITEM]: "li", [TEXT]: "p"};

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

/** A mirror inside ROOT, whose controls call ACTIVATE(index) with their
 *  node's index in the last tree shown and PRESS(index, down) as a pointer
 *  goes down on them and comes up. FIELDS are the native fields, by
 *  kit_field: each takes its node's place and order, and is hidden, not
 *  removed, while its node is absent, so it keeps its value. */
export function mirror(root, activate, press, fields) {
  const shown = new Map();
  let indexOf = new Map();

  const element = (role, flags, nodeKey) => {
    const key = role * 2 ** 32 + nodeKey;
    let e = shown.get(key);
    if (e === undefined && role === FIELD) {
      e = fields[nodeKey];
      shown.set(key, e);
    } else if (e === undefined) {
      e = document.createElement(TAGS[role] ?? "div");
      e.className = flags & OVER ? "node dock" : "node";
      if (role === GROUP) e.setAttribute("role", "group");
      if (role === BUTTON || role === TOGGLE) {
        e.type = "button";
        const index = () => indexOf.get(key);
        e.addEventListener("click", () => {
          if (index() !== undefined) activate(index());
        });
        e.addEventListener("pointerdown", () => {
          if (index() !== undefined) press(index(), true);
        });
        for (const end of ["pointerup", "pointercancel", "pointerleave"]) {
          e.addEventListener(end, () => press(index() ?? -1, false));
        }
      }
      shown.set(key, e);
    }
    return [key, e];
  };

  // What each element was last given: its node's hash (kit_node's), which
  // covers its role, flags and name, and its place. An unchanged node
  // costs no DOM read or write, and its name is not even read.
  const given = new WeakMap();
  const decoder = new TextDecoder();

  /** Shows the tree at ADDRESS in MEMORY (kit_tree's). */
  return function show(memory, address) {
    const count = new Uint32Array(memory.buffer, address, 1)[0];
    const words = new Uint32Array(memory.buffer, address + HEADER, count * (NODE / 4));
    const ints = new Int32Array(words.buffer, words.byteOffset, words.length);
    const floats = new Float32Array(words.buffer, words.byteOffset, words.length);
    const elements = new Array(count);
    const seen = new Set();
    // The element last placed in each parent, so siblings keep the tree's order.
    const placed = new Map();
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
        } else if (role === GROUP || role === LIST) {
          attribute(e, "aria-label", name);
        } else {
          const label = e.firstChild?.nodeType === Node.TEXT_NODE ? e.firstChild : null;
          if (label === null) e.prepend(name);
          else if (label.data !== name) label.data = name;
        }
        attribute(e, "aria-pressed", role === TOGGLE ? String((flags & PRESSED) !== 0) : null);
        attribute(e, "aria-expanded", flags & EXPANDED ? "true" : flags & COLLAPSED ? "false" : null);
        attribute(e, "aria-disabled", flags & DISABLED ? "true" : null);
        attribute(e, "aria-posinset", role === ITEM && position > 0 ? String(position) : null);
      }
      // An item's list length is its list's position.
      const size = role === ITEM && parent >= 0 && words[outer] === LIST ? words[outer + 11] : 0;
      if (was.size !== size) {
        was.size = size;
        attribute(e, "aria-setsize", size > 0 ? String(size) : null);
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
  };
}
