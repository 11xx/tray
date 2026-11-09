"""The appearance, light, dark or black: the skin each draws with, the
contrast of what it draws, and the Theme and Dark style settings that pick
it, under node with stub imports and in a headless browser."""

import base64
import itertools
import json
import struct
import zlib

import pytest
from conftest import control
from test_kit import APPEARANCES, WIDTH, palettes, run, state

THEME_KEY, STYLE_KEY = "tray.theme", "tray.dark-style"
# The light paper, as the page's computed style writes it.
LIGHT_PAPER = "rgb(240, 243, 239)"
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
SHOWN = """({appearance: document.documentElement.dataset.appearance,
           color: document.querySelector('meta[name="theme-color"]').content,
           schemes: document.querySelectorAll('meta[name="theme-color"]').length})"""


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
# meaning, an icon, a filled control, the meter or the focus ring. Edges of
# controls that their words already name, the rules between rows, and the
# state marks beside the state's own word carry nothing of their own, and
# are not counted.
TEXT, LARGE = 4.5, 3.0
PAIRS = [
    ("ink", "paper", TEXT),  # headings, the For row, the Settings' values
    ("ink", "slip", TEXT),  # a destination, a row opened, the note field
    ("quiet", "paper", TEXT),  # meta lines, the status line, settings' lines
    ("quiet", "slip", TEXT),  # an opened row's meta, a stand-in, the placeholder
    ("steel", "paper", TEXT),  # Hide and Show
    ("steel", "slip", TEXT),  # Undo, Hide on an opened row
    ("on-steel", "steel", TEXT),  # a picked destination or choice, Handled on
    ("tally", "paper", TEXT),  # the status line's failure
    ("amber", "slip", TEXT),  # a queue entry's problem
    ("on-tally", "tally", LARGE),  # the timer and Stop while recording
    ("paper", "quiet", LARGE),  # Saving
    ("on-steel", "steel", LARGE),  # Record
    ("steel", "paper", LARGE),  # a picked destination's or choice's fill
    ("steel", "slip", LARGE),  # Link on, a picked choice in its row
    ("tally", "paper", LARGE),  # the record bar while recording
    ("ink", "slip", LARGE),  # the tools' and a photo's remove icons
    ("quiet", "paper", LARGE),  # the meta line's icons
    ("on-tally", "tally", LARGE),  # the meter and the hold's fuse
    ("focus", "paper", LARGE),  # the focus ring
    ("focus", "slip", LARGE),
]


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
    text, 3 to 1 for large text and meaningful graphics. Rejects a skin row
    whose colours drift below what a reader needs."""
    colours = palettes(node)[appearance]
    short = [
        (fg, bg, round(contrast(colours[fg], colours[bg]), 2), least)
        for fg, bg, least in PAIRS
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
    """The opened Settings hold Theme, a radio group of System, Light and
    Dark, and Dark style, one of Standard and Black, each radio named and
    checked as the state's modes say, every one at least 48 px square; Dark
    style is absent while Theme is Light. Rejects choices drawn as plain
    buttons or toggles, a radio checked against the state, and Dark style
    offered when it cannot apply."""
    _, frame = run(
        node,
        [
            {"state": state(modes=modes)},
            {"layout": WIDTH},
            {"activate": "Settings"},
            {"layout": WIDTH},
        ],
    )
    themes = radios(frame, "Theme")
    assert themes == {name: name == theme for name in ("System", "Light", "Dark")}
    if style is None:
        assert groups(frame) == ["Theme"]
    else:
        assert groups(frame) == ["Theme", "Dark style"]
        styles = radios(frame, "Dark style")
        assert styles == {name: name == style for name in ("Standard", "Black")}
    for n in frame["tree"]:
        if n["role"] == 10:
            assert n["w"] >= 48 and n["h"] >= 48, n


# In the browser.


def pixel(p, x=2, y=2):
    """The colour drawn at X, Y of the viewport, as "#rrggbb"."""
    clip = {"x": x, "y": y, "width": 1, "height": 1, "scale": 1}
    data = base64.b64decode(
        p.browser.call("Page.captureScreenshot", {"format": "png", "clip": clip})[
            "data"
        ]
    )
    at, chunks = 8, b""
    while at < len(data):
        (length,) = struct.unpack(">I", data[at : at + 4])
        if data[at + 4 : at + 8] == b"IDAT":
            chunks += data[at + 8 : at + 8 + length]
        at += 12 + length
    # The first pixel of the first row, whatever its filter: with no
    # neighbours every filter leaves it as it is.
    raw = zlib.decompress(chunks)
    return "#" + raw[1:4].hex()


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


def expected(theme, style, dark):
    if theme == "light" or (theme != "dark" and not dark):
        return "light"
    return "black" if style == "black" else "dark"


def test_the_appearance_resolves_from_the_theme_the_style_and_the_phone(node, phone):
    """Each Theme (none kept, System, Light, Dark), Dark style (Standard,
    Black) and phone (light, dark) gives the appearance it should: dark
    when the theme is, or follows a dark phone, black when dark and the
    style is. Before the first frame (index.html) and once the app runs
    (host.js) they agree, and the page's one theme colour and the drawn
    paper are that appearance's paper. Rejects a theme that ignores the
    phone, a phone that overrides a chosen theme, and black outside the
    dark."""
    papers = {name: colours["paper"] for name, colours in palettes(node).items()}
    p = phone()
    p.inject(FIRST)
    p.open()
    ready(p)
    seen, wanted = [], []
    for theme, style, dark in itertools.product(
        (None, "system", "light", "dark"), ("standard", "black"), (False, True)
    ):
        keep(p, theme, style)
        scheme(p, dark)
        p.browser.reload()
        ready(p)
        first = p.browser.evaluate("window.__first.appearance")
        shown = p.browser.evaluate(SHOWN)
        seen.append(
            (first, shown["appearance"], shown["color"], shown["schemes"], pixel(p))
        )
        look = expected(theme, style, dark)
        wanted.append((look, look, papers[look], 1, papers[look]))
    assert seen == wanted


@pytest.mark.parametrize("look", ["dark", "black"])
def test_the_first_frame_of_a_dark_app_is_not_light(phone, look):
    """A phone whose kept Theme is Dark, with Dark style Standard or Black,
    paints its first frame in that appearance: the page's ground at the
    first animation frame and the background of the module's first layout
    are its paper, not light's. Rejects an appearance resolved only once
    the app's modules run, which shows light first."""
    p = opened(phone, "dark", "black" if look == "black" else "standard")
    first = p.browser.evaluate("window.__first")
    paper = {"dark": "rgb(19, 32, 27)", "black": "rgb(0, 0, 0)"}[look]
    layout = {"dark": 0x13201BFF, "black": 0x000000FF}[look]
    seen = (first.get("background"), first.get("appearance"), first.get("layout"))
    assert seen == (paper, look, layout)
    assert paper != LIGHT_PAPER


def choose(p, name):
    p.press(name)
    frames(p)


def test_a_choice_repaints_at_once_and_survives_a_reload(phone):
    """Picking Dark, then Black, in Settings repaints the page in that
    appearance with no reload, the radios checked to match; a reload keeps
    it, and picking Light takes Dark style away. Rejects a choice that
    waits for a reload, one forgotten by it, and Dark style left on offer
    under Light."""
    p = opened(phone)
    p.browser.evaluate("window.__kept = true")
    p.press("Settings")
    choose(p, "Dark")
    assert p.browser.evaluate(SHOWN)["appearance"] == "dark"
    assert pixel(p) == "#13201b"
    choose(p, "Black")
    assert p.browser.evaluate(SHOWN)["appearance"] == "black"
    assert pixel(p) == "#000000"
    assert p.browser.evaluate("window.__kept") is True
    p.browser.reload()
    ready(p)
    assert p.browser.evaluate("window.__first.appearance") == "black"
    p.press("Settings")
    frames(p)
    checked = p.browser.evaluate(
        """[...document.querySelectorAll('#tree [role=radio]')]
             .filter((e) => e.getAttribute('aria-checked') === 'true')
             .map((e) => e.textContent)"""
    )
    assert checked == ["Dark", "Black"]
    choose(p, "Light")
    assert p.browser.evaluate(SHOWN)["appearance"] == "light"
    assert pixel(p) == "#f0f3ef"
    assert p.browser.evaluate(f"!{control('Black')}") is True


def test_a_phone_turning_dark_repaints_an_app_that_follows_it(phone):
    """With Theme System, the phone turning dark and light again repaints
    the app in each with no reload; with Theme Light it stays light.
    Rejects an appearance read once at load."""
    p = opened(phone, "system", "black")
    p.browser.evaluate("window.__kept = true")
    assert pixel(p) == "#f0f3ef"
    scheme(p, True)
    frames(p)
    assert p.browser.evaluate(SHOWN)["appearance"] == "black"
    assert pixel(p) == "#000000"
    scheme(p, False)
    frames(p)
    assert pixel(p) == "#f0f3ef"
    p.press("Settings")
    choose(p, "Light")
    scheme(p, True)
    frames(p)
    assert p.browser.evaluate(SHOWN)["appearance"] == "light"
    assert pixel(p) == "#f0f3ef"
    assert p.browser.evaluate("window.__kept") is True


def test_the_mirror_reads_theme_and_dark_style_as_radio_groups(phone):
    """In the page's mirror, Theme and Dark style are radiogroups named so,
    holding radios named for their choices with aria-checked. Rejects
    choices a screen reader hears as plain buttons."""
    p = opened(phone)
    p.press("Settings")
    frames(p)
    read = p.browser.evaluate(
        """[...document.querySelectorAll('#tree [role=radiogroup]')].map((g) =>
             [g.getAttribute('aria-label'),
              [...g.querySelectorAll('[role=radio]')].map((r) =>
                [r.textContent, r.getAttribute('aria-checked')])])"""
    )
    assert read == [
        ["Theme", [["System", "true"], ["Light", "false"], ["Dark", "false"]]],
        ["Dark style", [["Standard", "true"], ["Black", "false"]]],
    ]
