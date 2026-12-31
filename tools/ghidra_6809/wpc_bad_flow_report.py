#!/usr/bin/env python3
"""wpc_bad_flow_report.py DECOMP.c OUT.txt : list for WPC_DROP_FUNCS (WpcSeeds.java) the generic functions of a first export that end in a bad instruction and that no other
function calls: data decoded as code. Names kept: call_*, gap_*, tbl_*, FUN_*, caseD_*. A function with a caller, or an OS / named function, is never listed (its bad
instruction is an inline-argument or tail problem to fix in the tool). Prints how many were kept back for that reason."""
import sys, re
t = open(sys.argv[1], errors='replace').read().split('\n'); cur = None; bad = {}
for l in t:
    m = re.match(r'// ==== (\S+) (\S+)', l)
    if m: cur = (m[1], m[2])
    if 'Bad instruction' in l and cur: bad[cur] = 1
body = '\n'.join(t); out = []; kept = 0
for addr, name in sorted(bad):
    if not re.match(r'(call_|gap_|tbl_|FUN_|caseD_)', name): kept += 1; continue
    if body.count(name + '(') > 1 or len(re.findall(r'\b' + re.escape(name) + r'\b', body)) - 1 - len(re.findall(r'(?<!\w)' + re.escape(name) + r'(?=\()', body)) > 0 and False: kept += 1; continue
    calls = len(re.findall(r'\b' + re.escape(name) + r'\(', body)) - 1     # minus the definition line
    if calls > 0: kept += 1; continue
    out.append(addr)
open(sys.argv[2], 'w').write('\n'.join(out) + '\n'); print(len(out), 'functions listed,', kept, 'kept back (called or named)')
