"""Executable stand-in for the structured ai-transcribe notes entry point."""

import json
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
status = {
    0: "succeeded",
    1: "failed",
    2: "refused",
    3: "partial",
    4: "unavailable",
    130: "cancelled",
}
if code:
    print(f"stub: failing with exit {code}", file=sys.stderr)
if "STUB_STDOUT" in os.environ:
    print(os.environ["STUB_STDOUT"])
else:
    segments = (
        [
            {"text": " Remember to file the tray note.", "start": 0.0, "end": 3.2},
            {"text": " It goes to the arc journal. ", "start": 4.1, "end": 6.0},
            {"text": "  A second thought after a pause.", "start": 8.6, "end": 11.5},
        ]
        if not code
        else None
    )
    print(
        json.dumps(
            {
                "schema": "ai-transcribe-result/1",
                "operation": operation,
                "status": status[code],
                "text": " ".join(segment["text"].strip() for segment in segments)
                if segments
                else None,
                "segments": segments,
                "route": "example:notes",
                "reported_model": "observed-example",
                "cost": {"estimated_usd": 0.001, "reported_usd": 0.002},
            }
        )
    )
sys.exit(code)
