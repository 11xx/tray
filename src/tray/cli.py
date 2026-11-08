"""The tray command line."""

import argparse
from importlib.metadata import version


def main():
    parser = argparse.ArgumentParser(prog="tray", description=__doc__)
    parser.add_argument(
        "--version", action="version", version="%(prog)s " + version("tray")
    )
    parser.parse_args()
