"""Measure `tray serve` at rest: its CPU and its threads' wakeups, with no
client and with one event stream open.

    uv run python scripts/service_idle.py [SECONDS] [ITEMS]

runs the service on a temporary store of ITEMS items (300) and samples its
CPU time and context switches over SECONDS (20) in each case.
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 20
items = int(sys.argv[2]) if len(sys.argv) > 2 else 300


def sample(pid):
    cpu = 0
    with open(f"/proc/{pid}/stat") as f:
        parts = f.read().rsplit(")", 1)[1].split()
        cpu = int(parts[11]) + int(parts[12])
    switches = 0
    for task in os.listdir(f"/proc/{pid}/task"):
        with open(f"/proc/{pid}/task/{task}/status") as f:
            for line in f:
                if line.startswith(
                    ("voluntary_ctxt_switches", "nonvoluntary_ctxt_switches")
                ):
                    switches += int(line.split()[1])
    return cpu, switches


with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    script = f"""
import sys
from pathlib import Path
from tray.store import NOTE_SCHEMA, Store
from tray.config import defaults
from tray.service import serve
store = Store(Path({str(d)!r}) / "data")
for n in range({items}):
    store.create({{"schema": NOTE_SCHEMA, "source": "phone", "text": f"note {{n}} " * 40, "parts": []}})
config = {{**defaults(), "allowed_logins": ["u@example.com"], "listen": "127.0.0.1:0", "transcriber": "/bin/false"}}
print("ready", flush=True)
serve(store, config)
"""
    proc = subprocess.Popen(
        [sys.executable, "-c", script],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout.readline().strip() == "ready"
    line = proc.stderr.readline()
    port = int(line.rsplit(" ", 1)[1])
    time.sleep(2)
    hz = os.sysconf("SC_CLK_TCK")

    def measure(label):
        c0, s0 = sample(proc.pid)
        time.sleep(seconds)
        c1, s1 = sample(proc.pid)
        print(
            json.dumps(
                {
                    "case": label,
                    "cpu_ms_per_min": round((c1 - c0) / hz * 1000 * 60 / seconds, 1),
                    "wakeups_per_s": round((s1 - s0) / seconds, 2),
                }
            )
        )

    measure("no client")
    s = socket.create_connection(("127.0.0.1", port))
    s.sendall(
        b"GET /events HTTP/1.1\r\nHost: x\r\nTailscale-User-Login: u@example.com\r\n\r\n"
    )
    time.sleep(1)
    measure("one stream")
    s.close()
    proc.terminate()
    proc.wait()
