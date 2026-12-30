#!/usr/bin/env python3
"""Builds the English disc from Dump/ (made by setup.py), translation/, glossary.tsv and pictures.tsv.

  python tools/build.py [name]        writes Build/NAME.bin and Build/NAME.cue (default name: Astronoka (English))
"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, HERE)


def main():
    name = sys.argv[1] if len(sys.argv) == 2 else "Astronoka (English)"
    if len(sys.argv) > 2 or name.startswith("-"):
        sys.exit(__doc__)
    if not os.path.exists(os.path.join(ROOT, "Dump", "disc.json")):
        sys.exit("Dump/ is missing: run setup.py first")
    import psx_disc, script
    try:
        script.apply(os.path.join(ROOT, "translation"), os.path.join(ROOT, "work", "en"))
        psx_disc.build(os.path.join(ROOT, "Dump"), os.path.join(ROOT, "Build"), name, True, os.path.join(ROOT, "work", "en"))
    except (ValueError, OSError) as e:
        sys.exit(f"ERROR: {e}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
