#!/usr/bin/env python3
"""Astronoka program files: load addresses, references, strings (imported by the other tools).

Each BIN/*.BIN is linked for one fixed address; the first word is an overlay number. Files with the same
base replace each other in RAM. A reference is either a 32-bit address in data ("ptr") or
built in code by lui + addiu/ori/load/store ("code": the two instruction offsets are kept).
"""
import os, re, struct
from collections import defaultdict

BASES = {"SLPM_860.88": 0x80010000 - 0x800, "BIN/BASE.BIN": 0x800D23A8,
         "BIN/MAIN.BIN": 0x8016A668, "BIN/BATTLE.BIN": 0x8016A668,
         **{f"BIN/{n}.BIN": 0x80190D50 for n in ("HOUSE", "MENU", "CITY", "ENDING", "INIT")}}
HERE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.join(HERE, "..", "Dump", "files")


def load(name, root=FILES):
    return open(os.path.join(root, *name.split("/")), "rb").read()


def code_mask(d):
    """bytearray, one flag per word: 1 = inside a function (prologue ... last jr ra + delay slot).
    Leaf functions without a stack frame count when they sit between others."""
    n = len(d) // 4
    w = struct.unpack_from(f"<{n}I", d)
    jr = [i for i, x in enumerate(w) if x == 0x03E00008]
    m = bytearray(n)
    if not jr:
        return m, w
    start = None
    prev = None
    for j in jr:
        # a gap of more than 0x1000 words without any return = new code area
        if prev is None or j - prev > 0x1000:
            k = j
            lo = max(0 if prev is None else prev + 2, j - 0x1000)
            first = [i for i in range(lo, j) if w[i] & 0xFFFF8000 == 0x27BD8000]
            k = first[0] if first else j
            start = k
        for i in range(start, min(n, j + 2)):
            m[i] = 1
        start, prev = j + 2, j
    return m, w


LOADSTORE = {0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x28, 0x29, 0x2A, 0x2B, 0x2E, 0x32, 0x3A}


def _writes(x):
    """register number written by an instruction (0 = none that matters)"""
    op = x >> 26
    if op == 0:
        return 0 if x & 0x3F in (8, 0x18, 0x19, 0x1A, 0x1B, 0x11, 0x13) else x >> 11 & 31
    if op == 3:
        return 31
    if 8 <= op <= 15 or 0x20 <= op <= 0x26:
        return x >> 16 & 31
    return 0


CALLER_SAVED = {1, 2, 3, *range(4, 16), 24, 25, 31}     # lost across a call


def walk_reg(w, mask, base, i, r, depth=200):
    """yield the word index of every instruction reached from i while register r keeps its value"""
    n, todo, seen = len(w), [i], set()

    def target(j):
        y = w[j]
        if y >> 26 in (2, 3):
            return (((y & 0x3FFFFFF) << 2 | 0x80000000) - base) // 4
        return j + 1 + (((y & 0xFFFF) ^ 0x8000) - 0x8000)

    while todo:
        j = todo.pop()
        for _ in range(depth):
            if not 0 <= j < n or not mask[j] or j in seen:
                break
            seen.add(j)
            yield j
            y = w[j]
            op = y >> 26
            p = w[j - 1] if j else 0                 # is j a delay slot? then act on the jump before it
            pop, pfn = p >> 26, p & 0x3F
            if _writes(y) == r:
                break
            if j - 1 in seen or j == i:
                if pop == 2:
                    todo.append(target(j - 1))
                    break
                if pop == 0 and pfn == 8:
                    break
                if (pop == 3 or pop == 0 and pfn == 9) and r in CALLER_SAVED:
                    break
                if pop in (1, 4, 5, 6, 7):
                    todo.append(target(j - 1))
            j += 1


def code_refs(w, mask, base):
    """yield (target, lui offset, low offset, kind): addr = address formed, mem = loaded / stored"""
    for i, x in enumerate(w):
        if not mask[i] or x >> 26 != 15:
            continue
        hi, r = (x & 0xFFFF) << 16, x >> 16 & 31
        # start after the lui; when the lui is a delay slot, follow the jump before it
        starts = [i + 1]
        p = w[i - 1] if i and mask[i - 1] else 0
        if p >> 26 == 2:
            starts = [(((p & 0x3FFFFFF) << 2 | 0x80000000) - base) // 4]
        elif p >> 26 in (1, 4, 5, 6, 7):
            starts.append(i + (((p & 0xFFFF) ^ 0x8000) - 0x8000))
        elif (p >> 26 == 3 or p >> 26 == 0 and p & 0x3F == 9) and r in CALLER_SAVED:
            continue
        for s in starts:
            for j in walk_reg(w, mask, base, s, r):
                y = w[j]
                op, lo = y >> 26, ((y & 0xFFFF) ^ 0x8000) - 0x8000
                if y >> 21 & 31 != r:
                    continue
                if op in (8, 9):
                    yield (hi + lo) & 0xFFFFFFFF, i * 4, j * 4, "addr"
                elif op == 13:
                    yield hi | y & 0xFFFF, i * 4, j * 4, "addr"
                elif op in LOADSTORE:
                    yield (hi + lo) & 0xFFFFFFFF, i * 4, j * 4, "mem"


def is_block_copy(w, mask, base, lo):
    """does the address formed at byte offset lo feed word loads (char buf[] = "...": fixed length copy)?"""
    r = w[lo // 4] >> 16 & 31
    regs = [(lo // 4 + 1, r)]
    for j in range(lo // 4 + 1, min(lo // 4 + 8, len(w))):      # the address may be moved once
        y = w[j]
        if y >> 26 == 0 and y & 0x3F in (0x21, 0x25) and r in (y >> 21 & 31, y >> 16 & 31) and 0 in (y >> 21 & 31, y >> 16 & 31):
            regs.append((j + 1, y >> 11 & 31))
    return any(w[j] >> 26 in (0x22, 0x23, 0x26) and w[j] >> 21 & 31 == q
               for s, q in regs for j in walk_reg(w, mask, base, s, q, 16))


def all_refs(root=FILES):
    """{address: [(file, kind, offset, offset2)]} over every program file"""
    out = defaultdict(list)
    for name, base in BASES.items():
        d = load(name, root)
        mask, w = code_mask(d)
        for i, x in enumerate(w):
            if not mask[i] and 0x80010000 <= x < 0x80200000:
                out[x].append((name, "ptr", i * 4, None))
        for t, a, b, k in set(code_refs(w, mask, base)):
            if 0x80010000 <= t < 0x80200000:
                out[t].append((name, k, a, b))
    return out


CH = rb"(?:[\x81-\x84\x87-\x9f\xe0-\xea][\x40-\x7e\x80-\xfc]|[\x81-\x9f\xff](?=%c)|[\x01-\x08\x0a\x20-\x7e])"   # a lead byte + %c: second half filled in at run time
STR = re.compile(rb"(?:" + CH + rb")+(?=\0)")


def strings(d, mask, min_jp=1):
    """[(offset, bytes)] zero-terminated Shift-JIS strings with Japanese on 4-byte boundaries, outside code"""
    out, pos = [], 0
    while pos < len(d):
        if pos // 4 < len(mask) and mask[pos // 4]:
            pos += 4
            continue
        m = STR.match(d, pos)
        if m and len(re.findall(rb"[\x81-\x9f\xe0-\xea][\x40-\xfc]", m.group())) >= min_jp:
            out.append((pos, m.group()))
            pos = (m.end() + 4) // 4 * 4
        else:
            pos += 4
    return out
