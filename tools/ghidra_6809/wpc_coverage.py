#!/usr/bin/env python3
"""Coverage report of a Ghidra run on a banked 6809 ROM: which non-empty ROM bytes no function and no defined data cover.

usage: wpc_coverage.py ROM decomp.c.coverage.csv OUT.md [OUT.csv]
The csv is written by WpcExport.java (block, start, end, bytes, kind). Each gap >= 4 bytes is classified:
  code?  the whole gap decodes cleanly, ends on a terminator, >= 4 instructions: probably code Ghidra never reached (a missed entry);
  data?  does not: tables, graphics, text.
The report lists the totals per bank and the largest code? gaps first, so missed code is visible at every export."""
import sys, csv, collections, re
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wpc_analyze import Rom, load

def gap_is_code(R, bank, a, n):
    """the whole gap decodes without an illegal opcode, ends exactly on a terminator and holds >= 4 instructions."""
    try: o = R.off(bank, a)
    except KeyError: return False
    if n >= 16 and len(set(R.d[o:o + n])) == 1: return False      # one repeated byte (AFM bank 0x18: 16 383 x 0x39 = rts fill of an unused bank): padding, never a missed function
    k = 0; last = None; cnt = 0
    for i in R.md.disasm(R.d[o:o + n], a):
        k += i.size; last = i; cnt += 1
        if i.mnemonic in ('swi', 'swi2', 'swi3', 'sync', 'cwai', 'reset'): return False
    t = last is not None and (last.mnemonic in ('rts', 'rti', 'jmp', 'bra', 'lbra') or (last.mnemonic in ('puls', 'pulu') and 'pc' in last.op_str))
    return k == n and cnt >= 4 and t

def main():
    rom, cov, out = sys.argv[1:4]; R = Rom(load(rom)); rows = []
    for r in csv.DictReader(open(cov)):
        if r['kind'] != 'gap': continue
        m = re.match(r'BANK([0-9A-F]+)$', r['block']); bank = int(m.group(1), 16) if m else 0x3f
        a = int(re.sub(r'.*::', '', r['start']), 16); n = int(r['bytes'])
        rows.append((bank, a, n, 'code?' if gap_is_code(R, bank, a, n) else 'data?'))
    per = collections.defaultdict(lambda: [0, 0, 0, 0])
    for b, a, n, k in rows:
        p = per[b]; i = 0 if k == 'code?' else 2; p[i] += 1; p[i + 1] += n
    L = ['# Coverage report', '', 'Gaps >= 4 bytes in non-empty ROM bytes (not 0xff) covered by no function and no defined data.', '',
         '| bank | code? gaps | code? bytes | data? gaps | data? bytes |', '|---|---|---|---|---|']
    for b in sorted(per): L.append('| %02x | %d | %d | %d | %d |' % (b, *per[b]))
    tc = sum(p[0] for p in per.values()); tb = sum(p[1] for p in per.values())
    L += ['', '**Total: %d code-like gaps (%d bytes) = candidates for a missed function entry.**' % (tc, tb), '',
          '## Largest code-like gaps (first 60)', '', '| address | bytes |', '|---|---|']
    for b, a, n, k in sorted([x for x in rows if x[3] == 'code?'], key=lambda x: -x[2])[:60]: L.append('| %02x:%04x | %d |' % (b, a, n))
    open(out, 'w').write('\n'.join(L) + '\n')
    if len(sys.argv) > 4:
        w = csv.writer(open(sys.argv[4], 'w', newline='')); w.writerow(['bank', 'address', 'bytes', 'class'])
        for b, a, n, k in rows: w.writerow(['%02x' % b, '%04x' % a, n, k])
    print('code-like gaps %d (%d bytes), data-like gaps %d' % (tc, tb, sum(p[2] for p in per.values())))
if __name__ == '__main__':
    main()
