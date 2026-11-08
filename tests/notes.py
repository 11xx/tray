"""Notes for the tests: sample media and a note stored through its manifest."""

import hashlib
import struct
import zlib

from tray.store import NOTE_SCHEMA

AUDIO = b"\x1aE\xdf\xa3\x9fB\x86\x81\x01 opus\r\n\x00\xff" * 64


def png(width=3, height=2, shade=0):
    """A small valid PNG of the given size, its pixels of one shade."""
    rows = b"".join(b"\0" + bytes((shade, 0, 0)) * width for _ in range(height))

    def chunk(kind, data):
        crc = struct.pack(">I", zlib.crc32(kind + data))
        return struct.pack(">I", len(data)) + kind + data + crc

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def digest(data):
    return hashlib.sha256(data).hexdigest()


def note(
    store,
    text="",
    audio=(),
    images=(),
    source="cli",
    id=None,
    hint=None,
    created=None,
    duration=None,
):
    """Store a note through its manifest, uploading its blobs first; return
    the receipt. created is an aware datetime."""
    parts = []
    for data in audio:
        store.put_blob(data, "audio/webm")
        part = {"kind": "audio", "blob": f"sha256:{digest(data)}", "type": "audio/webm"}
        if duration is not None:
            part["duration"] = duration
        parts.append(part)
    for data in images:
        store.put_blob(data, "image/png")
        parts.append(
            {"kind": "image", "blob": f"sha256:{digest(data)}", "type": "image/png"}
        )
    manifest = {"schema": NOTE_SCHEMA, "source": source, "text": text, "parts": parts}
    if hint is not None:
        manifest["hint"] = hint
    if created is not None:
        manifest["created"] = created.strftime("%Y-%m-%dT%H:%M:%SZ")
    return store.create(manifest, id=id)[0]
