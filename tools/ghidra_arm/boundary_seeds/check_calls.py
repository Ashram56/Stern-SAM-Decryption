#!/usr/bin/env python3
"""Completeness check of the decompile: every `bl` of the code whose target is a known function must be visible as a call in the C of the function that holds it (or of the function reached by a
plain branch to that piece of code). Prints the ones that are not. Usage: check_calls.py ROM LAYOUT EXPORT.c [OUT.tsv]   (layout: tools/ghidra/layout.py)"""
import bisect, collections, os, re, struct, sys
rom = open(sys.argv[1], 'rb').read(); LY = {l.split()[0]: int(l.split()[1], 16) for l in open(sys.argv[2])}; G = LY['GAMEFILE'] - 0x1000000
T = open(sys.argv[3], errors='ignore').read(); P = re.split(r'(?=^// ==== [0-9a-f]{8} )', T, flags=re.M)[1:]
F = sorted((int(f[8:16], 16), re.match(r'\S+', f[17:])[0], f.split('{', 1)[-1], set(re.findall(r'unreachable block \(ram,0x([0-9a-f]+)\)', f))) for f in P); K = [f[0] for f in F]; N = {f[0]: f[1] for f in F}
SP = ((0, LY['OSVAR']), (0x1000000, LY['GAMEVAR'])); br = collections.defaultdict(list); bl = []
def w(a): return struct.unpack_from('<I', rom, a + (0 if a < 0x1000000 else G))[0]
for lo, hi in SP:
    for a in range(lo, hi, 4):
        x = w(a); c = x >> 24 & 0xf
        if c in (10, 11) and x >> 28 != 15:
            d = x & 0xffffff; d -= (d & 0x800000) << 1; t = a + 8 + 4 * d
            if c == 11 and t in N: bl.append((a, t))
            if c == 10: br[t].append(a)
inl = {}; out = []
for a, t in bl:
    i = bisect.bisect(K, a) - 1
    if i < 0: continue
    if re.search(r'\b' + re.escape(N[t]) + r'\b', F[i][2]): continue
    # the piece may belong to other functions through a branch into [entry, a]
    j = {bisect.bisect(K, s) - 1 for e in range(max(F[i][0], a - 0x400), a + 4, 4) for s in br.get(e, ())} - {i}
    if any(re.search(r'\b' + re.escape(N[t]) + r'\b', F[k][2]) for k in j): continue
    u = [int(b, 16) for b in F[i][3]]; near = any(0 <= a - b < 0x60 for b in u)
    out.append((a, N[t], F[i][1], 'after a removed block' if near else ''))
print(len(bl), 'bl', len(out), 'not visible', collections.Counter(o[3] for o in out), len({o[2] for o in out}), 'functions')
if len(sys.argv) > 4: open(sys.argv[4], 'w').write(''.join('%08x\t%s\t%s\t%s\n' % o for o in out))
