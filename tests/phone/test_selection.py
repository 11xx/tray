"""Selecting the text of an opened note, in a headless browser emulating a
phone: where a selection lands, what it holds, that it shows over the
drawing, that nothing invisible is selectable, and what folding the row
does to it.

A drawn word's place comes from the layout, the module's text commands,
never from the DOM's text: each test finds the word in a command's line
and measures the line up to it in the drawing's own font."""

import base64
import hashlib
import json
import time

import pytest
from conftest import control, mirrored_text

from tray.store import NOTE_SCHEMA

WIDTH, HEIGHT, DENSITY = 412, 915, 3.5
TITLE = "The garden plan"
BODY = (
    f"{TITLE}\n\nWe went over the plan again and moved the beans to the south"
    " fence where the light stays longest in the afternoon.\nThe peas stay."
)
TRANSCRIPT = (
    "Remember the oat milk and the bread and the long list of things we said"
    " we would buy at the market on Saturday morning before the rain comes"
    " back over the hill.\n\nAnd the bread.\n"
)
# The module's last answers and its memory, read by the tests.
PROBE = r"""
(() => {
  const probe = window.__probe = {answered: {}};
  for (const way of ["instantiate", "instantiateStreaming"]) {
    const original = WebAssembly[way];
    WebAssembly[way] = async function (source, imports) {
      const made = await original.call(this, source, imports);
      const instance = made instanceof WebAssembly.Instance ? made : made.instance;
      const exports = {};
      for (const [name, value] of Object.entries(instance.exports)) {
        exports[name] = typeof value !== "function" ? value
          : function (...args) { return (probe.answered[name] = value.apply(this, args)); };
      }
      probe.memory = instance.exports.memory;
      const wrapped = {exports};
      return made instanceof WebAssembly.Instance ? wrapped : {module: made.module, instance: wrapped};
    };
  }
})();
"""
# The middle of WORD in the first drawn line holding it as a word at or
# below BELOW in the content, in the viewport, and the line's command:
# [x, y, command].
WORD_AT = r"""(async (word, below) => {
  const {readFrame} = await import('/draw.js');
  const probe = window.__probe;
  const {commands} = readFrame(probe.memory, probe.answered.kit_layout);
  const pattern = new RegExp(`(^|\\s)${word}(?=\\s|$|[.,])`);
  const c = commands.find((c) => c.kind === 3 && c.y >= below && pattern.test(c.text));
  const font = new OffscreenCanvas(1, 1).getContext('2d');
  font.font = `${c.weight} ${c.size}px Tray, sans-serif`;
  const at = c.text.search(pattern) + (c.text.search(pattern) > 0 || /^\s/.test(c.text) ? 1 : 0);
  const x = c.x + font.measureText(c.text.slice(0, at)).width + font.measureText(word).width / 2;
  return [x, c.y + c.h / 2 - document.getElementById('scroller').scrollTop, c];
})"""
SELECTED = "getSelection().toString()"
RAISED = "[...document.querySelectorAll('#tree [data-selected]')].map((e) => e.tagName)"


def frames(phone, count=3):
    phone.browser.evaluate(
        "new Promise((done) => { let n = COUNT; const next = () => --n > 0 ?"
        " requestAnimationFrame(next) : done(); requestAnimationFrame(next); })".replace(
            "COUNT", str(count)
        )
    )


def opened(phone, theme="light"):
    """The page on an emulated phone, with a note of BODY and a recording
    whose transcript is TRANSCRIPT opened, and its first line at the top."""
    p = phone()
    p.inject(PROBE)
    p.browser.call(
        "Emulation.setDeviceMetricsOverride",
        {
            "width": WIDTH,
            "height": HEIGHT,
            "deviceScaleFactor": DENSITY,
            "mobile": True,
        },
    )
    p.browser.call(
        "Emulation.setEmulatedMedia",
        {"features": [{"name": "prefers-color-scheme", "value": theme}]},
    )
    audio = b"\x1aE\xdf\xa3 opus" * 64
    p.store.put_blob(audio, "audio/webm")
    blob = hashlib.sha256(audio).hexdigest()
    part = {"kind": "audio", "blob": f"sha256:{blob}", "type": "audio/webm"}
    manifest = {"schema": NOTE_SCHEMA, "source": "cli", "text": BODY, "parts": [part]}
    p.store.create(manifest)
    p.store.set_transcript(blob, TRANSCRIPT)
    p.open()
    p.browser.wait_for(f"!!{control(TITLE)}", what="the note's row")
    p.press(TITLE)
    p.browser.wait_for(
        f"{mirrored_text()}.includes({json.dumps(TRANSCRIPT)})", what="the transcript"
    )
    frames(p)
    top = p.browser.evaluate(
        f"{control(TITLE)}.getBoundingClientRect().top"
        " + document.getElementById('scroller').scrollTop"
    )
    p.browser.evaluate(f"document.getElementById('scroller').scrollTo(0, {top - 40})")
    frames(p)
    return p


def word_at(phone, word, below=-1):
    return phone.browser.evaluate(f"{WORD_AT}({json.dumps(word)}, {below})")


def mouse(phone, kind, x, y, clicks=1, buttons=1):
    phone.browser.call(
        "Input.dispatchMouseEvent",
        {
            "type": kind,
            "x": x,
            "y": y,
            "button": "left",
            "buttons": buttons,
            "clickCount": clicks,
        },
    )


def double_click(phone, x, y):
    for clicks in (1, 2):
        mouse(phone, "mousePressed", x, y, clicks)
        mouse(phone, "mouseReleased", x, y, clicks, buttons=0)
    frames(phone, 2)


def shot(phone, x, y):
    """The pixels of a word's box around X, Y, as PNG bytes."""
    clip = {"x": x - 24, "y": y - 10, "width": 48, "height": 20, "scale": 1}
    data = phone.browser.call("Page.captureScreenshot", {"format": "png", "clip": clip})
    return base64.b64decode(data["data"])


@pytest.mark.parametrize("word", ["beans", "oat"], ids=["body", "transcript"])
def test_a_double_click_on_a_drawn_word_selects_that_word(phone, word):
    """A double click at the middle of a word as the layout draws it, in
    the note's text and in a transcript, selects exactly that word. Rejects
    selectable text the browser lays out on its own, which drifts from the
    drawing, and invisible names lying under the drawn words."""
    p = opened(phone)
    x, y, _ = word_at(p, word)
    double_click(p, x, y)
    assert p.browser.evaluate(SELECTED) == word
    assert p.browser.call("raised") == []


def test_a_drag_across_lines_selects_the_words_between_in_order(phone):
    """A drag from a word of a transcript to a word two drawn lines down
    selects the words between, in their order, as the transcript has them,
    one space where a line was broken; scrolling keeps it on those words.
    Rejects lines out of order, lines run together, and a line break for
    each line drawn."""
    p = opened(phone)
    x0, y0, first = word_at(p, "oat")
    lines = p.browser.evaluate(
        f"""(async () => {{
          const {{readFrame}} = await import('/draw.js');
          const probe = window.__probe;
          return readFrame(probe.memory, probe.answered.kit_layout).commands
            .filter((c) => c.kind === 3 && c.x === {first["x"]} && c.y >= {first["y"]})
            .slice(0, 3).map((c) => c.text);
        }})()"""
    )
    end = lines[2].split()[1]
    x1, y1, last = word_at(p, end, first["y"] + 2 * first["h"] - 1)
    assert last["y"] == first["y"] + 2 * first["h"], (first, last)
    start, width = (
        p.browser.evaluate(
            "(() => { const c = new OffscreenCanvas(1, 1).getContext('2d');"
            " c.font = '400 17px Tray, sans-serif';"
            f" return c.measureText({json.dumps(word)}).width; }})()"
        )
        for word in ("oat", end)
    )
    # From the first word's start to the last's end, each by its own width.
    start_x, end_x = x0 - 0.45 * start, x1 + 0.45 * width
    mouse(p, "mousePressed", start_x, y0)
    for k in range(1, 11):
        at = k / 10
        mouse(p, "mouseMoved", start_x + (end_x - start_x) * at, y0 + (y1 - y0) * at)
    mouse(p, "mouseReleased", end_x, y1, buttons=0)
    frames(p, 2)
    said = p.browser.evaluate(SELECTED)
    words = lines[0][lines[0].index("oat") :].split() + lines[1].split()
    expected = " ".join(words + lines[2].split()[:2])
    assert expected in TRANSCRIPT
    assert said == expected

    rect = "getSelection().getRangeAt(0).getBoundingClientRect().top"
    scroller = "document.getElementById('scroller')"
    before, top = p.browser.evaluate(f"[{rect}, {scroller}.scrollTop]")
    p.browser.evaluate(f"{scroller}.scrollBy(0, -120)")
    frames(p)
    moved = top - p.browser.evaluate(f"{scroller}.scrollTop")
    assert moved == 120
    assert p.browser.evaluate(SELECTED) == said
    assert p.browser.evaluate(rect) == pytest.approx(before + moved, abs=1)
    assert word_at(p, "oat")[1] == pytest.approx(y0 + moved, abs=1)


def test_nothing_invisible_is_selectable(phone):
    """Every mirror node computes user-select none, the opened note's lines
    alone text, and the note field stays selectable; a double click where
    only an item's or a static text's name lies, which activates nothing,
    selects nothing. Rejects the one-pixel names a long press selected, the
    Discard control's among them."""
    p = opened(phone)
    selectable = p.browser.evaluate(
        """(() => {
             const kinds = {};
             for (const e of document.querySelectorAll('#tree .node, #tree .lines')) {
               const key = `${e.className.split(' ')[0]} ${getComputedStyle(e).userSelect}`;
               kinds[key] = (kinds[key] ?? 0) + 1;
             }
             return kinds;
           })()"""
    )
    assert set(selectable) == {"node none", "lines text"}, selectable
    assert selectable["lines text"] == 2
    field = "getComputedStyle(document.getElementById('text')).userSelect"
    assert p.browser.evaluate(field) != "none"
    # Each in view, as the page runs on past the opened note.
    for index in range(3):
        name, x, y = p.browser.evaluate(
            f"""(() => {{
                 const row = document.querySelector('#tree li[aria-posinset="1"]');
                 const head = [...row.querySelectorAll('p')].find((e) => e.firstChild?.data.startsWith('Recording'));
                 const e = [row, head, document.querySelector('#tree h2')][{index}];
                 e.scrollIntoView({{block: 'start'}});
                 const r = e.getBoundingClientRect();
                 return [e.firstChild.data, r.left + 1, r.top + 0.5];
               }})()"""
        )
        assert 0 < y < HEIGHT / 2, (name, y)
        frames(p)
        double_click(p, x, y)
        assert p.browser.evaluate(SELECTED) == "", name
    assert (
        p.browser.evaluate(f"{control(TITLE)}.getAttribute('aria-expanded')") == "true"
    )


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_a_selected_word_shows_over_the_drawing(phone, theme):
    """With a word of the note's text selected, the pixels over it differ
    from the same pixels without the selection, in the light theme and the
    dark, and the node holding it rises over the tiles. Rejects a selection
    painted under the opaque tiles, where no one sees it."""
    p = opened(phone, theme)
    x, y, _ = word_at(p, "beans")
    before = shot(p, x, y)
    double_click(p, x, y)
    assert p.browser.evaluate(SELECTED) == "beans"
    assert p.browser.evaluate(RAISED) == ["P"]
    assert shot(p, x, y) != before
    p.browser.evaluate("getSelection().removeAllRanges()")
    frames(p)
    assert p.browser.evaluate(RAISED) == []
    assert shot(p, x, y) == before


def test_folding_the_row_clears_its_selection(phone):
    """Folding the opened row while a word of it is selected leaves nothing
    selected and nothing raised, and raises no error. Rejects a selection
    left on lines taken from the page."""
    p = opened(phone)
    x, y, _ = word_at(p, "oat")
    double_click(p, x, y)
    assert p.browser.evaluate(SELECTED) == "oat"
    p.press(TITLE)
    p.browser.wait_for(
        f"{control(TITLE)}.getAttribute('aria-expanded') === 'false'", what="folded"
    )
    frames(p)
    time.sleep(0.2)
    assert p.browser.evaluate("getSelection().rangeCount") == 0
    assert p.browser.evaluate(SELECTED) == ""
    assert p.browser.evaluate(RAISED) == []
    assert p.browser.evaluate("document.querySelectorAll('#tree .lines').length") == 0
    assert p.browser.call("raised") == []
