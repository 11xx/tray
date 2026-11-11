"""The recent list held whole and built near the viewport: however long it
grows, the page builds the rows within reach of the viewport and stands in
for the rest with their height, and every row stays reachable by scrolling,
by paging and by keyboard focus, in order."""

from conftest import control, listed
from test_frames import PROBE, SCROLLER, emulate, frames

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
