#!/usr/bin/env python3
"""Astronoka text engine patch: proportional letters and word wrap for plain ASCII text.

  python text_engine.py OUT_FOLDER [--gap 1] [--space 4]     writes OUT_FOLDER/SLPM_860.88 (from Dump/)

What changes in the game:
- single-byte ASCII is drawn with each letter's own width (the game's own letters, not redrawn).
  Two-byte characters, full-width Latin included, keep the 12-pixel pitch, so Japanese screens do not move.
- an ASCII word that does not fit the rest of the line moves to the next line as a whole.
- an ASCII character is rasterised once per frame (twice if also in a selected row) and reused: the game can only hold 210 characters per frame.
- speech bubbles and message boxes that size themselves to their text use the new widths; ASCII text without
  line breaks is wrapped at 216 pixels there (18 Japanese characters). Lists (one string per row) never wrap.
- a space keeps 12 pixels when no ASCII character comes before it on the line (padding in Japanese text).
- 80 KB of memory for text (POOL): the game has two drawing buffers of 163,200 bytes; the fullest list seen in play is
  39 KB (tools/measure.lua), so each is cut to BUFFER bytes. The room is always in memory and part of this file.
- the Astronet reader in HOUSE splits its text into lines itself: now with the same widths and whole words.
- names of crops: words separated by spaces, at most 39 letters and 190 pixels (else without the quality word).
- names the game lays over a row of two-byte spaces (tables in MAIN, HOUSE, INIT) are padded to the pixel instead.
- sprintf pads numbers with a space as wide as a digit. New control bytes for tables: 0B n = skip n pixels, 0C n = go to
  x = n from the left edge (in the script: {+n} and {>n}).
- player names: typed letters are stored as plain ASCII, so they are narrow inside sentences; up to 8 letters instead
  of 5 (Japanese letters: still 5, the stored field is too small for more); the name screen opens on the capital letters.
  Memory card titles get the name in full-width letters, as they expect.
- "," is a real comma (the game turns it into a Japanese one), "~" a tilde.

Original code (SLPM_860.88): 800329B0 draw_text(str, short rect[4], flags), 80032200 draw_char(code, x, y, colour),
8003262C end of frame: upload the characters.
"""
import argparse, os, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from mips_tool import asm  # noqa: E402
from refs import load  # noqa: E402

EXE = "SLPM_860.88"
A2F = 0x80010000 - 0x800
TEXT, TEXT_END = 0x800329B0, 0x80032C90     # draw_text, rewritten
CAVE1, CAVE1_END = 0x80032878, 0x800329B0   # measure_text: never called
CAVE2, CAVE2_END = 0x8002CEB4, 0x8002D270   # CdControl / CdControlF / CdControlB: never called
DRAW_CHAR, KINSOKU, ICON = 0x80032200, 0x800327D8, 0x80031908
ASCII, KANA = 0x80056D5C, 0x80056D1C        # code tables, indexed with the byte (ASCII) / byte - 0xA0
WIDTH, CACHE = CAVE2, CAVE2 + 96            # one byte per character 20..7F
CACHE_SIZE = 128 + 96                       # second half: characters of selected rows, rasterised differently
HELP = CACHE + CACHE_SIZE
COUNT = 0x48                                # gp offset: characters rasterised this frame (max 210)
LIMIT = 216                                 # widest self-sizing bubble
PAGE = 264                                  # the same for texts that start with [ (help page of a trap)
REDRAW = 0x100                              # colour flag: quad only, the picture is there already
BUF1, BUF_OLD, BUF_END = 0x8005B890, 0x27D80, 0x800AB390    # drawing buffers, back to back; the font tables follow
BUFFER = 0x1E000                            # new size of each
CODE = BUF1 + 2 * BUFFER                    # freed room: first more of our code, then text
LOGO_SIZE, LOGO_SHEET, LOGO_AT = (64, 32), (304, 160), (253, 203)       # translator's logo: size, place in the title picture (x even), on the screen
COPYRIGHT_X = 24                            # title screen: line moved left (was 52) to make room for it
POOL, POOL_END = CODE + 0x900, BUF_END - 128
NAME_BUF = POOL_END                          # 128 bytes: the name of a crop being put together
NAME_MAX, NAME_BYTES = 8, 10                # letters in the name screen; bytes stored (without the 0)
SPRINTF, STRCPY, MEMCPY, STRLEN = 0x80011CA0, 0x80011BA0, 0x800119D0, 0x80011BF0
SKIP, COLUMN, FIGURE = 0x0B, 0x0C, 0x1F     # new control bytes: skip n pixels, go to x = n, space as wide as a digit
DIGIT = 8
TITLE_COLUMN = 96                           # date in the save list; the widest name is 80
CODES = {",": "，", "~": "～"}
CELL = 12
REDRAWN = {"/": (7, 7, 6, 6, 5, 5, 5, 4, 4, 3, 3)}     # column of the pixel in each row; the game's own "/" is 11 wide, a digit 8


def hi(a):
    return (a + 0x8000) >> 16


def lo(a):
    return ((a & 0xFFFF) ^ 0x8000) - 0x8000


def glyph_place(d, code):
    lead, b = code >> 8, code & 0xFF
    table, font = {0x81: (0x800AB390, 0x800AB7EC), 0x82: (0x800AB44F, 0x800AC48E)}[lead]
    return font + d[table - A2F + b - 0x40 - (b >> 7)] * 22 - A2F


def glyph(d, code):
    """11 rows, bit 15 = leftmost pixel"""
    return struct.unpack_from("<11H", d, glyph_place(d, code))


def widths(d, gap, space):
    """{char: (empty columns on the left, advance)}; digits share one advance"""
    out = {" ": (0, space)}
    for c in map(chr, range(0x21, 0x7F)):
        o = ASCII + ord(c) * 2 - A2F
        rows = glyph(d, d[o] << 8 | d[o + 1])
        ink = [x for x in range(CELL) if any(r >> 15 - x & 1 for r in rows)]
        out[c] = (ink[0], min(15, ink[-1] - ink[0] + 1 + gap))
    digit = max(out[c][1] for c in "0123456789") - 1       # "4" is 2 wider than the others: 1 pixel gap for it
    for c in "0123456789":
        b, a = out[c]
        out[c] = (max(0, b - (digit - a) // 2), digit)
    return out


def helpers():
    """word_width, draw (with reuse), raster hook, end-of-frame hook"""
    W, C = WIDTH - 0x20, CACHE - 0x20
    return [
        # word_width(a0 = first letter) -> v0; changes t0-t3 only
        ("word", None),
        ("addu", "t1", "a0", "zero"), ("addiu", "v0", "zero", 0),
        ("lui", "t0", hi(W)), ("addiu", "t0", "t0", lo(W)),
        ("w1", None),
        ("lbu", "t2", 0, "t1"), ("addiu", "t1", "t1", 1),
        ("addiu", "t3", "t2", -1), ("sltiu", "t3", "t3", 8), ("bne", "t3", "zero", "w1"),    # colours 01-08
        ("addiu", "t3", "t2", -0x21), ("sltiu", "t3", "t3", 0x5E), ("beq", "t3", "zero", "w2"),
        ("addu", "t3", "t0", "t2"),
        ("lbu", "t3", 0, "t3"), ("nop",), ("andi", "t3", "t3", 15),
        ("j", "w1"), ("addu", "v0", "v0", "t3"),
        ("w2", None), ("jr", "ra"), ("nop",),

        # draw(a0 = code, a1 = x, a2 = y, a3 = colour, s1 = ASCII or 0) -> v0 = quad or 0
        ("draw", None),
        ("bne", "s1", "zero", "d1"), ("nop",), ("j", DRAW_CHAR), ("nop",),
        ("d1", None),
        ("lui", "t0", hi(C)), ("addiu", "t0", "t0", lo(C)), ("addu", "t0", "t0", "s1"),
        ("andi", "v0", "a3", 0x80), ("addu", "t0", "t0", "v0"),
        ("lbu", "t1", 0, "t0"), ("lw", "t2", COUNT, "gp"),
        ("bne", "t1", "zero", "d2"), ("sltiu", "v0", "t2", 210),
        ("beq", "v0", "zero", "d3"), ("addiu", "t1", "t2", 1), ("sb", "t1", 0, "t0"),
        ("d3", None), ("j", DRAW_CHAR), ("nop",),
        ("d2", None),
        ("addiu", "sp", "sp", -0x18), ("sw", "ra", 0x10, "sp"), ("sw", "t2", 0x14, "sp"),
        ("addiu", "t1", "t1", -1), ("sw", "t1", COUNT, "gp"),
        ("jal", DRAW_CHAR), ("ori", "a3", "a3", REDRAW),
        ("lw", "ra", 0x10, "sp"), ("lw", "t2", 0x14, "sp"), ("addiu", "sp", "sp", 0x18),
        ("jr", "ra"), ("sw", "t2", COUNT, "gp"),

        # inside draw_char, quad finished: skip the rasteriser when the picture exists
        ("raster", None),
        ("andi", "v0", "t7", REDRAW), ("beq", "v0", "zero", "r1"), ("andi", "v0", "t3", 0x8000),
        ("jr", "ra"), ("addu", "v0", "t0", "zero"),
        ("r1", None), ("beq", "v0", "zero", "r2"), ("addiu", "t1", "t5", -0x40), ("addiu", "t1", "t5", -0x41),
        ("r2", None), ("j", 0x8003235C), ("nop",),

        # end of frame: forget the pictures
        ("flush", None),
        ("sw", "zero", COUNT, "gp"), ("lui", "v0", hi(CACHE)), ("addiu", "v0", "v0", lo(CACHE)),
        ("addiu", "v1", "v0", CACHE_SIZE),
        ("f1", None), ("sw", "zero", 0, "v0"), ("addiu", "v0", "v0", 4), ("bne", "v0", "v1", "f1"), ("nop",),
        ("lw", "ra", 0x10, "sp"), ("j", 0x80032658), ("nop",),
    ]


def measure_calls(m):
    """the three copies of the old measuring loop (start, end, replacement). The game adds 1 to the width
    afterwards; without `less` a full line would make the box wider than LIMIT and draw_text break elsewhere"""
    less = [("slti", "t0", "v0", LIMIT), ("bne", "t0", "zero", "y"), ("nop",), ("addiu", "v0", "zero", LIMIT - 1),
            ("y", None)]
    return [
        (0x80033638, 0x80033748, [("lw", "a0", 0, "a3"), ("addiu", "a1", "zero", 0x7FFF),            # list rows
                                  ("jal", m), ("nop",), ("sh", "v0", 0x28, "sp"), ("sh", "v1", 0x2A, "sp"),
                                  ("j", 0x80033748), ("nop",)]),
        (0x80033790, 0x800338B4, [("lh", "a1", 0xC, "s2"), ("lbu", "v0", 0, "a0"), ("bne", "a1", "zero", "x"), ("addiu", "v1", "zero", 0x5B),
                                  ("bne", "v0", "v1", "x"),                                          # bubble; "[" = trap page
                                  ("addiu", "a1", "zero", LIMIT), ("addiu", "a1", "zero", PAGE), ("x", None),
                                  ("jal", m), ("nop",), ("slt", "t0", "v0", "a1"), ("bne", "t0", "zero", "y"), ("nop",),
                                  ("addiu", "v0", "a1", -1), ("y", None), ("sh", "v0", 0x2C, "sp"), ("sh", "v1", 0x2E, "sp"),
                                  ("j", 0x800338B4), ("nop",)]),
        (0x8003465C, 0x8003478C, [("addu", "s0", "a1", "zero"), ("addu", "a0", "a1", "zero"),        # yes/no box
                                  ("jal", m), ("addiu", "a1", "zero", LIMIT), *less,
                                  ("sh", "v0", 0xC, "s1"), ("sh", "v1", 0xE, "s1"),
                                  ("j", 0x8003478C), ("addu", "a1", "s0", "zero")]),
    ]


SAVED = [("s4", 0x28), ("s7", 0x34), ("s6", 0x30), ("fp", 0x38), ("ra", 0x3C), ("s5", 0x2C), ("s3", 0x24),
         ("s2", 0x20), ("s1", 0x1C), ("s0", 0x18)]


def draw_text(h, icon):
    """s0 character, s1 last ASCII character (0 = none), s2 x, s3 y, s4 text, s5 left margin << 4 | advance,
    s6 last character, s7 rect (x, y, w, h), fp colour; 10(sp) flag, 14(sp) used by the icon part"""
    newline = [("lh", "s2", 0, "s7"), ("addiu", "s3", "s3", 15)]
    return [
        ("addiu", "sp", "sp", -0x40), *[("sw", r, o, "sp") for r, o in SAVED],
        ("addu", "s4", "a0", "zero"), ("addu", "s7", "a1", "zero"), ("addiu", "s6", "zero", 1),
        ("lui", "v0", 0x40), ("and", "a2", "a2", "v0"), ("sw", "a2", 0x10, "sp"),
        ("sltu", "v0", "zero", "a2"), ("sll", "fp", "v0", 7), ("addu", "s1", "zero", "zero"),
        ("lh", "s2", 0, "s7"), ("lh", "s3", 2, "s7"), ("j", "next"), ("nop",),

        ("loop", None),
        ("andi", "v0", "s0", 0x80), ("beq", "v0", "zero", "ascii"), ("addiu", "v1", "s0", -0xA0),
        ("sltiu", "v0", "v1", 0x40), ("bne", "v0", "zero", "kana"), ("sll", "v1", "v1", 1),
        ("lbu", "v0", 0, "s4"), ("addiu", "s4", "s4", 1), ("sll", "v0", "v0", 8),
        ("j", "sjis"), ("or", "s0", "s0", "v0"),
        ("kana", None),
        ("lui", "v0", hi(KANA)), ("addu", "v0", "v0", "v1"), ("lhu", "s0", lo(KANA), "v0"), ("nop",),
        ("sjis", None),
        ("addiu", "s5", "zero", CELL), ("addu", "s1", "zero", "zero"),
        ("lh", "v0", 0, "s7"), ("lh", "v1", 4, "s7"), ("addu", "s6", "s0", "zero"), ("addu", "v0", "v0", "v1"),
        ("slt", "v0", "s2", "v0"), ("bne", "v0", "zero", "draw"), ("nop",),
        ("jal", KINSOKU), ("addu", "a0", "s0", "zero"),
        ("beq", "v0", "zero", "draw"), ("nop",), *newline,
        ("draw", None),
        ("andi", "v1", "s0", 0xFF), ("addiu", "v0", "zero", 0xFF), ("beq", "v1", "v0", "icon"),
        ("addu", "a0", "s0", "zero"),
        ("drawa", None),
        ("srl", "a1", "s5", 4), ("subu", "a1", "s2", "a1"), ("addu", "a2", "s3", "zero"),
        ("jal", h["draw"]), ("addu", "a3", "fp", "zero"),
        ("beq", "v0", "zero", "step"), ("addu", "a2", "v0", "zero"),
        # link the quad in front of the current ordering table entry (as the original)
        ("lui", "a0", 0xFF), ("ori", "a0", "a0", 0xFFFF), ("lui", "a1", 0xFF00), ("lui", "t1", 0x1F80),
        ("lw", "t0", 0, "t1"), ("lw", "v1", 0, "a2"), ("lw", "v0", 0, "t0"), ("and", "v1", "v1", "a1"),
        ("and", "t2", "v0", "a0"), ("or", "v1", "v1", "t2"), ("sw", "v1", 0, "a2"),
        ("and", "v0", "v0", "a1"), ("and", "a0", "a2", "a0"), ("or", "v0", "v0", "a0"), ("sw", "v0", 0, "t0"),
        ("step", None),
        ("andi", "v0", "s5", 15), ("j", "next"), ("addu", "s2", "s2", "v0"),

        ("ascii", None),
        ("sltiu", "v0", "s0", 0x20), ("bne", "v0", "zero", "control"), ("lui", "v0", hi(WIDTH - 0x20)),
        ("addu", "v0", "v0", "s0"), ("lbu", "s5", lo(WIDTH - 0x20), "v0"),
        ("addiu", "v0", "zero", 0x20), ("addu", "t9", "s1", "zero"),
        ("bne", "s0", "v0", "letter"), ("addu", "s6", "s0", "zero"),
        ("bne", "s1", "zero", "step"), ("addu", "s1", "s0", "zero"),       # space: nothing to draw, may stick out
        ("addiu", "s5", "zero", CELL), ("j", "step"), ("addu", "s1", "zero", "zero"),   # so the next one is wide too
        ("letter", None), ("addu", "s1", "s0", "zero"),
        ("sltiu", "v0", "t9", 0x21), ("beq", "v0", "zero", "fit"), ("andi", "v0", "s5", 15),
        ("jal", h["word"]), ("addiu", "a0", "s4", -1),                     # first letter of a word
        ("fit", None),
        ("lh", "v1", 0, "s7"), ("lh", "t0", 4, "s7"), ("addu", "v0", "v0", "s2"), ("addu", "t0", "t0", "v1"),
        ("slt", "t0", "t0", "v0"), ("beq", "t0", "zero", "fits"), ("sll", "t0", "s0", 1),
        ("beq", "s2", "v1", "fits"), ("nop",), *newline,
        ("fits", None),
        ("lui", "v0", hi(ASCII)), ("addu", "v0", "v0", "t0"), ("lhu", "a0", lo(ASCII), "v0"),
        ("j", "drawa"), ("nop",),

        ("control", None),
        ("addiu", "v0", "zero", 10), ("bne", "s0", "v0", "colour"), ("addiu", "v1", "s0", -1),
        ("addu", "s1", "zero", "zero"), ("lh", "v1", 0, "s7"),
        ("beq", "s6", "v0", "nl"), ("nop",), ("beq", "s2", "v1", "ctl_end"), ("nop",),
        ("nl", None), *newline, ("j", "ctl_end"), ("nop",),
        ("colour", None),
        ("sltiu", "v0", "v1", 8), ("beq", "v0", "zero", "position"), ("lw", "t0", 0x10, "sp"),
        ("andi", "v1", "v1", 7), ("beq", "t0", "zero", "ctl_end"), ("addu", "fp", "v1", "zero"),
        ("ori", "fp", "fp", 0x80),
        ("ctl_end", None), ("addu", "s6", "s0", "zero"), ("j", "next"), ("nop",),
        ("position", None),
        ("addiu", "v0", "zero", FIGURE), ("beq", "s0", "v0", "figure"), ("addiu", "v0", "s0", -SKIP),
        ("sltiu", "v1", "v0", 2), ("beq", "v1", "zero", "ctl_end"), ("addiu", "s1", "zero", 0x20),
        ("lbu", "v1", 0, "s4"), ("beq", "v0", "zero", "skip"), ("addiu", "s4", "s4", 1), ("lh", "s2", 0, "s7"), ("nop",),
        ("skip", None), ("j", "ctl_end"), ("addu", "s2", "s2", "v1"),
        ("figure", None), ("addiu", "s1", "zero", 0x20), ("j", "ctl_end"), ("addiu", "s2", "s2", DIGIT),
        ("next", None),
        ("lbu", "s0", 0, "s4"), ("nop",), ("bne", "s0", "zero", "loop"), ("addiu", "s4", "s4", 1),
        *[("lw", r, o, "sp") for r, o in SAVED], ("jr", "ra"), ("addiu", "sp", "sp", 0x40),
        ("icon", None), ("j", icon), ("nop",),
    ]


def icon_part(step):
    """two-byte code nnFF: number nn (0-99) in the small digits, as the original"""
    return [
        ("lw", "v0", 0x4C, "gp"), ("lw", "t0", 0x10, "sp"), ("sw", "v0", 0x14, "sp"),
        ("bne", "t0", "zero", "i1"), ("addu", "v0", "zero", "zero"), ("addiu", "v0", "zero", 9),
        ("i1", None), ("sw", "v0", 0x4C, "gp"), ("srl", "a0", "s0", 8),
        ("sltiu", "v0", "a0", 10), ("bne", "v0", "zero", "i2"), ("addiu", "a1", "s2", 6),
        ("addiu", "v0", "zero", 10), ("divu", "a0", "v0"), ("mflo", "a0"), ("mfhi", "s0"), ("nop",),
        ("jal", ICON), ("addu", "a2", "s3", "zero"),
        ("addu", "a0", "s0", "zero"), ("addiu", "a1", "s2", 12),
        ("i2", None), ("jal", ICON), ("addu", "a2", "s3", "zero"),
        ("lw", "v0", 0x14, "sp"), ("nop",), ("j", step), ("sw", "v0", 0x4C, "gp"),
    ]


def more_code(h):
    """h: addresses of helpers()"""
    W = WIDTH - 0x20
    return [
        # place(a0 = line, a1 = name, a2 = bytes of two-byte spaces at its start, a3 = 1: name on the right):
        # replaces those spaces by the name and a SKIP up to the same width (6 pixels per old byte)
        ("place", None),
        ("addiu", "sp", "sp", -0x28), ("sw", "ra", 0x24, "sp"), ("sw", "s0", 0x20, "sp"), ("sw", "s1", 0x1C, "sp"),
        ("sw", "s2", 0x18, "sp"), ("sw", "s3", 0x14, "sp"), ("sw", "s4", 0x10, "sp"),
        ("addu", "s0", "a0", "zero"), ("addu", "s1", "a1", "zero"), ("addu", "s2", "a2", "zero"),
        ("addu", "s3", "a3", "zero"), ("addu", "a0", "a1", "zero"),
        ("jal", "measure"), ("addiu", "a1", "zero", 0x7FFF),
        ("sll", "t0", "s2", 1), ("sll", "t1", "s2", 2), ("addu", "t0", "t0", "t1"), ("subu", "s4", "t0", "v0"),
        ("bgtz", "s4", "p1"), ("nop",), ("addiu", "s4", "zero", 4),        # too long: at least a gap
        ("p1", None),
        ("jal", STRLEN), ("addu", "a0", "s1", "zero"),
        ("addu", "t0", "s0", "s2"), ("addu", "t1", "s0", "v0"), ("addiu", "t1", "t1", 2),      # rest of the line: from, to
        ("addu", "t4", "t0", "zero"),
        ("p2", None), ("lbu", "t2", 0, "t4"), ("addiu", "t4", "t4", 1), ("bne", "t2", "zero", "p2"), ("subu", "t5", "t4", "t0"),
        ("sltu", "t2", "t0", "t1"), ("bne", "t2", "zero", "p4"), ("nop",),
        ("p3", None),                                                      # to the left (t5 bytes, 0 included)
        ("lbu", "t2", 0, "t0"), ("addiu", "t0", "t0", 1), ("sb", "t2", 0, "t1"), ("addiu", "t5", "t5", -1),
        ("bgtz", "t5", "p3"), ("addiu", "t1", "t1", 1), ("j", "p5"), ("nop",),
        ("p4", None),                                                      # to the right: from the end
        ("addu", "t0", "t0", "t5"), ("addu", "t1", "t1", "t5"),
        ("p4b", None),
        ("lbu", "t2", -1, "t0"), ("addiu", "t0", "t0", -1), ("sb", "t2", -1, "t1"), ("addiu", "t5", "t5", -1),
        ("bgtz", "t5", "p4b"), ("addiu", "t1", "t1", -1),
        ("p5", None),
        ("addiu", "t3", "zero", SKIP), ("beq", "s3", "zero", "p6"), ("nop",),
        ("sb", "t3", 0, "s0"), ("sb", "s4", 1, "s0"), ("addiu", "s0", "s0", 2),
        ("p6", None),
        ("lbu", "t2", 0, "s1"), ("addiu", "s1", "s1", 1), ("beq", "t2", "zero", "p7"), ("nop",),
        ("sb", "t2", 0, "s0"), ("j", "p6"), ("addiu", "s0", "s0", 1),
        ("p7", None), ("bne", "s3", "zero", "p8"), ("nop",), ("sb", "t3", 0, "s0"), ("sb", "s4", 1, "s0"),
        ("p8", None),
        ("lw", "ra", 0x24, "sp"), ("lw", "s0", 0x20, "sp"), ("lw", "s1", 0x1C, "sp"), ("lw", "s2", 0x18, "sp"),
        ("lw", "s3", 0x14, "sp"), ("lw", "s4", 0x10, "sp"), ("jr", "ra"), ("addiu", "sp", "sp", 0x28),

        # called like memcpy(to, name, length) where the game laid the name over two-byte spaces:
        # cell: the whole string is spaces; left7: 7 of them at the start; right8: 8 at the start, name ends where they end
        ("cell", None), ("addu", "t0", "a0", "zero"),
        ("c1", None), ("lbu", "t1", 0, "t0"), ("addiu", "t0", "t0", 1), ("bne", "t1", "zero", "c1"), ("nop",),
        ("subu", "a2", "t0", "a0"), ("addiu", "a2", "a2", -1), ("j", "place"), ("addu", "a3", "zero", "zero"),
        ("left7", None), ("addiu", "a2", "zero", 14), ("j", "place"), ("addu", "a3", "zero", "zero"),
        ("right8", None), ("addu", "a0", "a0", "a2"), ("addiu", "a0", "a0", -16), ("addiu", "a2", "zero", 16),
        ("j", "place"), ("addiu", "a3", "zero", 1),
        # right14: like strcpy(to, name), the name laid over the end of 14 of them
        ("right14", None), ("addu", "t0", "a1", "zero"),
        ("c2", None), ("lbu", "t1", 0, "t0"), ("addiu", "t0", "t0", 1), ("bne", "t1", "zero", "c2"), ("nop",),
        ("subu", "t0", "t0", "a1"), ("addu", "a0", "a0", "t0"), ("addiu", "a0", "a0", -29), ("addiu", "a2", "zero", 28),
        ("j", "place"), ("addiu", "a3", "zero", 1),

        # pad_to(a0 = text, a1 = pixels) -> v0 = its end, after a SKIP to that width
        ("pad_to", None),
        ("addiu", "sp", "sp", -0x20), ("sw", "ra", 0x1C, "sp"), ("sw", "a0", 0x10, "sp"), ("sw", "a1", 0x14, "sp"),
        ("jal", "measure"), ("addiu", "a1", "zero", 0x7FFF),
        ("lw", "t1", 0x14, "sp"), ("lw", "t0", 0x10, "sp"), ("subu", "t1", "t1", "v0"),
        ("q1", None), ("lbu", "t2", 0, "t0"), ("addiu", "t0", "t0", 1), ("bne", "t2", "zero", "q1"), ("nop",),
        ("bgtz", "t1", "q2"), ("addiu", "t3", "zero", SKIP), ("addiu", "t1", "zero", 4),
        ("q2", None),
        ("sb", "t3", -1, "t0"), ("sb", "t1", 0, "t0"), ("sb", "zero", 1, "t0"), ("lw", "ra", 0x1C, "sp"),
        ("addiu", "v0", "t0", 1), ("jr", "ra"), ("addiu", "sp", "sp", 0x20),

        # narrow(a0 = to, a1 = from): full-width letters that exist as ASCII -> ASCII, the rest unchanged, NAME_BYTES at most
        ("narrow", None),
        ("addiu", "t9", "a0", NAME_BYTES), ("lui", "t8", hi(ASCII)), ("addiu", "t8", "t8", lo(ASCII)),
        ("n1", None),
        ("lbu", "t0", 0, "a1"), ("lbu", "t1", 1, "a1"), ("beq", "t0", "zero", "n_end"), ("andi", "v0", "t0", 0x80),
        ("beq", "v0", "zero", "n_one"), ("sll", "t2", "t1", 8), ("or", "t2", "t2", "t0"),
        ("addiu", "t3", "zero", 0x20),
        ("n2", None),
        ("sll", "t4", "t3", 1), ("addu", "t4", "t4", "t8"), ("lhu", "t4", 0, "t4"), ("nop",),
        ("beq", "t4", "t2", "n_hit"), ("addiu", "t3", "t3", 1), ("sltiu", "v0", "t3", 0x7F),
        ("bne", "v0", "zero", "n2"), ("nop",),
        ("addiu", "v0", "a0", 2), ("sltu", "v0", "t9", "v0"), ("bne", "v0", "zero", "n_end"), ("nop",),
        ("sb", "t0", 0, "a0"), ("sb", "t1", 1, "a0"), ("addiu", "a0", "a0", 2), ("j", "n1"), ("addiu", "a1", "a1", 2),
        ("n_hit", None), ("addiu", "t0", "t3", -1), ("addiu", "a1", "a1", 1),
        ("n_one", None),
        ("beq", "a0", "t9", "n_end"), ("addiu", "a1", "a1", 1), ("sb", "t0", 0, "a0"), ("j", "n1"), ("addiu", "a0", "a0", 1),
        ("n_end", None), ("jr", "ra"), ("sb", "zero", 0, "a0"),

        # title(a0 = to, a1 = from; may be the same): a whole line like narrow, and two or more spaces (between name and date) become a
        # jump to TITLE_COLUMN. For the rows of the save list; the card and the comparison keep the full-width title
        ("title", None),
        ("addiu", "sp", "sp", -0x18), ("sw", "ra", 0x14, "sp"), ("sw", "a0", 0x10, "sp"),
        ("lui", "t8", hi(ASCII)), ("addiu", "t8", "t8", lo(ASCII)), ("jal", "n1"), ("addiu", "t9", "a0", 0x7FFF),
        ("lw", "t0", 0x10, "sp"), ("addiu", "t3", "zero", 0x20),
        ("row1", None), ("lbu", "t1", 0, "t0"), ("lbu", "t2", 1, "t0"), ("beq", "t1", "zero", "row_end"), ("nop",),
        ("bne", "t1", "t3", "row1"), ("addiu", "t0", "t0", 1), ("bne", "t2", "t3", "row1"), ("addu", "t4", "t0", "zero"),
        ("row2", None), ("lbu", "t1", 0, "t4"), ("addiu", "t4", "t4", 1), ("beq", "t1", "t3", "row2"), ("nop",),
        ("beq", "t1", "zero", "row_end"), ("addiu", "t2", "zero", COLUMN),
        ("sb", "t2", -1, "t0"), ("addiu", "t2", "zero", TITLE_COLUMN), ("sb", "t2", 0, "t0"),
        ("row3", None), ("sb", "t1", 1, "t0"), ("addiu", "t0", "t0", 1), ("beq", "t1", "zero", "row_end"), ("nop",),
        ("lbu", "t1", 0, "t4"), ("j", "row3"), ("addiu", "t4", "t4", 1),
        ("row_end", None), ("lw", "ra", 0x14, "sp"), ("nop",), ("jr", "ra"), ("addiu", "sp", "sp", 0x18),
        # the same after sprintf(to, format, title): the row of the game being played, in colour
        ("title_f", None),
        ("addiu", "sp", "sp", -0x18), ("sw", "ra", 0x14, "sp"), ("jal", SPRINTF), ("sw", "a0", 0x10, "sp"),
        ("lw", "a0", 0x10, "sp"), ("lw", "ra", 0x14, "sp"), ("addiu", "sp", "sp", 0x18), ("j", "title"), ("addu", "a1", "a0", "zero"),

        # seed swap of the SERVICE menu: heading of the list (box a0, text at +10h) and the question sprintf(to, format, title, title, seed, number)
        ("head", None),
        ("addiu", "sp", "sp", -0x18), ("sw", "ra", 0x14, "sp"), ("lw", "a1", 0x10, "a0"), ("sw", "a0", 0x10, "sp"),
        ("lui", "a0", hi(NAME_BUF)), ("jal", "title"), ("addiu", "a0", "a0", lo(NAME_BUF)),
        ("lw", "a0", 0x10, "sp"), ("lui", "v0", hi(NAME_BUF)), ("addiu", "v0", "v0", lo(NAME_BUF)), ("sw", "v0", 0x10, "a0"),
        ("lw", "ra", 0x14, "sp"), ("j", 0x800334E0), ("addiu", "sp", "sp", 0x18),
        ("move", None),
        ("addiu", "sp", "sp", -0xB8), ("sw", "ra", 0xB4, "sp"), ("sw", "a0", 0xA0, "sp"), ("sw", "a1", 0xA4, "sp"), ("sw", "a3", 0xA8, "sp"),
        ("addiu", "a0", "sp", 0x20), ("jal", "line"), ("addu", "a1", "a2", "zero"),
        ("lw", "a1", 0xA8, "sp"), ("jal", "line"), ("addiu", "a0", "sp", 0x60),
        ("lw", "a0", 0xA0, "sp"), ("lw", "a1", 0xA4, "sp"), ("lw", "t0", 0xC8, "sp"), ("lw", "t1", 0xCC, "sp"), ("addiu", "a2", "sp", 0x20),
        ("sw", "t0", 0x10, "sp"), ("sw", "t1", 0x14, "sp"), ("jal", SPRINTF), ("addiu", "a3", "sp", 0x60),
        ("lw", "ra", 0xB4, "sp"), ("nop",), ("jr", "ra"), ("addiu", "sp", "sp", 0xB8),
        ("line", None), ("lui", "t8", hi(ASCII)), ("addiu", "t8", "t8", lo(ASCII)), ("j", "n1"), ("addiu", "t9", "a0", 0x7FFF),

        # title screen: start of a frame (8002A540), then the translator's logo (picture: `logo` in pictures.py). What is added first is on top
        ("logo", None),
        ("addiu", "sp", "sp", -0x28), ("sw", "ra", 0x24, "sp"), ("jal", 0x8002A540), ("nop",),
        ("addiu", "a0", "sp", 0x10), ("addiu", "a1", "zero", LOGO_AT[0]), ("addiu", "a2", "zero", LOGO_AT[1]), ("addiu", "a3", "zero", 0x4000),
        ("addiu", "t0", "zero", 0xBC), ("sh", "t0", 0x10, "sp"),                               # 8 bit, VRAM 768,256, glow is added
        ("addiu", "t0", "zero", LOGO_SHEET[0] - 256), ("sb", "t0", 0x12, "sp"), ("addiu", "t0", "zero", LOGO_SHEET[1]), ("sb", "t0", 0x13, "sp"),
        ("addiu", "t0", "zero", LOGO_SIZE[0]), ("sh", "t0", 0x14, "sp"), ("addiu", "t0", "zero", LOGO_SIZE[1]), ("sh", "t0", 0x16, "sp"),
        ("addiu", "t0", "zero", 0x7BA8), ("jal", 0x80033150), ("sh", "t0", 0x18, "sp"),         # palette 640,494
        ("lw", "ra", 0x24, "sp"), ("nop",), ("jr", "ra"), ("addiu", "sp", "sp", 0x28),

        # wide(a0 = to, a1 = from): the other way round, writes no 0 at the end (used like memcpy)
        ("wide", None), ("lui", "t8", hi(ASCII)), ("addiu", "t8", "t8", lo(ASCII)),
        ("o1", None),
        ("lbu", "t0", 0, "a1"), ("lbu", "t1", 1, "a1"), ("beq", "t0", "zero", "o_end"), ("andi", "v0", "t0", 0x80),
        ("bne", "v0", "zero", "o2"), ("addiu", "a1", "a1", 1),
        ("sll", "t2", "t0", 1), ("addu", "t2", "t2", "t8"), ("lbu", "t0", 0, "t2"), ("lbu", "t1", 1, "t2"),
        ("j", "o3"), ("nop",),
        ("o2", None), ("addiu", "a1", "a1", 1),
        ("o3", None), ("sb", "t0", 0, "a0"), ("sb", "t1", 1, "a0"), ("j", "o1"), ("addiu", "a0", "a0", 2),
        ("o_end", None), ("jr", "ra"), ("nop",),

        # sprintf(to, format, name) with the name as it will be stored
        ("ask", None),
        ("addiu", "sp", "sp", -0x20), ("sw", "ra", 0x1C, "sp"), ("sw", "a0", 0x14, "sp"), ("sw", "a1", 0x18, "sp"),
        ("lui", "a0", hi(POOL - 16)), ("addiu", "a0", "a0", lo(POOL - 16)),
        ("jal", "narrow"), ("addu", "a1", "a2", "zero"),
        ("lw", "a0", 0x14, "sp"), ("lw", "a1", 0x18, "sp"), ("lw", "ra", 0x1C, "sp"),
        ("lui", "a2", hi(POOL - 16)), ("addiu", "a2", "a2", lo(POOL - 16)),
        ("j", SPRINTF), ("addiu", "sp", "sp", 0x20),

        # measure(a0 = text, a1 = widest line) -> v0 = width, v1 = height; same rules as draw_text.
        # t4 x, t5 x without trailing spaces, t6 widest line, t7 height, t9 last ASCII character; keeps a2, a3
        ("measure", None),
        ("addu", "t8", "ra", "zero"), ("addu", "t4", "zero", "zero"), ("addu", "t5", "zero", "zero"),
        ("addu", "t6", "zero", "zero"), ("addu", "t7", "zero", "zero"), ("addu", "t9", "zero", "zero"),
        ("m1", None),
        ("lbu", "v1", 0, "a0"), ("addiu", "a0", "a0", 1), ("beq", "v1", "zero", "m_end"), ("andi", "v0", "v1", 0x80),
        ("beq", "v0", "zero", "m_ascii"), ("addiu", "v0", "v1", -0xA0),
        ("sltiu", "v0", "v0", 0x40), ("bne", "v0", "zero", "m_wide"), ("nop",), ("addiu", "a0", "a0", 1),
        ("m_wide", None),
        ("addiu", "t4", "t4", CELL), ("addu", "t9", "zero", "zero"), ("j", "m1"), ("addu", "t5", "t4", "zero"),
        ("m_ascii", None),
        ("sltiu", "v0", "v1", 0x20), ("beq", "v0", "zero", "m_print"), ("addiu", "v0", "zero", 10),
        ("beq", "v1", "v0", "m_nl"), ("addiu", "v0", "zero", FIGURE),
        ("beq", "v1", "v0", "m_fig"), ("addiu", "v0", "v1", -SKIP), ("sltiu", "v0", "v0", 2),
        ("beq", "v0", "zero", "m1"), ("addiu", "v0", "zero", SKIP),                  # a colour: no width
        ("lbu", "t0", 0, "a0"), ("addiu", "a0", "a0", 1), ("beq", "v1", "v0", "m_skip"), ("addiu", "t9", "zero", 0x20),
        ("j", "m1"), ("addu", "t4", "t0", "zero"),                                   # COLUMN: x = value
        ("m_fig", None), ("addiu", "t9", "zero", 0x20), ("j", "m1"), ("addiu", "t4", "t4", DIGIT),
        ("m_skip", None), ("j", "m1"), ("addu", "t4", "t4", "t0"),
        ("m_nl", None), ("slt", "v0", "t6", "t5"),
        ("beq", "v0", "zero", "m2"), ("addu", "t4", "zero", "zero"), ("addu", "t6", "t5", "zero"),
        ("m2", None), ("addiu", "t7", "t7", 15), ("addu", "t9", "zero", "zero"),
        ("j", "m1"), ("addu", "t5", "zero", "zero"),
        ("m_print", None),
        ("addiu", "v0", "zero", 0x20), ("bne", "v1", "v0", "m_letter"), ("lui", "t0", hi(W)),
        ("beq", "t9", "zero", "m_wide"), ("addiu", "t0", "t0", lo(W)),
        ("lbu", "v0", 0x20, "t0"), ("nop",), ("andi", "v0", "v0", 15), ("addu", "t4", "t4", "v0"),
        ("j", "m1"), ("addu", "t9", "v1", "zero"),
        ("m_letter", None),
        ("addiu", "a0", "a0", -1), ("jal", h["word"]), ("nop",),              # rest of the word from here
        ("lbu", "t1", 0, "a0"), ("addiu", "a0", "a0", 1), ("addu", "t1", "t1", "t0"), ("lbu", "t1", 0, "t1"),
        ("sltiu", "t2", "t9", 0x21), ("andi", "t1", "t1", 15),
        ("bne", "t2", "zero", "m3"), ("addu", "t9", "v1", "zero"), ("addu", "v0", "t1", "zero"),
        ("m3", None), ("addu", "v0", "v0", "t4"), ("slt", "v0", "a1", "v0"), ("beq", "v0", "zero", "m5"), ("nop",),
        ("beq", "t4", "zero", "m5"), ("slt", "v0", "t6", "t5"),
        ("beq", "v0", "zero", "m4"), ("addu", "t4", "zero", "zero"), ("addu", "t6", "t5", "zero"),
        ("m4", None), ("addiu", "t7", "t7", 15),
        ("m5", None), ("addu", "t4", "t4", "t1"), ("j", "m1"), ("addu", "t5", "t4", "zero"),
        ("m_end", None),
        ("beq", "t4", "zero", "m6"), ("slt", "v0", "t6", "t5"), ("addiu", "t7", "t7", 15),
        ("m6", None), ("beq", "v0", "zero", "m7"), ("addu", "v1", "t7", "zero"), ("addu", "t6", "t5", "zero"),
        ("m7", None), ("jr", "t8"), ("addu", "v0", "t6", "zero"),

        # split(a0 = text, a1 = to, a2 = line width) -> v0 = number of line breaks; every line ends with a 0.
        # t4 x, t5 end of the line without trailing spaces, t6 colour, t7 breaks, t9 last ASCII character
        ("split", None),
        ("addiu", "sp", "sp", -0x20), ("sw", "ra", 0x1C, "sp"),
        ("addu", "t4", "zero", "zero"), ("addu", "t5", "a1", "zero"), ("addiu", "t6", "zero", 1),
        ("addu", "t7", "zero", "zero"), ("addu", "t9", "zero", "zero"),
        ("s1", None),
        ("lbu", "v1", 0, "a0"), ("lbu", "t8", 1, "a0"), ("beq", "v1", "zero", "s_end"), ("addiu", "a0", "a0", 1),
        ("andi", "v0", "v1", 0x80), ("bne", "v0", "zero", "s_two"), ("sltiu", "v0", "v1", 0x20),
        ("beq", "v0", "zero", "s_print"), ("addiu", "v0", "zero", 10),
        ("beq", "v1", "v0", "s_nl"), ("sltiu", "v0", "v1", 9), ("sb", "v1", 0, "a1"),
        ("beq", "v0", "zero", "s_pos"), ("addiu", "a1", "a1", 1), ("j", "s1"), ("addu", "t6", "v1", "zero"),   # colour
        ("s_pos", None),
        ("addiu", "v0", "zero", FIGURE), ("beq", "v1", "v0", "s_fig"), ("addiu", "t9", "zero", 0x20),
        ("addiu", "v0", "zero", SKIP), ("sb", "t8", 0, "a1"), ("addiu", "a1", "a1", 1), ("addiu", "a0", "a0", 1),
        ("beq", "v1", "v0", "s1"), ("addu", "t4", "t4", "t8"), ("j", "s1"), ("addu", "t4", "t8", "zero"),
        ("s_fig", None), ("j", "s1"), ("addiu", "t4", "t4", DIGIT),
        ("s_nl", None),
        ("sb", "zero", 0, "a1"), ("addiu", "a1", "a1", 1), ("addiu", "t7", "t7", 1), ("addiu", "t6", "zero", 1),
        ("addu", "t4", "zero", "zero"), ("addu", "t9", "zero", "zero"), ("j", "s1"), ("addu", "t5", "a1", "zero"),

        ("s_two", None),                                                   # Japanese: rules of the original
        ("slt", "v0", "t4", "a2"), ("bne", "v0", "zero", "s_fits"), ("sll", "t0", "t8", 8),
        ("sw", "a0", 0x10, "sp"), ("sw", "v1", 0x14, "sp"),
        ("jal", KINSOKU), ("or", "a0", "t0", "v1"),
        ("lw", "a0", 0x10, "sp"), ("lw", "v1", 0x14, "sp"), ("beq", "v0", "zero", "s_fits"), ("nop",),
        ("sb", "zero", 0, "a1"), ("addiu", "a1", "a1", 1), ("addiu", "t7", "t7", 1), ("addu", "t4", "zero", "zero"),
        ("s_fits", None),
        ("sb", "v1", 0, "a1"), ("addiu", "a1", "a1", 1), ("addiu", "v0", "v1", -0xA0), ("sltiu", "v0", "v0", 0x40),
        ("bne", "v0", "zero", "s_half"), ("addiu", "t4", "t4", CELL),
        ("sb", "t8", 0, "a1"), ("addiu", "a1", "a1", 1), ("addiu", "a0", "a0", 1),
        ("s_half", None), ("addu", "t9", "zero", "zero"), ("j", "s1"), ("addu", "t5", "a1", "zero"),

        ("s_print", None),
        ("addiu", "v0", "zero", 0x20), ("bne", "v1", "v0", "s_letter"), ("nop",),
        ("beq", "t9", "zero", "s_half0"), ("lui", "t0", hi(W)), ("lbu", "v0", lo(W) + 0x20, "t0"), ("nop",),
        ("andi", "v0", "v0", 15), ("addu", "t4", "t4", "v0"),
        ("sb", "v1", 0, "a1"), ("addiu", "a1", "a1", 1), ("j", "s1"), ("addu", "t9", "v1", "zero"),
        ("s_half0", None), ("sb", "v1", 0, "a1"), ("addiu", "a1", "a1", 1), ("j", "s_half"), ("addiu", "t4", "t4", CELL),
        ("s_letter", None),
        ("jal", h["word"]), ("addiu", "a0", "a0", -1),                     # rest of the word from here; keeps v1, a0
        ("lui", "t0", hi(W)), ("addu", "t0", "t0", "v1"), ("lbu", "t1", lo(W), "t0"), ("sltiu", "t2", "t9", 0x21),
        ("bne", "t2", "zero", "s_new"), ("andi", "t1", "t1", 15), ("addu", "v0", "t1", "zero"),
        ("s_new", None), ("addu", "v0", "v0", "t4"), ("slt", "v0", "a2", "v0"), ("beq", "v0", "zero", "s_put"), ("nop",),
        ("beq", "t4", "zero", "s_put"), ("addiu", "v0", "t6", -1),
        ("sb", "zero", 0, "t5"), ("addiu", "a1", "t5", 1), ("addiu", "t7", "t7", 1),
        ("beq", "v0", "zero", "s_put"), ("addu", "t4", "zero", "zero"),
        ("sb", "t6", 0, "a1"), ("addiu", "a1", "a1", 1),                   # the colour goes on in the next line
        ("s_put", None),
        ("sb", "v1", 0, "a1"), ("addiu", "a1", "a1", 1), ("addiu", "a0", "a0", 1), ("addu", "t4", "t4", "t1"),
        ("addu", "t9", "v1", "zero"), ("j", "s1"), ("addu", "t5", "a1", "zero"),
        ("s_end", None),
        ("sb", "zero", 0, "a1"), ("lw", "ra", 0x1C, "sp"), ("addu", "v0", "t7", "zero"), ("jr", "ra"),
        ("addiu", "sp", "sp", 0x20),
    ]


# names of crops and seeds: MAIN 8017A47C(item, field or 0) -> text. Texts that were copied with a fixed length and may now be
# longer: script.py puts them into the pool and passes their new addresses
NAME_AT, NAME_END = 0x8017A47C, 0x8017A714
NAME_LEN, NAME_PX = 39, 190                 # callers copy names to buffers of 40 bytes; price mark on the item page: 193 pixels
DAMAGED, STARTER, GOLDEN, BOOSTER, GOLDEN_BOOSTER = MOVABLE = tuple(
    ("BIN/MAIN.BIN", o) for o in (0x5030, 0x5110, 0x5118, 0x50E8, 0x50FC))


def item_name(h, f, text):
    """text: {key: address}. [quality] [trait step | Starter | Golden] vegetable [number], words separated by a space when ASCII.
    Without the quality word when it gets too long. s0 item, s1 end of the text, s2 field, s3 last character was ASCII,
    s4 = 1: second try without quality"""
    buf = NAME_BUF
    la = lambda reg, a: [("lui", reg, hi(a)), ("addiu", reg, reg, lo(a))]
    return [
        ("addiu", "sp", "sp", -0x30), ("sw", "ra", 0x2C, "sp"), ("sw", "s0", 0x18, "sp"), ("sw", "s1", 0x1C, "sp"),
        ("sw", "s2", 0x20, "sp"), ("sw", "s3", 0x24, "sp"), ("sw", "s4", 0x28, "sp"),
        ("addu", "s0", "a0", "zero"), ("addu", "s2", "a1", "zero"), ("addu", "s4", "zero", "zero"),
        ("lb", "v1", 1, "s0"), *la("a0", buf), ("slt", "v0", "v1", "zero"), ("beq", "v0", "zero", "crop"),
        ("addiu", "v0", "zero", 0x64),
        # booster seeds
        ("sll", "v1", "v1", 2), *la("v0", 0x8018FCFC), ("subu", "v0", "v0", "v1"), ("lw", "a2", 0, "v0"),
        ("lb", "a3", 2, "s0"), *la("a1", text[BOOSTER]), ("jal", SPRINTF), ("nop",), ("j", "end"), ("nop",),
        ("crop", None), ("bne", "v1", "v0", "again"), ("nop",),
        *la("a1", text[GOLDEN_BOOSTER]), ("jal", STRCPY), ("nop",), ("j", "end"), ("nop",),

        ("again", None),
        *la("s1", buf), ("sb", "zero", 0, "s1"), ("addu", "s3", "zero", "zero"),
        ("bne", "s4", "zero", "trait"), ("nop",),
        ("beq", "s2", "zero", "normal"), ("nop",), ("lbu", "v0", 2, "s2"), ("nop",), ("sltiu", "v0", "v0", 0x64),
        ("beq", "v0", "zero", "normal"), ("nop",),
        *la("a0", text[DAMAGED]), ("jal", "add"), ("nop",), ("j", "trait"), ("nop",),
        ("normal", None),
        ("lb", "v1", 1, "s0"), ("addiu", "v0", "zero", 0x63), ("beq", "v1", "v0", "trait"), ("nop",),
        ("jal", 0x8017A268), ("addu", "a0", "s0", "zero"),
        ("sll", "v0", "v0", 2), ("lui", "v1", hi(0x8018F900)), ("addu", "v1", "v1", "v0"), ("lw", "a0", lo(0x8018F900), "v1"),
        ("jal", "add"), ("nop",),
        ("trait", None),
        ("lb", "a1", 1, "s0"), *la("a0", text[GOLDEN]), ("beq", "a1", "zero", "put"), ("addiu", "v0", "zero", 0x63),
        *la("a0", text[STARTER]), ("beq", "a1", "v0", "put"), ("addiu", "a1", "a1", -1),
        ("jal", 0x8017A140), ("addu", "a0", "s0", "zero"),
        ("lb", "v1", 1, "s0"), ("addiu", "t0", "zero", 92), ("addiu", "v1", "v1", -1), ("mult", "v1", "t0"), ("mflo", "v1"),
        ("sll", "v0", "v0", 2), ("addu", "v0", "v0", "v1"), ("lui", "v1", hi(0x8018F568)), ("addu", "v1", "v1", "v0"),
        ("lw", "a0", lo(0x8018F568), "v1"), ("nop",),
        ("put", None), ("jal", "add"), ("nop",),
        ("lbu", "v0", 0, "s0"), ("lui", "v1", hi(0x8018F4C4)), ("sll", "v0", "v0", 2), ("addu", "v1", "v1", "v0"),
        ("lw", "a0", lo(0x8018F4C4), "v1"), ("jal", "add"), ("nop",),
        ("lhu", "v0", 2, "s0"), ("addiu", "v1", "zero", 0xFF), ("srl", "v0", "v0", 8), ("andi", "v0", "v0", 0x7F),
        ("beq", "v0", "zero", "long"), ("nop",),
        ("beq", "s3", "zero", "sign"), ("addiu", "t0", "zero", 0x20), ("sb", "t0", 0, "s1"), ("addiu", "s1", "s1", 1),
        ("sign", None), ("sb", "v1", 0, "s1"), ("sb", "v0", 1, "s1"), ("sb", "zero", 2, "s1"), ("addiu", "s1", "s1", 2),   # number sign
        ("long", None),
        ("bne", "s4", "zero", "end"), ("addiu", "s4", "s4", 1),
        *la("a0", buf), ("subu", "v0", "s1", "a0"), ("sltiu", "v0", "v0", NAME_LEN + 1), ("beq", "v0", "zero", "again"), ("nop",),
        ("jal", f["measure"]), ("addiu", "a1", "zero", 0x7FFF),
        ("sltiu", "v0", "v0", NAME_PX + 1), ("beq", "v0", "zero", "again"), ("nop",),
        ("end", None),
        *la("v0", buf), ("lw", "ra", 0x2C, "sp"), ("lw", "s0", 0x18, "sp"), ("lw", "s1", 0x1C, "sp"), ("lw", "s2", 0x20, "sp"),
        ("lw", "s3", 0x24, "sp"), ("lw", "s4", 0x28, "sp"), ("jr", "ra"), ("addiu", "sp", "sp", 0x30),

        # add(a0 = word): appends it at s1, with a space when both sides are ASCII
        ("add", None),
        ("beq", "a0", "zero", "a_none"), ("nop",),          # trait step 11 (value 40) has no word
        ("lbu", "t0", 0, "a0"), ("nop",), ("beq", "t0", "zero", "a_end"), ("andi", "t1", "t0", 0x80),
        ("bne", "t1", "zero", "copy"), ("nop",), ("beq", "s3", "zero", "copy"), ("addiu", "t1", "zero", 0x20),
        ("sb", "t1", 0, "s1"), ("addiu", "s1", "s1", 1),
        ("copy", None),
        ("lbu", "t0", 0, "a0"), ("lbu", "t1", 1, "a0"), ("beq", "t0", "zero", "a_end"), ("andi", "t2", "t0", 0x80),
        ("addiu", "a0", "a0", 1), ("addiu", "s3", "zero", 1), ("sb", "t0", 0, "s1"), ("beq", "t2", "zero", "copy"),
        ("addiu", "s1", "s1", 1),
        ("addu", "s3", "zero", "zero"), ("sb", "t1", 0, "s1"), ("addiu", "s1", "s1", 1), ("j", "copy"), ("addiu", "a0", "a0", 1),
        ("a_end", None), ("sb", "zero", 0, "s1"), ("a_none", None), ("jr", "ra"), ("nop",),
    ]


def patch_overlay(name, d, places=None):
    """player names, Astronet reader; d: contents of a program file after the text was put in"""
    from refs import BASES
    h, _ = labels(helpers(), HELP)
    f, _ = labels(more_code(h), CODE)
    jal = lambda a: 0x0C000000 | a >> 2 & 0x3FFFFFF
    li = lambda reg, v: 0x24000000 | reg << 16 | v              # addiu reg, zero, v (a1 = 5, a2 = 6)
    todo = {
        "BIN/INIT.BIN": [(0x801957AC, jal(SPRINTF), jal(f["ask"])), (0x801957D4, jal(STRCPY), jal(f["narrow"])),
                         (0x80196534, li(5, 5), li(5, NAME_MAX)),
                         (0x801952A0, 0x2A420005, 0x2A420000 | NAME_MAX),                    # letter slots shown
                         (0x80195308, li(5, 6), li(5, 8)), (0x8019530C, li(6, 0x7C), li(6, 0x68)),   # name box: tiles, x
                         (0x80198330, 0, 4),                                                                 # first page: capitals
                         (0x801976EC, jal(MEMCPY), jal(f["left7"])),
                         (0x80195E48, jal(0x8002A540), jal(f["logo"])), (0x80198A80, 0x00D20034, 0x00D20000 | COPYRIGHT_X),                                      # title screen
                         (0x80197660, jal(SPRINTF), jal(f["title_f"]))]      # card title in the swap service (SERVICE)
                        # letter in the asteroid's name on the licence: A-Z (second byte 60..79) instead of hiragana; v0 = random
                        + [(0x80195C30 + 4 * i, old, new) for i, (old, new) in enumerate(zip(
                            (0x00510018, 0x00001810, 0x00032103, 0x00021FC3, 0x00832023),
                            asm([("addiu", "v1", "zero", 26), ("divu", "v0", "v1"), ("mfhi", "v0"), ("j", 0x80195C6C),
                                 ("addiu", "v0", "v0", 0x60)])))],
        "BIN/MAIN.BIN": [(a, jal(MEMCPY), jal(f["wide"])) for a in (0x80181C30, 0x80181CF0)]
                        + [(a, jal(MEMCPY), jal(f["cell"])) for a in (0x8017C2E4, 0x8017C898, 0x8017CA30, 0x8017CF58,
                                                                      0x8017D128, 0x8017D738)]
                        + [(0x801804B4, jal(STRCPY), jal(f["title"])), (0x8018051C, jal(SPRINTF), jal(f["title_f"])),
                           (0x80173DC8, jal(0x800334E0), jal(f["head"])), (0x8017374C, jal(SPRINTF), jal(f["move"]))],
        "BIN/ENDING.BIN": [(a, jal(MEMCPY), jal(f["cell"])) for a in ENDING_NAMES]
                          + [(0x80197794, jal(STRCPY), jal(f["right14"]))],
        # reader: s4 = text, fp = where the lines go, wants s1 = number of line breaks at 801C8FF4
        "BIN/HOUSE.BIN": [(0x801C8F18 + 4 * i, old, new) for i, (old, new) in enumerate(zip(
            (0x92830000, 0x00000000, 0x10600033, 0x03C08021, 0x2402000A, 0x14620007),
            asm([("addu", "a0", "s4", "zero"), ("addu", "a1", "fp", "zero"), ("jal", f["split"]),
                 ("addiu", "a2", "zero", LIMIT), ("j", 0x801C8FF4), ("addu", "s1", "v0", "zero")])))]
                         + [(0x801C250C, jal(MEMCPY), jal(f["right8"]))]
                         # Pete's guess: words copied with 7, 5 and 7 bytes, now 8 (script.WIDER): lw a0, 4(a2); swl / swr a0 to s4 + 4
                         + [(0x801C4E7C, 0x80C40004, 0x8CC40004), (0x801C4E80, 0x80C50005, 0), (0x801C4E8C, 0xA2840004, 0xAA840007),
                            (0x801C4E90, 0xA2850005, 0xBA840004), (0x801C4E94, 0x80C30006, 0), (0x801C4E9C, 0xA2830006, 0),
                            (0x801C4F3C, 0x80C40004, 0x8CC40004), (0x801C4F48, 0xA2840004, 0xAA840007), (0x801C4F50, 0, 0xBA840004),
                            (0x801C4F60, 0x80C40004, 0x8CC40004), (0x801C4F64, 0x80C50005, 0), (0x801C4F70, 0xA2840004, 0xAA840007),
                            (0x801C4F74, 0xA2850005, 0xBA840004), (0x801C4F78, 0x80C30006, 0), (0x801C4F80, 0xA2830006, 0)]
                         # seed names in the crossing result: s1 = name, padded to 8 two-byte letters, then s1 = end
                         + [(0x801C4808 + 4 * i, old, new) for i, (old, new) in enumerate(zip(
                             (0x0C0046FC, 0x02202021, 0x00021042, 0x24030008, 0x00628023),
                             asm([("addu", "a0", "s1", "zero"), ("jal", f["pad_to"]), ("addiu", "a1", "zero", 96),
                                  ("j", 0x801C4848), ("addu", "s1", "v0", "zero")])))],
    }.get(name)
    if not todo:
        return d
    d = bytearray(d)
    for a, old, new in todo:
        if struct.unpack_from("<I", d, a - BASES[name])[0] != old:
            raise ValueError(f"{name} {a:08X}: unexpected original code")
        struct.pack_into("<I", d, a - BASES[name], new)
    if name == "BIN/MAIN.BIN":
        text = {k: (places or {}).get(k, BASES[k[0]] + k[1]) for k in MOVABLE}
        prog = item_name(h, f, text)
        local, end = labels(prog, NAME_AT)
        if end > NAME_END:
            raise ValueError(f"item_name: {end - NAME_END} bytes too long")
        at = NAME_AT - BASES[name]
        assert struct.unpack_from("<2I", d, at) == (0x27BDFFE0, 0xAFB20018)
        d[at:at + NAME_END - NAME_AT] = struct.pack(f"<{(end - NAME_AT) // 4}I", *asm(prog, NAME_AT)).ljust(NAME_END - NAME_AT, b"\0")
    return bytes(d)


OVERLAYS = ("BIN/INIT.BIN", "BIN/MAIN.BIN", "BIN/ENDING.BIN", "BIN/HOUSE.BIN")
ENDING_NAMES = (0x801969F4, 0x80197258, 0x801973B0, 0x80197640, 0x80197834, 0x801978EC)
TEXT_DEFAULTS = {"BIN/INIT.BIN": {0x3EC0: "最大８文字".encode("cp932")}}    # "at most 5 letters" in the name screen


def labels(prog, org):
    out, pc = {}, org
    for p in prog:
        if len(p) == 2 and p[1] is None:
            out[p[0]] = pc
        else:
            pc += 4
    return out, pc


def patch(d, gap=1, space=4):
    d = bytearray(d)

    def put(a, words, end):
        b = struct.pack(f"<{len(words)}I", *words)
        if a + len(b) > end:
            raise ValueError(f"{a:08X}: {len(b)} bytes, room for {end - a}")
        d[a - A2F:a - A2F + len(b)] = b

    def replace(a, old, words):
        have = list(struct.unpack_from(f"<{len(old)}I", d, a - A2F))
        if have != old:
            raise ValueError(f"{a:08X}: unexpected original code")
        put(a, words, a + 4 * len(old))

    for c, new in CODES.items():
        o = ASCII + ord(c) * 2 - A2F
        d[o:o + 2] = new.encode("cp932")
    for c, columns in REDRAWN.items():
        o = ASCII + ord(c) * 2 - A2F
        struct.pack_into("<11H", d, glyph_place(d, d[o] << 8 | d[o + 1]), *(1 << 15 - x for x in columns))
    w = widths(d, gap, space)
    table = bytes(w[chr(c)][0] << 4 | w[chr(c)][1] for c in range(0x20, 0x7F)) + b"\x04"
    d[CAVE2 - A2F:CAVE2_END - A2F] = bytes(CAVE2_END - CAVE2)
    d[WIDTH - A2F:WIDTH - A2F + 96] = table
    h, _ = labels(helpers(), HELP)
    f, _ = labels(more_code(h), CODE)
    put(HELP, asm(helpers(), HELP), CAVE2_END)
    main, _ = labels(draw_text(h, CAVE1), TEXT)
    put(TEXT, asm(draw_text(h, CAVE1), TEXT), TEXT_END)
    put(CAVE1, asm(icon_part(main["step"]), CAVE1), CAVE1_END)
    for a, end, prog in measure_calls(f["measure"]):
        d[a - A2F:end - A2F] = bytes(end - a)
        put(a, asm(prog, a), end)
    assert not any(d[CODE - A2F:POOL_END - A2F])            # start-up pictures sit lower, this part is empty
    for a in (0x8002A5E0, 0x8002AC98):       # second buffer = first + size
        old = [0x3C020002, 0x34427D80]
        replace(a, old[:1], [0x3C020000 | BUFFER >> 16])
        replace(a + 4, old[1:], [0x34420000 | BUFFER & 0xFFFF])
    put(CODE, asm(more_code(h), CODE), POOL - 64)            # then 32 bytes for pictures.py, last 16: the name being asked about
    if w["0"][1] != DIGIT:
        raise ValueError("DIGIT does not match the letter spacing")
    replace(0x80011CF8, [0x24140020], [0x24140000 | FIGURE])            # sprintf pads numbers with digit-wide spaces
    replace(0x8003234C, [0x31628000, 0x10400002], asm([("j", h["raster"]), ("nop",)]))
    replace(0x80032650, [0xAF800048, 0x8FBF0010], asm([("j", h["flush"]), ("nop",)]))
    return bytes(d), w


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out")
    ap.add_argument("--gap", type=int, default=1, help="pixels between letters, 1 of them taken by the shadow")
    ap.add_argument("--space", type=int, default=4)
    a = ap.parse_args()
    d, w = patch(load(EXE), a.gap, a.space)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, EXE), "wb") as f:
        f.write(d)
    print("advances:", " ".join(f"{c}{v[1]}" for c, v in w.items() if c != " "))


if __name__ == "__main__":
    main()
