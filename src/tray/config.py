"""Configuration: config.toml over defaults."""

import ipaddress
import os
import tomllib
from pathlib import Path

from ._version import VersionError, build_order
from .item import FORMATS

BITRATES = (16000, 24000)
# The phone's Undo window, in seconds, and how long Record is held to
# discard a recording, in milliseconds: always well past a tap.
UNDO_SECONDS = (2, 60)
HOLD_MS = (1000, 5000)


def config_path():
    base = os.environ.get("XDG_CONFIG_HOME", "")
    root = Path(base) if base and Path(base).is_absolute() else Path.home() / ".config"
    return root / "tray" / "config.toml"


def default_data_dir():
    base = Path(os.environ.get("XDG_AI_HOME") or Path.home() / ".local/ai")
    if not base.is_absolute():
        raise ValueError("XDG_AI_HOME must be absolute")
    return base / "tray"


def defaults():
    return {
        "format": "md",
        "data_dir": None,
        "media_keep_days": 30,
        "hints": ["arc", "karst"],
        "transcriber": "ai-transcribe",
        "bitrate": 24000,
        "undo_seconds": 8,
        "discard_hold_ms": 1500,
        "allowed_logins": [],
        "listen": "127.0.0.1:8740",
        "instance_label": None,
        "min_client": None,
    }


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_names(value):
    return isinstance(value, list) and all(
        isinstance(name, str) and name.strip() for name in value
    )


def _is_version(value):
    try:
        build_order(value)
    except VersionError:
        return False
    return True


def _is_loopback(value):
    host, _, port = value.rpartition(":")
    host = host.removeprefix("[").removesuffix("]")
    if not port.isdecimal() or not 0 < int(port) < 65536:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


CHECKS = {
    "format": (lambda v: v in FORMATS, "must be md or org"),
    "data_dir": (
        lambda v: Path(v).expanduser().is_absolute(),
        "must be an absolute path",
    ),
    "media_keep_days": (
        lambda v: _is_int(v) and v >= 0,
        "must be a nonnegative integer",
    ),
    "hints": (_is_names, "must be a list of names"),
    "destinations": (_is_names, "must be a list of names"),
    "transcriber": (lambda v: v.strip() != "", "must be a program name"),
    "bitrate": (lambda v: _is_int(v) and v in BITRATES, "must be 16000 or 24000"),
    "undo_seconds": (
        lambda v: _is_int(v) and UNDO_SECONDS[0] <= v <= UNDO_SECONDS[1],
        f"must be a whole number of seconds from {UNDO_SECONDS[0]} to {UNDO_SECONDS[1]}",
    ),
    "discard_hold_ms": (
        lambda v: _is_int(v) and HOLD_MS[0] <= v <= HOLD_MS[1],
        f"must be a whole number of milliseconds from {HOLD_MS[0]} to {HOLD_MS[1]}",
    ),
    "allowed_logins": (_is_names, "must be a list of logins"),
    "listen": (_is_loopback, "must be a loopback HOST:PORT"),
    "instance_label": (
        lambda v: v.strip() != "" and "\n" not in v,
        "must be one line of text",
    ),
    "min_client": (_is_version, "must be a tray version, such as 2026.11.9"),
}
STRINGS = (
    "format",
    "data_dir",
    "transcriber",
    "listen",
    "instance_label",
    "min_client",
)


def load(path=None):
    """The effective configuration. An explicit path must exist; the default
    path may be missing, which means defaults."""
    explicit = path is not None
    path = Path(path) if explicit else config_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        if explicit:
            raise ValueError(f"{path}: config file not found") from None
        raw = ""
    try:
        values = tomllib.loads(raw)
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{path}: {error}") from error
    config = defaults()
    for key, value in values.items():
        if key not in CHECKS:
            raise ValueError(f"{path}: unknown key {key!r}")
        check, rule = CHECKS[key]
        if (key in STRINGS and not isinstance(value, str)) or not check(value):
            raise ValueError(f"{path}: {key} {rule}")
        config[key] = value
    # destinations is the older name of hints, read when hints is not set.
    destinations = config.pop("destinations", None)
    if "hints" not in values and destinations is not None:
        config["hints"] = destinations
    data_dir = config["data_dir"]
    config["data_dir"] = str(
        Path(data_dir).expanduser() if data_dir else default_data_dir()
    )
    return config
