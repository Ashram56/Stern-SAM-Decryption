#!/usr/bin/env python3
"""Short list of the routines to read again after a tool change. usage: wpc_meaning_diff.py OLD_decomp.c NEW_decomp.c OUT.csv
Kinds: `test_or_loop` (a test or a loop appeared or disappeared: read these first), `constant_or_variable` (same tests, but a constant or a RAM address is shown that was not, or no longer: column `new` / `gone`),
`missing` (a routine of OLD that NEW does not have). Shifts, casts, names and types are ignored. The far stubs and `args` comments are not counted."""
import re, csv, sys

def load(p):
    r, k = {}, None
    for l in open(p):
        if l.startswith('// ===='): k = l.split()[2]; r[k] = []
        elif k: r[k].append(l.rstrip())
    return r

def body(ls):
    t = ' '.join(l for l in ls if not l.lstrip().startswith(('/*', '//')))
    return re.sub(r'>>|<<', '~', re.sub(r'(>>|<<) (0x)?[0-9a-f]+', '', t))

def cond(t): return len(re.findall(r"==|!=|<=|>=|(?<![-])[<>]|\b(?:if|while|for|switch)\b|&&|\|\|", t))

PLAIN = {0, 1, 2, 3, 4, 8, 0xf0, 0xf1, 0xfe, 0x100, 0xff00, 0x10000}   # byte / flag handling of the decompiler
def consts(t):
    t = re.sub(r"'\\x([0-9a-f]+)'", r' 0x\1 ', t); t = re.sub(r"'(.)'", lambda m: ' %d ' % ord(m[1]), t)
    c = {int(x, 0) for x in re.findall(r'(?<!\w)(0x[0-9a-f]+|[1-9]\d*)\b', t)} | {int(x, 16) for x in re.findall(r'\b(?:DAT|UNK|BYTE|WORD|PTR)_(?:BANK\w\w__)?([0-9a-f]{4})\b', t)}
    return c - PLAIN

def main(old, new, out):
    A, B = load(old), load(new); n = {}; w = csv.writer(open(out, 'w'), lineterminator='\n'); w.writerow(['entry', 'change', 'tests_before', 'tests_after', 'new', 'gone'])
    warn = lambda ls: sum('Removing unreach' in l for l in ls)
    for k in sorted(set(A) | set(B)):
        if k not in A: continue
        if k not in B: row = [k, 'missing', '', '', '', '']
        else:
            a, b = body(A[k]), body(B[k]); ca, cb, xa, xb = cond(a), cond(b), consts(a), consts(b)
            if abs(ca - cb) > 1 or warn(A[k]) != warn(B[k]): t = 'test_or_loop'
            elif xa != xb: t = 'constant_or_variable'
            else: continue
            row = [k, t, ca, cb, ' '.join('%x' % x for x in sorted(xb - xa)), ' '.join('%x' % x for x in sorted(xa - xb))]
        n[row[1]] = n.get(row[1], 0) + 1; w.writerow(row)
    print(out, n)

if __name__ == '__main__': main(*sys.argv[1:4])
