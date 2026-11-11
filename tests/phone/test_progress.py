"""The progress lines, the receipt's along its foot and the hold's along
Record's, in a headless browser against the real service: page elements
over the dock's drawing at the module's rectangles, run by the page's
compositor over the line's time, while the module lays nothing out for
them."""

from conftest import control
from test_composer import queue_empty, type_note
from test_frames import emulate, frames
from test_keyboard import KEYBOARD, keyboard_up

RECEIPT = "Note sent. text"
# Each line over the dock as {box: [x, y, w, h] in the viewport, track and
# color as computed, scale: its run's share shown now, origin, and runs:
# its run's animations as {duration, easing, frames, time, state}}.
LINES = """[...document.querySelectorAll('#dock .line')].map((line) => {
  const run = line.firstElementChild, style = getComputedStyle(run);
  const box = line.getBoundingClientRect();
  const matrix = style.transform.match(/^matrix\\(([^,]+)/);
  return {
    box: [box.x, box.y, box.width, box.height],
    track: getComputedStyle(line).backgroundColor,
    color: style.backgroundColor,
    scale: matrix ? +matrix[1] : 1,
    origin: style.transformOrigin,
    runs: run.getAnimations().map((a) => ({
      duration: a.effect.getTiming().duration, easing: a.effect.getTiming().easing,
      frames: a.effect.getKeyframes().map((k) => k.transform), time: a.currentTime,
      state: a.playState,
    })),
  };
})"""
NOW = "performance.now()"


def lines(p):
    return p.browser.evaluate(LINES)


def node_box(p, name):
    """The box of the mirror's node whose text is NAME, as [x, y, w, h]."""
    return p.browser.evaluate(
        "(() => { const e = [...document.querySelectorAll('#tree .node')]"
        f".find((n) => n.firstChild?.data === {name!r});"
        " const b = e.getBoundingClientRect(); return [b.x, b.y, b.width, b.height]; })()"
    )


def sent(p, text="the beans"):
    """Sends a typed note and waits for the receipt and the upload, so
    nothing but the Undo window changes the screen from then on. Answers
    the page's clock as Send was pressed."""
    type_note(p, text)
    pressed = p.browser.evaluate(NOW)
    p.press("Send")
    p.browser.wait_for(f"!!{control('Undo')}", what="the receipt")
    p.wait_items(1)
    queue_empty(p)
    frames(p)
    return pressed


def test_a_line_lies_at_the_modules_rectangle_with_the_keyboard_up_or_down(phone):
    """The receipt's line lies along its foot, as wide as the receipt and 3
    px tall, its bottom on the receipt's, in paper over no track; with the
    keyboard up the dock rides on it, and the line with it, in the room
    left above the keyboard. Rejects a line placed for the dock at rest and
    left there as the dock moves."""
    p = phone(undo_seconds=30)
    emulate(p)
    p.open()
    sent(p)
    for keyboard in (False, True):
        if keyboard:
            keyboard_up(p, "more")
            assert p.browser.evaluate(KEYBOARD) == "up"
        [line] = lines(p)
        x, y, w, h = node_box(p, RECEIPT)
        lx, ly, lw, lh = line["box"]
        assert (lx, lw, lh) == (x, w, 3), (line["box"], x, w)
        assert abs((ly + lh) - (y + h)) < 0.5, (line["box"], y + h)
        assert line["track"].endswith(", 0)")
        assert line["color"] == p.browser.evaluate(
            "getComputedStyle(document.documentElement).backgroundColor"
        )
        height = p.browser.evaluate("visualViewport.height")
        assert ly + lh <= height
