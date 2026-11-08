"""Make the phone app's typeface: Cantarell, the variable font, subset to the
characters the app shows, with tabular figures, as WOFF2.

    python scripts/phone_font.py SOURCE [DIR]

SOURCE is Cantarell-VF.otf (the cantarell-fonts package installs it, for
example under /usr/share/fonts/cantarell/). The script writes
cantarell.woff2 into DIR, the package's phone directory by default.

The canvas cannot ask for OpenType features, so the digits are mapped to
their tabular forms in the font itself: times and durations then keep their
width as they count. Glyphs outside the subset fall back to the platform's
faces. Needs fontTools with brotli (pyftsubset's dependencies).
"""

import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

OUT = Path(__file__).resolve().parent.parent / "src" / "tray" / "phone"
NAME = "cantarell.woff2"
# Basic Latin, Latin-1, Latin Extended-A, and the punctuation of plain text.
UNICODES = [
    *range(0x20, 0x7F),
    *range(0xA0, 0x180),
    0x2018,
    0x2019,
    0x201C,
    0x201D,
    0x2022,
    0x2026,
    0x2212,
    0x20AC,
]


def tabular_digits(font):
    """Maps the cmap's digits to the glyphs the tnum feature gives them."""
    gsub = font["GSUB"].table
    lookups = {
        index
        for record in gsub.FeatureList.FeatureRecord
        if record.FeatureTag == "tnum"
        for index in record.Feature.LookupListIndex
    }
    mapping = {}
    for index in sorted(lookups):
        for table in gsub.LookupList.Lookup[index].SubTable:
            mapping.update(getattr(table, "mapping", {}))
    for cmap in font["cmap"].tables:
        for code in range(ord("0"), ord("9") + 1):
            glyph = cmap.cmap.get(code)
            if glyph in mapping:
                cmap.cmap[code] = mapping[glyph]


def make(source, out_dir):
    font = TTFont(source)
    tabular_digits(font)
    options = subset.Options()
    options.flavor = "woff2"
    options.layout_features = ["kern", "liga", "locl", "ccmp", "mark", "mkmk"]
    options.name_IDs = ["*"]
    options.notdef_outline = True
    subsetter = subset.Subsetter(options)
    subsetter.populate(unicodes=UNICODES)
    subsetter.subset(font)
    out = Path(out_dir) / NAME
    font.flavor = "woff2"
    font.save(out)
    return out


def main(argv):
    if len(argv) not in (2, 3):
        sys.exit(__doc__)
    print(make(argv[1], argv[2] if len(argv) == 3 else OUT))


if __name__ == "__main__":
    main(sys.argv)
