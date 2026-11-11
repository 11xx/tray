"""The viewfinder's lens chips: the lenses a side of the phone has, found
from the focal lengths each input's still records, a chip each, and a
pinch that crosses from one lens to the next, in a headless browser
against the real service, on the stand-in camera of stand_in.py listing a
phone's inputs."""

from stand_in import PHONE, TELEPHOTO, camera, inputs_of
from test_viewfinder import (
    ZOOM,
    open_viewfinder,
    touch,
)

CHIPS = "[...document.querySelectorAll('#camera-chips button')]"
FINDING = "document.getElementById('camera-finding')"


def chips(p):
    """The chips' words and which is checked."""
    return p.browser.evaluate(
        f"{CHIPS}.map((e) => [e.textContent, e.getAttribute('aria-checked')])"
    )


def ready(count):
    """An expression for the picture shown with COUNT chips."""
    return f"{CHIPS}.length === {count} && {FINDING}.hidden"


def test_without_the_default_cameras_equivalent_the_viewfinder_offers_no_lens(phone):
    """Where the still of the camera a side opens by default, the
    ultrawide, records no 35 mm equivalent, no chip shows, though the main
    lens's does, and the lens row shows the camera's zoom as it does on a
    phone of one lens. Rejects factors guessed for a camera whose still
    records no equivalent."""
    listed = inputs_of(PHONE)
    for each in listed:
        if each["label"] == "camera 2, facing back":
            del each["eq"]
    p = phone()
    p.inject(camera(zoom=ZOOM, inputs=listed))
    touch(p)
    p.open()
    open_viewfinder(
        p, f"{FINDING}.hidden && !document.getElementById('camera-zoom').hidden"
    )
    assert p.browser.evaluate("document.getElementById('camera-chips').hidden")
    assert chips(p) == []
    assert (
        p.browser.evaluate("document.getElementById('camera-zoom').textContent")
        == "1.0x"
    )


def test_a_three_lens_phone_offers_three_chips(phone):
    """The same phone listing its telephoto, 52 mm equivalent, under other
    device IDs and in another order, offers 0.5x, 1x and 2x, in order of
    factor. Rejects lenses or factors keyed to device IDs, labels or the
    order the browser lists them in."""
    listed = inputs_of(TELEPHOTO, seed="another phone")[::-1]
    p = phone()
    p.inject(camera(zoom=ZOOM, inputs=listed))
    touch(p)
    p.open()
    open_viewfinder(p, ready(3))
    assert chips(p) == [["0.5x", "false"], ["1x", "true"], ["2x", "false"]]
