"""The page and its drawing worker (paint.js): what the page shows waits
for the worker's answer, and stays right while it waits and when the
worker fails."""

import time

from test_frames import emulate, frames

# Holds the drawing worker's answers while window.__hold is set, until
# window.__release() hands them over in order.
HOLD = """
window.__hold = false;
window.__held = [];
const Drawing = window.Worker;
window.Worker = class extends Drawing {
  set onmessage(answer) {
    super.onmessage = (event) => window.__hold ? window.__held.push(() => answer(event)) : answer(event);
  }
};
window.__release = () => {
  window.__hold = false;
  for (const answer of window.__held.splice(0)) answer();
};
"""
ROW = "#tree ul[aria-label=Recent] > li button"
OPENED = f"[...document.querySelectorAll('{ROW}')].filter((b) => b.getAttribute('aria-expanded') === 'true').map((b) => b.textContent)"


def test_a_tap_while_the_worker_draws_acts_on_the_control_tapped(phone):
    """A row tapped while the worker draws a layout that put new nodes
    before it, a queue entry's, is the row that opens once the answer
    shows. Rejects a tap read against the tree the module laid out since,
    in which its control's place names another node."""
    p = phone()
    p.inject(HOLD)
    emulate(p)
    for n in range(6):
        p.note(f"note {n}: short")
    p.open()
    p.browser.wait_for(
        f"document.querySelectorAll('{ROW}').length >= 6", what="the rows"
    )
    time.sleep(0.5)
    frames(p, 3)
    tapped = p.browser.evaluate(f"document.querySelector('{ROW}').textContent")
    p.proxy.fail_puts = True
    p.browser.evaluate("window.__hold = true")
    p.browser.evaluate(
        """import('/queue.js').then((q) => q.addText({id: '20261108T120000Z-held',
             text: 'an entry laid out while the worker draws', hint: null,
             created: '2026-11-08T12:00:00Z'}))"""
    )
    p.browser.wait_for("window.__held.length > 0", what="an answer held")
    entry = "document.getElementById('tree').textContent.includes('an entry laid out')"
    assert not p.browser.evaluate(entry), (
        "the mirror shows the new tree before the answer"
    )
    p.browser.evaluate(f"document.querySelector('{ROW}').click()")
    p.browser.evaluate("window.__release()")
    p.browser.wait_for(f"{OPENED}.length > 0", what="a row opened")
    frames(p, 3)
    assert p.browser.evaluate(entry)
    assert p.browser.evaluate(OPENED) == [tapped]
