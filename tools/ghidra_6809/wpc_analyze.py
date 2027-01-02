#!/usr/bin/env python3
"""Pre-analysis of a banked 6809 pinball ROM (Williams WPC, Stern Whitestar) for Ghidra.

Finds, from the ROM bytes alone (no emulator, no hand-made list):
  1. the memory layout (bank count, empty banks, fixed area = last 32 KB at 0x8000);
  2. the fixed-area wrappers that take inline arguments (JSR w ; .db args), by a static scan of the wrapper;
  3. which inline arguments are far code pointers (addr16, bank): far call, far jump, task create ...
     (a wrapper offset is a pointer slot when >= 80 % of its call sites hold a valid code pointer there);
  4. every code pointer stored as data (runs of records addr16+bank, or the registry at 0x8001), filtered by "the
     target decodes like a function";
and writes what WpcSetup.java reads: inline.csv (wrappers), seeds.csv (function entries, with provenance).

usage: wpc_analyze.py ROM OUTDIR [--min-run N] [--stats GT_FUNCTIONS_FILE]
Rationale and measurements: knowledge/ghidra_6809_banked.md."""
import sys, os, re, csv, collections, argparse
import capstone

def load(path):
    d = open(path, 'rb').read()
    if len(d) not in (0x80000, 0x100000, 0x200000, 0x40000, 0x20000):
        sys.exit('unexpected ROM size %d' % len(d))
    return d

class Rom:
    def __init__(s, d):
        s.d = d; s.n = len(d) // 0x4000            # number of 16 KB banks; the last two are the fixed area
        s.first = 0x40 - s.n if s.n <= 0x20 else 0   # 512 KB: banks 0x20-0x3f; 1 MB: 0x00-0x3f
        s.banks = {}; s.memo = {}
        for b in range(s.first, 0x3e):
            o = (b - s.first) * 0x4000
            if any(x != 0xff for x in d[o + 1:o + 0x4000]): s.banks[b] = o
        s.md = capstone.Cs(capstone.CS_ARCH_M680X, capstone.CS_MODE_M680X_6809); s.md.detail = True
    def off(s, bank, a):
        if a >= 0x8000: return len(s.d) - 0x10000 + a
        return s.banks[bank] + a - 0x4000
    def valid_ptr(s, a, b):
        return (0x8000 <= a <= 0xffff and b in (0x3e, 0x3f, 0)) or (0x4000 <= a < 0x8000 and b in s.banks)
    def starts_like_code(s, a, b):
        try: o = s.off(b, a)
        except KeyError: return False
        ins = list(s.md.disasm(s.d[o:o + 12], a))
        return len(ins) >= 2 and not any(i.mnemonic in ('swi', 'swi2', 'swi3', 'sync', 'cwai', 'reset') for i in ins[:2])
    def looks_like_function(s, a, b, need=3, maxn=120):
        k = (a if a >= 0x8000 else a | b << 16, need)
        if k not in s.memo: s.memo[k] = s._lf(a, b, need, maxn)
        return s.memo[k]
    def _lf(s, a, b, need, maxn):
        """linear decode: no illegal opcode, at least `need` instructions, reaches a terminator."""
        try: o = s.off(b, a)
        except KeyError: return False
        code = s.d[o:o + 600]; n = 0; pc = a
        for i in s.md.disasm(code, a):
            n += 1; m = i.mnemonic
            if m in ('rts', 'rti', 'jmp', 'bra', 'lbra') or (m in ('puls', 'pulu') and 'pc' in i.op_str):
                return n >= 1 and (n >= need or m in ('rts', 'rti'))
            if m in ('swi', 'swi2', 'swi3', 'sync', 'cwai', 'reset', 'illegal') or m.startswith('invalid'): return False
            if n >= maxn: return True
            pc = i.address + i.size
        return False

def inline_wrappers(R, known=None):
    """fixed-area JSR targets whose body reads the return address from the stack and advances it by N bytes.
    known: {target: inline length} of wrappers already found; a JSR to one of them is followed by that many data bytes, which must
    not be disassembled as code (a wrapper that far-calls with inline arguments would otherwise count those bytes, e.g. MM 1.09c
    3f:8aed read 9 instead of 3: its nested `jsr 8a05 ; .dw ; .db` bytes `40 37 39` were taken for `pulu`)."""
    known = known or {}
    REG = {'a': 1, 'b': 1, 'd': 2, 'x': 2, 'y': 2, 'u': 2, 's': 2, 'cc': 1, 'dp': 1, 'pc': 2}
    cnt = collections.Counter(); d = R.d; base = len(d) - 0x8000
    for o in range(len(d) - 3):
        if d[o] == 0xbd and d[o + 1] >= 0x80: cnt[d[o + 1] << 8 | d[o + 2]] += 1
    out = {}
    for t in cnt:
        if t < 0x8000: continue
        ptr = None; n = 0; fin = False; pos = t; done = False
        while not done:
            done = True
            for i in R.md.disasm(d[base + pos - 0x8000:base + pos - 0x8000 + 150], pos):
                tx = (i.mnemonic + ' ' + i.op_str).strip()
                if i.mnemonic == 'jsr' and i.size == 3 and known.get(int(i.op_str.replace('$', '').replace('0x', ''), 16) if re.match(r'^(\$|0x)?[0-9a-f]+$', i.op_str) else -1):
                    pos = i.address + i.size + known[int(i.op_str.replace('$', '').replace('0x', ''), 16)]; done = False; break   # skip the nested call's inline bytes
                if ptr is None:
                    if i.mnemonic in ('rts', 'jmp', 'lbra', 'bra') or (i.mnemonic.startswith('pul') and 'pc' in i.op_str): break   # end of an ordinary function: do not run on into the next one (MM 1.09c d79a)
                    m = re.match(r'ld([xuy]) (-?\d*), s$', tx)
                    if m: ptr = m.group(1)
                    continue
                if re.match(r'st%s (-?\d*), s$' % ptr, tx): fin = True; break
                if re.search(r', %s\+\+$' % ptr, tx): n += 2
                elif re.search(r', %s\+$' % ptr, tx): n += 1
                m = re.match(r'pul%s (.*)$' % ptr, tx)
                if m and ptr in 'us': n += sum(REG[x.strip()] for x in m.group(1).split(','))
                m = re.match(r'lea%s (-?\d+), %s$' % (ptr, ptr), tx)
                if m: n += int(m.group(1))
                if i.mnemonic in ('rts', 'jmp', 'lbra') or (i.mnemonic.startswith('pul') and 'pc' in i.op_str): break   # the routine returns without advancing the return address: not a wrapper, do not read the next routine (Monster Bash 3f:f273)
        if fin and n > 0: out[t] = (n, cnt[t])
    # A raw `bd hh ll` byte match can straddle two instructions (AFM 1.13b 2c:5371 `20 bd` `86 00` `a7 62` reads as jsr 8600) and land
    # in the middle of an instruction of a real wrapper (8600 = second byte of `puls a,x,pc` of 3f:85f4; 860b inside `jsr b4d4` of 3f:8601),
    # from where the next wrapper's body decodes and passes the test above. Such a target is not an entry: drop it.
    for t in sorted(out):
        if t not in out: continue
        bounds = set(); pos = t; end = t; stop = False
        while not stop and pos < t + 60:
            stop = True
            for i in R.md.disasm(d[base + pos - 0x8000:base + pos - 0x8000 + 60], pos):
                bounds.add(i.address); end = i.address + i.size
                if i.mnemonic in ('rts', 'jmp', 'lbra') or (i.mnemonic.startswith('pul') and 'pc' in i.op_str): break
                if i.mnemonic == 'jsr' and i.size == 3:
                    g = d[base + i.address - 0x8000 + 1] << 8 | d[base + i.address - 0x8000 + 2]
                    if g in out or g in known: pos = end + (out[g][0] if g in out else known[g]); end = pos; stop = False; break   # nested inline call: skip its data bytes
        for u in [u for u in out if t < u < end and u not in bounds and out[u][1] < out[t][1]]: del out[u]
    return out

def bank_local_wrappers(R):
    """Wrappers living in a switched bank (jsr target 0x4000-0x7fff, called from the same bank), same body test as inline_wrappers
    (ld[xuy] n,s ... st[xuy] n,s). Needs >= 2 calls. Returns {(bank, target): (n, calls)}. MM 1.09c 3a:4eb0 (3 inline bytes): its
    callers' inline bytes were disassembled as code (3a:4e8b)."""
    out = {}; d = R.d
    for bk, o in R.banks.items():
        cnt = collections.Counter()
        for k in range(0x4000 - 3):
            if d[o + k] == 0xbd and 0x40 <= d[o + k + 1] < 0x80: cnt[d[o + k + 1] << 8 | d[o + k + 2]] += 1
        for t, c in cnt.items():
            if c < 2 or t - 0x4000 >= 0x4000: continue
            ptr = None; n = 0; fin = False; ni = 0
            for i in R.md.disasm(d[o + t - 0x4000:o + min(0x4000, t - 0x4000 + 150)], t):
                tx = (i.mnemonic + ' ' + i.op_str).strip()
                ni += 1
                if ptr is None:
                    if ni > 3: break   # the return-address load comes right after the register push (a later `ldx n,s` is a local)
                    if i.mnemonic in ('rts', 'jmp', 'lbra', 'bra') or (i.mnemonic.startswith('pul') and 'pc' in i.op_str): break
                    m = re.match(r'ld([xuy]) (-?\d*), s$', tx)
                    if m: ptr = m.group(1)
                    continue
                if re.match(r'st%s (-?\d*), s$' % ptr, tx): fin = True; break
                if re.search(r', %s\+\+$' % ptr, tx): n += 2
                elif re.search(r', %s\+$' % ptr, tx): n += 1
                m = re.match(r'lea%s (-?\d+), %s$' % (ptr, ptr), tx)
                if m: n += int(m.group(1))
                if i.mnemonic in ('rts', 'jmp', 'lbra'): break
            if fin and n > 0: out[(bk, t)] = (n, c)
    return out

def never_returning(R, known):
    """fixed-area JSR/JMP targets that the static wrapper scan did not accept (they never return: far jump, far task
    jump) whose call sites are followed by a valid code pointer addr16+bank in >= 90 % of >= 5 sites."""
    d = R.d; cnt = collections.defaultdict(lambda: [0, 0])
    regions = [(o, 0x4000) for b, o in R.banks.items()] + [(len(d) - 0x8000, 0x8000)]
    for o0, size in regions:
        for k in range(size - 6):
            if d[o0 + k] in (0xbd, 0x7e):
                t = d[o0 + k + 1] << 8 | d[o0 + k + 2]
                if t < 0x8000 or t in known: continue
                ad = d[o0 + k + 3] << 8 | d[o0 + k + 4]; bk = d[o0 + k + 5]
                cnt[t][1] += 1
                if R.valid_ptr(ad, bk) and R.starts_like_code(ad, bk): cnt[t][0] += 1
    return {t: v[1] for t, v in cnt.items() if v[1] >= 5 and v[0] >= 0.9 * v[1]}

def call_sites(R, wr):
    """positions of `JSR wrapper` in every non-empty bank and in the fixed area -> (bank, addr, file offset)"""
    d = R.d; sites = collections.defaultdict(list)
    regions = [(b, o, 0x4000, o) for b, o in R.banks.items()] + [(0x3f, len(d) - 0x8000, 0x8000, len(d) - 0x8000)]
    for b, o, base, _ in regions:
        a0 = 0x4000 if b != 0x3f else 0x8000
        for k in range(0, (0x4000 if b != 0x3f else 0x8000) - 3):
            if d[o + k] == 0xbd:
                t = d[o + k + 1] << 8 | d[o + k + 2]
                if t in wr: sites[t].append((b, a0 + k, o + k))
    return sites

def pointer_slots(R, wr, sites):
    """for each wrapper and inline offset: fraction of sites holding a valid code pointer (addr16, bank)."""
    slots = {}; seeds = {}
    for t, (n, _) in wr.items():
        for k in range(0, n - 2):
            ok = 0; tot = 0; found = []
            for b, a, o in sites.get(t, []):
                p = o + 3 + k
                if p + 3 > len(R.d): continue
                ad = R.d[p] << 8 | R.d[p + 1]; bk = R.d[p + 2]; tot += 1
                if R.valid_ptr(ad, bk) and R.starts_like_code(ad, bk): ok += 1; found.append((bk, ad, b, a))
            if tot >= 2 and ok / tot >= 0.8:
                slots[(t, k)] = (ok, tot)
                for bk, ad, b, a in found: seeds.setdefault((bk if ad < 0x8000 else 0x3f, ad), 'call %02x:%04x via %04x+%d' % (b, a, t, k))
    return slots, seeds

def data_pointers(R, min_run, exclude):
    """runs of records (stride 3..24) holding a code pointer addr16+bank at a fixed offset (>= min_run records, >= 2
    distinct targets); the registry of far pointers at the start of the fixed area is one such run (stride 3)."""
    d = R.d; found = {}
    regions = [(b, o, 0x4000, 0x4000) for b, o in R.banks.items()] + [(0x3f, len(d) - 0x8000, 0x8000, 0x8000)]
    for b, o, size, a0 in regions:
        cand = [None] * size
        for k in range(size - 2):
            ad = d[o + k] << 8 | d[o + k + 1]; bk = d[o + k + 2]
            if R.valid_ptr(ad, bk) and R.looks_like_function(ad, bk): cand[k] = (bk if ad < 0x8000 else 0x3f, ad)
        for stride in range(3, 25):
            for k in range(size - 2):
                if cand[k] is None or (k >= stride and cand[k - stride] is not None): continue
                run = []; p = k
                while p < size - 2 and cand[p] is not None: run.append((a0 + p, cand[p])); p += stride
                if len(run) >= min_run and len(set(x[1] for x in run)) >= 2:
                    for src, key in run:
                        if key not in exclude: found.setdefault(key, 'table %02x:%04x stride %d (run %d)' % (b, src, stride, len(run)))
    return found

def direct_calls(R):
    """JSR / JMP (extended) targets: fixed-area targets seen once or more, in-bank targets (0x4000-0x7fff, same bank) seen from
    >= 2 sites; the target must decode like a function. Recursive descent misses them when the call site sits in
    bytes it never reached."""
    d = R.d; cnt = collections.defaultdict(set)
    regions = [(b, o, 0x4000, 0x4000) for b, o in R.banks.items()] + [(0x3f, len(d) - 0x8000, 0x8000, 0x8000)]
    for b, o, size, a0 in regions:
        for k in range(size - 2):
            if d[o + k] in (0xbd, 0x7e):
                t = d[o + k + 1] << 8 | d[o + k + 2]
                if t >= 0x8000: cnt[(0x3f, t)].add((b, a0 + k))
                elif t >= 0x4000 and b != 0x3f: cnt[(b, t)].add((b, a0 + k))
    out = {}
    for (b, t), s in cnt.items():
        if (t < 0x8000 and len(s) < 2) or not R.looks_like_function(t, b, 2 if t >= 0x8000 else 3): continue
        out[(b, t)] = 'jsr %d site(s) first %02x:%04x' % (len(s), *sorted(s)[0])
    return out

def dispatch_tables(A):
    """Computed dispatch: `ldx #T ; [deca] ; asla ; jsr/jmp [a,x]` (also y, u, aslb) or `asla ; ldx #T ; ldx a,x ; jsr ,x`. The words at T are entries, up to the first target above T."""
    n=len(A); out={}
    def off(b,a): return n-0x8000+a-0x8000 if a>=0x8000 else b*0x4000+a-0x4000
    nb=(n-0x8000)>>14
    pats=[(rb'(?:\x8e|\x10\x8e|\xce)([\x40-\xff].)(?:\x4a|\x5a)?(?:\x48|\x58)(?:\xad|\x6e)[\x95\x96\xb5\xb6\xd5\xd6]',1),(rb'\x48\x8e([\x40-\xff].)\xae\x86(?:\xad|\x6e)\x84',1)]
    for p,_ in pats:
        for m in re.finditer(p,A,re.S):
            o=m.start(); fixed=o>=n-0x8000; b=0x3f if fixed else o>>14; site=(o-(n-0x8000)+0x8000) if fixed else 0x4000+(o&0x3fff)
            T=m[1][0]<<8|m[1][1]
            if fixed and T<0x8000: continue
            lim=0x10000 if T>=0x8000 else 0x8000; end=lim; i=0; es=[]
            while T+2*i+1<end and i<64:
                q=off(b,T+2*i); v=A[q]<<8|A[q+1]
                ok = v>=0x8000 or (0x4000<=v<0x8000 and b!=0x3f and T<0x8000)
                if not ok or v>=0xfff0:
                    if i==0: i+=1; continue
                    break
                if v>T and (v>=0x8000)==(T>=0x8000): end=min(end,v)
                es.append((i,v)); i+=1
            if len([v for _,v in es])<2: continue
            for i,v in es: out.setdefault((0x3f if v>=0x8000 else b,v),'registry entry, dispatch table %02x:%04x[%d] read at %02x:%04x'%(b if T<0x8000 else 0x3f,T,i,b,site))
    return out
def main():
    ap = argparse.ArgumentParser(); ap.add_argument('rom'); ap.add_argument('out'); ap.add_argument('--no-tables', action='store_true', help='do not seed code pointers found in data tables (WpcSeeds.java applies them only to already-decoded code or to clean functions)')
    ap.add_argument('--direct', action='store_true', help='also seed every jsr/jmp target found by a byte scan (noisy; WpcSeeds.java already creates the targets of decoded call sites)')
    ap.add_argument('--min-run', type=int, default=3)
    ap.add_argument('--stats', help='file of "bank:addr" function entries (reference), prints recall')
    a = ap.parse_args(); os.makedirs(a.out, exist_ok=True)
    R = Rom(load(a.rom)); print('banks', len(R.banks), 'first', hex(R.first))
    wr = inline_wrappers(R)
    for _ in range(4):   # nested wrappers: re-measure with the lengths found so far until stable
        nw = inline_wrappers(R, {t: v[0] for t, v in wr.items()})
        if nw == wr: break
        wr = nw
    print('inline wrappers', len(wr))
    sites = call_sites(R, wr)
    nr = never_returning(R, wr); print('far-jump style wrappers (pointer after the call, no return)', ['%04x' % t for t in nr])
    wr.update({t: (3, c) for t, c in nr.items()}); sites = call_sites(R, wr)
    slots, s1 = pointer_slots(R, wr, sites); print('pointer slots', {'%04x+%d' % k: v for k, v in slots.items()})
    ptr = {}; [ptr.setdefault(t, k) for (t, k) in sorted(slots, key=lambda x: x[1])]
    names = {}; far = [t for t in ptr if wr[t][0] == 3 and ptr[t] == 0 and t not in nr]
    if far: names[max(far, key=lambda t: len(sites[t]))] = 'far_call'
    for t in nr: names[t] = 'far_jump_%04x' % t
    for t in ptr:
        if t not in names and ptr[t] == 2 and wr[t][0] == 5: names[t] = 'task_create_%04x' % t
        elif t not in names: names[t] = 'far_arg_%04x' % t
    w = csv.writer(open(os.path.join(a.out, 'inline.csv'), 'w', newline='')); w.writerow(['target', 'inline_bytes', 'calls', 'source', 'ptr_offset', 'name'])
    for t in sorted(wr): w.writerow(['%04x' % t, ('jump%d' % wr[t][0]) if t in nr else wr[t][0], len(sites.get(t, [])), 'static', ptr.get(t, ''), names.get(t, '')])
    for (bk, t), (n, c) in sorted(bank_local_wrappers(R).items()):
        w2 = csv.writer(open(os.path.join(a.out, 'inline.csv'), 'a', newline='')); w2.writerow(['%02x:%04x' % (bk, t), n, c, 'static bank-local', '', ''])
        print('bank-local inline wrapper %02x:%04x, %d bytes, %d calls' % (bk, t, n, c))
    s2 = data_pointers(R, a.min_run, set(s1)) if not a.no_tables else {}
    s3 = direct_calls(R) if a.direct else {}; print('direct jsr/jmp targets', len(s3))
    s4 = dispatch_tables(load(a.rom)); print('dispatch table entries', len(s4))
    seeds = dict(s1); [seeds.__setitem__(k, v) for k, v in s4.items()]; [seeds.setdefault(k, v) for k, v in s3.items()]; [seeds.setdefault(k, v) for k, v in s2.items()]
    w = csv.writer(open(os.path.join(a.out, 'seeds.csv'), 'w', newline=''))
    for (b, ad), src in sorted(seeds.items()): w.writerow(['fix' if b == 0x3f or ad >= 0x8000 else '%02x' % b, '%04x' % ad, src])
    print('seeds', len(seeds), '(call-site pointers %d, data tables %d)' % (len(s1), len(s2)))
    if a.stats:
        gt = set()
        for l in open(a.stats):
            l = l.strip()
            if l: b, ad = l.split(':'); gt.add((int(b, 16), int(ad, 16)))
        got = set(((b if ad < 0x8000 else 0x3f), ad) for (b, ad) in seeds)
        print('reference %d, found %d, missing %d, extra %d' % (len(gt), len(gt & got), len(gt - got), len(got - gt)))
        open(os.path.join(a.out, 'missing.txt'), 'w').write('\n'.join('%02x:%04x' % x for x in sorted(gt - got)))
        open(os.path.join(a.out, 'extra.txt'), 'w').write('\n'.join('%02x:%04x %s' % (x[0], x[1], seeds[x]) for x in sorted(got - gt)))
if __name__ == '__main__':
    main()
