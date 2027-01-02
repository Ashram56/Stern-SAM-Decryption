#!/usr/bin/env python3
"""Patch the wrong instruction semantics of Ghidra's stock 6x09.sinc (11.2.1). usage: fix_semantics.py IN OUT (called by install_fix.sh full, after direct_call.py)
COMB, COM <mem>: the stock macro always complements A.   BLT/LBLT: stock tests C ^ Z instead of N != V.   BGT/LBGT: stock tests (N == V) & C instead of Z == 0 & N == V.
ROR: stock shifts with the sign (bit 7 stays set when the carry is clear).   DAA: stock loses a carry that was already set.   SEX: stock sets no flag.
Each instruction is checked against the 6809 core by bench/semantics_bench.sh."""
import sys
s = open(sys.argv[1]).read()
def r(a, b, n=1):
    global s
    assert s.count(a) == n, '%d times instead of %d: %s' % (s.count(a), n, a)
    s = s.replace(a, b)
r("        A = ~A;\n", "        op = ~op;\n")
r("        op = (op s>> 1) | carryOut;\n", "        op = (op >> 1) | carryOut;\n")
for t in ('REL', 'REL2'):
    r("        local tmp = $(C) ^ $(Z);\n        if (tmp) goto %s;\n" % t, "        if ($(N) != $(V)) goto %s;\n" % t)
    r("        if (($(N) == $(V)) & $(C)) goto %s;\n" % t, "        if (($(Z) == 0) & ($(N) == $(V))) goto %s;\n" % t)
for t in ('REL', 'REL2'):   # not an error, but `(a < b) + (a == b)`: with a logical or the C reads `a <= b`
    r("        local tmp = $(C) + $(Z);\n        if (tmp == 0) goto %s;\n" % t, "        if (!($(C) || $(Z))) goto %s;\n" % t)
    r("        local tmp = $(C) + $(Z);\n        if (tmp) goto %s;\n" % t, "        if ($(C) || $(Z)) goto %s;\n" % t)
i = s.index("       if ( cc1 & cc2 )\n"); j = s.index("       <exitDAA>\n", i)
s = s[:i] + "       A = A + (cc1 * 0x60) + (cc2 * 0x06);\n       $(C) = cc1;\n" + s[j + len("       <exitDAA>\n"):]
r("    D = sext(B);\n", "    D = sext(B);\n    setNZFlags(D);\n")
open(sys.argv[2], 'w').write(s)
