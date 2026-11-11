"""The client gate as the phone app meets it: the page and its service
worker name their build in Tray-Client, and a page the service refuses as
too old says it must update, goes on uploading, and takes the new build as
soon as it is ready, keeping its draft and its queue, never cutting off a
recording."""

import json

import pytest
from conftest import control, mirrored_text
from test_composer import queue_empty, type_note
from test_discard import open_row
from test_labels import add
from test_update import (
    NEW,
    OLD,
    QUIET,
    deploy,
    loads,
    opened_on,
    running,
)

NEEDED = "Update needed. This version is out of date"
TEXT = "document.getElementById('text')"


def says(p, text, timeout=20):
    p.browser.wait_for(
        f"{mirrored_text()}.includes({json.dumps(text)})",
        timeout=timeout,
        what=f"the notice {text!r}",
    )


def route(asked):
    """The route a request asked for: its method and its path, any ID or
    digest and the query left out."""
    path = asked["path"].split("?")[0]
    parts = path.split("/")
    if parts[1] in ("items", "blobs") and len(parts) > 2:
        parts[2] = "*"
    return asked["method"], "/".join(parts)


def refuse(p):
    """Raises min_client past the page's build, and moves the store, so the
    page asks the service again and is refused."""
    p.server.min_client = NEW
    p.note("written as min_client is raised")
    says(p, NEEDED)


def test_the_page_and_its_worker_name_their_build_on_every_api_request(phone):
    """Each request the page makes of the service's routes, reading the
    list, a note, the settings, adding a label and discarding a note, and
    each of its uploads, HEAD and PUT of a blob and PUT of a note, names the
    build the page runs in Tray-Client; so does a note the service worker
    uploads through Background Sync. Rejects a page whose requests the gate
    cannot tell from a script's, which it would never refuse."""
    p = phone()
    opened_on(p, OLD)
    p.record(0.5)
    type_note(p, "named on every request")
    p.press("Send")
    p.wait_items(2)
    queue_empty(p)
    open_row(p, "named on every request")
    p.press("Discard this note")
    p.browser.wait_for("!!" + control("Undo"), what="the discard's receipt")
    add(p, "garden")
    p.browser.wait_for(f"!!{control('garden')}", what="the label added")
    api = [
        a
        for a in p.proxy.asked
        if route(a)[1].split("/")[1] in API and route(a) != ("GET", "/blobs/*")
    ]
    assert {route(a) for a in api} >= ROUTES
    assert {a["client"] for a in api} == {OLD}
    p.browser.evaluate(
        """Promise.all([import('/queue.js'), import('/id.js')]).then(async ([q, id]) => {
             const created = new Date();
             await q.addText({id: id.mintId(created), text: 'sent by the worker', hint: null,
                              created: created.toISOString()});
             const registration = await navigator.serviceWorker.ready;
             await registration.sync.register('tray-upload');
           })"""
    )
    p.wait_items(3)
    synced = [
        a
        for a in p.proxy.asked
        if a["method"] == "PUT" and (a["referer"] or "").endswith("/sw.js")
    ]
    assert synced
    assert {a["client"] for a in synced} == {OLD}


API = {"items", "blobs", "settings", "hints"}
ROUTES = {
    ("GET", "/settings"),
    ("GET", "/items"),
    ("GET", "/items/*"),
    ("POST", "/items/*/discard"),
    ("POST", "/hints/add"),
    ("HEAD", "/blobs/*"),
    ("PUT", "/blobs/*"),
    ("PUT", "/items/*"),
}


@pytest.mark.long
def test_a_refused_page_uploads_and_takes_the_new_build_at_once(phone):
    """A page the service refuses says it must update and offers Update,
    while a note sent then still reaches the service; once the new build is
    ready the page reloads into it at once, though the note field has the
    focus, and the draft typed and a capture still queued are there after
    the reload, the capture uploading. Rejects a refused page that waits
    for a quiet moment, stops uploading, or loses what it holds."""
    p = phone()
    opened_on(p, OLD)
    refuse(p)
    assert p.browser.evaluate(f"!!{control('Update')}")
    refused = [a for a in p.proxy.asked if a["status"] == 426]
    assert {route(a) for a in refused} >= {("GET", "/items"), ("GET", "/settings")}
    type_note(p, "sent while refused")
    p.press("Send")
    p.wait_items(2)
    queue_empty(p)
    p.proxy.fail_puts = True
    type_note(p, "queued while refused")
    p.press("Send")
    p.browser.wait_for(
        "import('/queue.js').then((q) => q.list())"
        ".then((es) => es.some((e) => e.error))",
        what="the capture to wait on the phone",
    )
    p.proxy.fail_puts = False
    type_note(p, "kept through the update")
    p.browser.evaluate(f"{TEXT}.focus()")
    deploy(p, NEW)
    p.note("written as the service is deployed")
    running(p, NEW, timeout=QUIET + 10)
    assert loads(p) == 2
    assert p.browser.evaluate(f"{TEXT}.value") == "kept through the update"
    queue_empty(p)
    texts = {p.store.first_line(item) for item in p.items()}
    assert {"sent while refused", "queued while refused"} <= texts
