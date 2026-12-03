"""The hint labels on the phone: Add opens a field in the row that adds one at
its end, a label held past a tap is removed with Undo, and a note keeps the
hint it was made with, in a headless browser against the real service."""

import json
import subprocess
import threading
from pathlib import Path

from conftest import control

SEED = ["arc", "karst", "garden"]
APP_JS = Path(__file__).parents[2] / "src" / "tray" / "phone" / "app.js"
FIELD = "document.getElementById('hint')"
SHOWN = "[...document.querySelectorAll('#tree .scrolls > button[aria-pressed]')]"
CACHE = "JSON.parse(localStorage.getItem('tray.settings'))?.hints"
FRAME = "new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))"

PROBE_FETCH = """
(() => {
  const realFetch = window.fetch.bind(window);
  window.__probe = {
    replies: [],
    arm: null,
    held: {},
    stripVersion: false,
    failNextSettings: false,
    settingsCount: 0,
  };
  window.fetch = async (url, options) => {
    const probe = window.__probe;
    const path = new URL(typeof url === "string" ? url : url.url, location.href).pathname;
    if (path !== "/settings" && !path.startsWith("/hints/")) {
      return realFetch(url, options);
    }
    if (path === "/settings") probe.settingsCount += 1;
    if (path === "/settings" && probe.failNextSettings) {
      probe.failNextSettings = false;
      const body = {error: "injected failure"};
      probe.replies.push({path, status: 503, body, delivered: true});
      return new Response(JSON.stringify(body), {
        status: 503,
        headers: {"Content-Type": "application/json", "Cache-Control": "no-store"},
      });
    }
    const reqText = typeof options?.body === "string" ? options.body : "";
    const hold =
      probe.arm !== null &&
      probe.arm.path === path &&
      (!probe.arm.match || reqText.includes(probe.arm.match))
        ? probe.arm.key
        : null;
    if (hold) probe.arm = null;
    let response = await realFetch(url, options);
    let body = await response.clone().json();
    if (probe.stripVersion && response.ok && body && typeof body === "object") {
      const {hints_revision, hints_timeline, revision, timeline, ...legacy} = body;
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
        const deadline = setTimeout(() => reject(Error("probe hold exceeded 6s")), 6000);
        probe.held[hold] = {reply, release() { clearTimeout(deadline); resolve(); }};
      });
      delete probe.held[hold];
    }
    reply.delivered = true;
    return response;
  };
})();
"""

NODE_RECONCILE_TRACE = r"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

const src = fs.readFileSync(process.argv[1], "utf8");
const start = src.indexOf("// Settings\n");
const end = src.indexOf("// Hint labels\n");
assert(start >= 0 && end > start, "Settings section not found in app.js");
const snippet = src.slice(start, end);

function harness(initial = ["General", "Straße"]) {
  const storage = {};
  const queued = [];
  let calls = 0;
  let scheduled = null;
  const app = {settings: {hints: [...initial]}, hint: null};
  const ctx = {
    FALLBACK_SETTINGS: {
      bitrate: 16000, hints: [], undo_seconds: 5, discard_hold_ms: 2000,
      version: "", instance_label: "",
    },
    SETTINGS_KEY: "tray.settings",
    app,
    localStorage: {
      setItem(k, v) { storage[k] = v; },
      getItem(k) { return storage[k] ?? null; },
    },
    AbortSignal: {timeout: () => undefined},
    render() {},
    renderRecent() {},
    SETTLE: 150,
    setTimeout(callback) {
      assert.strictEqual(scheduled, null);
      scheduled = callback;
      return 1;
    },
    ask(path) {
      assert.strictEqual(path, "/settings");
      calls += 1;
      const next = queued.shift();
      assert(next, "unexpected /settings call #" + calls);
      return next();
    },
  };
  vm.runInNewContext(
    snippet + "\nthis.__api = {changed, startHintRequest, finishHintRequest, acceptHintSnapshot, clearSettling: () => { settling = null; }, getState: () => ({hintTimeline, hintRevision})};",
    ctx,
  );
  return {
    app,
    api: ctx.__api,
    cache: () => JSON.parse(storage["tray.settings"]).hints,
    calls: () => calls,
    clearScheduled() {
      scheduled = null;
      ctx.__api.clearSettling();
    },
    runScheduled() {
      const callback = scheduled;
      scheduled = null;
      callback();
    },
    queueOk: (body) => queued.push(async () => ({
      ok: true, async json() { return {bitrate: 16000, version: "v1", ...body}; },
    })),
    queueFail: () => queued.push(async () => { throw new Error("offline"); }),
  };
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 10));

(async () => {
  // 1. Unversioned reversed start/commit: confirm succeeds -> keeps pick & cache.
  {
    const h = harness();
    const init = h.api.startHintRequest();
    h.api.acceptHintSnapshot(["General", "Straße"], null, null, init);
    h.api.finishHintRequest(init);
    const post = h.api.startHintRequest({mutation: true});
    const get = h.api.startHintRequest();
    h.api.acceptHintSnapshot(["General", "Straße", "Picked"], null, null, post);
    h.api.finishHintRequest(post);
    h.app.hint = "Picked";
    h.queueOk({hints: ["General", "Straße", "Picked"]});
    h.api.acceptHintSnapshot(["General", "Straße"], null, null, get);
    assert.strictEqual(h.app.hint, "Picked");
    assert.deepStrictEqual(h.cache(), ["General", "Straße", "Picked"]);
    h.api.finishHintRequest(get);
    await settle();
    assert.strictEqual(h.calls(), 1);
    assert.strictEqual(h.app.hint, "Picked");
    assert.deepStrictEqual(h.cache(), ["General", "Straße", "Picked"]);
  }

  // 2. Unversioned reversed start/commit: confirm fails -> keeps pick & cache, bounded.
  {
    const h = harness();
    const init = h.api.startHintRequest();
    h.api.acceptHintSnapshot(["General", "Straße"], null, null, init);
    h.api.finishHintRequest(init);
    const post = h.api.startHintRequest({mutation: true});
    const get = h.api.startHintRequest();
    h.api.acceptHintSnapshot(["General", "Straße", "Picked"], null, null, post);
    h.api.finishHintRequest(post);
    h.app.hint = "Picked";
    h.queueFail();
    h.api.acceptHintSnapshot(["General", "Straße"], null, null, get);
    h.api.finishHintRequest(get);
    await settle();
    assert.strictEqual(h.calls(), 1);
    assert.strictEqual(h.app.hint, "Picked");
    assert.deepStrictEqual(h.cache(), ["General", "Straße", "Picked"]);
  }

  // 3. Unversioned reversed overlap: genuine removal confirmed -> clears pick & cache.
  {
    const h = harness();
    const init = h.api.startHintRequest();
    h.api.acceptHintSnapshot(["General", "Straße"], null, null, init);
    h.api.finishHintRequest(init);
    const post = h.api.startHintRequest({mutation: true});
    const get = h.api.startHintRequest();
    h.api.acceptHintSnapshot(["General", "Straße", "Picked"], null, null, post);
    h.api.finishHintRequest(post);
    h.app.hint = "Picked";
    h.queueOk({hints: ["General", "Straße"]});
    h.api.acceptHintSnapshot(["General", "Straße"], null, null, get);
    assert.strictEqual(h.app.hint, "Picked");
    h.api.finishHintRequest(get);
    await settle();
    assert.strictEqual(h.calls(), 1);
    assert.strictEqual(h.app.hint, null);
    assert.deepStrictEqual(h.cache(), ["General", "Straße"]);
  }

  // 4 & 5. Mixed legacy writer: both delivery orders (T1 rev3 then legacy, and reverse).
  for (const legacyFirst of [false, true]) {
    const h = harness();
    const init = h.api.startHintRequest();
    h.api.acceptHintSnapshot(["One", "Two"], "aaaa000000000001", 2, init);
    h.api.finishHintRequest(init);
    h.app.hint = "Two";
    const gOld = h.api.startHintRequest();
    const gLegacy = h.api.startHintRequest();
    h.queueOk({hints: ["One", "Old"]});
    if (legacyFirst) {
      h.api.acceptHintSnapshot(["One", "Old"], null, null, gLegacy);
      h.api.finishHintRequest(gLegacy);
      h.api.acceptHintSnapshot(["One", "Two", "Old"], "aaaa000000000001", 3, gOld);
      h.api.finishHintRequest(gOld);
    } else {
      h.api.acceptHintSnapshot(["One", "Two", "Old"], "aaaa000000000001", 3, gOld);
      h.api.finishHintRequest(gOld);
      h.api.acceptHintSnapshot(["One", "Old"], null, null, gLegacy);
      h.api.finishHintRequest(gLegacy);
    }
    await settle();
    assert.strictEqual(h.calls(), 1);
    assert.strictEqual(h.app.hint, null);
    assert.deepStrictEqual(h.cache(), ["One", "Old"]);
  }

  // 6. Newer versioned edit (T2 rev1) during recovery converges cleanly.
  {
    const h = harness();
    const init = h.api.startHintRequest();
    h.api.acceptHintSnapshot(["One", "Two"], "aaaa000000000001", 2, init);
    h.api.finishHintRequest(init);
    h.app.hint = "Two";
    const rec = h.api.startHintRequest({reconcile: true});
    const newer = h.api.startHintRequest();
    h.api.acceptHintSnapshot(["One", "Old", "After"], "bbbb000000000002", 1, newer);
    h.api.finishHintRequest(newer);
    h.queueOk({
      hints: ["One", "Old", "After"],
      hints_revision: 1,
      hints_timeline: "bbbb000000000002",
    });
    h.api.acceptHintSnapshot(["One", "Old"], null, null, rec);
    h.api.finishHintRequest(rec);
    await settle();
    assert.strictEqual(h.calls(), 1);
    assert.strictEqual(h.app.hint, null);
    assert.deepStrictEqual(h.cache(), ["One", "Old", "After"]);
    assert.strictEqual(h.api.getState().hintTimeline, "bbbb000000000002");
    assert.strictEqual(h.api.getState().hintRevision, 1);
  }

  // 7. Store reset to seed (rev 0, no timeline) while overlapping reconciles cleanly.
  {
    const h = harness();
    const init = h.api.startHintRequest();
    h.api.acceptHintSnapshot(["General", "Straße", "Extra"], "aaaa000000000001", 3, init);
    h.api.finishHintRequest(init);
    h.app.hint = "Extra";
    const g1 = h.api.startHintRequest();
    const g2 = h.api.startHintRequest();
    h.api.acceptHintSnapshot(["General", "Straße", "Extra"], "aaaa000000000001", 3, g1);
    h.api.finishHintRequest(g1);
    h.queueOk({hints: ["General", "Straße"], hints_revision: 0});
    h.api.acceptHintSnapshot(["General", "Straße"], null, 0, g2);
    h.api.finishHintRequest(g2);
    await settle();
    assert.strictEqual(h.calls(), 1);
    assert.strictEqual(h.app.hint, null);
    assert.deepStrictEqual(h.cache(), ["General", "Straße"]);
    assert.strictEqual(h.api.getState().hintTimeline, null);
    assert.strictEqual(h.api.getState().hintRevision, 0);
  }

  // A legacy writer restores the pick while a versioned removal reply is in flight.
  for (const legacyFirst of [true, false]) {
    for (const confirmed of [["One", "Restored"], ["One"], null]) {
      const h = harness();
      const current = ["One", "Restored"];
      const timeline = "aaaa000000000001";
      const init = h.api.startHintRequest();
      h.api.acceptHintSnapshot(current, timeline, 2, init);
      h.api.finishHintRequest(init);
      h.app.hint = "Restored";
      const removal = [["One"], timeline, 3, h.api.startHintRequest()];
      const restoration = [current, null, null, h.api.startHintRequest()];
      if (confirmed) h.queueOk({hints: confirmed});
      else h.queueFail();
      for (const reply of legacyFirst ? [restoration, removal] : [removal, restoration]) {
        h.api.acceptHintSnapshot(...reply);
        assert.strictEqual(h.app.hint, "Restored");
        assert.deepStrictEqual(h.cache(), current);
        h.api.finishHintRequest(reply[3]);
      }
      await settle();
      assert.strictEqual(h.calls(), 1);
      assert.strictEqual(h.app.hint, confirmed?.length === 1 ? null : "Restored");
      assert.deepStrictEqual(h.cache(), confirmed ?? current);
    }
  }

  // An announced change precedes its coalesced GET. A pick made during that
  // interval survives an earlier response until the scheduled read settles.
  for (const [pick, current] of [
    ["Restored", ["One", "Restored"]],
    ["Restored", ["One"]],
    ["Restored", null],
    [null, ["One", "Restored"]],
  ]) {
    const h = harness();
    const timeline = "aaaa000000000001";
    const initial = ["One", "Restored"];
    const init = h.api.startHintRequest();
    h.api.acceptHintSnapshot(initial, timeline, 2, init);
    h.api.finishHintRequest(init);
    const old = h.api.startHintRequest();
    h.api.changed();
    h.api.changed();
    h.app.hint = pick;
    h.api.acceptHintSnapshot(["One"], timeline, 3, old);
    h.api.finishHintRequest(old);
    assert.strictEqual(h.calls(), 0);
    assert.strictEqual(h.app.hint, pick);
    assert.deepStrictEqual(h.cache(), initial);
    if (current) h.queueOk({hints: current});
    else h.queueFail();
    h.runScheduled();
    await settle();
    assert.strictEqual(h.calls(), 1);
    assert.strictEqual(h.app.hint, current?.length === 1 ? null : pick);
    assert.deepStrictEqual(h.cache(), current ?? initial);
  }

  // Pre-event Add (versioned or legacy) must not expose a removed label before
  // a post-event read confirms it, even when that post-event read fails.
  for (const [tl, rev, nextBody] of [
    ["aaaa000000000001", 2, {hints: ["One"], hints_timeline: "aaaa000000000001", hints_revision: 3}],
    [null, null, {hints: ["One"]}],
    [null, null, null],
  ]) {
    const h = harness();
    const init = h.api.startHintRequest();
    h.api.acceptHintSnapshot(["One"], tl, tl ? 1 : null, init);
    h.api.finishHintRequest(init);
    const post = h.api.startHintRequest({mutation: true});
    const oldGet = h.api.startHintRequest();
    h.api.changed();
    assert.strictEqual(h.api.acceptHintSnapshot(["One", "Ghost"], tl, rev, post), false);
    h.api.finishHintRequest(post);
    assert.deepStrictEqual(h.cache(), ["One"]);
    assert.strictEqual(h.calls(), 0);
    assert.strictEqual(h.api.acceptHintSnapshot(["One", "Ghost"], tl, rev, oldGet), false);
    h.api.finishHintRequest(oldGet);
    if (nextBody) h.queueOk(nextBody);
    else h.queueFail();
    h.runScheduled();
    await settle();
    assert.strictEqual(h.calls(), 1);
    assert.deepStrictEqual(h.cache(), ["One"]);
  }

  // Inverse case: a mutation started before a store notice commits after the
  // post-event GET read the old list. Both arrival orders converge to the new
  // label once settled, for both versioned and unversioned services.
  for (const versioned of [true, false]) {
    for (const postFirst of [true, false]) {
      const h = harness();
      const tl = versioned ? "aaaa000000000001" : null;
      const init = h.api.startHintRequest();
      h.api.acceptHintSnapshot(["One"], tl, versioned ? 1 : null, init);
      h.api.finishHintRequest(init);
      const post = h.api.startHintRequest({mutation: true});
      h.api.changed();
      const afterNotice = h.api.startHintRequest();
      // Clear scheduled handle as if the timer had already started afterNotice.
      h.clearScheduled();
      h.queueOk(
        versioned
          ? {hints: ["One", "Added"], hints_timeline: tl, hints_revision: 2}
          : {hints: ["One", "Added"]},
      );
      if (postFirst) {
        assert.strictEqual(
          h.api.acceptHintSnapshot(["One", "Added"], tl, versioned ? 2 : null, post),
          false,
        );
        h.api.finishHintRequest(post);
        assert.deepStrictEqual(h.cache(), ["One"]);
        h.api.acceptHintSnapshot(["One"], tl, versioned ? 1 : null, afterNotice);
        h.api.finishHintRequest(afterNotice);
      } else {
        h.api.acceptHintSnapshot(["One"], tl, versioned ? 1 : null, afterNotice);
        h.api.finishHintRequest(afterNotice);
        assert.strictEqual(
          h.api.acceptHintSnapshot(["One", "Added"], tl, versioned ? 2 : null, post),
          false,
        );
        h.api.finishHintRequest(post);
      }
      await settle();
      assert.strictEqual(h.calls(), 1);
      assert.deepStrictEqual(h.cache(), ["One", "Added"]);
    }
  }

  // An already-invalidated reader does not block an authoritative post-event
  // removal (versioned or legacy) and triggers zero redundant fetches.
  for (const [nextTl, nextRev] of [
    ["aaaa000000000001", 3],
    [null, null],
  ]) {
    const h = harness();
    const tl = "aaaa000000000001";
    const init = h.api.startHintRequest();
    h.api.acceptHintSnapshot(["One", "Target"], tl, 1, init);
    h.api.finishHintRequest(init);
    h.app.hint = "Target";
    const older = h.api.startHintRequest();
    h.api.changed();
    h.clearScheduled();
    const newest = h.api.startHintRequest();
    assert.strictEqual(
      h.api.acceptHintSnapshot(["One", "Another"], nextTl, nextRev, newest),
      true,
    );
    h.api.finishHintRequest(newest);
    assert.strictEqual(h.app.hint, null);
    assert.deepStrictEqual(h.cache(), ["One", "Another"]);
    assert.strictEqual(
      h.api.acceptHintSnapshot(["One", "Target", "Another"], tl, 2, older),
      false,
    );
    h.api.finishHintRequest(older);
    await settle();
    assert.strictEqual(h.calls(), 0);
    assert.strictEqual(h.app.hint, null);
    assert.deepStrictEqual(h.cache(), ["One", "Another"]);
  }

  // A live in-flight mutation still counts as overlap for a post-event GET
  // removing the current pick, deferring clearance until settled confirmation.
  {
    const h = harness();
    const tl = "aaaa000000000001";
    const init = h.api.startHintRequest();
    h.api.acceptHintSnapshot(["One", "Target"], tl, 1, init);
    h.api.finishHintRequest(init);
    h.app.hint = "Target";
    const liveMutation = h.api.startHintRequest({mutation: true});
    h.api.changed();
    h.clearScheduled();
    const postEventGet = h.api.startHintRequest();
    assert.strictEqual(
      h.api.acceptHintSnapshot(["One"], tl, 2, postEventGet),
      false,
    );
    h.api.finishHintRequest(postEventGet);
    assert.strictEqual(h.app.hint, "Target");
    assert.deepStrictEqual(h.cache(), ["One", "Target"]);
    h.queueOk({hints: ["One", "Target"], hints_timeline: tl, hints_revision: 3});
    assert.strictEqual(
      h.api.acceptHintSnapshot(["One", "Target"], tl, 3, liveMutation),
      false,
    );
    h.api.finishHintRequest(liveMutation);
    await settle();
    assert.strictEqual(h.calls(), 1);
    assert.strictEqual(h.app.hint, "Target");
    assert.deepStrictEqual(h.cache(), ["One", "Target"]);
  }

  // Same-timeline stale reply (read or pre-event mutation) drops with zero fetches.
  {
    const h = harness();
    const init = h.api.startHintRequest();
    h.api.acceptHintSnapshot(["General", "Straße"], null, 0, init);
    h.api.finishHintRequest(init);
    const g1 = h.api.startHintRequest();
    const p1 = h.api.startHintRequest({mutation: true});
    h.api.acceptHintSnapshot(["General", "Straße", "Picked"], "aaaa000000000001", 2, p1);
    h.api.finishHintRequest(p1);
    h.app.hint = "Picked";
    h.api.acceptHintSnapshot(["General", "Straße"], "aaaa000000000001", 1, g1);
    h.api.finishHintRequest(g1);
    const oldPost = h.api.startHintRequest({mutation: true});
    h.api.changed();
    h.clearScheduled();
    h.api.acceptHintSnapshot(["General", "Straße", "Picked"], "aaaa000000000001", 2, oldPost);
    h.api.finishHintRequest(oldPost);
    await settle();
    assert.strictEqual(h.calls(), 0);
    assert.strictEqual(h.app.hint, "Picked");
    assert.deepStrictEqual(h.cache(), ["General", "Straße", "Picked"]);
  }
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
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


def arm(p, path, name="one", match=None):
    p.browser.evaluate(
        f"window.__probe.arm = {json.dumps({'path': path, 'key': name, 'match': match})}"
    )


def held(p, name="one"):
    return p.browser.wait_for(
        f"window.__probe.held[{json.dumps(name)}]?.reply",
        what=f"held hint reply {name}",
    )


def release(p, name="one"):
    p.browser.evaluate(f"window.__probe.held[{json.dumps(name)}].release()")
    p.browser.wait_for(
        f"!window.__probe.held[{json.dumps(name)}]",
        what=f"released hint reply {name}",
    )
    p.browser.evaluate(FRAME)


def wait_status(p, prefix):
    p.browser.wait_for(
        f"document.querySelector('#status').textContent.startsWith({json.dumps(prefix)})",
        what=f"status starting with {prefix!r}",
    )


def test_hint_reconciliation_handles_legacy_writers_resets_and_unversioned_order(node):
    """The phone's hint snapshot reconciliation keeps valid selections and
    offline settings across overlapping unversioned or stale replies, honors
    genuine removals once settled (including legacy writers, resets and newer
    edits during recovery), and drops same-timeline stale replies without
    extra fetches."""
    subprocess.run(
        [node, "-e", NODE_RECONCILE_TRACE, str(APP_JS)],
        check=True,
    )


def test_add_opens_a_field_that_adds_a_label_at_the_rows_end(phone, monkeypatch):
    """Add, at the row's start, opens a focused field in its place; Enter
    adds the label typed, its whitespace collapsed, at the row's end, in the
    service's list, and closes the field. Picking a label leaves the row's
    order as it is. Then, on the same live page, overlapping legacy hints.json
    removals reconcile and clear the removed pick, reversed unversioned
    start/commit order converges without letting an invalidated GET clear the
    pick, and an equal-text reopen keeps the native Add field open and
    submittable."""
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
    p.browser.wait_for(
        f"{control('mahaf')}.getAttribute('aria-pressed') === 'true'",
        what="mahaf picked",
    )

    # Instrument fetch on the live page for overlapping order & field-occurrence checks.
    p.browser.evaluate(PROBE_FETCH)

    # 1. Overlapping legacy hints.json removal reconciles and clears the removed pick
    #    even when the older versioned GET lands first.
    arm(p, "/settings", "ver_old")
    p.store.add_hint("old", SEED)
    with_old = [*SEED, "mahaf", "old"]
    assert held(p, "ver_old")["body"]["hints"] == with_old
    arm(p, "/settings", "leg_new")
    after_legacy_rm = [*SEED, "old"]
    with p.store.locked():
        p.store.write(
            p.store.path("hints.json"),
            json.dumps(
                {"schema": "tray-hints/1", "hints": after_legacy_rm},
                ensure_ascii=False,
            ).encode("utf-8"),
        )
    leg_reply = held(p, "leg_new")
    assert "hints_revision" not in leg_reply["body"]
    release(p, "ver_old")
    assert labels(p) == [*SEED, "mahaf"]
    assert p.browser.evaluate(CACHE) == [*SEED, "mahaf"]
    assert (
        p.browser.evaluate(f"{control('mahaf')}.getAttribute('aria-pressed')") == "true"
    )
    release(p, "leg_new")
    shows(p, after_legacy_rm)
    assert not p.browser.evaluate(
        f"{SHOWN}.some((e) => e.getAttribute('aria-pressed') === 'true')"
    )
    assert p.browser.evaluate(CACHE) == after_legacy_rm

    # 2. Unversioned service with reversed start/commit order converges to the
    #    committed label via the post-event read and ignores the invalidated GET.
    p.browser.evaluate("window.__probe.stripVersion = true")
    post_entered = threading.Event()
    get_done = threading.Event()
    real_add = p.store.add_hint_snapshot
    real_settings = p.server.settings

    def delayed_add(label, seed=(), at=None):
        if label == "LegacyPick":
            post_entered.set()
            assert get_done.wait(5)
        return real_add(label, seed, at)

    def tracked_settings():
        ans = real_settings()
        if (
            post_entered.is_set()
            and not get_done.is_set()
            and ans["hints"] == after_legacy_rm
        ):
            get_done.set()
        return ans

    monkeypatch.setattr(p.store, "add_hint_snapshot", delayed_add)
    monkeypatch.setattr(p.server, "settings", tracked_settings)

    open_hint_field(p, "LegacyPick")
    key(p, "Enter")
    assert post_entered.wait(5)
    arm(p, "/settings", "stale_unver")
    p.store.create(
        {
            "schema": "tray-note/2",
            "created": "2026-12-02T22:00:00Z",
            "source": "phone",
            "device": "0" * 32,
            "hint": None,
            "text": "sse poke",
            "parts": [],
        },
        id="20261202T220000Z-aaaa",
    )
    assert held(p, "stale_unver")["body"]["hints"] == after_legacy_rm
    with_legacy_pick = [*after_legacy_rm, "LegacyPick"]
    wait_status(p, "LegacyPick added")
    shows(p, with_legacy_pick)
    pick(p, "LegacyPick")
    before_release = p.browser.evaluate("window.__probe.settingsCount")
    p.browser.evaluate("window.__probe.failNextSettings = true")
    release(p, "stale_unver")
    assert p.browser.evaluate("window.__probe.settingsCount") == before_release
    assert (
        p.browser.evaluate(f"{control('LegacyPick')}.getAttribute('aria-pressed')")
        == "true"
    )
    assert (
        labels(p) == with_legacy_pick and p.browser.evaluate(CACHE) == with_legacy_pick
    )
    p.browser.evaluate("window.__probe.failNextSettings = false")
    monkeypatch.undo()
    p.browser.evaluate("window.__probe.stripVersion = false")

    # 3. Equal-text reopen keeps the reopened field open, focused and submittable.
    arm(p, "/hints/add", "equal_add")
    open_hint_field(p, "Equal")
    key(p, "Enter")
    assert held(p, "equal_add")["status"] == 200
    key(p, "Escape")
    p.browser.wait_for(f"{FIELD}.hidden", what="field closed before equal reopen")
    open_hint_field(p, "Equal")
    release(p, "equal_add")
    wait_status(p, "Equal added")
    assert field_state(p) == [False, "Equal", True]
    type_into(p, FIELD, " 2")
    p.browser.wait_for(f"{FIELD}.value === 'Equal 2'", what="extended equal edit")
    key(p, "Enter")
    wait_status(p, "Equal 2 added")
    shows(p, [*with_legacy_pick, "Equal", "Equal 2"])
    p.browser.wait_for(f"{FIELD}.hidden", what="field closed after resubmit")
