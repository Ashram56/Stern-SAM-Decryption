"""Test vectors for every 6809 instruction (random registers, flags and memory), results from ../m6809.py. usage: semantics_vectors.py OUT [cases_per_opcode]
line: hex bytes | a b x y u s dp cc | expected a b x y u s dp cc pc | addr:val ... (memory written). Instruction at 1000, memory m[i] = (i*167 + i/256*59 + 13) & 255."""
import os, random, sys, tempfile
N = int(sys.argv[2]) if len(sys.argv) > 2 else 40
f = tempfile.NamedTemporaryFile(delete=False); f.write(bytes(0x100000)); f.close(); os.environ['MMROM'] = f.name
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')); import m6809
M = bytes((i * 167 + (i >> 8) * 59 + 13) & 255 for i in range(65536)); R = random.Random(6809)
class T(m6809.CPU):
    def rb(self, a): a &= 0xffff; return self.w.get(a, self.code.get(a, M[a]))
    def wb(self, a, v): self.w[a & 0xffff] = v & 0xff
skip = {(0, o) for o in (0x3c, 0x3f, 0x13)} | {(0x10, 0x3f), (0x11, 0x3f)}
IDX = [p for p in range(256) if p < 128 or ((p & 15) in (0, 1, 2, 3, 4, 5, 6, 8, 9, 11, 12, 13) and not ((p & 31) in (16, 18))) or p == 0x9f]
n = 0
with open(sys.argv[1], 'w') as out:
    for page in (0, 0x10, 0x11):
        for op in range(256):
            if (page, op) in skip or (page == 0 and op in (0x10, 0x11)): continue
            if page == 0x10 and not (0x21 <= op <= 0x2f or op in (0x83, 0x93, 0xa3, 0xb3, 0x8c, 0x9c, 0xac, 0xbc, 0x8e, 0x9e, 0xae, 0xbe, 0x9f, 0xaf, 0xbf, 0xce, 0xde, 0xee, 0xfe, 0xdf, 0xef, 0xff)): continue
            if page == 0x11 and op not in (0x83, 0x93, 0xa3, 0xb3, 0x8c, 0x9c, 0xac, 0xbc): continue
            hi, lo = op >> 4, op & 15
            if (op in (0x14, 0x15, 0x18, 0x1b, 0x38, 0x3e, 0x87, 0x8f, 0xc7, 0xcd, 0xcf)) or (hi in (0, 4, 5, 6, 7) and lo in (1, 2, 5, 11)) or op in (0x4e, 0x5e): continue
            k = N * 8 if (hi in (6, 10, 14) or op in (0x30, 0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37, 0x19, 0x1e, 0x1f)) else N
            for _ in range(k):
                c = T(); c.w = {}; b = ([page] if page else []) + [op]
                post = [R.randrange(256) for _ in range(3)]
                if hi in (6, 10, 14) or op in (0x30, 0x31, 0x32, 0x33): post[0] = R.choice(IDX)
                if op in (0x1e, 0x1f):   # same-size pairs, no PC
                    g = R.choice(((0, 1, 2, 3, 4), (8, 9, 10, 11))); post[0] = R.choice(g) << 4 | R.choice(g)
                if R.random() < .3: post[1] = 0
                b += post; c.code = {0x1000 + i: v for i, v in enumerate(b)}
                e8 = lambda: R.choice((0, 1, 0x7f, 0x80, 0xff, R.randrange(256), R.randrange(256), R.randrange(256)))
                c.a, c.b, c.dp, c.cc = e8(), e8(), R.randrange(0x20, 0x40), R.randrange(256)
                if R.random() < .2: c.a = post[0]
                if R.random() < .2: c.b = post[0]
                for r in 'xyus': setattr(c, r, R.choice((R.randrange(0x2000, 0xf000), R.randrange(65536), post[0] << 8 | post[1])) if r in 'xy' else R.randrange(0x2000, 0xf000))
                c.pc = 0x1000; pre = '%02x %02x %04x %04x %04x %04x %02x %02x' % (c.a, c.b, c.x, c.y, c.u, c.s, c.dp, c.cc)
                try: c.step()
                except Exception as e: raise SystemExit('%02x%02x %s' % (page, op, e))
                if any(0xff8 <= a < 0x1010 for a in c.w): continue
                out.write('%s|%s|%02x %02x %04x %04x %04x %04x %02x %02x %04x|%s\n' % (''.join('%02x' % v for v in b), pre, c.a, c.b, c.x, c.y, c.u, c.s, c.dp, c.cc, c.pc, ' '.join('%04x:%02x' % q for q in sorted(c.w.items())))); n += 1
print(n, 'vectors')
