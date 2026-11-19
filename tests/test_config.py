import pytest

from tray.config import load


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_AI_HOME", str(tmp_path / "ai"))
    path = tmp_path / "config" / "tray" / "config.toml"
    path.parent.mkdir(parents=True)
    return path


def test_a_missing_config_means_defaults(tmp_path, config_file):
    """Without a config file every key has its default and data_dir follows
    XDG_AI_HOME. Rejects a missing file treated as an error."""
    assert load() == {
        "format": "md",
        "data_dir": str(tmp_path / "ai" / "tray"),
        "media_keep_days": 30,
        "hints": ["arc", "karst"],
        "transcriber": "depose",
        "bitrate": 24000,
        "undo_seconds": 8,
        "discard_hold_ms": 1500,
        "allowed_logins": [],
        "listen": "127.0.0.1:8740",
        "instance_label": None,
        "min_client": None,
    }


def test_config_values_override_defaults(config_file, monkeypatch, tmp_path):
    """Set keys replace their defaults and data_dir expands ~. Rejects a
    config file that is read but ignored."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    config_file.write_text(
        'format = "org"\ndata_dir = "~/tray"\nbitrate = 16000\n'
        'transcriber = "ai-transcribe"\nlisten = "[::1]:9000"\nallowed_logins = ["someone@example.com"]\n'
    )
    config = load()
    assert config["format"] == "org"
    assert config["data_dir"] == str(tmp_path / "home" / "tray")
    assert config["bitrate"] == 16000
    assert config["transcriber"] == "ai-transcribe"
    assert config["listen"] == "[::1]:9000"
    assert config["allowed_logins"] == ["someone@example.com"]


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("colour = 1", "colour"),
        ('listen = "0.0.0.0:8740"', "listen"),
        ('listen = "100.64.0.1:8740"', "listen"),
        ('listen = "127.0.0.1"', "listen"),
        ('format = "txt"', "format"),
        ('data_dir = "relative/tray"', "data_dir"),
        ("bitrate = 32000", "bitrate"),
        ("media_keep_days = -1", "media_keep_days"),
        ('media_keep_days = "30"', "media_keep_days"),
        ('destinations = "arc"', "destinations"),
        ('hints = "arc"', "hints"),
        ('hints = ["arc", " "]', "hints"),
        ("transcriber = 1", "transcriber"),
        ("undo_seconds = 1", "undo_seconds"),
        ("undo_seconds = 8.5", "undo_seconds"),
        ("discard_hold_ms = 400", "discard_hold_ms"),
        ("discard_hold_ms = 6000", "discard_hold_ms"),
        ('instance_label = ""', "instance_label"),
        ('instance_label = "two\\nlines"', "instance_label"),
        ("instance_label = 1", "instance_label"),
    ],
)
def test_invalid_config_is_refused_naming_the_key(config_file, text, key):
    """An unknown key, a non-loopback listen address, or a value of the wrong
    type is refused with an error naming the key. Rejects silently ignored or
    unsafe settings."""
    config_file.write_text(text + "\n")
    with pytest.raises(ValueError, match=key):
        load()


def test_an_explicit_config_path_must_exist(tmp_path):
    """--config naming a missing file is an error. Rejects a mistyped path
    silently falling back to the default data directory."""
    with pytest.raises(ValueError, match="not found"):
        load(tmp_path / "nope.toml")


@pytest.mark.parametrize(
    "value",
    [
        '"2026.11"',
        '"2026.13.1"',
        '"2026.2.30"',
        '"2026.11.09"',
        '"v2026.11.9"',
        '"2026.11.9a0.dev3"',
        '"2026.11.9a0.dev3+gabc"',
        '"latest"',
        "20261109",
    ],
)
def test_a_min_client_that_is_not_a_tray_version_fails_the_load(config_file, value):
    """min_client must be a tray version, a release or a development build
    with its commit; anything else fails the configuration's load, naming
    the key and the rule. Rejects a minimum the gate cannot compare, which
    would refuse every copy of the app or none."""
    config_file.write_text(f"min_client = {value}\n")
    with pytest.raises(ValueError, match="min_client must be a tray version"):
        load()


@pytest.mark.parametrize(
    "value",
    ["2026.11.9", "2026.11.9.2", f"2026.11.10a0.dev4+g{'a' * 40}.dirty"],
)
def test_min_client_takes_a_release_or_a_development_build(config_file, value):
    """A release, a same-day release and a development build with its
    commit are each a min_client the load keeps as written. Rejects a check
    that refuses the versions tray itself names."""
    config_file.write_text(f'min_client = "{value}"\n')
    assert load()["min_client"] == value
