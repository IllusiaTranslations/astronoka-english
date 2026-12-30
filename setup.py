#!/usr/bin/env python3
"""First step: unpack your own copy of the game and put the Japanese next to the English.

  python setup.py "Astronoka (Japan) (Disc 1).cue"

The .bin must lie next to the .cue. Makes Dump/ (the unpacked disc, about 280 MB) and reference/ (the tables of translation/ with
the Japanese next to the English, for reading; the build uses the files in translation/). Both folders stay on your computer: git
ignores them. Run it again after editing to renew the reference files.
"""
import csv, hashlib, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SHA1 = "686726afd10925b69f98b3d1b2de7fcd51d3d4e4"
DUMP = os.path.join(HERE, "Dump")
sys.path.insert(0, os.path.join(HERE, "tools"))


def sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def reference():
    import translation
    japanese = {k: e["ja"] for k, e in translation.game().items()}
    os.makedirs(os.path.join(HERE, "reference"), exist_ok=True)
    for name in sorted(os.listdir(os.path.join(HERE, "translation"))):
        if name.endswith(".tsv"):
            with open(os.path.join(HERE, "translation", name), encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f, delimiter="\t"))
            with open(os.path.join(HERE, "reference", name), "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, ["Key", "Part", "Japanese", "English", "Note"], delimiter="\t", lineterminator="\r\n")
                w.writeheader()
                w.writerows({**r, "Japanese": japanese[r["Key"]]} for r in rows)
            print(f"reference/{name}: {len(rows)} texts")


def main():
    if len(sys.argv) != 2 or not sys.argv[1].lower().endswith(".cue"):
        sys.exit(__doc__)
    if not os.path.exists(os.path.join(DUMP, "disc.json")):
        import psx_disc
        try:
            found = sha1(psx_disc.read_cue(sys.argv[1])[0])
            if found != SHA1:
                sys.exit(f"This is not the original Japanese disc 1.\nSHA-1 of the .bin: {found}\nIt must be:        {SHA1}")
            psx_disc.extract(sys.argv[1], DUMP)
        except (ValueError, OSError) as e:
            sys.exit(f"ERROR: {e}")
    reference()
    print("Ready. Next: python tools/build.py")


if __name__ == "__main__":
    main()
