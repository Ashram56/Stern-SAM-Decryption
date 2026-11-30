#!/usr/bin/env python3
"""Signatures of the common OS routines of banked 6809 pinball ROMs (Williams WPC / WPC-95, Stern Whitestar), so a routine is named
once and found again in every other game.

A signature is the SHA1 of the routine's instruction stream (a call to another fixed-area routine contributes that routine's own shape, one level) with the operands that differ from game to game wildcarded (extended and
direct addresses = variables and routines, call targets); opcodes, immediates, indexed offsets (stack frame layout) and branch
displacements are kept, over the first instructions up to
the first terminator (at most 24). No ROM byte is stored, only the hash, so the database can be public.

  wpc_os_sig.py build ROM LABELS_CSV DB.json [--game NAME]   labels: lines `fix,ADDR,name[,comment]` (fixed area only), as WpcSetup reads
  wpc_os_sig.py match ROM DB.json OUT_LABELS.csv             writes labels.csv for WpcSetup.java / run_wpc_ghidra.sh, lists ambiguities
  wpc_os_sig.py selftest ROM DB.json                         every signature must match its own routine uniquely
Only routines that are unique inside the ROM they are built from are stored; a match is kept only when unique in the target."""
import sys, os, json, hashlib, csv, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wpc_analyze import Rom, load
import capstone
from capstone import m680x
MAXI = 24; MINI = 5
BR = {'bra', 'brn', 'bhi', 'bls', 'bcc', 'bcs', 'bne', 'beq', 'bvc', 'bvs', 'bpl', 'bmi', 'bge', 'blt', 'bgt', 'ble', 'bsr'}

def opcode_len(i):
    # prefix 0x10 / 0x11 + opcode; the rest of i.bytes is the operand. Post-bytes of indexed modes are operands too (wildcarded).
    return 2 if i.bytes[0] in (0x10, 0x11) else 1

def sig_at(R, a, depth=1):
    """(hash, n_instructions) of the fixed-area routine at a, or None when it is too short / not clean."""
    o = R.off(0x3f, a); parts = []
    for i in R.md.disasm(R.d[o:o + 200], a):
        b = bytes(i.bytes); k = opcode_len(i); m = i.mnemonic
        keep = m in BR and m != 'bsr'
        for op in i.operands:   # immediates and indexed (constant offsets, stack frame layout) are stable between games; extended / direct (variables) and call targets are not
            if op.type in (m680x.M680X_OP_IMMEDIATE, m680x.M680X_OP_INDEXED): keep = True
        tail = ''
        if keep: tail = ':' + b[k:].hex()
        elif depth and m in ('jsr', 'jmp') and len(b) == 3 and b[0] in (0xbd, 0x7e) and (b[1] << 8 | b[2]) >= 0x8000:
            c = sig_at(R, b[1] << 8 | b[2], 0); tail = '@' + (c[0][:10] if c else '?')   # a call to another OS routine: that routine's own shape
        parts.append(b[:k].hex() + tail)
        if m in ('rts', 'rti', 'jmp', 'lbra', 'bra') or (m in ('puls', 'pulu') and 'pc' in i.op_str) or len(parts) >= MAXI: break
        if m in ('swi', 'swi2', 'swi3', 'sync', 'cwai', 'reset'): return None
    if len(parts) < MINI: return None
    return hashlib.sha1('|'.join(parts).encode()).hexdigest(), len(parts)

def all_sigs(R):
    d = collections.defaultdict(list)
    for a in range(0x8000, 0x10000):
        s = sig_at(R, a)
        if s: d[s].append(a)
    return d

def read_labels(p):
    out = []
    for l in open(p):
        f = l.rstrip('\n').split(',', 3)
        if len(f) >= 3 and f[0] == 'fix': out.append((int(f[1], 16), f[2]))
    return out

def main():
    cmd = sys.argv[1]
    if cmd == 'build':
        R = Rom(load(sys.argv[2])); game = sys.argv[sys.argv.index('--game') + 1] if '--game' in sys.argv else os.path.basename(sys.argv[2])
        allsig = all_sigs(R); db = {}; skipped = []
        for a, name in read_labels(sys.argv[3]):
            s = sig_at(R, a)
            if not s: skipped.append((name, 'too short or not clean')); continue
            if len(allsig[s]) > 1: skipped.append((name, 'not unique in its own ROM')); continue
            db[s[0]] = {'name': name, 'instructions': s[1], 'game': game}
        json.dump({'maxi': MAXI, 'mini': MINI, 'sigs': db}, open(sys.argv[4], 'w'), indent=1, sort_keys=True)
        print('signatures %d, skipped %d' % (len(db), len(skipped)), skipped)
    elif cmd in ('match', 'selftest'):
        R = Rom(load(sys.argv[2])); db = json.load(open(sys.argv[3]))['sigs']; allsig = all_sigs(R); got = []; amb = []
        for (h, n), addrs in allsig.items():
            if h in db:
                (got if len(addrs) == 1 else amb).append((addrs[0] if len(addrs) == 1 else addrs, db[h]['name']))
        if cmd == 'selftest':
            print('matched uniquely %d of %d, ambiguous %d' % (len(got), len(db), len(amb))); sys.exit(0 if len(got) == len(db) else 1)
        with open(sys.argv[4], 'w', newline='') as f:
            w = csv.writer(f); w.writerow(['space', 'address', 'name', 'comment'])
            for a, name in sorted(got): w.writerow(['fix', '%04x' % a, name, 'OS signature'])
        print('labels written %d, ambiguous %d, not found %d' % (len(got), len(amb), len(db) - len(got) - len(amb)), [x[1] for x in amb])
if __name__ == '__main__':
    main()
