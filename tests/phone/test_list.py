"""The recent list held whole and built near the viewport: however long it
grows, the page builds the rows within reach of the viewport and stands in
for the rest with their height, and every row stays reachable by scrolling,
by paging and by keyboard focus, in order."""

import itertools
import math
from datetime import UTC, datetime, timedelta

from conftest import control, listed
from test_frames import PROBE, SCROLLER, emulate, frames

from tray.store import NOTE_SCHEMA

BUILT = """[...document.querySelectorAll('#tree ul[aria-label=Recent] > li')].map((li) => {
  const box = li.getBoundingClientRect();
  return [+li.getAttribute('aria-posinset'), box.top + SCROLLER.scrollTop, box.height];
}).sort((a, b) => a[0] - b[0])""".replace("SCROLLER", SCROLLER)
# Whether the rows in view are built, the rows before and after them alike,
# unless the list ends there.
COVERED = """(() => {
  const s = SCROLLER;
  const rows = BUILT;
  if (rows.length === 0) return false;
  const total = +document.querySelector('#tree ul[aria-label=Recent] > li').getAttribute('aria-setsize');
  const [first] = rows, last = rows.at(-1);
  return (first[0] === 1 || first[1] <= s.scrollTop) &&
         (last[0] === total || last[1] + last[2] >= s.scrollTop + s.clientHeight);
})()""".replace("SCROLLER", SCROLLER).replace("BUILT", BUILT)
COMMANDS = "new Uint32Array(window.__probe.memory.buffer, window.__probe.answered.kit_layout, 1)[0]"


# The built rows' labels by their place.
LABELS = """Object.fromEntries([...document.querySelectorAll('#tree ul[aria-label=Recent] > li')]
  .map((li) => [li.getAttribute('aria-posinset'), li.querySelector('button').textContent]))"""
ABOUT = "about the garden, the beans and the south fence"


def open_list(phone, count, note=None):
    """The page on a list of COUNT notes, "note 0" the oldest, every page of
    them loaded; NOTE(p, n) stores note n, when given."""
    p = phone()
    p.inject(PROBE)
    emulate(p)
    for n in range(count):
        if note is None:
            p.note(f"note {n}: {ABOUT}")
        else:
            note(p, n)
    p.open()
    p.browser.wait_for(f"{listed()} >= {min(count, 20)}", what="the first page")
    while p.browser.evaluate(listed()) < count:
        shown = p.browser.evaluate(listed())
        p.browser.evaluate(f"{SCROLLER}.scrollTo(0, 1e9)")
        p.browser.wait_for(f"!!{control('Show older items')}", what="Show older items")
        p.browser.evaluate(f"{control('Show older items')}.click()")
        p.browser.wait_for(
            f"{listed()} >= {min(count, shown + 20)} && !{control('Loading older items')}",
            what="an older page",
        )
    return p


def scroll_to(p, top):
    """Scrolls to TOP and waits until the rows in view are built."""
    p.browser.evaluate(f"{SCROLLER}.scrollTo(0, {top})")
    frames(p, 2)
    p.browser.wait_for(COVERED, what=f"the rows in view at {top}")
    frames(p, 2)


def test_a_long_list_builds_only_the_rows_near_the_viewport(phone):
    """With 1,000 rows, wherever the list is scrolled, the rows in view are
    built, and the mirror holds no more rows, and a layout no more commands,
    than the window within two viewports, or 1200 px, of the viewport takes.
    Rejects a page that builds every row it holds, or a window wider than
    its reach, and a window that does not follow the scroll."""
    p = open_list(phone, 1000)
    viewport = p.browser.evaluate(f"{SCROLLER}.clientHeight")
    end = p.browser.evaluate(f"{SCROLLER}.scrollHeight") - viewport
    reach = max(2 * viewport, 1200)
    assert end > 50 * viewport
    for top in (0, end // 4, end // 2, 3 * end // 4, end):
        scroll_to(p, top)
        rows = p.browser.evaluate(BUILT)
        places = [place for place, _, _ in rows]
        assert places == list(range(places[0], places[-1] + 1)), places
        pitch = min(b[1] - a[1] for a, b in itertools.pairwise(rows))
        bound = math.ceil((viewport + 2 * reach) / pitch) + 2
        assert len(rows) <= bound, (top, len(rows), bound)
        assert p.browser.evaluate(COMMANDS) <= 16 * len(rows) + 400


def test_scrolling_to_the_end_and_paging_reaches_the_last_row(phone):
    """Scrolled to the end, with Show older items pressed until it goes,
    the list holds every row: scrolled through from the top, it shows each
    note once, in places 1 to the last, and at the end the last row is
    built and the button is gone. Rejects a list capped short of its last
    row."""
    p = open_list(phone, 130)
    assert p.browser.evaluate(listed()) == 130
    viewport = p.browser.evaluate(f"{SCROLLER}.clientHeight")
    end = p.browser.evaluate(f"{SCROLLER}.scrollHeight") - viewport
    labels = {}
    for top in [*range(0, end, viewport), end]:
        scroll_to(p, top)
        labels.update(p.browser.evaluate(LABELS))
    assert sorted(map(int, labels)) == list(range(1, 131))
    assert sorted(labels.values()) == sorted(f"note {n}: {ABOUT}" for n in range(130))
    scroll_to(p, 10**9)
    assert not p.browser.evaluate(f"!!{control('Show older items')}")
    assert p.browser.evaluate(BUILT)[-1][0] == 130


def test_keyboard_focus_visits_every_row_in_order(phone):
    """Tab from the first row moves focus through every row of a list three
    windows long, one by one and in order, before it leaves the list.
    Rejects rows skipped at the window's edge."""
    p = open_list(phone, 150)
    scroll_to(p, 0)
    p.browser.evaluate(
        "document.querySelector('#tree ul[aria-label=Recent] > li button').focus()"
    )
    place = (
        "+(document.activeElement.closest('#tree ul[aria-label=Recent] > li')"
        "?.getAttribute('aria-posinset') ?? 0)"
    )
    seen = [p.browser.evaluate(place)]
    while seen[-1] != 0 and len(seen) < 200:
        for kind in ("keyDown", "keyUp"):
            p.browser.call(
                "Input.dispatchKeyEvent",
                {"type": kind, "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9},
            )
        frames(p, 3)
        seen.append(p.browser.evaluate(place))
    assert seen[:-1] == list(range(1, 151)), seen


def test_an_open_row_holds_its_place_anywhere_in_a_long_list(phone):
    """A row opened in the middle of a long list shows whole, and the rows
    after it sit at the same place whether the open row is built or has
    been left out of the window above them; scrolled back, it is still
    open where it was. Rejects room for the rows above the window that
    counts the open row as folded."""
    p = open_list(phone, 200)
    scroll_to(p, 0)
    rows = p.browser.evaluate(BUILT)
    pitch = rows[1][1] - rows[0][1]
    top = rows[0][1]
    middle = "document.querySelector('#tree li[aria-posinset=\"101\"] button')"
    scroll_to(p, top + 100 * pitch - 200)
    p.browser.evaluate(f"{middle}.click()")
    expanded = f"{middle}?.getAttribute('aria-expanded')"
    p.browser.wait_for(f"{expanded} === 'true'", what="the open row")
    frames(p, 4)

    def place_of(position):
        return next(y for at, y, _ in p.browser.evaluate(BUILT) if at == position)

    def height_of(position):
        return next(h for at, _, h in p.browser.evaluate(BUILT) if at == position)

    assert height_of(101) > 2 * pitch
    # A row below it, past the window's reach of it, first with the open
    # row built, then with the open row left out of the window above it.
    viewport = p.browser.evaluate(f"{SCROLLER}.clientHeight")
    below = 101 + math.ceil((max(2 * viewport, 1200) + 200) / pitch) + 1
    opened_at = place_of(101)
    scroll_to(p, opened_at + height_of(101) - 300)
    near = place_of(below)
    scroll_to(p, 10**9)
    scroll_to(p, near - 100)
    assert 101 not in [at for at, _, _ in p.browser.evaluate(BUILT)]
    assert place_of(below) == near
    scroll_to(p, opened_at - 100)
    assert place_of(101) == opened_at
    assert p.browser.evaluate(expanded) == "true"


def test_rows_of_their_own_heights_lie_where_the_list_placed_them(phone):
    """A list whose rows differ in height, one line of text or two, some
    under their day's heading, is as tall before its rows are laid out as
    after: scrolled through to its end and back, the content's height and
    every row's place hold, the rows in view are built, and no row overlaps
    the next. Rejects a window that places rows by one height, which moves
    the rows and the scroll's end as rows come to be laid out."""
    now = datetime.now(UTC).replace(microsecond=0)

    def note(p, n):
        text = f"note {n}" if n % 3 else f"note {n}: {ABOUT}, and the fence"
        created = (now - timedelta(hours=3 * (160 - n))).strftime("%Y-%m-%dT%H:%M:%SZ")
        p.store.create(
            {
                "schema": NOTE_SCHEMA,
                "source": "phone",
                "text": text,
                "parts": [],
                "created": created,
            }
        )

    p = open_list(phone, 160, note)
    scroll_to(p, 0)
    height = p.browser.evaluate(f"{SCROLLER}.scrollHeight")
    viewport = p.browser.evaluate(f"{SCROLLER}.clientHeight")
    places = {}
    for top in [
        *range(0, height - viewport, viewport // 2),
        height - viewport,
        0,
        height // 2,
    ]:
        scroll_to(p, top)
        assert p.browser.evaluate(f"{SCROLLER}.scrollHeight") == height, top
        rows = p.browser.evaluate(BUILT)
        heights = {round(h) for _, _, h in rows}
        assert {72, 96} <= heights or top > 0, heights
        for (a, y, h), (b, next_y, _) in itertools.pairwise(rows):
            assert b == a + 1 and next_y >= y + h, (a, y, h, next_y)
        for at, y, _ in rows:
            assert places.setdefault(at, y) == y, (top, at)
