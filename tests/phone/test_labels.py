"""The hint labels on the phone: Add opens a field in the row that adds one at
its end, a label held past a tap is removed with Undo, and a note keeps the
hint it was made with, in a headless browser against the real service."""

import json
import threading

import pytest
from conftest import control

SEED = ["arc", "karst", "garden"]
MIXED_SEED = ["arc", "Straße"]
FIELD = "document.getElementById('hint')"
NOTE = "document.getElementById('text')"
SHOWN = "[...document.querySelectorAll('#tree .scrolls > button[aria-pressed]')]"
CACHE = "JSON.parse(localStorage.getItem('tray.settings'))?.hints"
FRAME = "new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))"

PROBE_FETCH = """
(() => {
  const realFetch = window.fetch.bind(window);
  window.__probe = {
    replies: [],
    arm: null,
    held: null,
    stripRevision: false,
  };
  window.fetch = async (url, options) => {
    const probe = window.__probe;
    const path = new URL(typeof url === "string" ? url : url.url, location.href).pathname;
    if (path !== "/settings" && !path.startsWith("/hints/")) {
      return realFetch(url, options);
    }
    const reqText = typeof options?.body === "string" ? options.body : "";
    const hold =
      probe.arm !== null &&
      probe.arm.path === path &&
      (!probe.arm.match || reqText.includes(probe.arm.match));
    if (hold) probe.arm = null;
    let response = await realFetch(url, options);
    let body = await response.clone().json();
    if (probe.stripRevision && response.ok && body && typeof body === "object") {
      const {hints_revision, revision, ...legacy} = body;
      body = legacy;
      response = new Response(JSON.stringify(body), {
        status: response.status,
        headers: {"Content-Type": "application/json", "Cache-Control": "no-store"},
      });
    }
    const reply = {path, status: response.status, body, delivered: false};
    probe.replies.push(reply);
    if (hold) {
      await new Promise((resolve, reject) => {
        const deadline = setTimeout(() => reject(Error("probe hold exceeded 8s")), 8000);
        probe.held = {reply, release() { clearTimeout(deadline); resolve(); }};
      });
      probe.held = null;
    }
    reply.delivered = true;
    return response;
  };
})();
"""


def labels(p):
    """The labels the row shows, in their order."""
    return p.browser.evaluate(f"{SHOWN}.map((e) => e.firstChild.data)")


def shows(p, names):
    """Waits for the row to show NAMES, in their order."""
    shown = json.dumps(json.dumps(names, separators=(",", ":"), ensure_ascii=False))
    p.browser.wait_for(
        f"JSON.stringify({SHOWN}.map((e) => e.firstChild.data)) === {shown}",
        what=f"the row showing {names}",
    )


def add(p, text):
    """Opens the field with Add, types TEXT into it and presses Enter."""
    p.press("Add a label")
    p.browser.wait_for(
        f"!{FIELD}.hidden && document.activeElement === {FIELD}", what="the field"
    )
    p.browser.evaluate(
        f"""(() => {{ const field = {FIELD}; field.value = {json.dumps(text)};
             field.dispatchEvent(new Event('input'));
             field.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Enter'}})); }})()"""
    )


def opened(p):
    p.open()
    shows(p, SEED)


def test_add_opens_a_field_that_adds_a_label_at_the_rows_end(phone):
    """Add, at the row's start, opens a focused field in its place; Enter
    adds the label typed, its whitespace collapsed, at the row's end, in the
    service's list, and closes the field. Picking a label leaves the row's
    order as it is. Rejects a label kept on the phone alone, one put
    anywhere but the end, and a row that moves the picked label first."""
    p = phone(hints=SEED)
    opened(p)
    assert p.browser.evaluate(
        "[...document.querySelectorAll('#tree .scrolls > button')][0].textContent"
    ) == ("Add a label")
    p.press("garden")
    add(p, "  mahaf  ")
    shows(p, [*SEED, "mahaf"])
    assert p.store.hints(SEED) == [*SEED, "mahaf"]
    p.browser.wait_for(f"{FIELD}.hidden", what="the field closed")
    pressed = f"{control('garden')}.getAttribute('aria-pressed')"
    assert p.browser.evaluate(pressed) == "true"
    p.press("mahaf")
    assert labels(p) == [*SEED, "mahaf"]


def key(p, name):
    code = {"Enter": 13, "Escape": 27}[name]
    for kind in ("keyDown", "keyUp"):
        p.browser.call(
            "Input.dispatchKeyEvent",
            {
                "type": kind,
                "key": name,
                "code": name,
                "windowsVirtualKeyCode": code,
            },
        )


def type_into(p, selector, text):
    p.browser.evaluate(f"{selector}.focus()")
    p.browser.call("Input.insertText", {"text": text})


def field_state(p):
    return p.browser.evaluate(
        f"[{FIELD}.hidden, {FIELD}.value, document.activeElement === {FIELD}]"
    )


def open_hint_field(p, text=""):
    p.press("Add a label")
    p.browser.wait_for(
        f"!{FIELD}.hidden && {FIELD}.value === '' && document.activeElement === {FIELD}",
        what="the hint field",
    )
    if text:
        type_into(p, FIELD, text)
        p.browser.wait_for(
            f"{FIELD}.value === {json.dumps(text)}", what="typed hint text"
        )


def pick(p, name):
    p.press(name)
    p.browser.wait_for(
        f"{control(name)}?.getAttribute('aria-pressed') === 'true'",
        what=f"{name!r} picked",
    )


def arm(p, path, match=None):
    p.browser.evaluate(
        f"window.__probe.arm = {json.dumps({'path': path, 'match': match})}"
    )


def held(p):
    return p.browser.wait_for("window.__probe.held?.reply", what="held hint reply")


def release(p):
    p.browser.evaluate("window.__probe.held.release()")
    p.browser.wait_for("window.__probe.held === null", what="released hint reply")
    p.browser.evaluate(FRAME)


def wait_status(p, prefix):
    p.browser.wait_for(
        f"document.querySelector('#status').textContent.startsWith({json.dumps(prefix)})",
        what=f"status starting with {prefix!r}",
    )


def wait_settings(p, expected, count=1):
    return p.browser.wait_for(
        f"""(() => {{
          const found = window.__probe.replies.filter(
            (r) => r.delivered && r.path === '/settings' && r.status === 200
              && JSON.stringify(r.body.hints) === JSON.stringify({json.dumps(expected)})
          );
          return found.length >= {count} && found.at(-1).body;
        }})()""",
        what=f"settings with {expected}",
    )


def send_offline(p, text, count):
    type_into(p, NOTE, text)
    p.browser.wait_for(f"{NOTE}.value === {json.dumps(text)}", what="typed note")
    p.press("Send")
    return p.browser.wait_for(
        f"""import('/queue.js').then((q) => q.list()).then((es) => es.length === {count}
          && es.some((e) => e.text === {json.dumps(text)} && e.error)
          && es.map((e) => [e.id, e.hint]))""",
        what=f"{count} queued offline notes",
    )


@pytest.mark.long
def test_hint_snapshots_keep_selection_and_order_across_late_replies_and_offline_reload(
    phone, monkeypatch
):
    """Late GET /settings and hint mutation replies never revert a newer list,
    saved offline settings, or a valid pick; fresh external removals and Undo
    still apply; reversed server execution order converges by store revision;
    and unversioned legacy service replies still drop older overlapping reads."""
    p = phone(hints=MIXED_SEED)
    p.inject(PROBE_FETCH)
    p.open()
    shows(p, MIXED_SEED)
    wait_settings(p, MIXED_SEED, count=2)

    # 1. Delayed GET after Add + fresh GET + chip pick, then offline reload & receipts.
    available = [*MIXED_SEED, "Shared"]
    arm(p, "/settings")
    p.store.add_hint("Shared", MIXED_SEED)
    older = held(p)
    assert older["body"]["hints"] == available
    open_hint_field(p, "Picked")
    key(p, "Enter")
    latest = [*available, "Picked"]
    wait_status(p, "Picked added")
    shows(p, latest)
    wait_settings(p, latest)
    pick(p, "Picked")
    release(p)
    assert (
        p.browser.evaluate(f"{control('Picked')}.getAttribute('aria-pressed')")
        == "true"
    )
    assert labels(p) == latest
    assert p.browser.evaluate(CACHE) == latest

    p.browser.wait_for("navigator.serviceWorker.controller !== null", what="sw control")
    p.proxy.stop()
    first = send_offline(p, "before reload", 1)
    p.browser.reload()
    shows(p, latest)
    assert not p.browser.evaluate(
        f"{SHOWN}.some((e) => e.getAttribute('aria-pressed') === 'true')"
    )
    pick(p, "Picked")
    both = send_offline(p, "after reload", 2)
    assert [entry for entry in both if entry[0] == first[0][0]] == first
    pick(p, "arc")
    queued = send_offline(p, "control", 3)
    p.proxy.start()
    p.browser.evaluate("window.dispatchEvent(new Event('online'))")
    items = p.wait_items(3)
    p.browser.wait_for(
        "import('/queue.js').then((q) => q.list()).then((es) => es.length === 0)",
        what="empty queue after reconnect",
    )
    by_id = {item.id: item for item in items}
    hints_by_body = {}
    for item_id, queued_hint in queued:
        [sent] = p.proxy.puts_to(item_id)
        item = by_id[item_id]
        assert sent["status"] == 201
        assert item.digest == "sha256:" + sent["sha256"]
        assert item.hint == queued_hint
        hints_by_body[item.body] = item.hint
    assert hints_by_body == {
        "before reload": "Picked",
        "after reload": "Picked",
        "control": "arc",
    }

    # 2. Fresh external removal clears selection and persists.
    p.browser.reload()
    shows(p, latest)
    pick(p, "Picked")
    p.store.remove_hint("Picked", MIXED_SEED)
    wait_settings(p, available)
    shows(p, available)
    assert not p.browser.evaluate(
        f"{SHOWN}.some((e) => e.getAttribute('aria-pressed') === 'true')"
    )
    assert p.browser.evaluate(CACHE) == available

    # 3. Normal Undo restores at its place; held older Undo Add cannot reinstate a newer Remove.
    p.press("Remove label Shared")
    shows(p, MIXED_SEED)
    p.press("Undo")
    shows(p, available)
    p.press("Remove label Shared")
    shows(p, MIXED_SEED)
    arm(p, "/hints/add")
    p.press("Undo")
    assert held(p)["body"]["hints"] == available
    shows(p, available)
    p.press("Remove label Shared")
    shows(p, MIXED_SEED)
    release(p)
    assert labels(p) == MIXED_SEED
    assert p.browser.evaluate(CACHE) == MIXED_SEED

    # 4. Reversed processing & delivery order: Alpha starts first, executes second (higher rev),
    # arrives first; Beta starts second, executes first (lower rev), arrives second and is dropped.
    alpha_entered = threading.Event()
    beta_committed = threading.Event()
    real_add = p.store.add_hint_snapshot

    def reversed_add(label, seed=(), at=None):
        if label == "Alpha":
            alpha_entered.set()
            assert beta_committed.wait(5)
            return real_add(label, seed, at)
        result = real_add(label, seed, at)
        if label == "Beta":
            beta_committed.set()
        return result

    monkeypatch.setattr(p.store, "add_hint_snapshot", reversed_add)
    open_hint_field(p, "Alpha")
    key(p, "Enter")
    assert alpha_entered.wait(5)
    key(p, "Escape")
    p.browser.wait_for(f"{FIELD}.hidden", what="field closed before Beta")
    arm(p, "/hints/add", match="Beta")
    open_hint_field(p, "Beta")
    key(p, "Enter")
    beta_reply = held(p)
    assert beta_reply["body"]["hints"] == [*MIXED_SEED, "Beta"]
    final_reversed = [*MIXED_SEED, "Beta", "Alpha"]
    shows(p, final_reversed)
    pick(p, "Alpha")
    release(p)
    assert labels(p) == final_reversed
    assert p.browser.evaluate(CACHE) == final_reversed
    assert (
        p.browser.evaluate(f"{control('Alpha')}.getAttribute('aria-pressed')") == "true"
    )
    monkeypatch.undo()

    # 5. Legacy service without hint revisions still drops an older overlapping GET
    # and converges cleanly through its bounded reconcile refresh.
    p.browser.evaluate("window.__probe.stripRevision = true")
    p.store.add_hint("Compat", MIXED_SEED)
    compat = [*final_reversed, "Compat"]
    shows(p, compat)
    wait_settings(p, compat)
    arm(p, "/settings")
    p.store.add_hint("Legacy", MIXED_SEED)
    legacy_held = held(p)
    assert "hints_revision" not in legacy_held["body"]
    assert legacy_held["body"]["hints"] == [*compat, "Legacy"]
    open_hint_field(p, "Modern")
    key(p, "Enter")
    after_legacy = [*compat, "Legacy", "Modern"]
    wait_status(p, "Modern added")
    shows(p, after_legacy)
    release(p)
    wait_settings(p, after_legacy)
    assert labels(p) == after_legacy
    assert p.browser.evaluate(CACHE) == after_legacy


def test_add_field_keeps_later_edits_and_equal_text_after_reopen(phone):
    """A successful Add clears and closes the native field only while that
    submission still owns the field occurrence and text. Later edits in the
    same field, reopened equal text, conflicts and Escape all behave cleanly."""
    p = phone(hints=MIXED_SEED)
    p.inject(PROBE_FETCH)
    p.open()
    shows(p, MIXED_SEED)
    wait_settings(p, MIXED_SEED, count=2)
    expected = list(MIXED_SEED)

    # Real 409 conflict keeps text and focus; Escape closes it.
    open_hint_field(p, "STRASSE")
    key(p, "Enter")
    wait_status(p, "Could not add the label:")
    assert p.browser.evaluate("window.__probe.replies.at(-1).status") == 409
    assert field_state(p) == [False, "STRASSE", True]
    assert p.store.hints(MIXED_SEED) == expected
    key(p, "Escape")
    p.browser.wait_for(f"{FIELD}.hidden", what="field closed after conflict")
    assert field_state(p) == [True, "", False]

    # Immediate Add closes and clears the field.
    open_hint_field(p, "Immediate")
    key(p, "Enter")
    wait_status(p, "Immediate added")
    expected.append("Immediate")
    shows(p, expected)
    p.browser.wait_for(f"{FIELD}.hidden", what="field closed after immediate Add")
    assert field_state(p) == [True, "", False]

    # Same-field later edit while Add is pending remains open, focused and submittable.
    arm(p, "/hints/add")
    open_hint_field(p, "First")
    key(p, "Enter")
    assert held(p)["status"] == 200
    expected.append("First")
    type_into(p, FIELD, " later")
    p.browser.wait_for(f"{FIELD}.value === 'First later'", what="same-field edit")
    release(p)
    wait_status(p, "First added")
    shows(p, expected)
    assert field_state(p) == [False, "First later", True]
    key(p, "Enter")
    wait_status(p, "First later added")
    expected.append("First later")
    shows(p, expected)
    p.browser.wait_for(f"{FIELD}.hidden", what="field closed after resubmit")

    # Escape + reopen with EQUAL text keeps the reopened occurrence open and usable.
    arm(p, "/hints/add")
    open_hint_field(p, "Equal")
    key(p, "Enter")
    assert held(p)["status"] == 200
    expected.append("Equal")
    key(p, "Escape")
    p.browser.wait_for(f"{FIELD}.hidden", what="field closed before equal reopen")
    open_hint_field(p, "Equal")
    release(p)
    wait_status(p, "Equal added")
    shows(p, expected)
    assert field_state(p) == [False, "Equal", True]
    type_into(p, FIELD, " 2")
    p.browser.wait_for(f"{FIELD}.value === 'Equal 2'", what="extended equal edit")
    key(p, "Enter")
    wait_status(p, "Equal 2 added")
    expected.append("Equal 2")
    shows(p, expected)
    p.browser.wait_for(f"{FIELD}.hidden", what="field closed after equal-text extend")

    # Escape without reopen leaves the field closed while keeping the committed label.
    arm(p, "/hints/add")
    open_hint_field(p, "Closed")
    key(p, "Enter")
    assert held(p)["status"] == 200
    expected.append("Closed")
    key(p, "Escape")
    p.browser.wait_for(f"{FIELD}.hidden", what="field closed before release")
    release(p)
    wait_status(p, "Closed added")
    shows(p, expected)
    assert field_state(p) == [True, "", False]
    assert p.store.hints(MIXED_SEED) == expected
