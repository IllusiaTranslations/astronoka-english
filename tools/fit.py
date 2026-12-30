#!/usr/bin/env python3
"""Line breaks and box sizes exactly as the patched game makes them (text_engine.py); import, or

  python fit.py "text with \\n and {3}colours{1}" [width]      width: 216 = bubble (default), or the box width
"""
import os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from refs import load  # noqa: E402
from script import unshow  # noqa: E402
import text_engine as te  # noqa: E402

W = {ord(c): v[1] for c, v in te.widths(te.patch(load(te.EXE))[0], 1, 4).items()}


def lines(b, limit=te.LIMIT):
    """[(bytes, width without trailing spaces)] for text bytes b"""
    out, x, end, start, i, prev = [], 0, 0, 0, 0, 0
    while i < len(b):
        c = b[i]
        n = 2 if c >= 0x80 and not 0xA0 <= c < 0xE0 else 1
        if c == 10:
            out.append((b[start:i], end))
            x = end = prev = 0
            start = i + 1
        elif c >= 0x80 or c == 32 and not prev:
            x += 12
            end, prev = x, 0
        elif c == 32:
            x, prev = x + W[32], 32
        elif c > 32:
            need = W[c]
            if prev < 33:                           # first letter of a word: the whole word must fit
                j = i + 1
                while j < len(b) and (b[j] < 9 or 33 <= b[j] < 127):
                    need += W.get(b[j], 0)
                    j += 1
            if x and x + need > limit:
                out.append((b[start:i], end))
                x, start = 0, i
            x += W[c]
            end, prev = x, c
        elif c in (te.SKIP, te.COLUMN):
            x, prev, n = x + b[i + 1] if c == te.SKIP else b[i + 1], 32, 2
        elif c == te.FIGURE:
            x, prev = x + te.DIGIT, 32
        i += n
    if x:
        out.append((b[start:], end))
    return out


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    for t, w in lines(unshow(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else te.LIMIT):
        t = re.sub(rb"[\x0B\x0C].|\x1F", b" ", re.sub(rb"[\x01-\x08]", b"", t), flags=re.S)
        print(f"{w:4} {t.decode('cp932')}")
