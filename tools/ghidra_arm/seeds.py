#!/usr/bin/env python3
"""Function seeds for the SAM ARM7 image: BL targets, push{..lr} prologues, and pointer-table words
that land on a prologue. Usage: seeds.py ROM OUT.tsv   (code: OS 0..OS_END, GAME file 0x40000 -> 0x01000000)."""
import struct, sys
OS_END = 0x339e8; GAME_FILE = 0x40000; GAME_BASE = 0x01000000; GAME_LEN = 0x7db30
rom = open(sys.argv[1], 'rb').read()
def code_ranges():
    yield 0, OS_END, 0, 0
    yield GAME_BASE, GAME_BASE + GAME_LEN, GAME_FILE, GAME_BASE
def word_at(addr):
    if addr < OS_END: return struct.unpack_from('<I', rom, addr)[0]
    if GAME_BASE <= addr < GAME_BASE + GAME_LEN: return struct.unpack_from('<I', rom, addr - GAME_BASE + GAME_FILE)[0]
    return None
def in_code(a): return a % 4 == 0 and (0 <= a < OS_END or GAME_BASE <= a < GAME_BASE + GAME_LEN)
def is_prologue(w): return (w & 0xFFFF0000) == 0xE92D0000 and (w & 0x4000)  # stmdb sp!, {..., lr}
seeds = set(range(0, 0x20, 4))
for lo, hi, foff, base in code_ranges():
    for a in range(lo, hi, 4):
        w = word_at(a)
        if (w >> 24) in (0xEB,):  # BL always
            off = w & 0xFFFFFF
            if off & 0x800000: off -= 0x1000000
            t = a + 8 + off * 4
            if in_code(t): seeds.add(t)
        if is_prologue(w): seeds.add(a)
        # pointer words to a prologue
        if in_code(w) and w != a:
            tw = word_at(w)
            if tw is not None and is_prologue(tw): seeds.add(w)
# Leaf functions (no push {lr}) reached only through data tables (audit record functions, formatters, handlers): a data word that points into
# code is seeded when it sits next to other code pointers (table) and the target looks like code (owner rule 2026-12-01: fix the Ghidra seeding
# instead of reading such functions by hand). Needs capstone.
try:
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_ARM)
except ImportError:
    md = None
def in_code_hi(a): return a % 4 == 0 and (0x1000 <= a < OS_END or GAME_BASE <= a < GAME_BASE + GAME_LEN)
def looks_like_code(t):
    ins = list(md.disasm(b''.join(struct.pack('<I', word_at(t + 4 * i)) for i in range(4)), t))
    return len(ins) == 4 and all(i.id != 0 for i in ins) and sum(1 for i in ins if (word_at(t + 4 * ins.index(i)) >> 28) == 0xE) >= 3 \
        and word_at(t) != 0 and (word_at(t) >> 28) == 0xE and not is_prologue(word_at(t + 4))
if md:
    words = {}
    for lo, hi in ((OS_END, GAME_FILE), (GAME_FILE + GAME_LEN, min(len(rom), 0x800000))):
        for o in range(lo, hi, 4):
            words[o] = struct.unpack_from('<I', rom, o)[0]
    for o, w in words.items():
        if in_code_hi(w) and w not in seeds:
            if any((o + sgn * d) in words and in_code_hi(words[o + sgn * d]) for d in (4, 8, 12, 16, 20, 24, 32, 36, 48, 72) for sgn in (-1, 1)):
                if looks_like_code(w): seeds.add(w)
# Handler tables inside the OS image (pairs {code pointer, small operand length}, e.g. the sound script opcode table 0x319e4): runs of at least
# 4 consecutive pairs whose first word is code and second word <= 32 seed every handler (leaf handlers have no push {lr}). Owner rule 2026-12-01.
for o in range(0x1000, OS_END - 32, 4):
    run = 0
    while run < 64 and o + run * 8 + 8 <= len(rom):
        w, n = struct.unpack_from('<II', rom, o + run * 8)
        if not (in_code_hi(w) and n <= 32): break
        run += 1
    if run >= 8:
        for i in range(run): seeds.add(struct.unpack_from('<I', rom, o + i * 8)[0])
with open(sys.argv[2], 'w') as f:
    for s in sorted(seeds): f.write('%08x\t\n' % s)
print(len(seeds), 'seeds')
