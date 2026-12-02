#!/usr/bin/env python3
"""Second seeding pass for a SAM (ARM7) Ghidra export (owner rule 2026-12-01: fix Ghidra, never read by hand).

A code pointer passed to a task / hook registration call (task_spawn, task_create*, task_start_once, task_exit_handler_add, event_hook_add,
*handler_add, deff_start_wait_end*) shows up in the decompile as `&UNK_<addr>` when no function exists there: it is reached only through a
literal-pool pointer, never by a BL. Such a pointer is an entry by construction: append it to the seeds file (name entry_<addr>), then
regenerate the export (STSetup.java / seeds.py). Run again until it prints 0.

usage: seeds_from_decompile.py --rom ROM.bin --export export.c --seeds seeds.tsv [--rom-base 0x01000000 --rom-off 0x40000
         --code-hi 0x01061800 --os-hi 0x2fe5c]
seeds.tsv lines: `<hex address>\t<name>`. The defaults are Star Trek LE 1.61's memory map (OS 0.., game at 0x01000000 = file 0x40000):
give the values of your ROM.
"""
import argparse, re, struct

ap = argparse.ArgumentParser()
ap.add_argument('--rom', required=True)
ap.add_argument('--export', required=True, help='Ghidra decompile export (.c)')
ap.add_argument('--seeds', required=True)
ap.add_argument('--rom-base', type=lambda s: int(s, 0), default=0x01000000, help='address of the game image')
ap.add_argument('--rom-off', type=lambda s: int(s, 0), default=0x40000, help='file offset of the game image')
ap.add_argument('--code-hi', type=lambda s: int(s, 0), default=0x01061800, help='end of game code')
ap.add_argument('--os-hi', type=lambda s: int(s, 0), default=0x2fe5c, help='end of OS code')
a = ap.parse_args()

rom = open(a.rom, 'rb').read()
src = open(a.export, errors='replace').read()
lines = open(a.seeds).read().split('\n')
seeds = {int(l.split('\t')[0], 16) for l in lines if l.strip()}

def word(x):
    o = x - a.rom_base + a.rom_off if x >= a.rom_base else x
    return struct.unpack_from('<I', rom, o)[0]

new = set()
pat = (r'(task_[a-z_0-9]+|event_hook_add|[a-z_0-9]*spawn[a-z_0-9]*|[a-z_0-9]*handler_add|deff_start_wait_end[a-z_]*)'
       r'\s*\([^;]*?&(?:UNK|LAB|DAT)_([0-9a-f]{8})')
for m in re.finditer(pat, src):
    x = int(m.group(2), 16)
    in_code = (a.rom_base <= x < a.code_hi) or (0x1000 <= x < a.os_hi)
    # ARM word-aligned, first instruction has condition AL (a literal-pool word does not)
    if in_code and x % 4 == 0 and x not in seeds and (word(x) >> 28) == 0xE:
        new.add(x)
with open(a.seeds, 'a') as f:
    for x in sorted(new):
        f.write('%08x\tentry_%08x\n' % (x, x))
print(len(new), 'entry seeds added')
