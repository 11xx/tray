"""The store's generation: a number that moves whenever an item file or the
hint list changes.

A watcher thread takes a fingerprint of the items directory and the hint
list, the name, inode, size and modification time of each item file and of
the hint list's file, and moves the generation when
the fingerprint differs from the last one. It takes one at once when poked,
as the service's own writes do, and once every period while anyone listens,
which catches what other processes write. Nobody listening costs nothing but
the pokes.
"""

import os
import threading
from contextlib import contextmanager

from .store import HINTS_FILE, ITEM_FILE

WATCH_PERIOD = 1.0


def fingerprint(store):
    """The items directory's item files, then the hint list's file, as
    (name, inode, size, modification time) tuples, the item files sorted;
    empty while there is no items directory."""
    try:
        entries = list(os.scandir(store.path("items")))
    except FileNotFoundError:
        return ()
    found = []
    for entry in entries:
        if not ITEM_FILE.fullmatch(entry.name):
            continue
        try:
            stat = entry.stat(follow_symlinks=False)
        except FileNotFoundError:
            continue
        found.append((entry.name, stat.st_ino, stat.st_size, stat.st_mtime_ns))
    found.sort()
    try:
        stat = os.stat(store.path(HINTS_FILE), follow_symlinks=False)
        found.append((HINTS_FILE, stat.st_ino, stat.st_size, stat.st_mtime_ns))
    except FileNotFoundError:
        pass
    return tuple(found)


class Changes:
    """The generation and its watcher. wait() blocks a listener until the
    generation moves; close() ends every wait and the watcher."""

    def __init__(self, store, period=WATCH_PERIOD, log=None):
        self.store = store
        self.period = period
        self.log = log
        self.generation = 1
        self.condition = threading.Condition()
        self.listeners = 0
        self.closed = False
        self.poked = threading.Event()
        self.thread = threading.Thread(
            target=self._run, name="tray-changes", daemon=True
        )
        self.started = False
        self.last = None

    def start(self):
        """Start the watcher, unless it has started or closed. A close()
        from another thread waits for a start under way, so it always finds
        the watcher either running or never to run."""
        with self.condition:
            if self.started or self.closed:
                return
            self.started = True
            self.last = self._fingerprint()
            self.thread.start()

    def poke(self):
        """Look again now: something may have written to the store."""
        self.poked.set()

    def close(self):
        with self.condition:
            self.closed = True
            self.condition.notify_all()
            started = self.started
        self.poked.set()
        if started:
            self.thread.join()

    @contextmanager
    def listening(self):
        """Hold the watcher's period while a listener is connected; it looks
        once at the start, so the first answer is current."""
        with self.condition:
            self.listeners += 1
        self.poke()
        try:
            yield
        finally:
            with self.condition:
                self.listeners -= 1

    def wait(self, seen, timeout):
        """The generation once it differs from SEEN, or SEEN after TIMEOUT
        seconds; None once closed."""
        with self.condition:
            self.condition.wait_for(
                lambda: self.closed or self.generation != seen, timeout
            )
            return None if self.closed else self.generation

    def _fingerprint(self):
        try:
            return fingerprint(self.store)
        except (OSError, ValueError) as error:
            if self.log:
                self.log(f"watching the items failed: {error}")
            return self.last

    def _run(self):
        while True:
            with self.condition:
                period = self.period if self.listeners else None
            self.poked.wait(period)
            self.poked.clear()
            if self.closed:
                return
            current = self._fingerprint()
            if current != self.last:
                self.last = current
                with self.condition:
                    self.generation += 1
                    self.condition.notify_all()
