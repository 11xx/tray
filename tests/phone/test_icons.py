import importlib.util
from pathlib import Path

ROOT = Path(__file__).parents[2]


def test_the_icons_are_what_their_generator_draws():
    """Every committed icon is byte-identical to scripts/phone_icons.py's
    output, and the manifest names each of them. Rejects a binary icon
    without a generator that reproduces it."""
    spec = importlib.util.spec_from_file_location(
        "phone_icons", ROOT / "scripts" / "phone_icons.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    phone = ROOT / "src" / "tray" / "phone"
    drawn = dict(module.icons())
    assert sorted(drawn) == sorted(path.name for path in phone.glob("*.png"))
    manifest = (phone / "manifest.webmanifest").read_text()
    for name, data in drawn.items():
        assert (phone / name).read_bytes() == data, name
        assert f'"/{name}"' in manifest, name
