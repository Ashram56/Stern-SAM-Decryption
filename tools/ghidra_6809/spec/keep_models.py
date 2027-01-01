#!/usr/bin/env python3
"""Add to 6809.cspec one calling convention per set of preserved registers: keep_, keep_D, ... keep_DXYU (16; D as a whole, never half of it). A 6809 routine keeps registers by `pshs` / `puls`; without this the
decompiler treats every register as changed by every call. WpcExport.java picks the convention from column `keep` of wpc_regargs.py. usage: keep_models.py IN OUT"""
import sys, itertools
s = open(sys.argv[1]).read(); a = s.index('<prototype name="__stdcall"'); b = s.index('</input>', a) + len('</input>'); inp = s[s.index('<input>', a):b]
size = {'D': 2, 'X': 2, 'Y': 2, 'U': 2, 'CC': 1}; out = []
for n in range(5):
    for k in itertools.combinations('DXYU', n):
        o = next(r for r in ('D', 'X', 'Y', 'U', 'CC') if r not in k)
        killed = [r for r in ('D', 'X', 'Y', 'U', 'CC') if r not in k]
        out.append('  <prototype name="keep_%s" extrapop="2" stackshift="2">\n      %s\n      <output>\n        <pentry minsize="1" maxsize="%d">\n          <register name="%s"/>\n        </pentry>\n      </output>\n'
                   '      <unaffected>\n        <register name="S"/>\n%s      </unaffected>\n      <killedbycall>\n%s      </killedbycall>\n  </prototype>\n'
                   % (''.join(k), inp, size[o], o, ''.join('        <register name="%s"/>\n' % r for r in k), ''.join('        <register name="%s"/>\n' % r for r in killed)))
open(sys.argv[2], 'w').write(s.replace('</compiler_spec>', ''.join(out) + '</compiler_spec>'))
