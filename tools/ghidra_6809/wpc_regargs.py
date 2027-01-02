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
SLEEP = set()   # the OS task sleep: it stores A, B, X, Y, U in the task record and the scheduler loads them back on wake-up (AFM 3f:8446 `leau 15,u ; pshu a,b,x,y`, U at -2): every register is kept, which its own body (it ends in the scheduler) cannot show
for r in csv.DictReader(open(sys.argv[2])):
    funcs[parse(r['entry'])] = r['entry']
    if r.get('name', '').startswith('task_sleep'): SLEEP.add(parse(r['entry']))
STK = {}   # (bank, addr) -> registers of a pshs / puls (PC included)
SST = {}   # (bank, addr) -> (offset, size) of a write into the stack frame (`stb 3,s`, `inc ,s`)
SDEL = {}  # (bank, addr) -> bytes the instruction adds below the stack pointer (pshs, leas)
WR2 = ('std', 'stx', 'sty', 'stu'); WR1 = ('sta', 'stb', 'inc', 'dec', 'clr', 'com', 'neg', 'asl', 'lsl', 'asr', 'lsr', 'rol', 'ror')
SZ = {'CC': 1, 'A': 1, 'B': 1, 'D': 2, 'DP': 1, 'X': 2, 'Y': 2, 'U': 2, 'PC': 2}
FRM = {}; MOV = {}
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
        if m in WR1 + WR2 + ('leas',) and i.operands and i.operands[-1].type == capstone.m680x.M680X_OP_INDEXED and i.reg_name(i.operands[-1].idx.base_reg) == 's' and not i.operands[-1].idx.offset_reg and not i.operands[-1].idx.flags & 1:
            if m == 'leas': SDEL[k] = -i.operands[-1].idx.offset
            elif not i.operands[-1].idx.inc_dec: SST[k] = (i.operands[-1].idx.offset, 2 if m in WR2 else 1)
        if m in ('pshs', 'puls'): SDEL[k] = (1 if m == 'pshs' else -1) * sum(SZ.get(x.strip().upper(), 0) for x in i.op_str.split(','))
        if m == 'pshs': pushed = [x.strip().upper() for x in i.op_str.split(',') if x.strip().upper() in ('A', 'B')]  # stack order from the lowest address: A then B
        if m in ('pshs', 'puls'): STK[k] = {x.strip().upper() for x in i.op_str.split(',')}
        op = i.operands[-1] if i.operands else None
        if op is not None and op.type == capstone.m680x.M680X_OP_INDEXED and i.reg_name(op.idx.base_reg) == 's':   # an access to the stack frame: (offset or None, auto increment, plain)
            FRM[k] = (op.idx.offset if not op.idx.offset_reg and not op.idx.inc_dec else None, op.idx.inc_dec, not op.idx.flags & 1)
        if m in ('tfr', 'exg'): MOV[k] = [x.strip().upper() for x in i.op_str.split(',')]
        if m in ('pshu', 'pulu'): MOV[k] = [x.strip().upper() for x in i.op_str.split(',')]
        res = (i.size, m, rd, wr, tgt, sread, pushed); break
    insn[k] = res; return res
def far_target(bank, a, size):
    """generic far call `jsr 3f:8a05` + 3 inline bytes hi lo bank: the real callee key (bank, addr), or None"""
    o = fo(bank, a + size)
    if o + 3 > L: return None
    if TAB is not None and rom[o - 2:o] == TAB.to_bytes(2, 'big'):   # the two inline bytes name an entry `hi lo bank` of the fixed bank
        e = rom[o] << 8 | rom[o + 1]
        if not 0x8000 <= e <= 0xfffc: return None
        o = fo(0x3f, e)
    hi, lo, bk = rom[o], rom[o + 1], rom[o + 2]; ad = hi << 8 | lo
    if ad >= 0x8000: return (0x3f, ad)
    return (bk, ad)
FAR = 0x8a05
TAB = rom.find(bytes.fromhex('327f3457ee683710ef68ec84dd12a602'), L - 0x8000); TAB = None if TAB < 0 else TAB - L + 0x10000   # call through a table entry of the fixed bank (3f:871d)
FARN = {FAR: 3, TAB: 2}   # inline bytes of the two wrappers whose callee is named at the call
def window(bank, a, tgt):
    """key of a direct call: fixed bank, same bank, or the bank chosen just before by `ldb #bank ; jsr set_bank` in the fixed bank (3f:90eb calls bank 18, the developer's monitor: filled with rts)"""
    if tgt >= 0x8000: return (0x3f, tgt)
    if a < 0x8000: return (bank, tgt)
    o = fo(0x3f, a)
    for j in range(5, 10):
        if rom[o - j] == 0xc6 and rom[o - j + 2] == 0xbd and rom[o - j + 3] >= 0x80: return (rom[o - j + 1] & 0x3f, tgt)
    return None
def outs_of(k): return ALL if k is None else OUT[k] if k in OUT else set() if rom[fo(*k)] == 0x39 else ALL
INL = {}; FARJ = set()   # wrapper -> inline bytes; FARJ = far-jump wrappers (`jump3`: inline hi lo bank, no return)
if len(sys.argv) > 4:
    for r in csv.DictReader(open(sys.argv[4])):
        try: INL[int(r['target'], 16)] = int(r['inline_bytes'])
        except Exception:
            if str(r.get('inline_bytes', '')).startswith('jump3'): FARJ.add(int(r['target'], 16))
ALL = {'A', 'B', 'X', 'Y', 'U'}
IN = {k: set() for k in funcs}; OUT = {k: set() for k in funcs}; RUNS = set()
NEW = set()   # call targets that the list does not hold as functions (second entry inside a routine, AFM 3f:ad2e inside ad2b): analysed and written too, else their registers are unknown to every caller
def want(k):
    if k is not None and k not in funcs and k[1] >= 0x4000 and k[0] * 0x4000 < L and decode(*k) is not None: NEW.add(k)
    return k
def name(k): return '%04x' % k[1] if k[1] >= 0x8000 else 'BANK%02X::%04x' % k
def analyse(key):
    bank, a0 = key; seen = {}; work = [(a0, frozenset())]; inp = set(); wr_any = set(); n = 0; pend = []
    d0 = decode(bank, a0); saved = STK.get(key, set()) & {'A', 'B', 'X', 'Y', 'U'} if d0 and d0[1] == 'pshs' else set(); kept = set(saved)   # registers saved by the first instruction and restored at EVERY exit: not outputs (Monster Bash 3f:9f1e, 9370)
    slots = {}; n0 = 0; depth = {}   # saved register -> its bytes in the frame, counted from the stack pointer after the first `pshs`
    for x in ('CC', 'A', 'B', 'DP', 'X', 'Y', 'U', 'PC'):
        if saved and x in STK[key]: slots.update({n0 + q: x for q in range(SZ[x])}); n0 += SZ[x]
    def exit_(w, pulled=()): kept.intersection_update({x[1:] for x in w if x[0] == '~'} | set(pulled))
    while work and n < 4000:
        a, w = work.pop(); n += 1
        if a in seen and seen[a] <= w: continue
        seen[a] = w if a not in seen else (seen[a] & w)
        d = decode(bank, a)
        if d is None: continue
        size, m, rd, wr, tgt, sread, pushed = d
        if saved:   # a result written into the saved copy of a register (`stb 3,s` ... `puls a,b,x,pc`): that register is an output (Monster Bash 39:6e61 returns B so)
            dp = depth.get(a, 0) + (SDEL.get((bank, a), 0) if a != a0 else 0)
            for t in ((a + size + (INL.get(tgt, 0) if m == 'jsr' and tgt is not None else 0) + (3 if m == 'jsr' and tgt == FAR else 0)), tgt if m.startswith(('b', 'lb', 'jmp')) and m not in ('bsr', 'bita', 'bitb') else None):
                if t is not None: depth.setdefault(t, dp)
            if (bank, a) in SST:
                for q in range(SST[bank, a][1]):
                    x = slots.get(SST[bank, a][0] + q - depth.get(a, 0))
                    if x in kept: kept.discard(x); wr_any.add(x)
        if pushed and a == a0: pend = pushed
        elif m in ('pshs', 'leas'): pend = []   # the stack moved: offsets no longer name the arguments
        if sread is not None and sread < len(pend) and a0 != 0 and sread >= 0 and pend[sread] in 'AB': inp.add(pend[sread])   # A/B pushed at entry (pshs a,b) and read back from the stack (`lda ,s`): a register argument (AFM 3f:bd9a)
        inp |= rd - w
        if m == 'jsr' and tgt is not None and tgt in FARN and far_target(bank, a, size) is not None:   # far call: the callee's inputs / outputs are the caller's (per target, not the generic wrapper's)
            fk = want(far_target(bank, a, size))
            cw = OUT[fk] if fk in funcs else ALL
            if fk in funcs: inp |= IN[fk] - w
            wr_any |= cw; w2 = (w | cw) - {'~' + x for x in cw}
            work.append((a + size + FARN[tgt], frozenset(w2))); continue
        if m == 'jsr' and tgt in FARJ:   # far jump wrapper: a tail call
            fk = far_target(bank, a, size)
            if fk in funcs: inp |= IN[fk] - w; wr_any |= OUT[fk]
            else: wr_any |= ALL
            exit_({x for x in w if x[0] == '~' and x[1:] not in OUT.get(fk, ALL)}); continue
        if m in ('bsr', 'jsr', 'lbsr'):   # a call whose target is unknown (indirect, or not a function) may write everything
            ck = None if tgt is None else window(bank, a, tgt); ck = ck if ck is not None and ck not in funcs and rom[fo(*ck)] == 0x39 else want(ck)
            if ck in funcs: inp |= IN[ck] - w; cw = OUT[ck]
            elif ck is not None and rom[fo(*ck)] == 0x39: cw = set()
            else: cw = ALL; inp |= rd - w
            wr_any |= cw; work.append((a + size + (INL.get(tgt, 0) if tgt is not None and tgt >= 0x8000 else 0), frozenset((w | cw) - {'~' + x for x in cw}))); continue
        w2 = frozenset((set(w) | wr) - {'~' + x for x in wr}); wr_any |= wr
        if m == 'puls':
            if 'PC' in STK.get((bank, a), ()): exit_(w, STK[bank, a]); continue
            w2 = frozenset(set(w2) | {'~' + x for x in STK.get((bank, a), ()) if x in saved})
        if m == 'rts': exit_(w)   # (jmp / bra to another function: followed below, its exits count as exits of this one)
        if m in ('rts', 'rti') or (m == 'puls' and 'PC' in STK.get((bank, a), ())) : continue
        if m in ('bra', 'lbra', 'jmp') and tgt is not None: work.append((tgt, w2)); continue
        if m == 'jmp': wr_any |= ALL; kept.clear(); continue   # computed jump
        if m in ('rts', 'rti') : continue
        if tgt is not None and m.startswith(('b', 'lb')): work.append((tgt, w2))
        work.append((a + size, w2))
    if n >= 4000: kept.clear()
    RUNS.add(key)
    return inp, wr_any - kept, kept
REG5 = ('A', 'B', 'X', 'Y', 'U'); ORD = ('CC', 'A', 'B', 'DP', 'X', 'Y', 'U', 'PC')
RDS = {}   # function -> registers whose pushed entry value is read back from the stack (filled by outputs)
def outputs(key):
    """Registers that do not hold at every exit the value they had at the entry, followed through the stack (`pshs` anywhere, `puls`, `ldx 3,s`, `stb 2,s`) and tfr / exg. None when the walk
    does not finish or finds no exit. A state is the origin of each register ('A' = the entry value of A, None = something else) and of each byte pushed."""
    bank, a0 = key; st = {}; work = [(a0, ({r: r for r in REG5}, ()))]; n = 0; out = set(); ends = 0; rds = RDS.setdefault(key, set())
    def push(rg, sk, regs):
        add = []
        for x in ORD:
            if x in regs or x in 'AB' and 'D' in regs: add += [(rg.get(x), q) if rg.get(x) else None for q in range(SZ[x])]
        return tuple(add) + sk
    def pull(rg, sk, regs):
        for x in ORD:
            if x in regs or x in 'AB' and 'D' in regs:
                v, sk = sk[:SZ[x]], sk[SZ[x]:]
                if x != 'DP': rds.update(z[0] for z in v if z and z[0] != x)   # pulled into another register (`pshs a,b ... puls x`)
                if x in rg: rg[x] = v[0][0] if len(v) == SZ[x] and v[0] and all(v[q] == (v[0][0], q) for q in range(SZ[x])) else None
        return sk
    def at(rg, sk, off, x):
        v = sk[off:off + SZ[x]] if off is not None and off >= 0 else ()
        rg[x] = v[0][0] if len(v) == SZ[x] and v[0] and all(v[q] == (v[0][0], q) for q in range(SZ[x])) else None
    while work:
        n += 1
        if n > 6000: return None
        a, (rg, sk) = work.pop()
        if a in st:
            o, ok = st[a]; m2 = {r: rg[r] if rg[r] == o[r] else None for r in REG5}; d = min(len(ok), len(sk))
            k2 = tuple(x if x == y else None for x, y in zip(ok, sk)) if len(ok) == len(sk) else ()
            if m2 == o and k2 == ok: continue
            rg, sk = m2, k2
        st[a] = (dict(rg), sk); d = decode(bank, a)
        if d is None: return None
        size, m, rd, wr, tgt, sread, pushed = d; rg = dict(rg); k = (bank, a); nxt = a + size
        def leave():
            out.update(r for r in REG5 if rg[r] != r)
        def lose(c):
            for r in c: rg[r] = None
        if m == 'jsr' and tgt is not None and tgt in FARN and far_target(bank, a, size) is not None: lose(OUT.get(far_target(bank, a, size), ALL)); work.append((nxt + FARN[tgt], (rg, sk))); continue
        if m == 'jsr' and tgt in FARJ: lose(OUT.get(far_target(bank, a, size), ALL)); leave(); ends += 1; continue
        if m in ('bsr', 'jsr', 'lbsr'): lose(ALL if tgt is None else outs_of(window(bank, a, tgt))); work.append((nxt + (INL.get(tgt, 0) if tgt is not None and tgt >= 0x8000 else 0), (rg, sk))); continue
        if m == 'pshs': sk = push(rg, sk, STK[k])
        elif m == 'puls':
            sk = pull(rg, sk, STK[k])
            if 'PC' in STK[k]: leave(); ends += 1; continue
        elif m == 'pshu': rg['U'] = None
        elif m == 'pulu': lose([r for r in REG5 if r in MOV[k] or r in 'AB' and 'D' in MOV[k]] + ['U'])
        elif m in ('tfr', 'exg'):
            x, y = MOV[k]; vx, vy = rg.get(x), rg.get(y)
            def put(r, v, z):
                if r in rg: rg[r] = v if len(r) == len(z) and z in rg and (r in 'AB') == (z in 'AB') else None
                elif r == 'D': lose('AB')
                elif r == 'S': return ()
                return sk
            sk = put(y, vx, x)
            if m == 'exg': sk = put(x, vy, y) if sk == st[a][1] else ()
            if y == 'PC': leave(); ends += 1; continue
        elif m == 'rts': leave(); ends += 1; continue
        elif m == 'rti': continue
        else:
            f = FRM.get(k); src = {r: rg[r] for r in REG5}; lose(wr & set(REG5))
            if f is not None and f[2] and m not in ('clr', 'leas', 'std', 'stx', 'sty', 'stu', 'sta', 'stb', 'sts'):   # the entry value of a register read back from the stack at any depth (`pshs a,b,x,y ; leas -3,s ; ldd 3,s`, Monster Bash 35:4585), or its address taken (`leax ,s`)
                off = 0 if f[1] else f[0]
                if off is not None and off >= 0: rds.update(z[0] for z in sk[off:off + (2 if m[-1] in 'dxyu' and not m.startswith('lea') or m in ('cmps', 'lds') else 1)] if z)
            if m == 'lds': sk = ()
            elif f is not None:
                off, inc, plain = f
                if m == 'leas': sk = () if off is None else ((None,) * -off + sk if off < 0 else sk[off:])
                elif inc: sk = (sk[inc:] if inc > 0 else (None,) * -inc + sk)
                elif plain and off is not None and m in ('lda', 'ldb', 'ldx', 'ldy', 'ldu'): at(rg, sk, off, m[2].upper())
                elif plain and off is not None and m == 'ldd': at(rg, sk, off, 'A'); at(rg, sk, off + 1, 'B')
                elif plain and off is not None and m in WR1 + WR2:
                    w = {'sta': ['A'], 'stb': ['B'], 'std': ['A', 'B'], 'stx': ['X'], 'sty': ['Y'], 'stu': ['U']}.get(m); l = list(sk)
                    v = [(src[r], q) if src[r] else None for r in w for q in range(SZ[r])] if w else [None]
                    for q, z in enumerate(v):
                        if 0 <= off + q < len(l): l[off + q] = z
                    sk = tuple(l)
        if m == 'jmp' and tgt is None: lose(ALL); leave(); ends += 1; continue
        if m in ('bra', 'lbra', 'jmp'): work.append((tgt, (rg, sk))); continue
        if tgt is not None and m in CONDB: work.append((tgt, (dict(rg), sk)))
        work.append((nxt, (rg, sk)))
    return out if ends else None
CONDB = {'bcc', 'bcs', 'beq', 'bne', 'bmi', 'bpl', 'bhi', 'bls', 'bge', 'blt', 'bgt', 'ble', 'bvc', 'bvs', 'lbcc', 'lbcs', 'lbeq', 'lbne', 'lbmi', 'lbpl', 'lbhi', 'lbls', 'lbge', 'lblt', 'lbgt', 'lble', 'lbvc', 'lbvs'}
for _ in range(40):
    changed = False
    for k in NEW - set(funcs): funcs[k] = name(k); IN[k] = set(); OUT[k] = set(); changed = True
    for k in funcs:
        if k in SLEEP: continue
        i, w, kept = analyse(k); o = outputs(k); i |= RDS[k]; w = (w if o is None else o - kept) | OUT[k]   # never shrinks: the passes settle
        if i != IN[k] or w != OUT[k]: IN[k], OUT[k] = i, w; changed = True
    if not changed and not NEW - set(funcs): break
else: print('warning: register analysis not settled')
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
        if m == 'jsr' and tgt is not None and tgt in FARN and far_target(bank, a, size) in funcs:   # far call: what the caller reads after it is an output of the real callee
            OUTS[far_target(bank, a, size)] |= after_call(bank, a + size + FARN[tgt])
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
    ab = {'A', 'B'} & OUTS[k] & w
    if ab or len({'A', 'B'} & w) == 1: r.append('D')   # only one half written: D is returned whole, the kept half goes through as input -> output (a convention that keeps half of D makes the decompiler fold constants, AFM 37:4608)
    order = {'CC': 0, 'D': 1, 'A': 1, 'B': 1, 'X': 2, 'Y': 3, 'U': 4}; r.sort(key=lambda x: order[x]); RET[k] = r[:3]   # at most three registers (composite return storage)
with open(sys.argv[3], 'w', newline='') as f:
    wr = csv.writer(f); wr.writerow(['entry', 'regs', 'ret', 'keep', 'pass'])
    for k, e in funcs.items():
        half = len({'A', 'B'} & OUT[k]) == 1; p = sorted((IN[k] | ({'A'} if half else set())) & {'A', 'B', 'X', 'Y', 'U'}); regs_ = ''.join(sorted({'D' if r in 'AB' else r for r in p}))
        keep = ('' if {'A', 'B'} & OUT[k] else 'D') + ''.join(x for x in 'XYU' if x not in OUT[k])   # registers the callee leaves as they were (never written, or saved and restored at every exit)
        thru = 'D' if half and not {'A', 'B'} & IN[k] else ''   # `pass`: D is an input only because half of it goes through unchanged (the callee reads neither half)
        wr.writerow([e, regs_, '+'.join(RET[k]), keep, thru])
print('functions', len(funcs), 'with register inputs', sum(1 for k in funcs if IN[k] & {'A', 'B', 'X', 'Y', 'U'}))
