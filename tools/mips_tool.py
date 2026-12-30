#!/usr/bin/env python3
"""MIPS executables (PS1 / PS2 / PSP): disassemble, find references, assemble small patches.

  python mips_tool.py info EXE
  python mips_tool.py dis  EXE 0x146E28 [0x147000]          (default 64 instructions)
  python mips_tool.py xref EXE 0x1F2808 [0x1F2A08]          code building / loading / calling it
  python mips_tool.py imm  EXE 336 0x150                    code using a constant (e.g. glyph size)

EXE: ELF (program headers are used) or PS-X EXE; for anything else add --raw 0xADDRESS.
Needs capstone. PS2 extras: lq/sq are shown, MMI / VU macro ops are printed as raw words (use Ghidra
with an Emotion Engine plugin for code that depends on them).
asm() below assembles short routines for code caves: labels, branches, loads, jumps.
"""
import struct, sys

REGS = ("zero at v0 v1 a0 a1 a2 a3 t0 t1 t2 t3 t4 t5 t6 t7 s0 s1 s2 s3 s4 s5 s6 s7 t8 t9 k0 k1 gp sp fp ra").split()
R = {r: i for i, r in enumerate(REGS)}
LOADS = {"lb": 0x20, "lh": 0x21, "lw": 0x23, "lbu": 0x24, "lhu": 0x25, "lwu": 0x27, "ld": 0x37,
         "sb": 0x28, "sh": 0x29, "sw": 0x2B, "sd": 0x3F}
IMM = {"addi": 8, "addiu": 9, "slti": 0xA, "sltiu": 0xB, "andi": 0xC, "ori": 0xD, "xori": 0xE, "daddiu": 0x19}
ALU = {"addu": 0x21, "subu": 0x23, "and": 0x24, "or": 0x25, "xor": 0x26, "nor": 0x27, "slt": 0x2A, "sltu": 0x2B,
       "daddu": 0x2D}
SHIFT = {"sll": 0, "srl": 2, "sra": 3}


class Exe:
    """segments: [(file offset, address, size)]"""

    def __init__(self, path, raw=None):
        self.d = d = open(path, "rb").read()
        self.kind, self.entry, self.ps2 = "raw", None, False
        if raw is not None:
            self.segments = [(0, raw, len(d))]
        elif d[:4] == b"\x7fELF":
            self.entry, ph = struct.unpack_from("<2I", d, 24)
            size, n = struct.unpack_from("<2H", d, 42)
            rows = [struct.unpack_from("<8I", d, ph + i * size) for i in range(n)]
            self.segments = [(r[1], r[2], r[4]) for r in rows if r[0] == 1 and r[4]]
            self.ps2 = struct.unpack_from("<I", d, 36)[0] & 0x00FF0000 == 0x00920000   # EF_MIPS_MACH_5900
            self.kind = "ELF (PS2 R5900)" if self.ps2 else "ELF"
        elif d[:8] == b"PS-X EXE":
            self.entry = struct.unpack_from("<I", d, 0x10)[0]
            addr, size = struct.unpack_from("<2I", d, 0x18)
            self.segments, self.kind = [(0x800, addr, min(size, len(d) - 0x800))], "PS-X EXE"
        else:
            sys.exit("unknown executable: give its load address with --raw")

    def offset(self, va):
        for o, a, n in self.segments:
            if a <= va < a + n:
                return o + va - a
        raise ValueError(f"0x{va:X} is not in the file")

    def word(self, va):
        return struct.unpack_from("<I", self.d, self.offset(va))[0]

    def words(self):
        for o, a, n in self.segments:
            for k in range(0, n - 3, 4):
                yield a + k, struct.unpack_from("<I", self.d, o + k)[0]


def s16(x):
    return x - 0x10000 if x & 0x8000 else x


class Dis:
    def __init__(self, ps2=False):
        import capstone as c
        self.ps2 = ps2
        self.md = c.Cs(c.CS_ARCH_MIPS, (c.CS_MODE_MIPS64 if ps2 else c.CS_MODE_MIPS32) + c.CS_MODE_LITTLE_ENDIAN)

    def text(self, w, va):
        op = w >> 26
        if self.ps2 and op in (0x1E, 0x1F):
            return f"{'lq' if op == 0x1E else 'sq'} ${REGS[w >> 16 & 31]}, {s16(w & 0xFFFF)}(${REGS[w >> 21 & 31]})"
        if self.ps2 and op in (0x1C, 0x12, 0x36, 0x3E):
            return {0x1C: ".mmi", 0x12: ".vu0"}.get(op, ".lqc2/sqc2") + f" 0x{w:08X}"
        i = next(self.md.disasm(struct.pack("<I", w), va), None)
        return f"{i.mnemonic} {i.op_str}".strip() if i else f".word 0x{w:08X}"


def xrefs(exe, lo, hi, window=0x80):
    """(address, word, target, how) for lui+low-half pairs, jumps / calls and data pointers into [lo, hi)"""
    luis = {}
    for va, w in exe.words():
        op, rs, rt, imm = w >> 26, w >> 21 & 31, w >> 16 & 31, w & 0xFFFF
        if op in (2, 3):
            t = (va + 4 & 0xF0000000) | (w & 0x3FFFFFF) << 2
            if lo <= t < hi:
                yield va, w, t, "call" if op == 3 else "jump"
        if lo <= w < hi:
            yield va, w, w, "pointer"
        if op == 0x0F:
            luis[rt] = imm << 16, va
            continue
        if rs in luis and va - luis[rs][1] < window and (op in (8, 9, 0xD) or op >= 0x20 or op in (0x1A, 0x1B, 0x1E, 0x1F)):
            t = luis[rs][0] | imm if op == 0xD else luis[rs][0] + s16(imm) & 0xFFFFFFFF
            if lo <= t < hi:
                yield va, w, t, "address" if op in (8, 9, 0xD) else "load/store"


def asm(prog, org=0):
    """[(mnemonic, operands...)] -> words. A label is (name, None). Operand order = normal MIPS syntax:
    ("lw","t0",4,"sp") ("addiu","t0","t1",-1) ("lui","t0",0x1234) ("addu","t0","t1","t2")
    ("sll","t0","t1",2) ("beq","t0","zero","label") ("j"|"jal", address or label) ("jr","ra")
    ("mult"|"divu","t0","t1") ("mflo"|"mfhi","t0") ("nop",). DELAY SLOTS ARE YOURS: the instruction
    after every branch / jump runs; on PS1 the value of a load is not ready in the next instruction."""
    isl = lambda p: len(p) == 2 and p[1] is None
    labels, pc = {}, 0
    for p in prog:
        if isl(p):
            labels[p[0]] = pc
        else:
            pc += 1
    out = []
    i = lambda op, rs, rt, imm: op << 26 | rs << 21 | rt << 16 | imm & 0xFFFF
    r = lambda rs, rt, rd, sa, fn: rs << 21 | rt << 16 | rd << 11 | sa << 6 | fn
    for p in prog:
        if isl(p):
            continue
        op, a, k = p[0], p[1:], len(out)
        for v in a:
            if isinstance(v, int) and op not in ("j", "jal") and not -0x8000 <= v <= 0xFFFF:
                raise ValueError(f"immediate out of range: {p}")
        if op == "nop":
            w = 0
        elif op in LOADS:
            w = i(LOADS[op], R[a[2]], R[a[0]], a[1])
        elif op in IMM:
            w = i(IMM[op], R[a[1]], R[a[0]], a[2])
        elif op == "lui":
            w = i(0x0F, 0, R[a[0]], a[1])
        elif op in SHIFT:
            w = r(0, R[a[1]], R[a[0]], a[2], SHIFT[op])
        elif op in ALU:
            w = r(R[a[1]], R[a[2]], R[a[0]], 0, ALU[op])
        elif op in ("beq", "bne"):
            w = i(4 if op == "beq" else 5, R[a[0]], R[a[1]], labels[a[2]] - (k + 1))
        elif op in ("blez", "bgtz"):
            w = i(6 if op == "blez" else 7, R[a[0]], 0, labels[a[1]] - (k + 1))
        elif op in ("j", "jal"):
            t = org + 4 * labels[a[0]] if isinstance(a[0], str) else a[0]
            w = (2 if op == "j" else 3) << 26 | t >> 2 & 0x3FFFFFF
        elif op in ("jr", "mflo", "mfhi"):
            w = r(R[a[0]], 0, 0, 0, 8) if op == "jr" else r(0, 0, R[a[0]], 0, 0x12 if op == "mflo" else 0x10)
        elif op in ("mult", "multu", "div", "divu"):
            w = r(R[a[0]], R[a[1]], 0, 0, {"mult": 0x18, "multu": 0x19, "div": 0x1A, "divu": 0x1B}[op])
        else:
            raise ValueError(f"unknown instruction {op}")
        out.append(w)
    return out


def patch_words(buf, exe, edits):
    """edits: [(address, expected original word, new word)]: refuses when the original differs."""
    for va, old, _ in edits:
        have = struct.unpack_from("<I", buf, exe.offset(va))[0]
        if have != old:
            raise ValueError(f"0x{va:X}: expected {old:08X}, found {have:08X} (other version or already patched)")
    for va, _, new in edits:
        struct.pack_into("<I", buf, exe.offset(va), new)


def main():
    a, raw = sys.argv[1:], None
    if "--raw" in a:
        k = a.index("--raw")
        raw = int(a[k + 1], 0)
        del a[k:k + 2]
    if len(a) < 2 or a[0] not in ("info", "dis", "xref", "imm") or (a[0] != "info" and len(a) < 3):
        sys.exit(__doc__)
    exe = Exe(a[1], raw)
    if a[0] == "info":
        print(exe.kind, f"entry 0x{exe.entry:X}" if exe.entry is not None else "")
        for o, v, n in exe.segments:
            print(f"file 0x{o:X} -> 0x{v:08X}, 0x{n:X} bytes")
        return
    dis = Dis(exe.ps2)
    v = [int(x, 0) for x in a[2:]]
    if a[0] == "dis":
        for va in range(v[0], v[1] if len(v) > 1 else v[0] + 256, 4):
            print(f"{va:08X}  {exe.word(va):08X}  {dis.text(exe.word(va), va)}")
    elif a[0] == "xref":
        for va, w, t, how in xrefs(exe, v[0], v[1] if len(v) > 1 else v[0] + 1):
            print(f"{va:08X}  {how:<10} 0x{t:X}  {dis.text(w, va) if how != 'pointer' else ''}")
    else:
        for va, w in exe.words():
            if w >> 26 in IMM.values() and w & 0xFFFF in {x & 0xFFFF for x in v}:
                print(f"{va:08X}  {w:08X}  {dis.text(w, va)}")


if __name__ == "__main__":
    main()
