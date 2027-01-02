#!/usr/bin/env python3
"""Function seeds for a SAM ARM7 image (gcc code, no Thumb).
usage: seeds.py ROM OUT.tsv LAYOUT.txt [NAMES.tsv] [FIX.tsv]   (layout: layout.py)
Two sources, both strong:
 1. targets of `bl` (any condition);
 2. boundaries: the first instruction after a terminator (return, unconditional `b`, `ldm ..pc`) once the literal pool, the switch tables and
    the padding are skipped, when no branch and no switch table of the image reaches it. This gives the functions that only a pointer table or
    nothing references, and it starts at the true entry: a `push {..lr}` seed can sit 1 to 8 instructions inside (gcc schedules a test before it).
"""
import os, struct, sys
import capstone
L = {l.split()[0]: int(l.split()[1], 16) for l in open(sys.argv[3])}
OS_END = L["OSVAR"]; GAME_FILE = L["GAMEFILE"]; GAME_BASE = 0x01000000; GAME_END = L["GAMEVAR"]
rom = open(sys.argv[1], 'rb').read()
def foff(a): return a if a < 0x01000000 else a - GAME_BASE + GAME_FILE
def w(a): return struct.unpack_from('<I', rom, foff(a))[0]
RANGES = ((0, OS_END), (GAME_BASE, GAME_END))
def in_code(a): return a % 4 == 0 and any(lo <= a < hi for lo, hi in RANGES)
md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_ARM)
def sx(v): return v - 0x1000000 if v & 0x800000 else v
lit, tab, bl, br, sw = set(), set(), set(), set(), set()
for lo, hi in RANGES:
    for a in range(lo, hi, 4):                       # switch tables: ldrls pc,[pc,rN,lsl #2] (bounded by the cmp just before)
        x = w(a)
        if (x & 0x0FFFF0F0) == 0x079FF000 or (x & 0x0FFFFFF0) == 0x079FF100:
            n = None
            for k in range(1, 6):
                y = w(a - 4 * k)
                if (y & 0x0FF0F000) == 0x03500000:
                    imm = y & 0xFF; rot = (y >> 8 & 15) * 2; n = ((imm >> rot) | (imm << (32 - rot))) & 0xFFFFFFFF if rot else imm; break
            if n is None or n > 2000: print('switch without bound at %x' % a); continue
            for k in range(n + 1):
                tab.add(a + 8 + 4 * k); br.add(w(a + 8 + 4 * k)); sw.add(w(a + 8 + 4 * k))
for lo, hi in RANGES:
    for a in range(lo, hi, 4):
        if a in tab: continue
        x = w(a); c = x >> 28
        if c == 15: continue
        if (x & 0x0F7F0000) == 0x051F0000: lit.add((a + 8 + (x & 0xFFF) * (1 if x & 0x800000 else -1)) & ~3)   # ldr/ldrb rX,[pc,#i]
        elif (x & 0x0F3F0090) == 0x011F0090 or (x & 0x0F7F0090) == 0x015F0090:                                       # ldrh/ldrsh [pc,#i]
            lit.add((a + 8 + ((x >> 4 & 0xF0) | (x & 15)) * (1 if x & 0x800000 else -1)) & ~3)
for lo, hi in RANGES:
    for a in range(lo, hi, 4):
        if a in tab or a in lit: continue
        x = w(a); c = x >> 28
        if c == 15: continue
        if (x >> 24 & 15) == 0xB and in_code(a + 8 + 4 * sx(x & 0xFFFFFF)): bl.add(a + 8 + 4 * sx(x & 0xFFFFFF))
        if (x >> 24 & 15) == 0xA: br.add(a + 8 + 4 * sx(x & 0xFFFFFF))
NORET = {int(l.split()[0], 16) for l in open(os.environ.get('NORET') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'noreturn.tsv')) if l.strip()}
def term(a):
    x = w(a)
    if x >> 28 != 0xE: return False
    if a >= 4 and in_code(a - 4) and w(a - 4) == 0xE1A0E00F: return False          # mov lr,pc; mov pc,rN = indirect call, not an end
    if (x >> 24) == 0xEB and a + 8 + 4 * sx(x & 0xFFFFFF) in NORET: return True      # bl to a function that never returns: what follows is another function
    return (x >> 24) == 0xEA or x in (0xE1A0F00E, 0xE12FFF1E) or (x & 0x0E108000) == 0x08108000 or (x & 0x0C50F000) == 0x0410F000 \
        or ((x & 0x0C00F000) == 0x0000F000 and (x >> 21 & 15) not in (8, 9, 10, 11) and (x & 0x0E000090) != 0x90)
bound = {}; shared = set()                          # shared: after a terminator AND reached by a branch: tail-called function or block of the function
for lo, hi in RANGES:
    a = lo
    while a < hi:
        if a in tab or a in lit or not term(a): a += 4; continue
        b = a + 4
        while b < hi and (b in tab or b in lit or w(b) == 0): b += 4
        if b < hi and b not in br and b not in bl:
            i = next(md.disasm(rom[foff(b):foff(b) + 4], b), None)
            bound[b] = 'ok' if i is not None and w(b) >> 28 != 15 else 'not code'
        elif b < hi and b in br and b not in bl and b not in sw:
            shared.add(b)
        a = b
words = {w(a) for a in lit} | {struct.unpack_from('<I', rom, o)[0] for lo, n in ((OS_END, L['OSCOPY']), (GAME_FILE + GAME_END - GAME_BASE, GAME_FILE + L['GAMESIZE']), (0x50000, GAME_FILE)) for o in range(lo, n - 3, 4)}
def prologue(b): return (w(b) & 0xFFFF4000) == 0xE92D4000 or w(b) == 0xE52DE004 or any((w(b + 4 * k) & 0xFFFF4000) == 0xE92D4000 and not any(term(b + 4 * j) or b + 4 * j in lit for j in range(k + 1)) for k in (1, 2))
ptr = {b for b in shared if b in words}; pro = {b for b in shared if b not in ptr and prologue(b)}
for b in ptr | pro: bound[b] = 'ok'
print('tail-called functions added:', len(ptr), 'by a pointer,', len(pro), 'by their prologue')
fix = {}
for l in open(sys.argv[5]) if len(sys.argv) > 5 else []:
    if l[0] != '#' and l.strip(): p = l.split('\t'); fix[int(p[0], 16)] = p[1]
names = {}
if len(sys.argv) > 4 and sys.argv[4] != '-':
    for l in open(sys.argv[4]):
        p = l.rstrip('\n').split('\t')
        if len(p) > 1 and p[1] and not l.startswith('#'): names[int(p[0], 16)] = p[1]
seeds = set(range(0, 0x20, 4)) | {GAME_BASE} | bl | {b for b, v in bound.items() if v == 'ok'} | {a for a, v in fix.items() if v == 'add'}
seeds -= {a for a, v in fix.items() if v == 'drop'}
with open(sys.argv[2], 'w') as f:
    for s in sorted(seeds): f.write('%08x\t%s\t\n' % (s, names.get(s, '')))
print(len(seeds), 'seeds:', len(bl), 'bl targets,', sum(v == 'ok' for v in bound.values()), 'boundaries; rejected', [hex(b) for b, v in bound.items() if v != 'ok'])
miss = [hex(a) for a in names if a not in seeds]
if miss: print('names without a seed:', miss)
