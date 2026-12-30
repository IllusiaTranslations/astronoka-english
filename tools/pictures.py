#!/usr/bin/env python3
"""Astronoka: English words in the pictures (menu buttons, tabs, date line). Words: ../pictures.tsv.

  python pictures.py preview out.png      one sheet of each kind, before and after
  python pictures.py check                does every word fit?
(script.py apply writes the changed DATA.PKG and executable.)

Where: DATA.PKG holds 8-bit sheets whose right part is really 4-bit, twice as wide (buttons); the executable holds two 4-bit sheets
(0x5BE30 date line, 0x636B0 tabs) and the save / load buttons (0x6B3D0). In all of them colour 1 = letters, 2 = their shadow.
The letters are the game's own font. The pictures keep size and place, only pixels change.
Date line: glyph rectangles at 80056CF8 (u, v, w, h), drawn from right to left by 80031C70; patched to "Yr1 1/16 Mon Sp".
"""
import collections, os, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import text_engine as te  # noqa: E402
import tim_tool  # noqa: E402
from mips_tool import asm  # noqa: E402
from refs import load  # noqa: E402

PKG = "DATA.PKG"
STEP = 0x1E800
FARM = [0x74A800 + i * STEP for i in range(16)]
SHOP = [0x943000, 0x958800, 0x96E000, 0x983800, 0xBE4000, 0xBF9800, 0xC0F000, 0xC24800]
TOWN = [0xB74000, 0xB90000, 0xBAC000, 0xBC8000]
# sheet: file, TIM offsets, columns (x in 4-bit pixels, width, row distance)
SHEETS = {"farm": (PKG, FARM, [(768, 88, 24), (856, 88, 24), (944, 80, 20)]),
          "shop": (PKG, SHOP, [(640, 80, 20)]),
          "town": (PKG, TOWN, [(768, 80, 20), (848, 80, 20)]),
          "night": (PKG, [0x24FC800], [(640, 80, 20), (768, 88, 24)]),
          "tabs": (te.EXE, [0x636B0], [(0, 64, 16)]),
          "card": (te.EXE, [0x6B3D0], [(0, 88, 24)])}
DATE, GLYPHS = 0x5BE30, 0x80056CF8
# the licence of the opening (4-bit, left part of the title sheet): stamp, and printed brackets around words that INIT:003F58 writes
LICENCE = 0x24E0000
STAMP = (124, 37, 187, 51)                  # inside of the stamp's frame
BRACKETS = [(61, 82), (76, 58), (151, 82)]  # top row and left edge of the right bracket; words start at x = 20
STAMP_FONT = {                              # as tall and thin as the Japanese characters were
    "A": ".##. #..# #..# #..# #### #..# #..# #..# #..#", "E": "#### #... #... #... ###. #... #... #... ####",
    "F": "#### #... #... #... ###. #... #... #... #...", "I": "# # # # # # # # #", "L": "#... #... #... #... #... #... #... #... ####",
    "M": "#...# ##.## ##.## #.#.# #.#.# #.#.# #...# #...# #...#", "N": "#...# ##..# ##..# #.#.# #.#.# #.#.# #..## #..## #...#",
    "O": ".##. #..# #..# #..# #..# #..# #..# #..# .##.", "R": "###. #..# #..# #..# ###. ##.. #.#. #.#. #..#",
    "S": ".##. #..# #... #... .##. ...# ...# #..# .##.", "T": "##### ..#.. ..#.. ..#.. ..#.. ..#.. ..#.. ..#.. ..#..",
    "W": "#...# #...# #...# #.#.# #.#.# #.#.# #.#.# .#.#. .#.#.", " ": ". . . . . . . . ."}
# row distance: (height of the button, where the 11 letter rows start). The original letters fill rows 2-12 of the tall buttons and
# 2-10 of the others; capitals are 9 rows, so they go to 3-11 and 2-10, tails one row further down, then the shadow
HEIGHT = {24: (17, 2), 20: (15, 1), 16: (14, 1)}
MARGIN = {24: 4, 20: 4, 16: 3}              # free columns between the last letter and the rounded end
BODY = 15                                   # rows of a button that can hold letters
NARROW = {"M": ("#.....#", "##...##", "##...##", "#.#.#.#", "#.#.#.#", "#..#..#", "#..#..#", "#.....#", "#.....#"),
          "W": ("#.....#", "#.....#", "#.....#", "#..#..#", "#..#..#", "#.#.#.#", "#.#.#.#", ".#...#.", ".#...#.")}


def words():
    out = {}
    for line in open(os.path.join(HERE, "..", "pictures.tsv"), encoding="utf-8"):
        line = line.rstrip("\n")
        if line and not line.startswith("#"):
            s, c, r, ja, en = line.split("\t")[:5]
            out.setdefault(s, {})[int(c), int(r)] = en
    return out


_exe = load(te.EXE)


def letters(word, narrow=False):
    """rows (11) of '#' / '.', letters one empty column apart"""
    rows = [""] * 11
    for k, ch in enumerate(word):
        if ch == " ":
            add = ["..."] * 11
        elif narrow and ch in NARROW:
            add = ["." * 7, *NARROW[ch], "." * 7]
        else:
            o = te.ASCII + 2 * ord(ch) - te.A2F
            g = [format(v, "016b")[:12].replace("0", ".").replace("1", "#") for v in te.glyph(_exe, _exe[o] << 8 | _exe[o + 1])]
            on = [i for i in range(12) if any(r[i] == "#" for r in g)]
            add = [r[on[0]:on[-1] + 1] for r in g]
        rows = [a + ("." if k else "") + b for a, b in zip(rows, add)]
    return rows


class Sheet:
    """4-bit view of a TIM's pixels, 8-bit ones twice as wide"""

    def __init__(self, data, at):
        self.t = tim_tool.Tim(data, at)
        self.w = self.t.words * 4
        self.p = bytearray(v for b in self.t.raw for v in (b & 15, b >> 4))

    def get(self, x, y):
        return self.p[y * self.w + x]

    def set(self, x, y, v):
        self.p[y * self.w + x] = v

    def write(self, data):
        b = bytes(a | c << 4 for a, c in zip(self.p[::2], self.p[1::2]))
        data[self.t.data_at:self.t.data_at + len(b)] = b


def stamp(sheet, rows, x, y, box):
    """letters in colour 1, shadow (2) one pixel right and down; box = (x0, y0, x1, y1) that must hold both"""
    ink = {(x + i, y + j) for j, r in enumerate(rows) for i, c in enumerate(r) if c == "#"}
    for i, j in ink | {(i + 1, j + 1) for i, j in ink}:
        if not (box[0] <= i < box[2] and box[1] <= j < box[3]):
            raise ValueError("does not fit")
        sheet.set(i, j, 1 if (i, j) in ink else 2)


def buttons(sheet, columns, todo, name):
    for c, (x, w, step) in enumerate(columns):
        rows = sorted(r for k, r in todo if k == c)
        old = [[[sheet.get(x + i, r * step + j) for i in range(w)] for j in range(BODY)] for r in rows]
        high, top = HEIGHT[step]                    # the flat part: columns with the full top (7) and bottom (3) edge
        flat = [i for i in range(w) if sheet.get(x + i, rows[0] * step) == 7 and sheet.get(x + i, rows[0] * step + high - 1) == 3]
        left, right = flat[0], flat[-1] + 1 - MARGIN[step]
        blank = []
        for j in range(BODY):                       # the empty button: what is there when no letter covers it
            row = [collections.Counter(b[j][i] for b in old if b[j][i] not in (1, 2)) for i in range(w)]
            body = sum((row[i] for i in range(10, w - 12)), collections.Counter()).most_common(1)
            blank.append([n.most_common(1)[0][0] if n else body[0][0] if body and 8 <= i < w - 6 else None for i, n in enumerate(row)])
        for k, r in enumerate(rows):
            for j in range(BODY):
                for i in range(w):
                    if old[k][j][i] in (1, 2) and blank[j][i] is not None:
                        sheet.set(x + i, r * step + j, blank[j][i])
            g = letters(todo[c, r])
            try:
                stamp(sheet, g, x + right - len(g[0]), r * step + top, (x + left, r * step + 1, x + flat[-1] + 1, r * step + high - 1))
            except ValueError:
                raise ValueError(f"pictures.tsv: {name} {c} {r}: {todo[c, r]!r} is {len(g[0])} pixels wide, room for {right - left}") from None


def licence(s, todo):
    x0, y0, x1, y1 = STAMP
    paper = 5
    ink = {(x, y): s.get(x, y) for x in range(x0, x1) for y in range(y0, y1) if s.get(x, y) != paper}
    word = todo[0, 0]
    if set(word) - set(STAMP_FONT):
        raise ValueError(f"pictures.tsv: {word!r}: the stamp only has the letters {''.join(STAMP_FONT)}")
    glyphs = [STAMP_FONT[c].split() for c in word]
    wide = sum(len(g[0]) for g in glyphs) + len(glyphs) - 1
    if wide > x1 - x0 - 2:
        raise ValueError(f"pictures.tsv: {word!r} is {wide} pixels wide, the stamp has room for {x1 - x0 - 2}")
    for x, y in ink:
        s.set(x, y, paper)
    x = x0 + (x1 - x0 - wide) // 2
    for g in glyphs:
        for j, row in enumerate(g):
            for i, c in enumerate(row):
                if c == "#":                        # the uneven colour of the nearest old ink
                    at = (x + i, y0 + 3 + j)
                    s.set(*at, ink[min(ink, key=lambda p: ((p[0] - at[0]) ** 2 + (p[1] - at[1]) ** 2, p))])
        x += len(g[0]) + 1
    for r, (top, old) in enumerate(BRACKETS):
        new = 20 + len(letters(todo[1, r])[0]) + 2  # as far from the word as the left one
        part = [[s.get(old - 2 + i, top + j) for i in range(8)] for j in range(11)]
        if new > old:
            raise ValueError(f"pictures.tsv: {todo[1, r]!r} is too wide for its line on the licence")
        for j in range(11):
            for i in range(8):
                s.set(old - 2 + i, top + j, paper)
        for j in range(11):
            for i in range(8):
                s.set(new - 2 + i, top + j, part[j][i])


LOGO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "illusia_logo.png")
LOGO_ROW, LOGO_FIRST = 6, 16                    # palette row; its colours 0-15 belong to the copyright line


def logo(d):
    """the translator's logo (with transparency), shrunk to te.LOGO_SIZE, into the empty corner of the title screen's picture; drawn by `logo` in text_engine.py.
    Solid pixels cover what is behind them; the glow (STP bit) is added to it"""
    from PIL import Image
    im, t = Image.open(LOGO).convert("RGBA"), tim_tool.Tim(bytes(d), 0)
    x0, y0 = te.LOGO_SHEET
    w, h = te.LOGO_SIZE
    if im.width * h != im.height * w:
        raise ValueError(f"{LOGO}: {im.size}, must have the shape of {w} x {h}")
    im = im.convert("RGBa").resize((w, h), Image.LANCZOS).convert("RGBA")
    px = []
    for r, g, b, a in (im.getpixel((x, y)) for y in range(h) for x in range(w)):
        c = [(v * a // 255 * 31 + 127) // 255 for v in (r, g, b)]
        px.append(None if not any(c) else (*c, 0 if a >= 200 else 1))
    count = collections.Counter(p for p in px if p)
    keep = [c for c, _ in count.most_common(256 - LOGO_FIRST)]      # the few rarest colours: nearest one of the same kind
    near = {c: min((k for k in keep if k[3] == c[3]), key=lambda k: sum((p - q) ** 2 for p, q in zip(k, c))) for c in count}
    pal = t.pal_at + 512 * LOGO_ROW + 2 * LOGO_FIRST
    assert not any(d[pal:pal + 2 * (256 - LOGO_FIRST)]), "colours in use"
    for i, (r, g, b, stp) in enumerate(keep):
        struct.pack_into("<H", d, pal + 2 * i, r | g << 5 | b << 10 | stp << 15)
    for y in range(h):
        at = t.data_at + (y0 + y) * t.words * 2 + x0
        assert not any(d[at:at + w]), "part of the picture in use"
        d[at:at + w] = bytes(0 if not p else LOGO_FIRST + keep.index(near[p]) for p in px[y * w:y * w + w])


def date_line(exe, todo):
    """new glyphs for the date; returns {glyph number: (u, v, w, h)}"""
    s = Sheet(bytes(exe), DATE)
    rect = {g: tuple(exe[GLYPHS - te.A2F + 4 * g + i] for i in range(4)) for g in range(0x22)}
    new = {}

    def cell(word, x, y, w, h=12, gap=0):
        g = letters(word, True)
        for j in range(h):
            for i in range(w):
                s.set(x + i, y + j, 0)
        try:
            stamp(s, g, x, y, (x, y, x + w, y + h))
        except ValueError:
            raise ValueError(f"pictures.tsv: {word!r} is {len(g[0]) + 1} pixels wide, room for {w}") from None
        return x, y, len(g[0]) + 1 + gap, h

    ink = [v for v, _ in collections.Counter(s.get(x, y) for x in range(120, 140) for y in range(12, 24)).most_common()
           if v not in (0, 1, 2)][0]                # Sunday has its own red
    x, y, w, h = rect[0x0F]
    for j in range(h):                              # year, month, day signs: 46 pixels side by side
        for i in range(46):
            s.set(x + i, y + j, 0)
    new[0x0F] = cell(todo["date"][0, 0], x, y, 15, gap=1)
    sx, sy, sw, sh = rect[0x1F]                     # the slash stands one pixel higher than the digits: move it down
    for j in reversed(range(sh)):
        for i in range(sw):
            s.set(sx + i, sy + j, s.get(sx + i, sy + j - 1) if j else 0)
    new[0x10] = (*rect[0x1F][:2], 8, h)             # month: the sheet's own narrow slash
    new[0x11] = (x + 42, y, 4, h)                   # after the day: nothing
    space = [[x + 16, 26, y], [0, 140, 12]]         # free places for the weekdays: x, pixels, row
    for i in range(140):
        for j in range(12, 24):
            s.set(i, j, 0)
    for k in sorted(range(7), key=lambda k: -len(letters(todo["weekday"][0, k], True)[0])):
        need = len(letters(todo["weekday"][0, k], True)[0]) + 1 + 3        # shadow, gap to the season
        a = min((a for a in space if a[1] >= need), key=lambda a: a[1] - need, default=None)
        if not a:
            raise ValueError("pictures.tsv: the weekdays are too wide together")
        new[0x12 + k] = cell(todo["weekday"][0, k], a[0], a[2], need, gap=3)
        for i in range(need):
            for j in range(h):
                if k == 6 and s.get(a[0] + i, a[2] + j) == 1:
                    s.set(a[0] + i, a[2] + j, ink)
        a[0], a[1] = a[0] + need, a[1] - need
    for k in range(4):
        x, y, w, h = rect[0x19 + k]
        cell(todo["season"][0, k], x, y, w)
    s.write(exe)
    return new


def patch_exe(exe, tail):
    """pictures of the executable and the order of the date line; tail = free address for 8 instructions"""
    exe, todo = bytearray(exe), words()
    for name in ("tabs", "card"):
        for at in SHEETS[name][1]:
            s = Sheet(bytes(exe), at)
            buttons(s, SHEETS[name][2], todo[name], name)
            s.write(exe)
    for g, r in date_line(exe, todo).items():
        exe[GLYPHS - te.A2F + 4 * g:GLYPHS - te.A2F + 4 * g + 4] = bytes(r)

    def put(a, old, new):
        have = list(struct.unpack_from(f"<{len(old)}I", exe, a - te.A2F))
        if have != old:
            raise ValueError(f"{a:08X}: unexpected original code")
        struct.pack_into(f"<{len(new)}I", exe, a - te.A2F, *new)

    # "year" sign in front of the number instead of behind it. s2 = x (right edge of what comes next), s4 = y
    put(0x80031E64, [0x06C0001B], [0x06C0005F])                          # no year: straight to the end
    put(0x80031E6C, [0x2404000F, 0x02402821, 0x0C00C642, 0x02803021], [0x2652FFFB, 0, 0, 0])     # only a gap of 5
    put(0x80031E84, [0x02429023], [0])
    put(0x80031ED4, [0x0800C7F9, 0x02401021], asm([("j", tail), ("nop",)]))
    put(tail, [0] * 8, asm([("addiu", "a0", "zero", 0x0F), ("addu", "a1", "s2", "zero"), ("jal", 0x80031908),
                            ("addu", "a2", "s4", "zero"), ("j", 0x80031FE4), ("subu", "v0", "s2", "v0"), ("nop",), ("nop",)]))
    return bytes(exe)


def patch_pkg(d):
    d, todo = bytearray(d), words()
    for name, (f, places, columns) in SHEETS.items():
        if f == PKG:
            for at in places:
                s = Sheet(bytes(d[at:at + 0x40000]), 0)
                buttons(s, columns, todo[name], name)
                part = bytearray(d[at:at + 0x40000])
                s.write(part)
                d[at:at + 0x40000] = part
    part = bytearray(d[LICENCE:LICENCE + 0x40000])
    s = Sheet(bytes(part), 0)
    licence(s, todo["licence"])
    s.write(part)
    logo(part)
    d[LICENCE:LICENCE + 0x40000] = part
    return bytes(d)


def preview(out):
    from PIL import Image
    pkg = load(PKG)
    new, exe, exe2 = patch_pkg(pkg), load(te.EXE), bytearray(load(te.EXE))
    exe2 = patch_exe(exe2, te.CODE)
    pal = [(60, 40, 70), (255, 255, 255), (20, 20, 20)] + [(40 + 12 * i, 70 + 12 * i, 100 + 9 * i) for i in range(13)]
    parts = [(pkg, new, 0x74A800, (768, 0, 1024, 224)), (pkg, new, 0xB74000, (768, 0, 928, 224)), (pkg, new, 0x24FC800, (640, 0, 856, 224)),
             (exe, exe2, 0x636B0, (0, 0, 64, 150)), (exe, exe2, DATE, (0, 0, 140, 36)), (exe, exe2, 0x6B3D0, (0, 0, 88, 48))]
    W = Image.new("RGB", (sum(b[2] - b[0] + 8 for *_, b in parts), 460), (90, 60, 90))
    x = 0
    for a, b, at, box in parts:
        for k, d in enumerate((a, b)):
            s = Sheet(bytes(d), at)
            im = Image.new("RGB", (box[2] - box[0], box[3] - box[1]))
            im.putdata([pal[s.get(i, j)] for j in range(box[1], box[3]) for i in range(box[0], box[2])])
            W.paste(im, (x, 230 * k))
        x += box[2] - box[0] + 8
    W.resize((W.width * 2, W.height * 2), 0).save(out)


if __name__ == "__main__":
    if sys.argv[1:2] == ["preview"] and len(sys.argv) == 3:
        preview(sys.argv[2])
    elif sys.argv[1:] == ["check"]:
        patch_pkg(load(PKG))
        patch_exe(load(te.EXE), te.CODE)
        print("every word fits")
    else:
        sys.exit(__doc__)
