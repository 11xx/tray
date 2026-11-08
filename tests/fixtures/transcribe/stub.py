"""Stand-in for ai-transcribe: `stub.py AUDIO --output-dir DIR`.

It copies the fixture job beside it into DIR/local/<job>/ and prints the path
of the job's transcript.md as its last stdout line, as ai-transcribe does.

  STUB_EXIT=N     exit N without writing a job (default 0)
  STUB_COUNT=F    append one line to F per run
  STUB_SLEEP=S    sleep S seconds before anything else is written
  STUB_SILENT=1   print no path, so the caller must find segments.jsonl
"""

import os
import shutil
import sys
import time
from pathlib import Path

audio, flag, output = sys.argv[1:]
assert flag == "--output-dir" and Path(audio).is_absolute()
if os.environ.get("STUB_COUNT"):
    with open(os.environ["STUB_COUNT"], "a") as count:
        count.write(audio + "\n")
time.sleep(float(os.environ.get("STUB_SLEEP", "0")))
code = int(os.environ.get("STUB_EXIT", "0"))
if code:
    print(f"stub: failing with exit {code}", file=sys.stderr)
    sys.exit(code)
job = Path(output, "local", "user __ 2026-11-08 __ note [stub0001]")
shutil.copytree(Path(__file__).parent / "job", job, dirs_exist_ok=True)
print("transcribing")
if not os.environ.get("STUB_SILENT"):
    print(job / "transcript.md")
