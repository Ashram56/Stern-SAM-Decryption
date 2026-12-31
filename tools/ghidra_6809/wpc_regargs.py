#!/usr/bin/env python3
"""Register inputs of the small OS functions of a banked WPC ROM, for Ghidra's export (WpcExport.java, env WPC_REG_PARAMS).
Why: the 6809 passes arguments in A, B, X, Y, U; Ghidra's decompiler drops an argument it cannot prove is read (`lda #0x55 ; jsr c133` becomes `call_c133()`; AFM 1.13b 3f:bd9a)
because the calling convention lets every call clobber D and the callee's use of A is shadowed by the callee's own callee. This tool computes, per function, the registers READ BEFORE
THEY ARE WRITTEN on some path (inputs), through bsr / jsr (a callee's inputs are inputs of the caller unless written before the call; a callee's registers count as written after it),
and writes `entry,regs` (regs in D X Y U; A or B -> D) for WpcExport to declare as parameters. pshs / pshu (save) and puls / pulu (restore) are ignored.
usage: wpc_regargs.py ROM FUNCTIONS_CSV OUT_CSV      (FUNCTIONS_CSV = WpcExport's <out>.functions.csv: entry is `addr` in the fixed bank or `BANKxx::addr`)"""
import sys, csv, capstone
rom = open(sys.argv[1], 'rb').read(); L = len(rom)
md = capstone.Cs(capstone.CS_ARCH_M680X, capstone.CS_MODE_M680X_6809); md.detail = True
def fo(bank, a): return L - 0x10000 + a if a >= 0x8000 else (bank & (L // 0x4000 - 1)) * 0x4000 + (a - 0x4000)
def parse(e):
    if '::' in e: b, a = e.split('::'); return int(b[4:], 16), int(a, 16)
    return 0x3f, int(e, 16)
R = {'a': {'A'}, 'b': {'B'}, 'd': {'A', 'B'}, 'x': {'X'}, 'y': {'Y'}, 'u': {'U'}}
def regs(names): out = set()
def conv(names):
    out = set()
    for n in names: out |= R.get(n, set())
    return out
funcs = {}
for r in csv.DictReader(open(sys.argv[2])): funcs[parse(r['entry'])] = r['entry']
insn = {}   # (bank, addr) -> (len, mnemonic, reads, writes, target, kind)
def decode(bank, a):
    k = (bank, a)
    if k in insn: return insn[k]
    o = fo(bank, a); res = None
    for i in md.disasm(rom[o:o + 6], a):
        rd, wr = i.regs_access(); rd = conv([i.reg_name(x) for x in rd]); wr = conv([i.reg_name(x) for x in wr])
        m = i.mnemonic; tgt = None
        if m in ('pshs', 'pshu'): rd = set()
        if m in ('puls', 'pulu'): wr = set()
        if i.operands and i.operands[0].type == capstone.m680x.M680X_OP_RELATIVE: tgt = i.operands[0].rel.address
        elif i.operands and i.operands[0].type == capstone.m680x.M680X_OP_EXTENDED: tgt = i.operands[0].ext.address
        sread = None
        if m.startswith(('ld', 'cmp', 'add', 'sub', 'and', 'or', 'eor', 'bit')) and len(i.operands) > 1 and i.operands[1].type == capstone.m680x.M680X_OP_INDEXED and i.reg_name(i.operands[1].idx.base_reg) == 's': sread = i.operands[1].idx.offset
        pushed = None
        if m == 'pshs': pushed = [x.strip().upper() for x in i.op_str.split(',') if x.strip().upper() in ('A', 'B')]  # stack order from the lowest address: A then B
        res = (i.size, m, rd, wr, tgt, sread, pushed); break
    insn[k] = res; return res
IN = {k: set() for k in funcs}; OUT = {k: set() for k in funcs}
def analyse(key):
    bank, a0 = key; seen = {}; work = [(a0, frozenset())]; inp = set(); wr_any = set(); n = 0; pend = []
    while work and n < 4000:
        a, w = work.pop(); n += 1
        if a in seen and seen[a] <= w: continue
        seen[a] = w if a not in seen else (seen[a] & w)
        d = decode(bank, a)
        if d is None: continue
        size, m, rd, wr, tgt, sread, pushed = d
        if pushed and a == a0: pend = pushed
        elif m in ('pshs', 'leas'): pend = []   # the stack moved: offsets no longer name the arguments
        if sread is not None and sread < len(pend) and a0 != 0 and sread >= 0 and pend[sread] in 'AB': inp.add(pend[sread])   # A/B pushed at entry (pshs a,b) and read back from the stack (`lda ,s`): a register argument (AFM 3f:bd9a)
        inp |= rd - w
        if m in ('bsr', 'jsr', 'lbsr') and tgt is not None:
            ck = (bank if tgt < 0x8000 else 0x3f, tgt)
            if tgt >= 0x8000: ck = (0x3f, tgt)
            if ck in funcs: inp |= IN[ck] - w; w2 = w | OUT[ck]
            else: w2 = w
            wr_any |= OUT.get(ck, set()); work.append((a + size, frozenset(w2))); continue
        w2 = frozenset(set(w) | wr); wr_any |= wr
        if m in ('rts', 'rti') or (m == 'puls' and 'pc' in str(d)) : continue
        if m in ('bra', 'lbra', 'jmp') and tgt is not None: work.append((tgt, w2)); continue
        if m in ('jmp', 'puls', 'pulu', 'rts', 'rti') : continue
        if tgt is not None and m.startswith(('b', 'lb')): work.append((tgt, w2))
        work.append((a + size, w2))
    return inp, wr_any
for _ in range(6):
    changed = False
    for k in funcs:
        i, w = analyse(k)
        if i != IN[k] or w != OUT[k]: IN[k], OUT[k] = i, w; changed = True
    if not changed: break
with open(sys.argv[3], 'w', newline='') as f:
    wr = csv.writer(f); wr.writerow(['entry', 'regs'])
    for k, e in funcs.items():
        p = sorted(IN[k] & {'A', 'B', 'X', 'Y', 'U'}); regs_ = ''.join(sorted({'D' if r in 'AB' else r for r in p}))
        if regs_: wr.writerow([e, regs_])
print('functions', len(funcs), 'with register inputs', sum(1 for k in funcs if IN[k] & {'A', 'B', 'X', 'Y', 'U'}))
