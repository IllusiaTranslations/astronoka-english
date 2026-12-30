#!/usr/bin/env python3
"""PS1 disc images (.bin/.cue, one MODE2/2352 track): extract to a folder, build back bit-perfect.

  python psx_disc.py extract "game.cue" dump_folder        (folder must be new or empty)
  python psx_disc.py build   dump_folder out_folder        (writes <original name>.bin + .cue)
  python psx_disc.py build   dump_folder out_folder --name "test01" [--force]
  python psx_disc.py build   dump_folder out_folder --edits folder --name "test01"
  python psx_disc.py verify  dump_folder                   (builds in memory, compares SHA-1)

Dump folder:
  files/     the disc's files. Normal files are plain data, exactly as long as the disc says.
             Files with streaming sectors (XA audio, STR video) have 2336 bytes per sector
             (8 subheader + 2328), the layout jPSXdec and dumpsxiso use: "raw" in disc.json.
  system/    every sector that belongs to no file: licence, volume descriptor, path tables,
             directories, gaps, plus the original .cue. Same two layouts (.dat plain, .raw 2336).
  disc.json  where everything goes, the subheaders, and SHA-1s of the original.

build regenerates sync, headers, EDC and ECC. An untouched dump gives the original image. Edited files
are listed. --edits: a folder laid out like files/ whose files replace those of the dump, so the dump
itself can stay pristine. Every file keeps its place on the disc. A plain file may change length while it fits its
original sectors (the directory record is updated); build REFUSES one that does not fit.
Raw files must keep their length and are written as they are (their EDC is not recomputed).
extract always finishes with a verify, so a dump that cannot be rebuilt is reported at once.
"""
import argparse, hashlib, json, os, re, struct, sys

import numpy as np

import iso_tool

RAW, SEC, STREAM = 2352, 2048, 2336
CHUNK = 2048   # sectors encoded at once

# ---- EDC / ECC -------------------------------------------------------------------------------

_EDC = np.zeros(256, np.uint32)
for _i in range(256):
    _e = _i
    for _ in range(8):
        _e = (_e >> 1) ^ (0xD8018001 if _e & 1 else 0)
    _EDC[_i] = _e
_F = np.array([(i << 1) ^ (0x11D if i & 0x80 else 0) for i in range(256)], np.uint8)
_B = np.zeros(256, np.uint8)
_B[np.arange(256) ^ _F] = np.arange(256)


def edc(a):
    """a: (bytes, sectors) uint8 -> (4, sectors) uint8"""
    e = np.zeros(a.shape[1], np.uint32)
    for row in a:
        e = (e >> 8) ^ _EDC[(e ^ row) & 0xFF]
    return np.stack([(e >> s & 0xFF).astype(np.uint8) for s in (0, 8, 16, 24)])


def _parity(a, dest, majors, minors, mult, inc):
    """a: (2340, sectors), the sector from its header on; writes 2*majors parity rows at dest"""
    size = majors * minors
    start = np.arange(majors) // 2 * mult + np.arange(majors) % 2
    x = np.zeros((majors, a.shape[1]), np.uint8)
    y = x.copy()
    for m in range(minors):
        v = a[(start + m * inc) % size]
        x = _F[x ^ v]
        y ^= v
    x = _B[_F[x] ^ y]
    a[dest:dest + majors] = x
    a[dest + majors:dest + 2 * majors] = x ^ y


def headers(lba, n):
    """(n, 16): sync, BCD minute/second/frame, mode 2"""
    t = np.arange(lba, lba + n) + 150
    h = np.zeros((n, 16), np.uint8)
    h[:, 1:11] = 0xFF
    for c, v in ((12, t // 4500), (13, t // 75 % 60), (14, t % 75)):
        h[:, c] = v // 10 * 16 + v % 10
    h[:, 15] = 2
    return h


def encode_plain(lba, sub, data):
    """Mode 2 Form 1 sectors. sub: (n, 4) subheaders, data: (n, 2048) -> (n, 2352)"""
    n = len(data)
    a = np.zeros((RAW, n), np.uint8)
    a[16:20] = a[20:24] = sub.T
    a[24:2072] = data.T
    a[2072:2076] = edc(a[16:2072])
    body = a[12:]                             # header counts as zero in Mode 2
    _parity(body, 2064, 86, 24, 2, 86)
    _parity(body, 2236, 52, 43, 86, 88)
    a[:16] = headers(lba, n).T
    return a.T


def encode_raw(lba, body):
    return np.hstack([headers(lba, len(body)), body])


# ---- dump ------------------------------------------------------------------------------------

def sha1(b):
    return hashlib.sha1(b).hexdigest()


def read_cue(path):
    """(bin path, cue bytes); only a single MODE2/2352 track is supported"""
    cue = open(path, "rb").read()
    text = cue.decode("utf-8", "replace")
    names = re.findall(r'^\s*FILE\s+"?(.+?)"?\s+BINARY\s*$', text, re.M | re.I)
    tracks = re.findall(r"^\s*TRACK\s+\d+\s+(\S+)", text, re.M | re.I)
    if len(names) != 1 or [t.upper() for t in tracks] != ["MODE2/2352"]:
        raise ValueError(f"{path}: need one FILE with one MODE2/2352 track, found {len(names)} file(s), tracks {tracks}")
    return os.path.join(os.path.dirname(os.path.abspath(path)), names[0]), cue


def runs(items):
    """run-length list [[count, value], ...]"""
    out = []
    for v in items:
        if out and out[-1][1] == v:
            out[-1][0] += 1
        else:
            out.append([1, v])
    return out


def plain_mask(img, lba, n):
    """which sectors are exactly reproduced by encode_plain"""
    ok = np.zeros(n, bool)
    for i in range(0, n, CHUNK):
        s = img[lba + i:lba + min(i + CHUNK, n)]
        ok[i:i + len(s)] = (encode_plain(lba + i, s[:, 16:20], s[:, 24:2072]) == s).all(1)
    return ok


def extract(cue_path, out, log=print):
    bin_path, cue = read_cue(cue_path)
    if os.path.isdir(out) and os.listdir(out):
        raise ValueError(f"{out}: not empty")
    if os.path.getsize(bin_path) % RAW:
        raise ValueError(f"{bin_path}: size is not a multiple of {RAW}")
    img = np.fromfile(bin_path, np.uint8).reshape(-1, RAW)
    total = len(img)
    odd = np.flatnonzero((img[:, :16] != headers(0, total)).any(1))
    if len(odd):
        raise ValueError(f"{len(odd)} sectors with irregular sync/header/mode, first at LBA {odd[0]}")
    regions, pos = [], 0

    def add(path, lba, n, size=None, rec=None, iso=None):
        """size None = not a file"""
        s = img[lba:lba + n]
        tail = b""
        plain = bool(plain_mask(img, lba, n).all())
        if plain:
            data = s[:, 24:2072].tobytes()
            if size is not None:
                data, tail = data[:size], data[size:]
        else:
            if size is not None and size != n * SEC:
                raise ValueError(f"{iso}: streaming file with odd size {size}")
            data = s[:, 16:].tobytes()
        if size is None:
            path += ".dat" if plain else ".raw"
        dst = os.path.join(out, *path.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            f.write(data)
        r = {"path": path, "lba": lba, "sectors": n, "kind": "plain" if plain else "raw",
             "size": len(data), "sha1": sha1(data)}
        if plain:
            r["subheaders"] = runs(x.tobytes().hex() for x in s[:, 16:20])
        if any(tail):
            r["tail"] = tail.hex()           # leftover bytes after the end of the file
        if rec is not None:
            r["record"] = [rec // RAW, rec % RAW - 24]
        regions.append(r)

    def gap(a, b):
        if a >= b:
            return
        for start, end in [(0, 16)] if a == 0 and b >= 16 else []:   # licence area in one piece
            add("system/00000_licence", start, end)
            a = end
        for n, _ in runs(plain_mask(img, a, b - a).tolist()):
            add(f"system/{a:06d}", a, n)
            a += n

    for iso, rec, lba, size in sorted(iso_tool.Image(bin_path).walk(), key=lambda e: (e[2], e[3])):
        parts = iso.strip("/").split("/")
        if any(p in ("", ".", "..") or re.search(r'[\\:*?"<>|]', p) for p in parts):
            raise ValueError(f"unsafe file name on disc: {iso!r}")
        n = (size + SEC - 1) // SEC
        if lba + n > total or (n and lba < pos):
            raise ValueError(f"{iso}: overlaps another file or lies outside the image")
        if n:
            gap(pos, lba)
            pos = lba + n
        add("files/" + "/".join(parts), lba, n, size, rec, iso)
    gap(pos, total)

    with open(os.path.join(out, "system", "original.cue"), "wb") as f:
        f.write(cue)
    info = {"format": "psx_disc 1", "name": os.path.splitext(os.path.basename(bin_path))[0],
            "cue_name": os.path.basename(cue_path), "bin_name": os.path.basename(bin_path),
            "sectors": total, "bin_sha1": sha1(img), "cue_sha1": sha1(cue), "regions": regions}
    with open(os.path.join(out, "disc.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(info, f, indent=1, ensure_ascii=False)
    nf = sum(r["path"].startswith("files/") for r in regions)
    log(f"{nf} files, {len(regions) - nf} system pieces, {total} sectors")
    return verify(out, log)


# ---- build -----------------------------------------------------------------------------------

def load(dump, edits=None):
    """(info, {region index: bytes}, [changed paths]); sizes checked, directory records updated"""
    info = json.load(open(os.path.join(dump, "disc.json"), encoding="utf-8"))
    regs = info["regions"]
    datas, changed = {}, []
    over = {}
    for dp, _, names in os.walk(edits) if edits else []:
        for n in names:
            full = os.path.join(dp, n)
            over["files/" + os.path.relpath(full, edits).replace(os.sep, "/")] = full
    unknown = set(over) - {r["path"] for r in regs}
    if unknown or edits and not over:
        raise ValueError(f"{edits}: " + (f"not on the disc: {sorted(unknown)}" if unknown else "no files"))
    for i, r in enumerate(regs):
        d = open(over.get(r["path"]) or os.path.join(dump, *r["path"].split("/")), "rb").read()
        if sha1(d) != r["sha1"]:
            changed.append(r["path"])
            room = r["sectors"] * SEC
            if r["kind"] == "raw" or r["path"].startswith("system/"):
                if len(d) != r["size"]:
                    raise ValueError(f"{r['path']}: must stay {r['size']} bytes, is {len(d)}")
            elif len(d) > room:
                raise ValueError(f"{r['path']}: {len(d)} bytes do not fit its {r['sectors']} sectors ({room} bytes)")
        datas[i] = d
    for i, r in enumerate(regs):
        if "record" in r and r["kind"] == "plain" and len(datas[i]) != r["size"]:
            lba, off = r["record"]
            j = next(j for j, q in enumerate(regs) if q["lba"] <= lba < q["lba"] + q["sectors"])
            at = (lba - regs[j]["lba"]) * SEC + off
            b = bytearray(datas[j])
            if regs[j]["kind"] != "plain" or struct.unpack_from("<I", b, at + 2)[0] != r["lba"]:
                raise ValueError(f"{r['path']}: directory record not found at LBA {lba}")
            n = len(datas[i])
            b[at + 10:at + 18] = struct.pack("<I", n) + struct.pack(">I", n)
            datas[j] = bytes(b)
    return info, datas, changed


def sectors(info, datas):
    """yield the image in order"""
    pos = 0
    for i, r in sorted(enumerate(info["regions"]), key=lambda x: (x[1]["lba"], x[1]["sectors"])):
        n, lba, d = r["sectors"], r["lba"], datas[i]
        if not n:
            continue
        if lba != pos:
            raise ValueError(f"disc.json: gap or overlap at LBA {pos}")
        pos += n
        if r["kind"] == "raw":
            body = np.frombuffer(d, np.uint8).reshape(n, STREAM)
            for k in range(0, n, CHUNK):
                yield encode_raw(lba + k, body[k:k + CHUNK]).tobytes()
            continue
        tail = bytes.fromhex(r.get("tail", "")) if len(d) == r["size"] else b""
        body = np.frombuffer((d + tail).ljust(n * SEC, b"\0"), np.uint8).reshape(n, SEC)
        sub = np.frombuffer(b"".join(bytes.fromhex(h) * c for c, h in r["subheaders"]), np.uint8).reshape(n, 4)
        for k in range(0, n, CHUNK):
            yield encode_plain(lba + k, sub[k:k + CHUNK], body[k:k + CHUNK]).tobytes()
    if pos != info["sectors"]:
        raise ValueError(f"disc.json: {pos} sectors described, {info['sectors']} expected")


def report(info, digest, cue, changed, log):
    for p in changed:
        log(f"changed: {p}")
    same = digest == info["bin_sha1"]
    log(f"bin SHA-1 {digest}: " + ("IDENTICAL to the original" if same else "differs from the original"))
    cue_same = sha1(cue) == info["cue_sha1"]
    log("cue: " + ("IDENTICAL to the original" if cue_same else "differs from the original"))
    if not same and not changed:
        raise ValueError("nothing was changed, yet the image differs: do not use this dump")
    return same and cue_same


def verify(dump, log=print):
    info, datas, changed = load(dump)
    h = hashlib.sha1()
    for b in sectors(info, datas):
        h.update(b)
    cue = open(os.path.join(dump, "system", "original.cue"), "rb").read()
    return report(info, h.hexdigest(), cue, changed, log)


def build(dump, out, name=None, force=False, edits=None, log=print):
    info, datas, changed = load(dump, edits)
    cue = open(os.path.join(dump, "system", "original.cue"), "rb").read()
    bin_name, cue_name = info["bin_name"], info["cue_name"]
    if name:
        cue = cue.replace(bin_name.encode("utf-8"), (name + ".bin").encode("utf-8"))
        bin_name, cue_name = name + ".bin", name + ".cue"
    bp, cp = os.path.join(out, bin_name), os.path.join(out, cue_name)
    if not force and (os.path.exists(bp) or os.path.exists(cp)):
        raise ValueError(f"{bp} / .cue exists; use --force to overwrite")
    os.makedirs(out, exist_ok=True)
    h = hashlib.sha1()
    with open(bp, "wb") as f:
        for b in sectors(info, datas):
            f.write(b)
            h.update(b)
    with open(cp, "wb") as f:
        f.write(cue)
    log(bp)
    return report(info, h.hexdigest(), cue, changed, log)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("extract")
    p.add_argument("cue")
    p.add_argument("dump")
    p = sub.add_parser("build")
    p.add_argument("dump")
    p.add_argument("out")
    p.add_argument("--name", help="base name of the new .bin/.cue")
    p.add_argument("--edits", help="folder with replacement files")
    p.add_argument("--force", action="store_true", help="overwrite existing output")
    p = sub.add_parser("verify")
    p.add_argument("dump")
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    a = ap.parse_args()
    try:
        if a.cmd == "extract":
            ok = extract(a.cue, a.dump)
        elif a.cmd == "verify":
            ok = verify(a.dump)
        else:
            build(a.dump, a.out, a.name, a.force, a.edits)
            ok = True
    except (ValueError, OSError) as e:
        sys.exit(f"ERROR: {e}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
