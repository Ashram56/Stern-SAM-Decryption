#!/usr/bin/env python3
"""Functions whose C was wrong before spec/fix_semantics.py (Ghidra's stock 6x09.sinc): they hold blt / bgt (conditions shown wrong), ror, com of B or memory, daa, or a flag test after sex.
usage: wpc_signed_sites.py ROM FUNCTIONS_CSV OUT_CSV   (FUNCTIONS_CSV = decomp.c.functions.csv, column `ranges`). Re-read first the rules that rest on the rows `condition`."""
import csv, sys, capstone
rom = open(sys.argv[1], 'rb').read(); md = capstone.Cs(capstone.CS_ARCH_M680X, capstone.CS_MODE_M680X_6809); N = len(rom) // 0x4000; out = []; tot = {}
for r in csv.DictReader(open(sys.argv[2])):
    e = r['entry']; bank = int(e[4:6], 16) if '::' in e else None; sites = []
    for g in (r.get('ranges') or '').split():
        a, z = (int(x.split('::')[-1], 16) for x in g.split('-')); b = bank
        if a < 0x4000: continue
        while a <= z:
            o = len(rom) - 0x10000 + a if a >= 0x8000 else ((b or 0) % N) * 0x4000 + a - 0x4000; i = next(md.disasm(rom[o:o + 5], a), None)
            if i is None: a += 1; continue
            m = i.mnemonic; k = 'condition' if m in ('blt', 'bgt', 'lblt', 'lbgt') else 'ror' if m.startswith('ror') else 'com' if m in ('com', 'comb') else m if m in ('daa', 'sex') else None
            if k: sites.append((k, '%04x %s' % (a, m))); tot[k] = tot.get(k, 0) + 1
            a += i.size
    if sites: out.append([e, r['name'], ' '.join(sorted({k for k, _ in sites})), '; '.join(s for _, s in sites)])
with open(sys.argv[3], 'w', newline='') as f: w = csv.writer(f); w.writerow(['entry', 'name', 'kinds', 'sites']); w.writerows(out)
print(len(out), 'functions,', sum('condition' in x[2] for x in out), 'with a signed condition; sites', tot)
