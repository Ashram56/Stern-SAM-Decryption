#!/usr/bin/env python3
"""Routines that are new, gone or changed between two exports of the same ROM.

usage: wpc_export_diff.py old_decomp.c new_decomp.c out.csv

Changed = the C differs once the noise is taken out: generated variable names, label and function
name prefixes (FUN_/b34_/gap_/orph_ name the same address), white space, comments, and the
signatures. `kind`: new, gone, content (the calls, inline arguments, RAM names or the number of tests differ: read it again),
body (the code differs, those do not: a condition or an argument became visible, or another spelling), interface (only what goes in or comes out
differs), named (same C once the address names are levelled: not listed).
"""
import csv, re, sys

def load(p):
    r, k, b = {}, None, []
    for l in open(p, errors='replace'):
        if l.startswith('// ==== '):
            if k: r[k] = ''.join(b)
            k = l.split()[2]; b = []
        elif k: b.append(l)
    if k: r[k] = ''.join(b)
    return r

def level(t):
    t = re.sub(r'/\*.*?\*/', ' ', t, flags=re.S)
    t = re.sub(r'\b[A-Za-z]+_BANK([0-9A-F]{2})__([0-9a-f]{4})\b', lambda m: 'F_%s_%s' % (m[1].lower(), m[2]), t)
    t = re.sub(r'\b(?:[a-z]+_)?b([0-9a-f]{2})_([0-9a-f]{4})\b', r'F_\1_\2', t)
    t = re.sub(r'\b(?:FUN|call|gap|orph|tail|ret|LAB|thunk_FUN)_([0-9a-f]{4})\b', r'F_\1', t)
    t = re.sub(r'\b(?:[a-z]{1,3}Var\d+|[a-z]*(?:Stack|local)_\w+|extraout_\w+|in_[A-Z]+(?:_\d+)?)\b', 'v', t)
    t = re.sub(r'^\s*(?:undefined\d?|byte|u?short|u?int\d?|char|bool|code|long\d*|uint\d)\s[^;(=]*;\s*$', '', t, flags=re.M)
    return t

def body(t):
    i = t.find('{'); t = t[i:] if i >= 0 else t
    t = re.sub(r'\((?:undefined\d?|byte|u?short|u?int\d?|char|bool)\s*\**\)', '', t)
    return re.sub(r'\s+', '', re.sub(r'\bv\b', 'v', t))

def facts(t):
    """what a reader looks up: calls, inline arguments, constants, RAM names, number of ifs and loops."""
    args = re.findall(r'/\*\s*args ([0-9a-f ]+?)\s*\*/', t); t = body(level(t))
    return (sorted(set(re.findall(r'\b(?:F_\w+|far_\w+|[a-z]\w+)(?=\()', t)) - {'if', 'while', 'switch', 'return', 'for'}), sorted(set(args)),
            sorted(set(re.findall(r'\b_?DAT_\w+', t.replace('_DAT', 'DAT')))), len(re.findall(r'\bif\(|\bwhile\(|\bfor\(', t)) )

def main():
    a, b = load(sys.argv[1]), load(sys.argv[2]); n = {}
    with open(sys.argv[3], 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['entry', 'kind'])
        for k in sorted(set(a) | set(b), key=lambda x: (':' not in x, x)):
            if k not in a: d = 'new'
            elif k not in b: d = 'gone'
            else:
                x, y = level(a[k]), level(b[k])
                if re.sub(r'\s+', '', x) == re.sub(r'\s+', '', y): continue
                bx, by = body(x), body(y)
                d = 'interface' if bx == by or re.sub(r'\((?:v|,|CONCAT\d\d|[()])*\)', '()', bx) == re.sub(r'\((?:v|,|CONCAT\d\d|[()])*\)', '()', by) else 'body'
                if d == 'body' and facts(a[k]) != facts(b[k]): d = 'content'
            n[d] = n.get(d, 0) + 1; w.writerow([k, d])
    print(len(a), '->', len(b), n)
main()
