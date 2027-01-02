#!/usr/bin/env python3
"""Short list of the routines to read again after a tool change. usage: wpc_meaning_diff.py OLD_decomp.c NEW_decomp.c OUT.csv
`test_or_loop`: a test or a loop appeared or disappeared (read these first); `value_or_argument`: a constant, variable or argument is now shown (or no longer) with the same tests. Names and types of variables are ignored."""
import re,csv,sys
def load(p):
    r,k={},None
    for l in open(p):
        if l.startswith('// ===='): k=l.split()[2]; r[k]=[]
        elif k: r[k].append(l.rstrip())
    return r
def body(ls):
    o=[]
    for l in ls:
        if l.lstrip().startswith(('/*','//')): continue
        o.append(l)
    return ' '.join(o)
def cond(t):
    t=re.sub(r'\b(?:far_\w+|FUN_871d|far_jump)\b','F',t)
    t=re.sub(r'>>|<<','~',t); c=re.findall(r"==|!=|<=|>=|(?<![-])[<>]|\b(?:if|while|for|switch)\b|&&|\|\|",t)
    return sorted(c)
def consts(t): return sorted(re.findall(r'(?:DAT|UNK|SUB|BYTE)_\w+|0x[0-9a-f]+|\'[^\']+\'',t))
def nc(t): return re.sub(r'\b(undefined\d?|u?short|byte|char|u?int\d?|bool|code)\b|[ *()]','',t)
out=sys.argv[3]; A,B=load(sys.argv[1]),load(sys.argv[2]); w=csv.writer(open(out,'w')); w.writerow(['entry','change','tests_before','tests_after']); n={}
warn=lambda ls:sum('Removing unreach' in l for l in ls)
for k in B:
    if k not in A: continue
    a,b=body(A[k]),body(B[k]); ca,cb=cond(a),cond(b)
    if abs(len(ca)-len(cb))>1 or warn(A[k])!=warn(B[k]): t='test_or_loop'
    elif consts(re.sub(r'\(.*?\)\s*\{','',a,count=1))!=consts(re.sub(r'\(.*?\)\s*\{','',b,count=1)): t='value_or_argument'
    else: continue
    n[t]=n.get(t,0)+1; w.writerow([k,t,len(ca),len(cb)])
print(out,n)
