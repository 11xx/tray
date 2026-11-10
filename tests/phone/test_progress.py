"""The progress lines, the receipt's along its foot and the hold's along
Record's, in a headless browser against the real service: page elements
over the dock's drawing at the module's rectangles, run by the page's
compositor over the line's time, while the module lays nothing out for
them."""

import time

import pytest
from conftest import control
from test_composer import queue_empty, type_note
from test_discard import hold
from test_frames import PROBE, RESET, SEEN, emulate, frames
from test_keyboard import KEYBOARD, keyboard_up

TAP = 400  # app.js's TAP: a press longer than this is a hold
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
# The hold's line: the one over a faint track.
HELD = """[...document.querySelectorAll('#dock .line')]
  .some((line) => getComputedStyle(line).backgroundColor.endsWith(', 0.35)'))"""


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


def test_the_receipts_line_runs_on_the_compositor_and_the_dock_rests(phone):
    """The receipt's line is an element over the dock whose run shrinks it
    from its left end, linearly, from whole to nothing over the Undo
    window, already as far in as the window is; while it runs a second
    passes with no layout of the dock or the content, and the line still
    shortens. Rejects a line the module draws, which lays the dock out ten
    times a second to move it, and a run that starts afresh where the
    window had already begun."""
    p = phone(undo_seconds=8)
    p.inject(PROBE)
    emulate(p)
    p.open()
    pressed = sent(p)
    [line] = lines(p)
    [run] = line["runs"]
    assert (run["duration"], run["easing"], run["state"]) == (8000, "linear", "running")
    assert run["frames"] == ["scaleX(1)", "scaleX(0)"]
    assert line["origin"].startswith("0px ")
    in_window = p.browser.evaluate(NOW) - pressed
    assert 0 < run["time"] <= in_window, (run["time"], in_window)
    assert in_window - run["time"] < 1000

    p.browser.evaluate(RESET)
    time.sleep(1)
    calls = p.browser.evaluate(SEEN)["calls"]
    [later] = lines(p)
    assert not {"kit_dock", "kit_layout"} & set(calls), calls
    assert later["scale"] < line["scale"] - 0.08
    assert later["runs"][0]["time"] - run["time"] >= 900


def test_the_hold_line_runs_over_the_hold_and_leaves_as_record_is_let_go(phone):
    """Held past a tap, Record's line, over a faint track of its own, grows
    from its left end to whole over the rest of the hold, discard_hold_ms
    less the tap; let go early, the line is gone by the next frames and the
    recording runs on. Rejects a line the module draws a frame at a time,
    and one that stays after Record is let go."""
    p = phone(discard_hold_ms=3000)
    emulate(p)
    p.open()
    p.press("Start recording")
    p.browser.wait_for("document.body.dataset.recording === 'true'")
    time.sleep(0.6)
    seen = {}

    def during():
        p.browser.wait_for(HELD, what="the hold's line", timeout=2)
        seen["line"] = lines(p)[-1]

    hold(p, "Stop recording", 1.5, during=during)
    p.browser.wait_for(f"!({HELD})", what="the line to leave", timeout=0.3)
    line = seen["line"]
    [run] = line["runs"]
    assert (run["duration"], run["easing"]) == (3000 - TAP, "linear")
    assert run["frames"] == ["scaleX(0)", "scaleX(1)"]
    assert line["origin"].startswith("0px ")
    assert line["track"].startswith("rgba(") and line["track"].endswith(", 0.35)")
    assert line["color"] == line["track"].replace("rgba", "rgb").rsplit(",", 1)[0] + ")"
    assert p.browser.evaluate("document.body.dataset.recording") == "true"
    p.press("Stop recording")


def test_a_line_part_run_goes_on_from_where_it_stands_as_the_dock_changes(phone):
    """Two seconds into an eight-second Undo window, text typed over three
    lines grows the note box and the dock under the receipt: the receipt's
    line keeps its run, showing what the window has left, and does not
    start whole again. Rejects a line whose run starts afresh each time the
    page lays the dock out."""
    p = phone(undo_seconds=8)
    emulate(p)
    p.open()
    sent(p)
    time.sleep(2)
    [before] = lines(p)
    type_note(p, "one\ntwo\nthree")
    p.browser.wait_for(f"!!{control('Start recording into the note')}")
    frames(p, 4)
    [after] = lines(p)
    [run] = after["runs"]
    assert after["box"][1] != before["box"][1]
    assert run["time"] >= before["runs"][0]["time"]
    assert after["scale"] < 0.8
    assert after["scale"] == pytest.approx(1 - run["time"] / 8000, abs=0.002)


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


def test_under_reduced_motion_the_lines_stand_still(phone):
    """Under reduced motion the receipt's line stands whole and the hold's
    track stands empty, neither with a run, and a second later both are as
    they were. Rejects a line that runs, or that the module moves, when the
    phone asks for reduced motion."""
    p = phone(undo_seconds=8, discard_hold_ms=3000)
    emulate(p)
    p.browser.call(
        "Emulation.setEmulatedMedia",
        {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]},
    )
    p.open()
    sent(p)
    [receipt] = lines(p)
    time.sleep(1)
    assert lines(p) == [receipt]
    assert (receipt["scale"], receipt["runs"]) == (1, [])

    p.press("Start recording")
    p.browser.wait_for("document.body.dataset.recording === 'true'")
    time.sleep(0.6)
    seen = {}

    def during():
        p.browser.wait_for(HELD, what="the hold's line", timeout=2)
        seen["first"] = lines(p)[-1]
        time.sleep(0.8)
        seen["later"] = lines(p)[-1]

    hold(p, "Stop recording", 2, during=during)
    held = seen["first"]
    assert seen["later"] == held
    assert (held["scale"], held["runs"]) == (0, [])
    assert held["track"].endswith(", 0.35)")
    p.press("Stop recording")
