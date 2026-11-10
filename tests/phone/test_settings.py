"""Settings, the end of the page: its fields in order, its segmented
controls and their contrast, under node with stub imports, and choosing in
them by tap and by key in a headless browser."""

import json

import pytest
from conftest import control
from test_frames import open_phone
from test_kit import APPEARANCES, WIDTH, inside, node_named, run, state
from test_theme import LARGE, TEXT, contrast, frames, radios

RECT, BORDER, TEXT_COMMAND = 1, 2, 3
ORIGINALS, THEME_LIGHT, THEME_DARK, STYLE_BLACK = 2, 8, 16, 32
GROUPS = {
    "Photos": ["Smaller", "Original"],
    "Theme": ["System", "Light", "Dark"],
    "Dark style": ["Standard", "Black"],
}


def hex_of(colour):
    return f"#{colour >> 8:06x}"


def content(frame, kind):
    return [c for c in frame["content"]["commands"] if c["kind"] == kind]


def group_node(frame, name):
    [found] = [n for n in frame["tree"] if n["role"] == 9 and n["name"] == name]
    return found


def options(frame, name):
    """The radios of the radio group NAME, in order."""
    tree = frame["tree"]
    index = tree.index(group_node(frame, name))
    return [n for n in tree if n["role"] == 10 and n["parent"] == index]


def test_settings_close_the_page_with_no_show_or_hide(node):
    """Settings are always shown, last on the page under a heading that is
    not a control: the microphone, Photos, Theme, Dark style, Recording
    quality and Version, top to bottom, after the recent list and Show
    older items, with no Show or Hide drawn or in the tree. Rejects
    Settings folded behind a control, and settings out of their order."""
    recent = [{"text": "a note", "when": "12:00", "state": "open"}]
    [frame] = run(
        node,
        [
            {"state": state(recent=recent, flags=128, version="2026.11.9")},
            {"layout": WIDTH},
        ],
    )
    tree = frame["tree"]
    heading = node_named(frame, "Settings")
    assert heading["role"] == 4
    assert [n["role"] for n in tree if n["name"] == "Settings"] == [4]
    assert not [n for n in tree if n["name"] in ("Show", "Hide")]
    words = {c["text"] for c in content(frame, TEXT_COMMAND)}
    assert not words & {"Show", "Hide"}
    above = [node_named(frame, "a note"), node_named(frame, "Show older items")]
    assert all(n["y"] + n["h"] <= heading["y"] for n in above)
    microphone = frame["fields"][1][1]
    tops = [microphone] + [
        n["y"]
        for n in (
            group_node(frame, "Photos"),
            group_node(frame, "Theme"),
            group_node(frame, "Dark style"),
            node_named(frame, "Recording quality, 24 kbps"),
            node_named(frame, "Version, 2026.11.9"),
        )
    ]
    assert heading["y"] < tops[0] and tops == sorted(tops)
    assert [n["name"] for n in tree if n["role"] != 0][-1] == "Version, 2026.11.9"


@pytest.mark.parametrize(
    ("group", "modes", "picked"),
    [
        ("Photos", 0, "Smaller"),
        ("Photos", ORIGINALS, "Original"),
        ("Theme", 0, "System"),
        ("Theme", THEME_LIGHT, "Light"),
        ("Theme", THEME_DARK, "Dark"),
        ("Dark style", 0, "Standard"),
        ("Dark style", STYLE_BLACK, "Black"),
    ],
)
def test_a_segmented_control_is_one_pill_split_into_radios(node, group, modes, picked):
    """A segmented control is one pill 48 px tall across the text column,
    ringed once, radius 24, holding a radio group named for its setting:
    its radios named for its choices, as wide as each other, filling the
    pill, the checked one as the state's modes say. Only the checked one
    is filled, the whole of its part, in ink, its name bold in the paper;
    the others' names are regular, in ink. Rejects choices drawn as pills
    apart, several filled, and a fill that leaves the ring showing on the
    picked part."""
    [frame] = run(node, [{"state": state(modes=modes)}, {"layout": WIDTH}])
    palette = frame["palette"]
    ink, paper = palette[2], palette[0]
    box = group_node(frame, group)
    assert (box["x"], box["w"], box["h"]) == (20, WIDTH - 40, 48)
    rings = [b for b in content(frame, BORDER) if inside(b, box)]
    assert [(b["w"], b["h"], b["radius"]) for b in rings] == [(box["w"], 48, 24)]
    parts = options(frame, group)
    assert radios(frame, group) == {name: name == picked for name in GROUPS[group]}
    assert sum(p["w"] for p in parts) == pytest.approx(box["w"])
    assert len({round(p["w"], 3) for p in parts}) == 1
    fills = [r for r in content(frame, RECT) if inside(r, box)]
    [chosen] = [p for p in parts if p["flags"] & 1]
    assert [(f["x"], f["w"], f["h"], f["color"]) for f in fills] == [
        (chosen["x"], chosen["w"], 48, ink)
    ]
    # Drawn over the ring, which it covers.
    drawn = frame["content"]["commands"]
    assert drawn.index(rings[0]) < drawn.index(fills[0])
    for part in parts:
        [label] = [t for t in content(frame, TEXT_COMMAND) if inside(t, part)]
        on = part is chosen
        assert label["text"] == part["name"]
        assert (label["color"], label["weight"]) == ((paper, 700) if on else (ink, 400))


@pytest.mark.parametrize("appearance", list(APPEARANCES))
def test_a_segmented_control_meets_aa_in_every_appearance(node, appearance):
    """In light, dark and black, as the module draws them: a picked
    choice's name on its fill, and an unpicked one's on the page, reach 4.5
    to 1; the picked part's fill and the ring reach 3 to 1 on the page.
    Rejects a segmented control whose choices a reader cannot make out, or
    whose picked part or outline cannot be found."""
    [frame] = run(
        node, [{"state": state(flags=APPEARANCES[appearance])}, {"layout": WIDTH}]
    )
    paper = hex_of(frame["palette"][0])
    for group in ("Photos", "Theme", "Dark style"):
        box = group_node(frame, group)
        [ring] = [b for b in content(frame, BORDER) if inside(b, box)]
        [fill] = [r for r in content(frame, RECT) if inside(r, box)]
        seen = {"ring": contrast(hex_of(ring["color"]), paper)}
        seen["fill"] = contrast(hex_of(fill["color"]), paper)
        for part in options(frame, group):
            [label] = [t for t in content(frame, TEXT_COMMAND) if inside(t, part)]
            ground = fill["color"] if part["flags"] & 1 else frame["palette"][0]
            seen[part["name"]] = contrast(hex_of(label["color"]), hex_of(ground))
        least = {name: LARGE if name in ("ring", "fill") else TEXT for name in seen}
        short = {
            name: round(seen[name], 2) for name in seen if seen[name] < least[name]
        }
        assert short == {}, (group, short)


# In the browser.


# An expression for the names of the radio group {group}'s checked radios.
CHECKED = """(() => {{
  const g = [...document.querySelectorAll('#tree [role=radiogroup]')]
    .find((e) => e.getAttribute('aria-label') === {group});
  return [...(g?.querySelectorAll('[role=radio]') ?? [])]
    .filter((r) => r.getAttribute('aria-checked') === 'true')
    .map((r) => r.textContent);
}})()"""


def checked(p, group):
    return p.browser.evaluate(CHECKED.format(group=json.dumps(group)))


def chosen(p, group, name, focused=False):
    """Waits until NAME is GROUP's one checked radio, and with FOCUSED
    the focused element too."""
    focus = f" && document.activeElement === {control(name)}" if focused else ""
    p.browser.wait_for(
        f"JSON.stringify({CHECKED.format(group=json.dumps(group))})"
        f" === {json.dumps(json.dumps([name]))}{focus}",
        what=f"{name} chosen in {group}",
    )


def focus(p, name):
    p.browser.evaluate(f"{control(name)}.focus()")


def tap(p, name):
    """A finger put down and lifted on the middle of the control NAME."""
    p.browser.evaluate(f"{control(name)}.scrollIntoView({{block: 'center'}})")
    frames(p)
    x, y = p.browser.evaluate(
        f"(() => {{ const b = {control(name)}.getBoundingClientRect();"
        " return [b.x + b.width / 2, b.y + b.height / 2]; })()"
    )
    for kind in ("touchStart", "touchEnd"):
        p.browser.call(
            "Input.dispatchTouchEvent",
            {
                "type": kind,
                "touchPoints": [] if kind == "touchEnd" else [{"x": x, "y": y}],
            },
        )
    frames(p)


def key(p, name):
    for kind in ("rawKeyDown", "keyUp"):
        p.browser.call(
            "Input.dispatchKeyEvent",
            {
                "type": kind,
                "key": name,
                "code": name,
                "windowsVirtualKeyCode": {
                    "ArrowLeft": 37,
                    "ArrowUp": 38,
                    "ArrowRight": 39,
                    "ArrowDown": 40,
                }[name],
            },
        )
    frames(p)


def kept(p, name):
    return p.browser.evaluate(f"localStorage.getItem({json.dumps(name)})")


def test_a_tap_chooses_and_the_arrow_keys_move_the_choice(phone):
    """In each segmented control, a tap on a choice checks it and keeps it
    on the phone; only the checked radio is in the focus order, and from it
    the right and down arrows check and focus the next choice, the left and
    up arrows the one before, round the group's ends. Rejects a radio group
    whose choices are each a stop of the focus order, or that arrow keys
    cannot move along, as a screen reader's user expects them to."""
    p = open_phone(phone)
    stops = p.browser.evaluate(
        """[...document.querySelectorAll('#tree [role=radio]')]
             .filter((r) => r.tabIndex >= 0).map((r) => r.textContent)"""
    )
    assert stops == ["Smaller", "System", "Standard"]

    tap(p, "Original")
    chosen(p, "Photos", "Original")
    assert kept(p, "tray.originals") == "true"
    focus(p, "Original")
    key(p, "ArrowRight")
    chosen(p, "Photos", "Smaller", focused=True)
    assert kept(p, "tray.originals") == "false"
    key(p, "ArrowLeft")
    chosen(p, "Photos", "Original", focused=True)

    tap(p, "Dark")
    chosen(p, "Theme", "Dark")
    assert kept(p, "tray.theme") == "dark"
    tap(p, "Black")
    chosen(p, "Dark style", "Black")
    assert kept(p, "tray.dark-style") == "black"
    focus(p, "Black")
    key(p, "ArrowUp")
    chosen(p, "Dark style", "Standard", focused=True)
    key(p, "ArrowDown")
    chosen(p, "Dark style", "Black", focused=True)

    focus(p, "Dark")
    key(p, "ArrowRight")
    chosen(p, "Theme", "System", focused=True)
    key(p, "ArrowLeft")
    chosen(p, "Theme", "Dark", focused=True)
    key(p, "ArrowLeft")
    chosen(p, "Theme", "Light", focused=True)
    assert kept(p, "tray.theme") == "light"
    p.browser.wait_for(f"!{control('Black')}", what="Dark style gone")


@pytest.mark.parametrize(
    ("stored", "shown"), [("true", "Original"), ("false", "Smaller")]
)
def test_photos_keeps_the_switch_s_stored_setting(phone, stored, shown):
    """Photos reads and writes the setting Keep original photos kept,
    tray.originals: "true" opens on Original, anything else on Smaller,
    with the line saying what that choice does, and choosing the other
    stores the other value, which a reload keeps. Rejects a Photos control
    under a new key, which loses the choice a phone already made."""
    p = phone()
    p.open()
    p.browser.evaluate(f"localStorage.setItem('tray.originals', {json.dumps(stored)})")
    p.browser.reload()
    p.browser.wait_for(f"!!{control(shown)}")
    assert checked(p, "Photos") == [shown]
    line = {
        "Original": "Original: the photo as the camera made it, location included.",
        "Smaller": "Smaller: at most 2560 px on the longer side, location removed.",
    }
    assert p.browser.evaluate(
        f"document.getElementById('tree').textContent.includes({json.dumps(line[shown])})"
    )
    other = "Smaller" if shown == "Original" else "Original"
    p.press(other)
    p.browser.wait_for(f"{control(other)}.getAttribute('aria-checked') === 'true'")
    assert kept(p, "tray.originals") == ("true" if other == "Original" else "false")
    p.browser.reload()
    p.browser.wait_for(f"!!{control(other)}")
    assert checked(p, "Photos") == [other]
