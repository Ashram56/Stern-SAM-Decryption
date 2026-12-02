"""Replay check of inline-argument lengths (label: replay). For each wrapper of rom_data/<ver>/inline_calls.csv, run the wrapper's own 6809 code
on tools/ghidra_6809/m6809.py with a fake caller (return address R in a ROM bank), every nested call stubbed, and report how far the return address advanced
when the code leaves the fixed area. usage: MMROM=... python3 tools/inline_len_replay.py [csv]"""
import csv, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import m6809
R = 0x4100
LENS = {}   # target -> inline length of nested wrappers (so a skipped nested call also skips its inline bytes)
FIXED = {0x8a05: 3, 0x8a2a: 3, 0x8a3f: 3}
def run(target, a=0x12, b=0x34, x=0x4200, y=0x4300, u=0x4400):
    c = m6809.CPU(0x3a); c.s = 0x3000
    c.a, c.b, c.x, c.y, c.u = a, b, x, y, u
    def hook(cpu, t, r):
        n = FIXED.get(t, LENS.get(t, 0))
        if n < 0: n = 0
        cpu.pc = r + n; return True            # nested call skipped, its inline bytes skipped with it
    c.call_hook = hook
    c.push16('s', R); c.pc = target
    for _ in range(400):
        try: c.step()
        except Exception as e: return None, 'exc ' + str(e)[:30]
        if c.pc < 0x8000 and c.pc != 0: return c.pc - R, ''
    return None, 'steps'
if __name__ == '__main__':
    path = sys.argv[1] if len(sys.argv) > 1 else 'rom_data/v109c/inline_calls.csv'
    rows = list(csv.DictReader(open(path)))
    for r in rows:
        if r['inline_bytes'].isdigit(): LENS[int(r['target'], 16)] = int(r['inline_bytes'])
    for r in rows:
        if not r['inline_bytes'].isdigit(): print(r['target'], r['inline_bytes'], 'control leaves (far jump): not measured'); continue
        t = int(r['target'], 16); n, why = run(t)
        flag = '' if n == int(r['inline_bytes']) else ('DIFF' if n is not None else '??')
        print(r['target'], r['inline_bytes'], n, why, flag)
