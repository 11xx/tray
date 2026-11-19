"""Inject process exits, delayed execution or malformed protocol output."""

import os
import sys
import time
from pathlib import Path

operation, audio, *options = sys.argv[1:]
assert operation == "run" and Path(audio).is_file()
assert options == ["--setup", "notes", "--caller-tag", "tray", "--json"]
if count_path := os.environ.get("STUB_COUNT"):
    with open(count_path, "a") as count:
        count.write(audio + "\n")
time.sleep(float(os.environ.get("STUB_SLEEP", "0")))
code = int(os.environ.get("STUB_EXIT", "0"))
if code:
    print(f"stub: failing with exit {code}", file=sys.stderr)
if "STUB_STDOUT" in os.environ:
    print(os.environ["STUB_STDOUT"])
sys.exit(code)
