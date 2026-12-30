#!/usr/bin/env python3
"""Astronoka script: dump the text, put it back.

  python script.py dump  out.tsv            all text (key, ja, speaker, scene, section, kind)
  python script.py apply translation folder the translation (all of translation/*.tsv + glossary); or one edits.tsv. Writes the changed program files (key <TAB> new text) and the executable
                                            with the text engine (text_engine.py) and the text that needs more room;
                                            DATA.PKG with the words of pictures.tsv (pictures.py)
  python script.py check                    round trip + "move every string" test, writes nothing

key  = FILE:offset. kind:
  ptr     free to move: all its references are known and get patched
  copy    code copies it with a fixed byte count (char buf[] = "..."): stays in place, same length or
          shorter (padded with 00) unless the code is patched too
  slot    name inside a fixed 0xB8-byte trap record: at most 21 bytes. BASE and INIT hold the same records
          (INIT is copied over BASE when the game starts anew): change both
  unused  no reference found; left alone
Text notation: \\n = line break, {1}..{8} = control bytes 01-08 (colours),
{+20} = skip 20 pixels, {>100} = go on at 100 pixels from the left edge (needs the text engine patch),
{82} / {FF} before %c = first half of a character completed at run time, %.. = printf, \\\\ = backslash.
"""
import csv, os, re, struct, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from refs import BASES, CH, code_mask, code_refs, is_block_copy, load, strings  # noqa: E402

# end of each overlay's memory incl. zeroed variables, from the loader table (SLPM_860.88 at 0x2F7AC)
RAM_END = {"BIN/BASE.BIN": 0x8016A668, "BIN/MAIN.BIN": 0x80190D50, "BIN/BATTLE.BIN": 0x80177D10,
           "BIN/INIT.BIN": 0x801BBCE8, "BIN/MENU.BIN": 0x801BBCE8, "BIN/HOUSE.BIN": 0x801CDA58,
           "BIN/CITY.BIN": 0x801A407C, "BIN/ENDING.BIN": 0x801AEDA4}
TRAPS = {"BIN/BASE.BIN": 0x1E9B8, "BIN/INIT.BIN": 0xAB4}     # 46 records
TRAP_SIZE, TRAP_COUNT, TRAP_NAME = 0xB8, 46, 22
UNUSED = {"BIN/HOUSE.BIN": [0x73C], "BIN/CITY.BIN": [0x216C, 0x21C8]}


def show(b):
    out = ""
    for m in re.finditer(CH, b):
        c = m.group()
        if len(c) == 2:
            out += c.decode("cp932")
        elif c[0] < 9 or c[0] > 0x7E:
            out += "{%d}" % c[0] if c[0] < 9 else "{%02X}" % c[0]
        else:
            out += {"\\": "\\\\", "\n": "\\n"}.get(chr(c[0]), chr(c[0]))
    return out


def unshow(t):
    out = b""
    for m in re.finditer(r"\{([+>]\d+)\}|\{([1-8]|[0-9A-F]{2})\}|\\(.)|(.)", t, re.S):
        pos, code, esc, c = m.groups()
        if pos:
            n = int(pos[1:])
            if not 0 < n < 256 or n == 37:          # 37 = "%", which sprintf would take as a format
                raise ValueError(f"{{{pos}}}: 1 to 255, not 37")
            out += bytes([0x0B if pos[0] == "+" else 0x0C, n])
            continue
        out += bytes([int(code, 16)]) if code else (b"\n" if esc == "n" else (esc or c).encode("cp932"))
    return out


def collect(name, d=None):
    """[{off, raw, kind, ptr: [offsets], code: [(lui, low)]}] sorted by offset"""
    d = load(name) if d is None else d
    base = BASES[name]
    mask, w = code_mask(d)
    ptr, code = {}, {}
    for i, x in enumerate(w):
        if not mask[i] and base <= x < base + len(d):
            ptr.setdefault(x - base, []).append(i * 4)
    for t, a, b, k in sorted(set(code_refs(w, mask, base))):
        if k == "addr" and base <= t < base + len(d):
            code.setdefault(t - base, []).append((a, b))
    first_code = mask.index(1) * 4
    found = dict(strings(d, mask))
    for o in set(ptr) | set(code):              # referenced strings without Japanese, in the text area only
        if o < first_code and o not in found:
            m = re.compile(CH + rb"+(?=\0)").match(d, o)
            if m:
                found[o] = m.group()
    traps = {TRAPS[name] + i * TRAP_SIZE for i in range(TRAP_COUNT)} if name in TRAPS else set()
    out = []
    for o, raw in sorted(found.items()):
        p, c = ptr.get(o, []), code.get(o, [])
        if o in traps:
            kind = "slot"
        elif o in UNUSED.get(name, []):
            kind = "unused"
        elif name == "BIN/BASE.BIN" and re.fullmatch(rb"[FXLRGEC]+", raw):
            continue                            # movement scripts of the Baboo, not text
        elif not p and not c or o > first_code and not re.search(rb"(?:[\x81-\x9f][\x40-\xfc]){3}", raw):
            continue                            # graphics / model data that decodes by accident
        else:
            kind = "copy" if any(is_block_copy(w, mask, base, b) for _, b in c) else "ptr"
        out.append({"off": o, "raw": raw, "kind": kind, "ptr": p, "code": c})
    return out


# words of Pete's guess in the crossbreeding shed: text_engine.patch_overlay makes the game copy all 8 bytes of their place
WIDER = {s.encode("cp932"): 7 for s in ("強化種", "野菜", "なにか")}


def room(d, e):
    """bytes available in place, terminator not counted"""
    if e["kind"] == "slot":
        return TRAP_NAME - 1
    if e["raw"] in WIDER and e["kind"] == "copy":
        return WIDER[e["raw"]]
    if e["kind"] in ("copy", "unused"):
        return len(e["raw"])
    return (len(e["raw"]) + 4) // 4 * 4 - 1


def repoint(d, base, e, addr):
    for o in e["ptr"]:
        assert struct.unpack_from("<I", d, o)[0] == base + e["off"]
        struct.pack_into("<I", d, o, addr)
    for hi, lo in e["code"]:
        ori = struct.unpack_from("<I", d, lo)[0] >> 26 == 13
        struct.pack_into("<H", d, lo, addr & 0xFFFF)
        struct.pack_into("<H", d, hi, (addr + (0 if ori else 0x8000)) >> 16)


class Pool:
    """room for text in the executable (text_engine.POOL), shared by all program files; same text stored once"""

    def __init__(self, start, end, movable=()):
        self.movable = movable
        self.start, self.end, self.data, self.known = start, end, bytearray(), {}
        self.places = {}                            # (file, offset) -> address, for texts whose code is patched

    def add(self, t):
        if t not in self.known:
            if self.start + len(self.data) + len(t) > self.end:
                raise ValueError(f"text pool full ({self.end - self.start} bytes)")
            self.known[t] = self.start + len(self.data)
            self.data += t
        return self.known[t]


def build(name, new, d=None, move_all=False, pool=None):
    """new: {offset: bytes}. Longer strings go to space freed by other strings of the file, then to the pool.
    move_all (test only): every string goes behind the overlay's variables, memory the game really uses."""
    src = load(name) if d is None else d
    base, d = BASES[name], bytearray(src)
    entries = collect(name, src)
    unknown = set(new) - {e["off"] for e in entries}
    if unknown:
        raise ValueError(f"{name}: no string at {[hex(o) for o in unknown]}")
    moved, free = [], []
    for e in entries:
        t = new.get(e["off"], e["raw"])
        if t == e["raw"] and not move_all:
            continue
        if e["kind"] == "unused":
            continue
        size = room(d, e)
        if t == e["raw"] and e["kind"] != "ptr":
            continue
        if pool and (name, e["off"]) in pool.movable:
            e["now"] = pool.places[name, e["off"]] = pool.add(t + b"\0" * (4 - len(t) % 4))
            for o in e["ptr"]:
                struct.pack_into("<I", d, o, e["now"])
            e["code"] = []
            continue
        if len(t) <= size and not (move_all and e["kind"] == "ptr"):
            d[e["off"]:e["off"] + size] = t.ljust(size, b"\0")
            used = (len(t) + 4) // 4 * 4            # a shorter line leaves room for others
            if e["kind"] == "ptr" and size + 1 > used:
                free.append([e["off"] + used, size + 1 - used])
        elif e["kind"] != "ptr":
            raise ValueError(f"{name}:{e['off']:06X} ({e['kind']}): {len(t)} bytes, only {size} possible")
        else:
            moved.append((e, t))
            if not move_all:
                d[e["off"]:e["off"] + size + 1] = bytes(size + 1)
                free.append([e["off"], size + 1])
    joined = []
    for f in sorted(free):                          # neighbouring gaps become one
        if joined and sum(joined[-1]) == f[0]:
            joined[-1][1] += f[1]
        else:
            joined.append(f)
    free = joined
    tail = bytearray()
    at = (RAM_END[name] + 3) // 4 * 4
    for e, t in sorted(moved, key=lambda x: -len(x[1])):
        t = t + b"\0" * (4 - len(t) % 4)
        f = min((f for f in free if f[1] >= len(t)), key=lambda f: f[1], default=None)
        if f:
            d[f[0]:f[0] + len(t)] = t
            addr = base + f[0]
            f[0] += len(t)
            f[1] -= len(t)
        elif pool:
            addr = pool.add(t)
        elif move_all:
            addr = at + len(tail)
            tail += t
        else:
            raise ValueError(f"{name}:{e['off']:06X}: {len(t)} bytes do not fit inside the file and there is no pool")
        repoint(d, base, e, addr)
        e["now"] = addr
    if moved and not tail:                          # one lui may serve several strings: look at every reference again
        mask, w = code_mask(bytes(d))
        refs = {(a, b): t for t, a, b, k in code_refs(w, mask, base) if k == "addr"}
        for e in entries:
            for c in e["code"]:
                if refs.get(c) != e.get("now", base + e["off"]):
                    raise ValueError(f"{name}:{e['off']:06X}: code reference {c} broken by a moved string")
    if tail:
        d += bytes(at - base - len(d)) + tail
    return bytes(d)


TEXT_FILES = [n for n in BASES if n in RAM_END]


def dump(path):
    n = 0
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("key\tja\tspeaker\tscene\tsection\tkind\n")
        for name in TEXT_FILES:
            sec = name[4:-4]
            for e in collect(name):
                f.write(f"{sec}:{e['off']:06X}\t{show(e['raw'])}\t\t\t{sec}\t{e['kind']}\n")
                n += 1
    print(f"{n} strings -> {path}")


# parts whose boxes are not 216 pixels wide: lines are left as they are
OTHER_WIDTH = ("Trap help", "Item page", "Name screen", "Save and load", "Contests", "Calendar", "Contest: judges", "Contest: one line", "Farmer Ranking", "AstroNet", "Ending: cert")


def balance(text):
    """dialogue whose last line would be one lonely word: breaks it into lines of similar length (same number of lines)"""
    import fit
    body = text[:-2] if text.endswith("\\n") else text
    if "\\n" in body or "%" in body or "{>" in body:
        return text
    b = unshow(body)
    lines = fit.lines(b)
    widest = max((w for _, w in lines), default=0)
    if len(lines) < 2 or lines[-1][1] * 5 > widest * 2:
        return text
    limit = next(x for x in range(widest // 2, 217) if len(fit.lines(b, x)) == len(lines))
    parts = [p for p, _ in fit.lines(b, limit)]
    if not all(p.endswith(b" ") for p in parts[:-1]):
        return text
    words, out = body.split(" "), []
    for p in parts[:-1]:
        n = p.count(b" ")
        out.append(" ".join(words[:n]))
        words = words[n:]
    return "\\n".join(out + [" ".join(words)]) + text[len(body):]


def edits(path):
    """{key: new text}. A file without a header: key <TAB> text. A folder (translation/): every .tsv in it, columns Key and English
    (the way a spreadsheet program saves them, empty = not translated), on top of the texts that are exactly a glossary term."""
    if not os.path.isdir(path):
        rows = (x.rstrip("\n").split("\t") for x in open(path, encoding="utf-8") if x.strip() and x[0] != "#")
        return {r[0]: r[1] for r in rows}
    import glossary
    new, seen = glossary.names()[0], {}
    for f in sorted(os.listdir(path)):
        if f.endswith(".tsv"):
            for r in csv.DictReader(open(os.path.join(path, f), encoding="utf-8-sig", newline=""), delimiter="\t"):
                if r["Key"] in seen:
                    raise ValueError(f"{r['Key']} is in {seen[r['Key']]} and in {f}")
                seen[r["Key"]] = f
                if r["English"]:                    # a space behind a button sign would be as wide as a Japanese one
                    t = re.sub(r"([○△×□■]) (?=[!-~])", r"\1{+4}", r["English"])
                    new[r["Key"]] = t if r["Part"].startswith(OTHER_WIDTH) else balance(t)
    return new


def apply(tsv, out):
    import text_engine as te
    new, pool = {}, Pool(te.POOL, te.POOL_END, te.MOVABLE)
    for key, text in edits(tsv).items():
        sec, off = key.split(":")
        new.setdefault(f"BIN/{sec}.BIN", {})[int(off, 16)] = unshow(text)
    for name, strings_ in te.TEXT_DEFAULTS.items():
        new[name] = {**strings_, **new.get(name, {})}
    for name in [n for n in TEXT_FILES if n in new or n in te.OVERLAYS]:
        n = new.get(name, {})
        src, d = load(name), te.patch_overlay(name, build(name, n, pool=pool), pool.places)
        dst = os.path.join(out, *name.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            f.write(d)
        assert len(src) == len(d)
        print(f"{dst}: {len(n)} strings")
    exe, _ = te.patch(load(te.EXE))
    exe = bytearray(exe)
    exe[te.POOL - te.A2F:te.POOL - te.A2F + len(pool.data)] = pool.data
    import pictures
    with open(os.path.join(out, te.EXE), "wb") as f:
        f.write(pictures.patch_exe(exe, te.POOL - 64))
    with open(os.path.join(out, pictures.PKG), "wb") as f:
        f.write(pictures.patch_pkg(load(pictures.PKG)))
    print(f"{os.path.join(out, pictures.PKG)}: words of pictures.tsv")
    print(f"{os.path.join(out, te.EXE)}: text engine, pool {len(pool.data)} of {te.POOL_END - te.POOL} bytes used")


def cstr(d, o):
    return bytes(d[o:d.index(0, o)])


def check():
    from collections import Counter
    total = 0
    for name in TEXT_FILES:
        d, base = load(name), BASES[name]
        ent = collect(name)
        total += len(ent)
        assert all(unshow(show(e["raw"])) == e["raw"] for e in ent), name
        assert build(name, {e["off"]: unshow(show(e["raw"])) for e in ent}) == d, name
        # move every movable string; wipe the old places; every reference must still find its text
        m = bytearray(build(name, {}, move_all=True))
        touched = set()
        for e in ent:
            for o in e["ptr"]:
                touched.update(range(o, o + 4))
            for hi, lo in e["code"]:
                touched.update((hi, hi + 1, lo, lo + 1))
        assert all(m[i] == d[i] or i in touched for i in range(len(d))), name
        for e in ent:
            if e["kind"] == "ptr":
                m[e["off"]:e["off"] + len(e["raw"])] = b"\xEE" * len(e["raw"])
        mask, w = code_mask(bytes(m[:len(d)]))
        found = {}
        for t, a, b, k in code_refs(w, mask, base):
            found.setdefault((a, b), set()).add(t)
        refs = 0
        for e in ent:
            if e["kind"] != "ptr":
                continue
            for a in [struct.unpack_from("<I", m, o)[0] for o in e["ptr"]] + [t for r in e["code"] for t in found[r]]:
                assert cstr(m, a - base) == e["raw"], (name, hex(e["off"]))
                refs += 1
        size = sum(len(e["raw"]) for e in ent)
        print(f"{name:15} {len(ent):5} strings {size:7,} bytes  {dict(Counter(e['kind'] for e in ent))}  {refs} references ok")
    print(f"{total} strings: rebuild identical, every reference follows its moved string")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:2] == ["dump"] and len(sys.argv) == 3:
        dump(sys.argv[2])
    elif sys.argv[1:2] == ["apply"] and len(sys.argv) == 4:
        apply(sys.argv[2], sys.argv[3])
    elif sys.argv[1:] == ["check"]:
        check()
    else:
        sys.exit(__doc__)
