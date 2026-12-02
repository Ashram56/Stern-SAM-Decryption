#!/usr/bin/env python3
"""Code entries that only a data table references (a task, callback or effect table), for FixTailCalls.java's TF_EXTRA.
Usage: table_entries.py ROM GAME_FILE_OFFSET GAME_BASE CODE_SIZE SEEDS.txt > extra.txt
Scans the ROM image for aligned 32-bit words that point into the game code (GAME_BASE .. GAME_BASE+CODE_SIZE, 4-aligned) at an ARM prologue
(stmfd/push with lr, `e92d4xxx`) and are not already a seed. Ghidra's analyzer does not follow table pointers, so these functions are missing
from the export (Transformers: 88 of them, 159 more entries that only `LAB_` labels named). Review the list: a data word can look like a pointer."""
import sys, struct
rom = open(sys.argv[1], 'rb').read(); off, base, size = int(sys.argv[2], 0), int(sys.argv[3], 0), int(sys.argv[4], 0)
seeds = {int(l, 16) for l in open(sys.argv[5]) if l.strip()}
out = set()
for i in range(0, len(rom) - 3, 4):
    v = struct.unpack_from('<I', rom, i)[0]
    if base <= v < base + size and v % 4 == 0 and v not in seeds:
        o = off + v - base
        if o + 4 <= len(rom) and (struct.unpack_from('<I', rom, o)[0] >> 20) == 0xe92:
            out.add(v)
print('\n'.join('%x' % v for v in sorted(out)))
