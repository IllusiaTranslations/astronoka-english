#!/usr/bin/env python3
"""PS1 TIM pictures inside any file: find, export to PNG, look through, put edited ones back.

  python tim_tool.py list   FILE [FILE ...] > tims.csv         every TIM: file, offset, bits, size, palettes, place in VRAM
  python tim_tool.py export FILE OFFSET out.png [--pal 0]      one picture (indexed PNG: the palette stays as it is)
  python tim_tool.py sheet  out_folder FILE [FILE ...] [--min 16] [--pal 0]    contact sheets, each picture with its offset
  python tim_tool.py import FILE OFFSET edited.png OUT_FILE [--pal 0]   same size; writes a changed copy of FILE

4 and 8 bit pictures are exported as indexed PNG. Edit them as indexed images: import takes the colour numbers as they are.
An edited true-colour PNG works too: every colour is matched to the nearest one of the palette, and import says how far off.
Transparency: colour value 0000 is exported as transparent. Other colours with the STP bit keep it (the palette is not changed).
Needs Pillow. Only finds uncompressed TIMs with consistent headers.
"""
import argparse, csv, os, struct, sys

from PIL import Image, ImageDraw


def rgb(v):
    return tuple((v >> s & 31) * 255 // 31 for s in (0, 5, 10))


class Tim:
    def __init__(self, d, at):
        """raises ValueError when there is no valid TIM at offset at"""
        if at + 20 > len(d) or struct.unpack_from("<I", d, at)[0] != 0x10:
            raise ValueError("no TIM")
        flags = struct.unpack_from("<I", d, at + 4)[0]
        if flags not in (2, 3, 8, 9):
            raise ValueError("no TIM")
        self.at, self.mode, p = at, flags & 7, at + 8
        self.pals, self.pal_xy, self.pal_at = [], None, None
        if flags & 8:
            n, x, y, w, h = struct.unpack_from("<I4H", d, p)
            if n != 12 + w * h * 2 or x + w > 1024 or y + h > 512 or not w * h or p + n + 12 > len(d):
                raise ValueError("no TIM")
            size = (16, 256)[self.mode] if self.mode < 2 else w
            v = struct.unpack_from(f"<{w * h}H", d, p + 12)
            self.pals = [v[i:i + size] for i in range(0, w * h, size)]
            self.pal_xy, self.pal_at = (x, y), p + 12
            p += n
        n, x, y, w, h = struct.unpack_from("<I4H", d, p)
        if n != 12 + w * h * 2 or x + w > 1024 or y + h > 512 or not w * h or p + n > len(d):
            raise ValueError("no TIM")
        self.xy, self.words, self.h, self.data_at = (x, y), w, h, p + 12
        self.w = {0: w * 4, 1: w * 2, 2: w, 3: w * 2 // 3}[self.mode]
        self.end = p + n
        self.raw = d[p + 12:p + n]

    @property
    def bits(self):
        return (4, 8, 16, 24)[self.mode]

    def indices(self):
        if self.mode == 1:
            return self.raw
        return bytes(x for b in self.raw for x in (b & 15, b >> 4))

    def image(self, pal=0):
        if self.mode < 2:
            im = Image.frombytes("P", (self.w, self.h), self.indices())
            p = self.pals[pal] if self.pals else [i * 0x421 * (2 if self.mode == 0 else 1) // (1 if self.mode == 0 else 8) & 0x7FFF
                                                  for i in range(16 if self.mode == 0 else 256)]
            im.putpalette([c for v in p for c in rgb(v)])
            clear = bytes(0 if v == 0 and self.pals else 255 for v in p)
            if 0 in clear:
                im.info["transparency"] = clear
            return im
        if self.mode == 2:
            v = struct.unpack(f"<{self.w * self.h}H", self.raw)
            im = Image.new("RGBA", (self.w, self.h))
            im.putdata([rgb(x) + (0 if x == 0 else 255,) for x in v])
            return im
        row = self.words * 2
        return Image.frombytes("RGB", (self.w, self.h), b"".join(self.raw[y * row:y * row + self.w * 3] for y in range(self.h)))

    def encode(self, im, pal=0):
        """(new pixel data, largest colour distance)"""
        if im.size != (self.w, self.h):
            raise ValueError(f"picture is {im.size}, must stay {self.w}x{self.h}")
        if self.mode > 1:
            raise ValueError("only 4 and 8 bit pictures can be imported")
        worst = 0
        if im.mode == "P":
            idx = im.tobytes()
            if max(idx) >= (16, 256)[self.mode]:
                raise ValueError("uses colour numbers the picture cannot have")
        else:
            p, seen, idx = self.pals[pal], {}, bytearray()
            cols = [rgb(v) for v in p]
            for px in im.convert("RGBA").getdata():
                if px not in seen:
                    if px[3] < 128 and 0 in p:
                        seen[px] = p.index(0)
                    else:
                        dist, best = min((sum((a - b) ** 2 for a, b in zip(px, c)), i) for i, c in enumerate(cols) if p[i] != 0 or 0 not in p)
                        seen[px], worst = best, max(worst, dist ** .5)
                idx.append(seen[px])
        if self.mode == 0:
            idx = bytes(a | b << 4 for a, b in zip(idx[::2], idx[1::2]))
        return bytes(idx), worst


def find(d, step=4):
    """every TIM in d (they start on 4-byte boundaries); a TIM inside another one's pixels is skipped"""
    at, out = 0, []
    while (at := d.find(b"\x10\0\0\0", at)) >= 0:
        if at % step:
            at += 1
            continue
        try:
            t = Tim(d, at)
        except (ValueError, struct.error):
            at += step
            continue
        out.append(t)
        at = (t.end + step - 1) // step * step
    return out


def sheets(files, out, least, pal):
    os.makedirs(out, exist_ok=True)
    W, H, x, y, row, n = 1500, 1500, 0, 0, 0, 0
    page, seen, index = Image.new("RGB", (W, H), (90, 60, 90)), set(), []

    def save():
        nonlocal page, n, x, y, row
        page.save(os.path.join(out, f"sheet{n:02d}.png"))
        page, n, x, y, row = Image.new("RGB", (W, H), (90, 60, 90)), n + 1, 0, 0, 0

    for f in files:
        for t in find(open(f, "rb").read()):
            key = (t.raw, t.w, t.h)
            if key in seen or t.w < least or t.h < least:
                continue
            seen.add(key)
            im = t.image(min(pal, max(0, len(t.pals) - 1))).convert("RGBA")
            w, h = max(im.width, 58) + 4, im.height + 14
            if x + w > W:
                x, y, row = 0, y + row, 0
            if y + h > H:
                save()
            page.paste(im, (x, y + 11), im)
            ImageDraw.Draw(page).text((x, y), f"{t.at:X}", fill=(255, 255, 0))
            index.append((f"sheet{n:02d}", os.path.basename(f), f"{t.at:X}", t.w, t.h))
            x, row = x + w, max(row, h)
    save()
    with open(os.path.join(out, "index.csv"), "w", newline="") as g:
        csv.writer(g).writerows([("sheet", "file", "offset", "w", "h"), *index])
    print(f"{len(index)} different pictures on {n} sheets in {out}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, args in (("list", ["files+"]), ("export", ["file", "offset", "png"]), ("sheet", ["out", "files+"]),
                       ("import", ["file", "offset", "png", "out"])):
        p = sub.add_parser(name)
        for a in args:
            p.add_argument(a.rstrip("+"), **({"nargs": "+"} if a.endswith("+") else {}))
        p.add_argument("--pal", type=int, default=0)
        p.add_argument("--min", type=int, default=16)
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    a = ap.parse_args()
    if a.cmd == "list":
        w = csv.writer(sys.stdout, lineterminator="\n")
        w.writerow("file offset bits w h palettes vram_x vram_y pal_x pal_y".split())
        for f in a.files:
            for t in find(open(f, "rb").read()):
                w.writerow([f, f"0x{t.at:X}", t.bits, t.w, t.h, len(t.pals), *t.xy, *(t.pal_xy or ("", ""))])
    elif a.cmd == "sheet":
        sheets(a.files, a.out, a.min, a.pal)
    else:
        d = bytearray(open(a.file, "rb").read())
        t = Tim(bytes(d), int(a.offset, 16))
        if a.cmd == "export":
            im = t.image(a.pal)
            im.save(a.png, **({"transparency": im.info["transparency"]} if "transparency" in im.info else {}))
            print(f"{t.w}x{t.h}, {t.bits} bit, {len(t.pals)} palettes")
        else:
            data, worst = t.encode(Image.open(a.png), a.pal)
            d[t.data_at:t.data_at + len(data)] = data
            with open(a.out, "wb") as f:
                f.write(d)
            print(f"written; largest colour difference {worst:.0f}")


if __name__ == "__main__":
    main()
