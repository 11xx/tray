"""The appearance, light, dark or black: the skin each draws with, the
contrast of what it draws, and the Theme and Dark style settings that pick
it, under node with stub imports and in a headless browser."""

import json

import pytest
from test_kit import APPEARANCES, WIDTH, palettes, run, state

THEME_KEY, STYLE_KEY = "tray.theme", "tray.dark-style"
# The page's appearance and ground at its first frame, painted before the
# module is, and the background of the module's first layout.
FIRST = r"""
(() => {
  const first = window.__first = {};
  requestAnimationFrame(() => {
    first.appearance = document.documentElement.dataset.appearance;
    first.background = getComputedStyle(document.documentElement).backgroundColor;
  });
  for (const way of ["instantiate", "instantiateStreaming"]) {
    const original = WebAssembly[way];
    WebAssembly[way] = async function (source, imports) {
      // A frame is painted before the module is.
      await new Promise((done) => requestAnimationFrame(() => setTimeout(done)));
      const made = await original.call(this, source, imports);
      const instance = made instanceof WebAssembly.Instance ? made : made.instance;
      const exports = {...instance.exports};
      exports.kit_layout = (width) => {
        const at = instance.exports.kit_layout(width);
        first.layout ??= new Uint32Array(instance.exports.memory.buffer, at, 4)[2];
        return at;
      };
      const wrapped = {exports};
      return made instanceof WebAssembly.Instance ? wrapped : {module: made.module, instance: wrapped};
    };
  }
})();
"""


def luminance(hex_colour):
    def channel(v):
        v /= 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = (int(hex_colour[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a, b):
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


# What the screen draws on what, by skin role, and the least contrast WCAG
# AA asks of it: 4.5 for text, 3 for large text (bold 19 px and over: the
# headings, Record, Stop and the timer) and for the graphics that carry
# meaning, an icon, a control's outline or fill, a note's state edge, the
# meter or the focus ring. Two pairs the design accepts below 3 are left
# out: rule, which only divides rows and outlines a Send that has nothing
# to send, its word quiet; and a slip on the paper, found by its text and
# its edge, not by its fill.
TEXT, LARGE = 4.5, 3.0
PAIRS = [
    ("ink", "paper", TEXT),  # headings, the For row, Settings, an unpicked segment
    ("ink", "slip", TEXT),  # a destination, a row opened, the note field
    ("quiet", "paper", TEXT),  # meta lines, the status line, settings' lines
    ("quiet", "slip", TEXT),  # an opened row's meta, a stand-in, the placeholder
    ("steel", "slip", TEXT),  # Undo
    ("on-steel", "steel", TEXT),  # a picked destination, Handled on
    ("tally", "paper", TEXT),  # the status line's failure
    ("tally", "slip", TEXT),  # a recording not transcribed, in an opened note
    ("paper", "ink", TEXT),  # Close on an opened note, a picked segment
    ("amber", "slip", TEXT),  # a queue entry's problem
    ("on-amber", "amber", TEXT),  # words on amber
    ("on-tally", "tally", LARGE),  # the timer and Stop while recording
    ("paper", "quiet", LARGE),  # Saving
    ("on-steel", "steel", LARGE),  # Record
    ("steel", "paper", LARGE),  # a picked control's fill, a filed or done edge
    ("steel", "slip", LARGE),  # Link on, a picked choice in its row
    ("tally", "paper", LARGE),  # the record bar while recording
    ("ink", "slip", LARGE),  # the tools' and a photo's remove icons, Close's fill
    ("quiet", "paper", LARGE),  # icons, outlines, a segment ring, a discarded edge
    ("quiet", "slip", LARGE),  # outlines and a discarded edge on a slip
    ("amber", "paper", LARGE),  # a queue entry's problem edge
    ("copper", "paper", LARGE),  # an archived edge, lying flat
    ("copper", "slip", LARGE),  # an archived note opened
    ("on-tally", "tally", LARGE),  # the meter and the hold's fuse
    ("focus", "paper", LARGE),  # the focus ring
    ("focus", "slip", LARGE),
]
# The open edge: canary, which light cannot see on its paper or slip, so
# there a keyline in the key carries it, found against both and bounding
# the canary; dark and black draw canary alone.
OPEN_EDGE = {
    "light": [("key", "slip"), ("key", "paper"), ("key", "canary")],
    "dark": [("canary", "slip"), ("canary", "paper")],
    "black": [("canary", "slip"), ("canary", "paper")],
}


def test_black_is_dark_on_a_black_page(node):
    """KIT_BLACK with KIT_DARK draws dark's palette on a #000000 page, and
    KIT_BLACK alone draws light. Rejects a black flag the skin ignores,
    which leaves black dark, and one that changes more than the paper."""
    skin = palettes(node)
    assert skin["black"]["paper"] == "#000000"
    assert {**skin["black"], "paper": skin["dark"]["paper"]} == skin["dark"]
    assert skin["light"] != skin["dark"]
    [alone] = run(node, [{"state": state(flags=8192)}, {"layout": WIDTH}])
    light = [record["palette"] for record in run(node, [{"layout": WIDTH}])]
    assert alone["palette"] == light[0]


@pytest.mark.parametrize("appearance", list(APPEARANCES))
def test_every_pair_the_appearance_draws_meets_aa(node, appearance):
    """Each text and graphic pair the screen draws, from the skin's own
    values in the module, meets WCAG AA in the appearance: 4.5 to 1 for
    text, 3 to 1 for large text and meaningful graphics, the open edge
    included, by its keyline where it has one. Rejects a skin row whose
    colours drift below what a reader needs, and an open edge no one can
    find."""
    colours = palettes(node)[appearance]
    pairs = PAIRS + [(fg, bg, LARGE) for fg, bg in OPEN_EDGE[appearance]]
    clear = [(fg, bg) for fg, bg, _ in pairs if None in (colours[fg], colours[bg])]
    assert clear == []
    short = [
        (fg, bg, round(contrast(colours[fg], colours[bg]), 2), least)
        for fg, bg, least in pairs
        if contrast(colours[fg], colours[bg]) < least
    ]
    assert short == []


def radios(frame, group):
    """The radios of the radio group named GROUP, as {name: checked}."""
    tree = frame["tree"]
    [index] = [i for i, n in enumerate(tree) if n["role"] == 9 and n["name"] == group]
    return {
        n["name"]: bool(n["flags"] & 1)
        for n in tree
        if n["role"] == 10 and n["parent"] == index
    }


def groups(frame):
    return [n["name"] for n in frame["tree"] if n["role"] == 9]


@pytest.mark.parametrize(
    ("modes", "theme", "style"),
    [(0, "System", "Standard"), (16 | 32, "Dark", "Black"), (8, "Light", None)],
    ids=["system", "dark-black", "light"],
)
def test_theme_and_dark_style_are_radio_groups(node, modes, theme, style):
    """Settings hold Theme, a radio group of System, Light and Dark, and
    Dark style, one of Standard and Black, each radio named and checked as
    the state's modes say, every one at least 48 px square; Dark style is
    present under Dark and System and absent while Theme is Light. Rejects
    choices drawn as plain buttons or toggles, a radio checked against the
    state, and Dark style offered when it cannot apply, or missing when it
    can."""
    [frame] = run(node, [{"state": state(modes=modes)}, {"layout": WIDTH}])
    themes = radios(frame, "Theme")
    assert themes == {name: name == theme for name in ("System", "Light", "Dark")}
    if style is None:
        assert groups(frame) == ["Photos", "Theme"]
    else:
        assert groups(frame) == ["Photos", "Theme", "Dark style"]
        styles = radios(frame, "Dark style")
        assert styles == {name: name == style for name in ("Standard", "Black")}
    for n in frame["tree"]:
        if n["role"] == 10:
            assert n["w"] >= 48 and n["h"] >= 48, n


# In the browser.


def frames(p, count=3):
    p.browser.evaluate(
        "new Promise((done) => { let n = COUNT; const next = () => --n > 0 ?"
        " requestAnimationFrame(next) : done(); requestAnimationFrame(next); })".replace(
            "COUNT", str(count)
        )
    )


def scheme(p, dark):
    p.browser.call(
        "Emulation.setEmulatedMedia",
        {
            "features": [
                {"name": "prefers-color-scheme", "value": "dark" if dark else "light"}
            ]
        },
    )


def ready(p):
    p.browser.wait_for("document.body.dataset.ready === 'true'", what="the app")
    frames(p)


def opened(phone, theme=None, style=None, dark=False):
    """The app with THEME and STYLE kept on the phone, None for none, on a
    phone that is DARK."""
    p = phone()
    p.inject(FIRST)
    scheme(p, dark)
    p.open()
    ready(p)
    keep(p, theme, style)
    p.browser.reload()
    ready(p)
    return p


def keep(p, theme, style):
    for key, value in ((THEME_KEY, theme), (STYLE_KEY, style)):
        if value is None:
            p.browser.evaluate(f"localStorage.removeItem({json.dumps(key)})")
        else:
            p.browser.evaluate(
                f"localStorage.setItem({json.dumps(key)}, {json.dumps(value)})"
            )
