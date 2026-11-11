#!/usr/bin/env python3
"""Which gates a change's paths can affect.

Arc runs this as each gate's selector: it reads an arc-gate-delta/1 object on
standard input, the paths that differ from a tree the gate already passed on,
and prints an arc-gate-selection/1 answer naming the gates those paths can
affect. A gate the answer leaves out keeps its earlier pass.

A path no rule names affects every gate, so a new kind of file is gated in
full until a rule says what it can break.
"""

import json
import sys
from fnmatch import fnmatchcase

# The first rule whose pattern matches a path decides the gates it affects.
# `*` crosses directories.
RULES = (
    # Read by people only.
    ("README.md", ()),
    ("CHANGELOG.md", ()),
    (".arc/*", ()),
    # Emacs. The unit tests read tray.el's Version header.
    ("emacs/tray.el", ("emacs", "test")),
    ("emacs/*", ("emacs",)),
    ("tests/emacs/*", ("emacs",)),
    # The phone app: its page, the module built from phone/, and their tests.
    ("src/tray/phone/*", ("phone", "test")),
    ("phone/*", ("phone",)),
    ("tests/phone/*.py", ("phone", "lint")),
    ("tests/phone/*", ("phone",)),
    ("tests/screen_build.py", ("phone", "lint")),
    # The guide and the units ship in the package and are read by the CLI.
    ("src/tray/guide.md", ("test",)),
    ("src/tray/units/*", ("test",)),
    # The service and the store, which the browser tests run for real.
    ("src/*.py", ("test", "phone", "lint")),
    ("hatch_build.py", ("test", "lint")),
    ("tests/conftest.py", ("test", "phone", "lint")),
    ("tests/*.py", ("test", "lint")),
    ("tests/fixtures/*", ("test",)),
    ("scripts/*.py", ("test", "lint")),
)


def affected(paths, gates):
    """The gates among `gates` that a change to `paths` can affect, in the
    order given."""
    found = set()
    for path in paths:
        for pattern, names in RULES:
            if fnmatchcase(path, pattern):
                found.update(names)
                break
        else:
            return list(gates)
    return [gate for gate in gates if gate in found]


def answer(request):
    try:
        if request["schema"] != "arc-gate-delta/1":
            raise ValueError(request["schema"])
        paths, gates = request["paths"], request["gates"]
        if not all(isinstance(item, str) for item in (*paths, *gates)):
            raise TypeError("paths and gates are strings")
    except (KeyError, TypeError, ValueError):
        return {"schema": "arc-gate-selection/1", "complete": False, "gates": []}
    return {
        "schema": "arc-gate-selection/1",
        "complete": True,
        "request": request,
        "gates": affected(paths, gates),
    }


def main():
    try:
        request = json.load(sys.stdin)
    except ValueError:
        request = None
    json.dump(answer(request), sys.stdout)


if __name__ == "__main__":
    main()
