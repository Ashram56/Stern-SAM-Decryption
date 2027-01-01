#!/usr/bin/env python3
"""Register inputs of the small OS functions of a banked WPC ROM, for Ghidra's export (WpcExport.java, env WPC_REG_PARAMS).
Why: the 6809 passes arguments in A, B, X, Y, U; Ghidra's decompiler drops an argument it cannot prove is read (`lda #0x55 ; jsr c133` becomes `call_c133()`; AFM 1.13b 3f:bd9a)
because the calling convention lets every call clobber D and the callee's use of A is shadowed by the callee's own callee. This tool computes, per function, the registers READ BEFORE
THEY ARE WRITTEN on some path (inputs), through bsr / jsr (a callee's inputs are inputs of the caller unless written before the call; a callee's registers count as written after it),
and writes `entry,regs` (regs in D X Y U; A or B -> D) for WpcExport to declare as parameters. pshs / pshu (save) and puls / pulu (restore) are ignored.
usage: wpc_regargs.py ROM FUNCTIONS_CSV OUT_CSV [INLINE_CSV]  (third column `ret` = output registers that callers read after the call: CC when a conditional branch follows the call before any flag write (carry / zero result), D (A and/or B), X, Y, U; INLINE_CSV = analysis/inline.csv so the inline bytes of a call are skipped)      (FUNCTIONS_CSV = WpcExport's <out>.functions.csv: entry is `addr` in the fixed bank or `BANKxx::addr`)"""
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
STK = {}   # (bank, addr) -> registers of a pshs / puls (PC included)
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
        if m in ('pshs', 'puls'): STK[k] = {x.strip().upper() for x in i.op_str.split(',')}
        res = (i.size, m, rd, wr, tgt, sread, pushed); break
    insn[k] = res; return res
def far_target(bank, a, size):
    """generic far call `jsr 3f:8a05` + 3 inline bytes hi lo bank: the real callee key (bank, addr), or None"""
    o = fo(bank, a + size)
    if o + 3 > L: return None
    hi, lo, bk = rom[o], rom[o + 1], rom[o + 2]; ad = hi << 8 | lo
    if ad >= 0x8000: return (0x3f, ad)
    return (bk, ad)
FAR = 0x8a05
IN = {k: set() for k in funcs}; OUT = {k: set() for k in funcs}; RUNS = set()
def analyse(key):
    bank, a0 = key; seen = {}; work = [(a0, frozenset())]; inp = set(); wr_any = set(); n = 0; pend = []
    d0 = decode(bank, a0); saved = STK.get(key, set()) & {'A', 'B', 'X', 'Y', 'U'} if d0 and d0[1] == 'pshs' else set(); kept = set(saved)   # registers saved by the first instruction and restored at EVERY exit: not outputs (Monster Bash 3f:9f1e, 9370)
    def exit_(w, pulled=()): kept.intersection_update({x[1:] for x in w if x[0] == '~'} | set(pulled))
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
        if m == 'jsr' and tgt == FAR and far_target(bank, a, size) is not None:   # far call: the callee's inputs / outputs are the caller's (per target, not the generic wrapper's)
            fk = far_target(bank, a, size)
            if fk in funcs: inp |= IN[fk] - w; w2 = w | OUT[fk]; wr_any |= OUT.get(fk, set())
            else: w2 = w
            work.append((a + size + 3, frozenset(w2))); continue
        if m in ('bsr', 'jsr', 'lbsr') and tgt is not None:
            ck = (bank if tgt < 0x8000 else 0x3f, tgt)
            if tgt >= 0x8000: ck = (0x3f, tgt)
            if ck in funcs: inp |= IN[ck] - w; w2 = w | OUT[ck]
            else: w2 = w
            wr_any |= OUT.get(ck, set()); work.append((a + size, frozenset(w2))); continue
        w2 = frozenset((set(w) | wr) - {'~' + x for x in wr}); wr_any |= wr
        if m == 'puls':
            if 'PC' in STK.get((bank, a), ()): exit_(w, STK[bank, a]); continue
            w2 = frozenset(set(w2) | {'~' + x for x in STK.get((bank, a), ()) if x in saved})
        if m in ('rts', 'jmp') or (m in ('bra', 'lbra') and tgt is not None and (bank if tgt < 0x8000 else 0x3f, tgt) in funcs and (bank if tgt < 0x8000 else 0x3f, tgt) != key): exit_(w)
        if m in ('rts', 'rti') or (m == 'puls' and 'PC' in STK.get((bank, a), ())) : continue
        if m in ('bra', 'lbra', 'jmp') and tgt is not None: work.append((tgt, w2)); continue
        if m in ('jmp', 'puls', 'pulu', 'rts', 'rti') : continue
        if tgt is not None and m.startswith(('b', 'lb')): work.append((tgt, w2))
        work.append((a + size, w2))
    RUNS.add(key)
    return inp, wr_any - kept
for _ in range(6):
    changed = False
    for k in funcs:
        i, w = analyse(k)
        if i != IN[k] or w != OUT[k]: IN[k], OUT[k] = i, w; changed = True
    if not changed: break
INL = {}
if len(sys.argv) > 4:
    for r in csv.DictReader(open(sys.argv[4])):
        try: INL[int(r['target'], 16)] = int(r['inline_bytes'])
        except Exception: pass
CONDB = {'bcc', 'bcs', 'beq', 'bne', 'bmi', 'bpl', 'bhi', 'bls', 'bge', 'blt', 'bgt', 'ble', 'bvc', 'bvs', 'lbcc', 'lbcs', 'lbeq', 'lbne', 'lbmi', 'lbpl', 'lbhi', 'lbls', 'lbge', 'lblt', 'lbgt', 'lble', 'lbvc', 'lbvs'}
CCW = ('add', 'sub', 'cmp', 'ld', 'tst', 'and', 'or', 'eor', 'inc', 'dec', 'neg', 'com', 'clr', 'lsl', 'lsr', 'asl', 'asr', 'rol', 'ror', 'mul', 'adc', 'sbc', 'bit', 'sex', 'abx', 'daa', 'andcc', 'orcc', 'st')
OUTS = {k: set() for k in funcs}   # registers read by some caller right after the call
def after_call(bank, a):
    seen = set(); w = set(); n = 0; jumps = 0
    while n < 10:
        d = decode(bank, a)
        if d is None: break
        size, m, rd, wr, tgt, sread, pushed = d; n += 1
        seen |= (rd - w)
        if m in CONDB:
            if 'CC' not in w: seen.add('CC')
            break
        if m in ('bsr', 'jsr', 'lbsr') and tgt is not None:
            ck = (0x3f if tgt >= 0x8000 else bank, tgt)
            if ck in funcs: seen |= IN[ck] - w
            break
        if m in ('bra', 'lbra', 'jmp') and tgt is not None and 0x4000 <= tgt < 0x8000 and jumps < 2:   # unconditional jump: the registers are read at its target
            a = tgt; jumps += 1; continue
        if m in ('rts', 'rti', 'bra', 'lbra', 'jmp', 'puls', 'pulu') or m in ('bsr', 'jsr', 'lbsr'): break
        w |= wr
        if m.startswith(CCW): w.add('CC')
        a += size
    return seen
for key in funcs:
    bank, a0 = key; o = fo(bank, a0)
    a = a0; end = a0 + 4000
    for _ in range(3000):
        d = decode(bank, a)
        if d is None: break
        size, m, rd, wr, tgt, sread, pushed = d
        if m == 'jsr' and tgt == FAR and far_target(bank, a, size) in funcs:   # far call: what the caller reads after it is an output of the real callee
            OUTS[far_target(bank, a, size)] |= after_call(bank, a + size + 3)
        if m in ('jsr', 'bsr', 'lbsr') and tgt is not None:
            ck = (0x3f if tgt >= 0x8000 else bank, tgt)
            if ck in funcs:
                nxt = a + size + INL.get(tgt, 0) if tgt >= 0x8000 else a + size
                OUTS[ck] |= after_call(bank, nxt)
        if m in ('rts', 'rti', 'jmp', 'bra', 'lbra') or (m == 'puls' and 'PC' in STK.get((bank, a), ())): break
        a += size
        if a >= 0xffff or a < 0x4000: break
def passthrough(bank, a, regs):
    """registers of `regs` not written between `a` and the next rts (linear, 10 instructions): the caller's output goes through this call"""
    w = set(); n = 0
    while n < 10:
        d = decode(bank, a)
        if d is None: return set()
        size, m, rd, wr, tgt, sread, pushed = d; n += 1
        if m == 'rts': return set(regs) - w
        if m == 'puls' and 'PC' in STK.get((bank, a), ()): return set(regs) - w - STK[bank, a]   # `jsr G ; puls a,b,x,pc`: the flags (and the registers not pulled) are G's (Monster Bash 3f:85a9)
        if m == 'puls': w |= STK.get((bank, a), set()); a += size; continue
        if m in ('bra', 'lbra', 'jmp'): return set(regs) - w if tgt is not None else set()
        if m in CONDB or m in ('bsr', 'jsr', 'lbsr', 'rti', 'pulu'): return set()
        w |= wr
        if m.startswith(CCW): w.add('CC')
        a += size
    return set()
for _ in range(4):   # tail wrappers: F ends with `bsr G ; rts` or `jmp G`: what F's callers read after F is also read after G
    ch = False
    for key in funcs:
        bank, a0 = key; a = a0
        for _i in range(3000):
            d = decode(bank, a)
            if d is None: break
            size, m, rd, wr, tgt, sread, pushed = d
            if m in ('jsr', 'bsr', 'lbsr', 'jmp', 'bra', 'lbra') and tgt is not None and OUTS[key]:
                ck = (0x3f if tgt >= 0x8000 else bank, tgt)
                if ck in funcs and ck != key:
                    nxt = a + size + (INL.get(tgt, 0) if tgt >= 0x8000 else 0)
                    pt = OUTS[key] if m in ('jmp', 'bra', 'lbra') else passthrough(bank, nxt, OUTS[key])
                    new = (pt & {'A', 'B', 'D', 'X', 'Y', 'U', 'CC'}) - OUTS[ck]
                    if new: OUTS[ck] |= new; ch = True
            if m in ('rts', 'rti', 'jmp', 'bra', 'lbra') or (m == 'puls' and 'PC' in STK.get((bank, a), ())): break
            a += size
            if a >= 0xffff or a < 0x4000: break
    if not ch: break
RET = {}
for k in funcs:
    w = OUT[k]; r = []
    if 'CC' in OUTS[k]: r.append('CC')
    for x in ('X', 'Y', 'U'):
        if x in OUTS[k] and x in w: r.append(x)
    if ({'A', 'B'} & OUTS[k]) and ({'A', 'B'} & w): r.append('D')
    order = {'CC': 0, 'D': 1, 'X': 2, 'Y': 3, 'U': 4}; r.sort(key=lambda x: order[x]); RET[k] = r[:3]   # at most three registers (composite return storage)
with open(sys.argv[3], 'w', newline='') as f:
    wr = csv.writer(f); wr.writerow(['entry', 'regs', 'ret'])
    for k, e in funcs.items():
        p = sorted(IN[k] & {'A', 'B', 'X', 'Y', 'U'}); regs_ = ''.join(sorted({'D' if r in 'AB' else r for r in p}))
        if regs_ or RET[k]: wr.writerow([e, regs_, '+'.join(RET[k])])
print('functions', len(funcs), 'with register inputs', sum(1 for k in funcs if IN[k] & {'A', 'B', 'X', 'Y', 'U'}))
