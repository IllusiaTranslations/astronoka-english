#!/usr/bin/env python3
"""ISO9660 disc images: list, extract, replace files with the smallest possible change.

  python iso_tool.py list    game.iso
  python iso_tool.py extract game.iso out_folder [PATH/FILE.DAT ...]      (no path = everything)
  python iso_tool.py replace game.iso new.iso PATH/FILE.DAT=local.dat [...]
(ISO paths without a leading slash: Git Bash rewrites /PATH to C:/Program Files/Git/PATH.)

READ works on 2048-byte images (.iso) and raw 2352-byte CD images (.bin, Mode 1 / Mode 2 Form 1).
REPLACE works on 2048-byte images only: a raw CD image also needs EDC/ECC recomputed per sector
(PS1: use psx_disc.py). Mode 2 FORM 2 files (XA audio, STR video)
are extracted as 2048 bytes per sector, i.e. NOT usable - psx_disc.py keeps them whole.

replace: the image is copied byte for byte; a file that still fits its old sectors is written in
place, otherwise it is appended at the end of the image; its directory record and the volume size
are updated. Nothing else moves, so games that hard-code LBAs of OTHER files keep working (a game
that hard-codes the LBA of a file you made bigger does not). A UDF tree, if present, keeps pointing
at the old data (PS2 games read through ISO9660). Every file is read back and compared.
Proven on one PS2 DVD game (2026-10), where a pycdlib full rebuild produced a broken image.
"""
import os, shutil, struct, sys

SEC = 2048
SYNC = b"\x00" + b"\xff" * 10 + b"\x00"


class Image:
    """Read access to the 2048-byte user data of an image's sectors."""

    def __init__(self, path):
        self.path, self.f = path, open(path, "rb")
        head = self.f.read(16)
        self.raw = head[:12] == SYNC
        self.step = 2352 if self.raw else SEC
        self.skip = 0 if not self.raw else (16 if head[15] == 1 else 24)
        pvd = self.read(16, 1)
        if pvd[:6] != b"\x01CD001":
            raise ValueError(f"{path}: no ISO9660 volume descriptor (not a plain .iso / data-track .bin)")
        self.root = struct.unpack_from("<I", pvd, 158)[0], struct.unpack_from("<I", pvd, 166)[0]

    def read(self, lba, n):
        if not self.raw:
            self.f.seek(lba * SEC)
            return self.f.read(n * SEC)
        self.f.seek(lba * 2352)
        d = self.f.read(n * 2352)
        return b"".join(d[i + self.skip:i + self.skip + SEC] for i in range(0, len(d), 2352))

    def entries(self, lba, size):
        """(name, is_dir, record image offset, lba, size) of a directory"""
        d, o = self.read(lba, (size + SEC - 1) // SEC), 0
        while o < size:
            ln = d[o]
            if ln == 0:   # records do not cross sectors
                o = (o // SEC + 1) * SEC
                continue
            name = d[o + 33:o + 33 + d[o + 32]]
            if name not in (b"\x00", b"\x01"):
                rec = (lba + o // SEC) * self.step + self.skip + o % SEC
                yield (name.decode("ascii", "replace").split(";")[0], bool(d[o + 25] & 2), rec,
                       struct.unpack_from("<I", d, o + 2)[0], struct.unpack_from("<I", d, o + 10)[0])
            o += ln

    def walk(self, at=None, prefix=""):
        for name, is_dir, rec, lba, size in self.entries(*(at or self.root)):
            if is_dir:
                yield from self.walk((lba, size), prefix + "/" + name)
            else:
                yield prefix + "/" + name, rec, lba, size

    def find(self, path):
        """(record image offset, lba, size) of a file, case-insensitive"""
        want = "/" + path.strip("/").upper()
        for p, rec, lba, size in self.walk():
            if p.upper() == want:
                return rec, lba, size
        raise FileNotFoundError(path)

    def file_bytes(self, path):
        _, lba, size = self.find(path)
        return self.read(lba, (size + SEC - 1) // SEC)[:size]

    def extract(self, path, dst):
        _, lba, size = self.find(path)
        os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
        with open(dst, "wb") as o:
            while size > 0:
                d = self.read(lba, min(4096, (size + SEC - 1) // SEC))
                if not d:
                    raise EOFError(f"{path}: image ends early")
                o.write(d[:size])
                size -= len(d)
                lba += len(d) // SEC


def replace(src, dst, files, log=print):
    """files: {ISO path: bytes or local file path}. Writes dst; src is only read."""
    if os.path.abspath(src) == os.path.abspath(dst):
        raise ValueError("output must differ from the input")
    img = Image(src)
    if img.raw:
        raise ValueError("raw 2352-byte image: replacing files needs EDC/ECC; for PS1 use psx_disc.py")
    plan = [(p, *img.find(p), d if isinstance(d, (bytes, bytearray)) else open(d, "rb").read())
            for p, d in files.items()]
    shutil.copyfile(src, dst)
    with open(dst, "r+b") as f:
        end = f.seek(0, 2)
        if end % SEC:
            end += f.write(b"\0" * (-end % SEC))
        for path, rec, lba, size, data in plan:
            fits = len(data) <= (size + SEC - 1) // SEC * SEC
            new = lba if fits else end // SEC
            f.seek(new * SEC)
            f.write(data + b"\0" * (-len(data) % SEC))
            if not fits:
                end += (len(data) + SEC - 1) // SEC * SEC
            f.seek(rec + 2)
            f.write(struct.pack("<I", new) + struct.pack(">I", new)
                    + struct.pack("<I", len(data)) + struct.pack(">I", len(data)))
            log(f"{path}: {size} B @LBA {lba} -> {len(data)} B @LBA {new} ({'in place' if fits else 'appended'})")
        f.seek(16 * SEC + 80)
        f.write(struct.pack("<I", end // SEC) + struct.pack(">I", end // SEC))
    out = Image(dst)
    for path, *_, data in plan:
        if out.file_bytes(path) != bytes(data):
            raise IOError(f"{path}: read-back differs")
    log(f"{dst}: {end // SEC} sectors, {len(plan)} file(s) verified")


def main():
    a = sys.argv[1:]
    if len(a) < 2 or a[0] not in ("list", "extract", "replace"):
        sys.exit(__doc__)
    if a[0] == "replace":
        return replace(a[1], a[2], dict(x.split("=", 1) for x in a[3:]))
    img = Image(a[1])
    if a[0] == "list":
        print(f"{'raw 2352' if img.raw else '2048'}-byte sectors")
        for p, rec, lba, size in img.walk():
            print(f"{lba:>9} {size:>13,}  {p}")
        return
    for p in a[3:] or [x[0] for x in img.walk()]:
        img.extract(p, os.path.join(a[2], *[s for s in p.split("/") if s not in ("", "..")]))
        print(p)


if __name__ == "__main__":
    main()
