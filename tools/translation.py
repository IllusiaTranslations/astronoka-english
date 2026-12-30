#!/usr/bin/env python3
"""Checks the translation (../translation/*.tsv: Key, Part, Japanese, English, Note).

  python translation.py check [file.tsv]      one file or all: placeholders, colours, answer marks, height, text not in the font
  python translation.py stats                 how much of the game is translated
  python translation.py todo BIN [from to]    lines of a program file that nobody translated yet: todo MENU 37E0 3B00
Glossary words: glossary.py lint translation
"""
import csv, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fit  # noqa: E402
import script  # noqa: E402
from refs import load  # noqa: E402

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "translation")


NAMELESS = {"MAIN:003C98"}         # bus board: "Home" instead of the name, which can be too wide


def game():
    """{key: entry} of all texts"""
    out = {}
    for name in script.TEXT_FILES:
        out.update({f"{name[4:-4]}:{e['off']:06X}": {**e, "ja": script.show(e["raw"])} for e in script.collect(name, load(name))})
    return out


def rows(only=None):
    for f in sorted(os.listdir(DIR)):
        if f.endswith(".tsv") and only in (None, f):
            for r in csv.DictReader(open(os.path.join(DIR, f), encoding="utf-8-sig", newline=""), delimiter="\t"):
                yield f, r


def problems(e, r, text):
    ja, en = e["ja"], r["English"]
    specs = lambda t: re.findall(r"%[-+0-9]*[a-z]", t)
    if r.get("Japanese", ja) != ja:
        yield "Japanese column differs from the game"
    letter = r["Part"].startswith("AstroNet") and "messages" in r["Part"] and set(specs(ja)) == set(specs(en)) == {"%s"}      # always the name
    if not letter and r["Key"] not in NAMELESS and [x[-1] for x in specs(ja)] != [x[-1] for x in specs(en)]:
        yield f"placeholders {specs(ja)} -> {specs(en)}"
    if set(re.findall(r"\{[1-8]\}", en)) - set(re.findall(r"\{[1-8]\}", ja)) - {"{1}", "{3}"}:
        yield "new colour"
    last = lambda t: (re.findall(r"\{[1-8]\}", t) or ["{1}"])[-1]
    if last(ja) == "{1}" != last(en):
        yield "colour is not switched back with {1}"
    if (ja[:1] == "!") != (en[:1] == "!"):
        yield "! at the start marks an answer: keep it, and only there"
    try:
        b = script.unshow(text)
    except (ValueError, UnicodeEncodeError) as x:
        yield str(x)
        return
    if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", en):
        yield "Japanese left"
    if re.search(r"[‘’“”–—…é]", en):
        yield "sign that is drawn wide: use ' \" - ..."
    if e["kind"] != "ptr" and len(b) > script.room(load_file(r["Key"]), e):
        yield f"{len(b)} letters, the game copies {script.room(load_file(r['Key']), e)}"
    page = r["Part"].startswith(("Trap help", "Item page"))         # wider box, up to 11 / 6 lines
    n, old = len(fit.lines(b.rstrip(b"\n"), 264 if page else 216)), ja.rstrip("\\n").count("\\n") + 1
    net = r["Part"].startswith("AstroNet")              # the reader scrolls; subjects have one line of 190 pixels; name at most 5 times
    if net and en.count("%s") > 5:
        yield "the reader can put in the name only 5 times"
    if net and r["Part"].endswith("subjects") and max(w for _, w in fit.lines(b, 999)) > 190:
        yield "subject too long"
    if not net and not r["Part"].startswith("Ending: cert") and n > (11 if page else max(3, old)):
        yield f"{n} lines, Japanese {old}"
    if en.startswith("[") != r["Part"].startswith("Trap help"):
        yield "[ at the start makes the box 264 pixels wide: trap pages need it, nothing else may have it"
    for part, _ in fit.lines(b)[1:]:
        if part and part[0] in b".,!?" and part[:2] != b"..":
            yield "a line starts with a punctuation mark"


def load_file(key):
    return load(f"BIN/{key.split(':')[0]}.BIN")


def check(only):
    g, n, bad = game(), 0, 0
    texts = script.edits(DIR)
    for f, r in rows(only):
        if r["Key"] not in g:
            print(f"{f} {r['Key']}: no such text in the game")
            bad += 1
        elif r["English"]:
            n += 1
            for p in problems(g[r["Key"]], r, texts[r["Key"]]):
                bad += 1
                print(f"{f} {r['Key']}: {p}\n    {r['English'][:150]}")
    print(f"{n} texts checked, {bad} problems")


def stats():
    g, done = game(), set(script.edits(DIR))
    size = lambda k: len(g[k]["raw"])
    for s in sorted({k.split(":")[0] for k in g}) + [""]:
        k = [x for x in g if x.startswith(s) and g[x]["kind"] != "unused"]
        d = [x for x in k if x in done]
        print(f"{s or 'all':7} {len(d):5} of {len(k):5} texts, {100 * sum(map(size, d)) / sum(map(size, k)):5.1f}% of the letters")


def todo(s, a="0", b="FFFFFF"):
    done = set(script.edits(DIR))
    for k, e in game().items():
        if k.startswith(s + ":") and int(a, 16) <= e["off"] <= int(b, 16) and k not in done and e["kind"] != "unused":
            print(f"{k}\t{e['ja']}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:2] == ["check"]:
        check(sys.argv[2] if len(sys.argv) > 2 else None)
    elif sys.argv[1:] == ["stats"]:
        stats()
    elif sys.argv[1:2] == ["todo"] and len(sys.argv) in (3, 5):
        todo(*sys.argv[2:])
    else:
        sys.exit(__doc__)
