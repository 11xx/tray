"""The phone's note IDs (id.js), minted under node."""

import json
import subprocess
from pathlib import Path

ID_JS = Path(__file__).parents[2] / "src" / "tray" / "phone" / "id.js"

MINT = """
const {mintId} = await import(process.argv[1]);
const created = new Date(Date.UTC(2026, 10, 10, 17, 59, 56, 412));
const ids = Array.from({length: 4000}, () => mintId(created));
console.log(JSON.stringify(ids));
"""


def test_minted_tails_leave_out_the_look_alike_letters(node):
    """The phone mints an ID as the capture's UTC time to the second and a
    tail drawn from all 32 characters of 0-9 and a-z without i, l, o and u.
    Rejects a tail that can hold a letter read as 0, 1 or v, and an alphabet
    that never draws some of its characters."""
    done = subprocess.run(
        [node, "--input-type=module", "-e", MINT, ID_JS.as_uri()],
        capture_output=True,
        text=True,
        check=True,
    )
    ids = json.loads(done.stdout)
    assert {value[:-4] for value in ids} == {"20261110T175956Z-"}
    assert set("".join(value[-4:] for value in ids)) == set(
        "0123456789abcdefghjkmnpqrstvwxyz"
    )
