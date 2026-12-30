#!/usr/bin/env python3
"""Astronoka glossary (../glossary.tsv: Group, Japanese, English, Status, Lines, Limit, Note).

  python glossary.py check                  length limits, double names, trap names complete
  python glossary.py names edits.tsv        writes an edits file: every text of the game that is exactly a glossary term
  python glossary.py lint translation         translated lines that contain a Japanese term but not its English one
Status: official (from the game itself), proposed, question, decided.
"""
import collections, csv, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fit  # noqa: E402
import script  # noqa: E402
import text_engine as te  # noqa: E402
from refs import load  # noqa: E402

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "glossary.tsv")


def rows():
    return list(csv.DictReader(open(PATH, encoding="utf-8-sig"), delimiter="\t"))    # quoted the way spreadsheet programs save it


def check():
    bad, g = [], rows()
    en, ja = collections.defaultdict(set), collections.Counter(r["Japanese"] for r in g)
    for r in g:
        en[r["English"]].add(r["Japanese"])
        if r["Group"] == "Traps" and len(r["English"].encode("cp932")) > script.TRAP_NAME - 1:
            bad.append(f"{r['English']}: {len(r['English'])} letters, at most {script.TRAP_NAME - 1}")
        if r["Status"] not in ("official", "proposed", "question", "decided"):
            bad.append(f"{r['Japanese']}: unknown status {r['Status']!r}")
    bad += [f"{k}: used for {', '.join(v)}" for k, v in en.items() if len(v) > 1]
    bad += [f"{k}: listed {n} times" for k, n in ja.items() if n > 1]
    slots = {script.show(e["raw"]) for e in script.collect("BIN/BASE.BIN") if e["kind"] == "slot"}
    bad += [f"trap without entry: {t}" for t in sorted(slots - set(ja))]
    # names of crops: trait word + vegetable must fit; the game drops the quality word when all three are too long
    of = lambda *groups: [r["English"] for r in g if r["Group"].startswith(groups)]
    px = {t: max(x for _, x in fit.lines(t.encode(), 9999)) for t in of("Trait", "Quality", "Vegetables")}
    number, space = 16, 4
    ok = lambda *w: (sum(px[x] for x in w) + space * (len(w) - 1) + number <= te.NAME_PX
                     and sum(map(len, w)) + len(w) - 1 + 3 <= te.NAME_LEN)
    pairs = [(t, v) for t in of("Trait") for v in of("Vegetables")]
    bad += [f"{t} {v}: too long for a crop name" for t, v in pairs if not ok(t, v)]
    full = [ok(q, t, v) for q in of("Quality") for t, v in pairs]
    print(f"crop names: {100 * sum(full) // len(full)}% keep their quality word")
    print("\n".join(bad) or f"{len(g)} terms, no problems; " + ", ".join(f"{n} {s}" for s, n in collections.Counter(r["Status"] for r in g).items()))


WORDS = ("Trait words", "Quality words")                # parts of crop names, too common as plain words for lint


def names():
    """{key: English} for every text of the game that is exactly a term; and a list of those that do not fit"""
    words, out, long = {r["Japanese"]: r["English"] for r in rows()}, {}, []
    for name in script.TEXT_FILES:
        d = load(name)
        for e in script.collect(name, d):
            t = words.get(script.show(e["raw"]))
            if t is None or e["kind"] == "unused":
                continue
            key = f"{name[4:-4]}:{e['off']:06X}"
            fixed = e["kind"] != "ptr" and (name, e["off"]) not in te.MOVABLE
            if fixed and len(t) > script.room(d, e):
                long.append(f"{key}: {t!r} has {len(t)} letters, the game copies only {script.room(d, e)}; left out")
            else:
                out[key] = t
    return out, long


def lint(path):
    source, n = {}, 0
    terms = sorted((r for r in rows() if not r["Group"].startswith(WORDS)), key=lambda r: -len(r["Japanese"]))
    exact = names()[0]
    for key, text in script.edits(path).items():
        if exact.get(key) == text:
            continue
        sec, off = key.split(":")
        if sec not in source:
            name = f"BIN/{sec}.BIN"
            source[sec] = {e["off"]: script.show(e["raw"]) for e in script.collect(name, load(name))}
        ja = source[sec][int(off, 16)].replace("\\n", "")
        for r in terms:                                 # longest first, so a part of a longer term is not asked for
            part = re.escape(r["Japanese"])              # a katakana name inside a longer katakana word is something else
            part = (r"(?<![ァ-ヶー])" if re.match("[ァ-ヶ]", part) else "") + part + (r"(?![ァ-ヶー])" if re.search("[ァ-ヶー]$", part) else "")
            if re.search(part, ja):
                ja = re.sub(part, "|", ja)
                if r["English"].lower() not in text.replace("\\n", " ").lower():
                    print(f"{key}: {r['Japanese']} -> {r['English']}?  {text[:70]}")
                    n += 1
    print(f"{n} places to look at")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:] == ["check"]:
        check()
    elif sys.argv[1:2] == ["names"] and len(sys.argv) == 3:
        out, long = names()
        open(sys.argv[2], "w", encoding="utf-8", newline="\n").writelines(f"{k}\t{t}\n" for k, t in out.items())
        print("\n".join(long + [f"{sys.argv[2]}: {len(out)} texts"]))
    elif sys.argv[1:2] == ["lint"] and len(sys.argv) == 3:
        lint(sys.argv[2])
    else:
        sys.exit(__doc__)
