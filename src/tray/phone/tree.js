// The module's accessibility tree (phone/kit/kit.h) as DOM nodes over the
// canvases: one element per node, nested as the nodes are, placed where a
// canvas draws it, with a real role and its name as its own text, and
// invisible. The dock's node is fixed to the bottom of the viewport, over
// the content and its layer, with the dock's controls inside it. Controls
// are <button>s, so focus, Enter, Space and a screen reader's activation
// are the browser's own, and each click activates its node. Each node
// keeps its element from layout to layout by its key, so focus stays on a
// control while the screen changes around it, and only what differs from
// the page is written.

const GROUP = 1, BUTTON = 2, TOGGLE = 3, HEADING = 4, LIST = 5, ITEM = 6, TEXT = 7, FIELD = 8;
const PRESSED = 1, EXPANDED = 2, COLLAPSED = 4, DISABLED = 8, OVER = 16;
const NODE = 40, HEADER = 8;
const TAGS = {[GROUP]: "div", [BUTTON]: "button", [TOGGLE]: "button", [HEADING]: "h2",
              [LIST]: "ul", [ITEM]: "li", [TEXT]: "p"};

/** The tree header at ADDRESS in MEMORY as nodes: {role, flags, parent,
 *  key, x, y, w, h, name}. */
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

  const element = (node) => {
    const key = `${node.role}:${node.key}`;
    let e = shown.get(key);
    if (e === undefined && node.role === FIELD) {
      e = fields[node.key];
      shown.set(key, e);
    } else if (e === undefined) {
      e = document.createElement(TAGS[node.role] ?? "div");
      e.className = node.flags & OVER ? "node dock" : "node";
      if (node.role === GROUP) e.setAttribute("role", "group");
      if (node.role === BUTTON || node.role === TOGGLE) {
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

  // What each element was last given, so an unchanged node costs no DOM
  // read or write.
  const given = new WeakMap();

  return function show(nodes) {
    const boxes = [];
    const elements = [];
    const seen = new Set();
    // The element last placed in each parent, so siblings keep the tree's order.
    const placed = new Map();
    indexOf = new Map();
    nodes.forEach((node, index) => {
      const [key, e] = element(node);
      seen.add(key);
      indexOf.set(key, index);
      elements[index] = e;
      const outer = node.parent >= 0 ? boxes[node.parent] : {x: 0, y: 0};
      boxes[index] = node;
      const size = `width:${node.w}px;height:${node.h}px`;
      const place = node.flags & OVER
        ? `position:fixed;left:0;bottom:0;${size};z-index:2`
        : `left:${node.x - outer.x}px;top:${node.y - outer.y}px;${size}`;
      const home = node.parent >= 0 ? elements[node.parent] : root;
      const previous = placed.get(home) ?? null;
      placed.set(home, e);
      const was = given.get(e);
      if (was === undefined || was.name !== node.name || was.flags !== node.flags || was.place !== place) {
        given.set(e, {name: node.name, flags: node.flags, place});
        if (node.role === FIELD) {
          e.hidden = false;
        } else if (node.role === GROUP || node.role === LIST) {
          attribute(e, "aria-label", node.name);
        } else {
          const label = e.firstChild?.nodeType === Node.TEXT_NODE ? e.firstChild : null;
          if (label === null) e.prepend(node.name);
          else if (label.data !== node.name) label.data = node.name;
        }
        attribute(e, "aria-pressed", node.role === TOGGLE ? String((node.flags & PRESSED) !== 0) : null);
        attribute(e, "aria-expanded", node.flags & EXPANDED ? "true" : node.flags & COLLAPSED ? "false" : null);
        attribute(e, "aria-disabled", node.flags & DISABLED ? "true" : null);
        e.style.cssText = place;
      }
      if (e.parentElement !== home || e.previousElementSibling !== previous) {
        home.insertBefore(e, previous ? previous.nextSibling : home.firstElementChild);
      }
    });
    for (const [key, e] of shown) {
      if (!seen.has(key)) {
        if (fields.includes(e)) e.hidden = true;
        else e.remove();
        shown.delete(key);
        given.delete(e);
      }
    }
  };
}
