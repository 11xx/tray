import json
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from tray.item import Item, check_id, parse, render, valid_id

ID = "20261103T231620Z-7f3k"

ORG_FILE = """\
:PROPERTIES:
:ID:         20261103T231620Z-7f3k
:CREATED:    [2026-11-03 Tue 23:16]
:SOURCE:     phone-voice
:HINT:       the "phone app" idea: arc
:AUDIO:      audio/20261103T231620Z-7f3k.webm
:DURATION:   0:42
:TRANSCRIPT: done
:STATE:      filed
:TARGET:     arc:mahaf:x.md karst:lib:rec
:TRIAGED:    [2026-11-04 Wed 09:01]
:NOTE:       filed under "plans": the hint said so
:PURGED:     [2026-12-05 Sat 03:00]
:DIGEST:     sha256:{digest}
:END:

First line.

Last line, then blank lines.


""".format(digest="0123456789abcdef" * 4)


def full_item(fmt, body):
    return Item(
        id=ID,
        created=datetime(2026, 11, 3, 23, 16, tzinfo=UTC),
        source="phone-voice",
        hint='the "phone app" idea: arc',
        audio=f"audio/{ID}.webm",
        duration="0:42",
        transcript="done",
        state="filed",
        targets=("arc:mahaf:x.md", "karst:lib:rec"),
        triaged=datetime(2026, 11, 4, 9, 1, tzinfo=UTC),
        note='filed under "plans": the hint said so',
        purged=datetime(2026, 12, 5, 3, 0, tzinfo=UTC),
        digest="sha256:" + "0123456789abcdef" * 4,
        body=body,
        format=fmt,
    )


@pytest.mark.parametrize("fmt", ["md", "org"])
@pytest.mark.parametrize(
    "body",
    [
        "First line.\n\nLast line, then blank lines.\n\n\n",
        "No final newline",
        "\n  starts with a blank line\r\nand a CRLF",
        "",
    ],
)
def test_every_property_and_the_body_bytes_survive_a_round_trip(fmt, body):
    """An item in either format, with every property set, reads back equal and
    re-renders byte-identical. Rejects a renderer that drops Org properties,
    mis-quotes Markdown values, or normalizes the body."""
    item = full_item(fmt, body)
    data = render(item)
    assert parse(data, fmt) == item
    assert render(parse(data, fmt)) == data
    assert data.endswith(b"\n\n" + body.encode())


def test_org_drawer_matches_the_documented_layout():
    """The Org drawer pads keys so values start at column 13 and keeps several
    targets on one TARGET line. Rejects a renderer that drifts from the layout
    Org and people read."""
    item = full_item("org", "First line.\n\nLast line, then blank lines.\n\n\n")
    assert render(item).decode() == ORG_FILE
    assert parse(ORG_FILE.encode(), "org") == item


def test_org_parsing_tolerates_any_spacing():
    """Org keys parse with any spacing before the value. Rejects a parser bound
    to tray's own padding, which would refuse files people edit."""
    data = ORG_FILE.replace(":ID:         ", ":ID: ").replace(
        ":STATE:      ", ":STATE:\t"
    )
    assert parse(data.encode(), "org") == parse(ORG_FILE.encode(), "org")


@pytest.mark.parametrize(
    ("field", "value"),
    [("duration", "0:42"), ("hint", "2026-11-03"), ("note", "yes"), ("hint", "1:2:3")],
)
def test_markdown_values_that_yaml_would_retype_are_quoted(field, value):
    """Every Markdown front-matter value is JSON-encoded, so YAML readers keep
    "0:42", "2026-11-03" and "yes" as strings. Rejects bare values."""
    item = replace(full_item("md", "body"), **{field: value})
    lines = render(item).decode().split("\n")
    header = lines[1 : lines.index("---", 1)]
    assert f"{field}: {json.dumps(value)}" in header
    for line in header:
        _, raw = line.split(": ", 1)
        assert raw.startswith(('"', "["))
        json.loads(raw)
    assert getattr(parse(render(item), "md"), field) == value


def test_unknown_properties_are_kept_on_rewrite():
    """A property tray does not know survives a parse and render. Rejects a
    rewrite that silently drops what a person added to the drawer."""
    data = ORG_FILE.replace(":END:", ":CATEGORY:   ideas\n:END:").encode()
    item = parse(data, "org")
    assert item.extra == (("CATEGORY", "ideas"),)
    assert render(item) == data


@pytest.mark.parametrize(
    ("value", "ok"),
    [
        (ID, True),
        ("20261103T231620Z-7F3K", False),
        ("20261103T231620Z-7f3", False),
        ("20261331T231620Z-7f3k", False),
        ("20261103T246020Z-7f3k", False),
        ("20261103T231620-7f3k", False),
        (ID + "\n", False),
    ],
)
def test_ids_are_checked_by_shape_and_real_date(value, ok):
    """An ID is YYYYMMDDTHHMMSSZ-xxxx with a real date and time. Rejects
    impossible dates and stray characters."""
    assert valid_id(value) is ok
    if not ok:
        with pytest.raises(ValueError):
            check_id(value)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        (":STATE:      filed", ":STATE:      lost", "state"),
        (":SOURCE:     phone-voice\n", "", "SOURCE"),
        (":TARGET:     arc:mahaf:x.md", ":TARGET:     arc:mahaf", "targets"),
        (":DURATION:   0:42", ":DURATION:   42s", "duration"),
        (":END:", ":NOTE: twice\n:END:", "twice"),
        (":END:", "no drawer end", ":END:"),
    ],
)
def test_malformed_files_are_refused(old, new, message):
    """A file with an invalid or missing property is refused with a message
    naming it. Rejects a parser that accepts what tray could not have written."""
    with pytest.raises(ValueError, match=message):
        parse(ORG_FILE.replace(old, new, 1).encode(), "org")


def test_a_nul_byte_in_the_body_is_refused():
    """The body may not contain NUL. Rejects binary content posing as text."""
    with pytest.raises(ValueError, match="NUL"):
        parse(ORG_FILE.encode() + b"\0", "org")
