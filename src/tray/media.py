"""Blob types: the allowed list, recognised by their bytes, and the pixel
size of an image."""

import struct

from .item import TYPES

MAX_BLOB = 64 * 1024 * 1024
# Other names clients give the allowed types.
ALIASES = {
    "audio/x-wav": "audio/wav",
    "audio/wave": "audio/wav",
    "audio/vnd.wave": "audio/wav",
    "audio/x-m4a": "audio/mp4",
    "audio/m4a": "audio/mp4",
    "audio/mp3": "audio/mpeg",
    "audio/x-flac": "audio/flac",
    "image/jpg": "image/jpeg",
}


def canonical_type(value):
    """The allowed type a Content-Type names, parameters ignored, or None."""
    media = value.split(";", 1)[0].strip().lower()
    media = ALIASES.get(media, media)
    return media if media in TYPES else None


def sniff(data):
    """The allowed type whose signature data starts with, or None."""
    head = bytes(data[:16])
    riff = head[8:12] if head.startswith(b"RIFF") else None
    signatures = (
        (head.startswith(b"\x1aE\xdf\xa3"), "audio/webm"),
        (head.startswith(b"OggS"), "audio/ogg"),
        (head[4:8] == b"ftyp", "audio/mp4"),
        (riff == b"WAVE", "audio/wav"),
        (head.startswith(b"fLaC"), "audio/flac"),
        (head.startswith(b"\xff\xd8\xff"), "image/jpeg"),
        (head.startswith(b"\x89PNG\r\n\x1a\n"), "image/png"),
        (riff == b"WEBP", "image/webp"),
        (head.startswith(b"ID3") or _mpeg_frame(head), "audio/mpeg"),
    )
    return next((type for matched, type in signatures if matched), None)


def _mpeg_frame(head):
    """Whether head starts with an MPEG audio frame header: the sync bits,
    a known version and a known layer."""
    return (
        len(head) >= 2
        and head[0] == 0xFF
        and head[1] & 0xE0 == 0xE0
        and head[1] & 0x18 != 0x08
        and head[1] & 0x06 != 0
    )


def _jpeg_size(data):
    at = 2
    while at + 4 <= len(data):
        if data[at] != 0xFF:
            return None
        marker = data[at + 1]
        if marker == 0xFF:
            at += 1
            continue
        if marker in (0x01, *range(0xD0, 0xDA)):
            at += 2
            continue
        (length,) = struct.unpack(">H", data[at + 2 : at + 4])
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            if at + 9 > len(data):
                return None
            height, width = struct.unpack(">HH", data[at + 5 : at + 9])
            return width, height
        at += 2 + length
    return None


def _webp_size(data):
    chunk = data[12:16]
    if chunk == b"VP8 " and len(data) >= 30:
        width, height = struct.unpack("<HH", data[26:30])
        return width & 0x3FFF, height & 0x3FFF
    if chunk == b"VP8L" and len(data) >= 25:
        (bits,) = struct.unpack("<I", data[21:25])
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk == b"VP8X" and len(data) >= 30:
        width = int.from_bytes(data[24:27], "little") + 1
        height = int.from_bytes(data[27:30], "little") + 1
        return width, height
    return None


def _png_size(data):
    if len(data) < 24 or data[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", data[16:24])


def image_size(data, type):
    """The (width, height) in pixels of an image of the given type, or None
    when its header does not say."""
    measure = {
        "image/png": _png_size,
        "image/jpeg": _jpeg_size,
        "image/webp": _webp_size,
    }
    size = measure[type](data) if type in measure else None
    return size if size and all(size) else None
