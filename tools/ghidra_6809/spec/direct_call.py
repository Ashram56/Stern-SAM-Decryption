#!/usr/bin/env python3
"""Patch Ghidra's 6x09.sinc: `jsr $hhll` becomes a direct call (see install_fix.sh). `jmp $hhll` is left alone: as a direct goto it pulls shared tails into
the first function that jumps there (Monster Bash: 451 functions lost). usage: direct_call.py IN OUT"""
import sys
s = open(sys.argv[1]).read()
def r(a, b):
    global s
    assert s.count(a) == 1, 'pattern not found once: ' + a
    s = s.replace(a, b)
r(":JSR OP2J    is (op=0x9D | op=0xAD | op=0xBD) ... & OP2J", ":JSR ABS2    is op=0xBD; ABS2\n{\n        local addr:2 = inst_next;\n        Push2(S, addr);\n        call ABS2;\n}\n\n:JSR OP2J    is (op=0x9D | op=0xAD) ... & OP2J")
r("REL2: addr    is simm16 [ addr = inst_next + simm16; ]   { export *:2 addr; } ", "REL2: addr    is simm16 [ addr = inst_next + simm16; ]   { export *:2 addr; } \nABS2: imm16    is imm16   { export *:2 imm16; }")
open(sys.argv[2], 'w').write(s)
