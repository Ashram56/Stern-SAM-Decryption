#!/usr/bin/env python3
"""Decode the inline arguments of calls in the exported C (WpcExport shows them only as `/* args 00 00 19 40 14 */` above `call_d7e0();`: the bytes follow the `jsr` in the code, so Ghidra cannot make them
parameters). A layouts file describes the bytes of each routine (by name as exported, e.g. `call_d7e0`, or by address); the tool adds a second comment with the decoded fields:
    /* args 00 29 18 40 1b */   ->   /* args 00 29 18 40 1b */  /* decoded: X=0x0029 B=24 x0=64 y0=27 */
Layouts CSV (header `name,fields`): fields = space separated `label:type`, type = `w` (word, hex), `b` (byte, decimal), `bh` (byte, hex), `x` / `y` (the two bytes of a cursor word: high = x0, low = y0 -> labels `x0` `y0`).
usage: wpc_inline_decode.py DECOMP.c LAYOUTS.csv OUT.c   (OUT may equal DECOMP)"""
import sys, re, csv
src, lay, out = sys.argv[1:4]
L = {}
for r in csv.DictReader(open(lay)): L[r['name'].strip()] = r['fields'].split()
text = open(src).read().split('\n'); res = []; n = 0; i = 0
callre = re.compile(r'\b(call_[0-9a-f]+|[A-Za-z_]\w*)\(')
while i < len(text):
    m = re.match(r'(\s*)/\* args ([0-9a-f ]+) \*/\s*$', text[i])
    res.append(text[i])
    if m:
        j = i + 1
        while j < len(text) and not text[j].strip(): j += 1
        mm = callre.search(text[j]) if j < len(text) else None
        # the call may be wrapped in an assignment / if: take the first identifier followed by `(` that is a known layout
        for c in re.finditer(r'\b(\w+)\(', text[j] if j < len(text) else ''):
            if c.group(1) in L:
                b = [int(x, 16) for x in m.group(2).split()]; f = []; k = 0; ok = True
                for fld in L[c.group(1)]:
                    lab, ty = fld.split(':')
                    if ty == 'w' and k + 2 <= len(b): f.append('%s=0x%04x' % (lab, b[k] << 8 | b[k + 1])); k += 2
                    elif ty == 'b' and k < len(b): f.append('%s=%d' % (lab, b[k])); k += 1
                    elif ty == 'bh' and k < len(b): f.append('%s=0x%02x' % (lab, b[k])); k += 1
                    elif ty == 'xy' and k + 2 <= len(b): f.append('x0=%d y0=%d' % (b[k], b[k + 1])); k += 2
                    else: ok = False
                if ok and f: res.append(m.group(1) + '/* decoded: ' + ' '.join(f) + ' */'); n += 1
                break
    i += 1
open(out, 'w').write('\n'.join(res)); print('inline calls decoded:', n)
