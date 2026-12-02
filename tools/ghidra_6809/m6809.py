"""Minimal Motorola 6809 interpreter for WPC-95 code (own code, no third-party CPU core).
Memory: 0x0000-0x3fff RAM/IO (write 0x3ffc = bank), 0x4000-0x7fff banked ROM window, 0x8000-0xffff fixed ROM.
Calls (JSR/BSR/LBSR) are passed to a hook first; the hook returns True when it handled the call."""
import os
ROM = open(os.environ.get('MMROM', '/tmp/claude-0/mm.rom'), 'rb').read()
BANKREG = 0x3ffc

def rom_off(bank, a):
    if a >= 0x8000:
        return len(ROM) - 0x10000 + a
    return (bank & (len(ROM) // 0x4000 - 1)) * 0x4000 + (a - 0x4000)   # 512 KB image: banks 0x20-0x3f; 1 MB image (1.09c): banks 0x00-0x3f

class CPU:
    C, V, Z, N, I, H, F, E = 1, 2, 4, 8, 16, 32, 64, 128
    def __init__(self, bank=0x3f):
        self.ram = bytearray(0x4000)
        self.bank = bank
        self.a = self.b = 0
        self.x = self.y = self.u = self.s = self.pc = 0
        self.dp = 0
        self.cc = 0x50
        self.call_hook = None
        self.steps = 0

    def rb(self, a):
        a &= 0xffff
        if a < 0x4000:
            if a == BANKREG: return self.bank
            return self.ram[a]
        return ROM[rom_off(self.bank, a)]
    def wb(self, a, v):
        a &= 0xffff; v &= 0xff
        if a < 0x4000:
            self.ram[a] = v
            if a == BANKREG: self.bank = v
    def rw(self, a): return (self.rb(a) << 8) | self.rb(a + 1)
    def ww(self, a, v): self.wb(a, v >> 8); self.wb(a + 1, v)
    def f8(self):
        v = self.rb(self.pc); self.pc = (self.pc + 1) & 0xffff; return v
    def f16(self):
        v = self.rw(self.pc); self.pc = (self.pc + 2) & 0xffff; return v
    @property
    def d(self): return (self.a << 8) | self.b
    @d.setter
    def d(self, v): self.a = (v >> 8) & 0xff; self.b = v & 0xff

    def sf(self, bit, c):
        if c: self.cc |= bit
        else: self.cc &= ~bit & 0xff
    def gf(self, bit): return 1 if self.cc & bit else 0
    def nz8(self, v):
        self.sf(self.N, v & 0x80); self.sf(self.Z, (v & 0xff) == 0)
    def nz16(self, v):
        self.sf(self.N, v & 0x8000); self.sf(self.Z, (v & 0xffff) == 0)

    def push8(self, st, v):
        setattr(self, st, (getattr(self, st) - 1) & 0xffff); self.wb(getattr(self, st), v)
    def push16(self, st, v):
        self.push8(st, v & 0xff); self.push8(st, v >> 8)
    def pull8(self, st):
        v = self.rb(getattr(self, st)); setattr(self, st, (getattr(self, st) + 1) & 0xffff); return v
    def pull16(self, st):
        h = self.pull8(st); return (h << 8) | self.pull8(st)

    @staticmethod
    def sx8(v): return v - 256 if v & 0x80 else v
    @staticmethod
    def sx16(v): return v - 65536 if v & 0x8000 else v

    def idx(self):
        pb = self.f8()
        r = ('x', 'y', 'u', 's')[(pb >> 5) & 3]
        if not pb & 0x80:
            off = pb & 0x1f
            if off & 0x10: off -= 32
            return (getattr(self, r) + off) & 0xffff
        t = pb & 0x0f; ind = pb & 0x10
        R = getattr(self, r)
        if t == 0: ea = R; setattr(self, r, (R + 1) & 0xffff)
        elif t == 1: ea = R; setattr(self, r, (R + 2) & 0xffff)
        elif t == 2: R = (R - 1) & 0xffff; setattr(self, r, R); ea = R
        elif t == 3: R = (R - 2) & 0xffff; setattr(self, r, R); ea = R
        elif t == 4: ea = R
        elif t == 5: ea = R + self.sx8(self.b)
        elif t == 6: ea = R + self.sx8(self.a)
        elif t == 8: ea = R + self.sx8(self.f8())
        elif t == 9: ea = R + self.sx16(self.f16())
        elif t == 11: ea = R + self.sx16(self.d)
        elif t == 12: o = self.sx8(self.f8()); ea = self.pc + o
        elif t == 13: o = self.sx16(self.f16()); ea = self.pc + o
        elif t == 15: ea = self.f16()
        else: raise Exception('bad idx %02x at %04x' % (pb, self.pc))
        ea &= 0xffff
        if ind: ea = self.rw(ea)
        return ea

    def add8(self, a, b, c=0):
        r = a + b + c
        self.sf(self.H, ((a & 15) + (b & 15) + c) > 15)
        self.sf(self.C, r > 255)
        self.sf(self.V, (~(a ^ b) & (a ^ r)) & 0x80)
        r &= 0xff; self.nz8(r); return r
    def sub8(self, a, b, c=0):
        r = a - b - c
        self.sf(self.C, r < 0)
        self.sf(self.V, ((a ^ b) & (a ^ r)) & 0x80)
        r &= 0xff; self.nz8(r); return r
    def add16(self, a, b):
        r = a + b
        self.sf(self.C, r > 0xffff)
        self.sf(self.V, (~(a ^ b) & (a ^ r)) & 0x8000)
        r &= 0xffff; self.nz16(r); return r
    def sub16(self, a, b):
        r = a - b
        self.sf(self.C, r < 0)
        self.sf(self.V, ((a ^ b) & (a ^ r)) & 0x8000)
        r &= 0xffff; self.nz16(r); return r
    def logic(self, r):
        r &= 0xff; self.nz8(r); self.sf(self.V, 0); return r

    def rmw(self, op, v):
        if op == 0x0: r = self.sub8(0, v)
        elif op == 0x3:
            r = (~v) & 0xff; self.nz8(r); self.sf(self.V, 0); self.sf(self.C, 1)
        elif op == 0x4:
            self.sf(self.C, v & 1); r = v >> 1; self.nz8(r)
        elif op == 0x6:
            c = self.gf(self.C); self.sf(self.C, v & 1); r = (v >> 1) | (c << 7); self.nz8(r)
        elif op == 0x7:
            self.sf(self.C, v & 1); r = (v >> 1) | (v & 0x80); self.nz8(r)
        elif op == 0x8:
            self.sf(self.C, v & 0x80); self.sf(self.V, (v ^ (v << 1)) & 0x80); r = (v << 1) & 0xff; self.nz8(r)
        elif op == 0x9:
            c = self.gf(self.C); self.sf(self.C, v & 0x80); self.sf(self.V, (v ^ (v << 1)) & 0x80)
            r = ((v << 1) | c) & 0xff; self.nz8(r)
        elif op == 0xA:
            r = (v - 1) & 0xff; self.nz8(r); self.sf(self.V, v == 0x80)
        elif op == 0xC:
            r = (v + 1) & 0xff; self.nz8(r); self.sf(self.V, v == 0x7f)
        elif op == 0xD:
            r = v; self.nz8(r); self.sf(self.V, 0)
        elif op == 0xF:
            r = 0; self.sf(self.N, 0); self.sf(self.Z, 1); self.sf(self.V, 0); self.sf(self.C, 0)
        else:
            raise Exception('bad rmw %x' % op)
        return r

    def cond(self, c):
        C, Z, N, V = self.gf(1), self.gf(4), self.gf(8), self.gf(2)
        t = [True, False, not (C or Z), C or Z, not C, C, not Z, Z, not V, V, not N, N,
             N == V, N != V, (not Z) and N == V, Z or N != V][c]
        return bool(t)

    def tfr_get(self, r):
        return {0: self.d, 1: self.x, 2: self.y, 3: self.u, 4: self.s, 5: self.pc,
                8: self.a, 9: self.b, 10: self.cc, 11: self.dp}.get(r, 0xffff if r < 8 else 0xff)
    def tfr_set(self, r, v):
        if r == 0: self.d = v
        elif r == 1: self.x = v & 0xffff
        elif r == 2: self.y = v & 0xffff
        elif r == 3: self.u = v & 0xffff
        elif r == 4: self.s = v & 0xffff
        elif r == 5: self.pc = v & 0xffff
        elif r == 8: self.a = v & 0xff
        elif r == 9: self.b = v & 0xff
        elif r == 10: self.cc = v & 0xff
        elif r == 11: self.dp = v & 0xff

    def pshs(self, st, m):
        other = 'u' if st == 's' else 's'
        if m & 0x80: self.push16(st, self.pc)
        if m & 0x40: self.push16(st, getattr(self, other))
        if m & 0x20: self.push16(st, self.y)
        if m & 0x10: self.push16(st, self.x)
        if m & 0x08: self.push8(st, self.dp)
        if m & 0x04: self.push8(st, self.b)
        if m & 0x02: self.push8(st, self.a)
        if m & 0x01: self.push8(st, self.cc)
    def puls(self, st, m):
        other = 'u' if st == 's' else 's'
        if m & 0x01: self.cc = self.pull8(st)
        if m & 0x02: self.a = self.pull8(st)
        if m & 0x04: self.b = self.pull8(st)
        if m & 0x08: self.dp = self.pull8(st)
        if m & 0x10: self.x = self.pull16(st)
        if m & 0x20: self.y = self.pull16(st)
        if m & 0x40: setattr(self, other, self.pull16(st))
        if m & 0x80: self.pc = self.pull16(st)

    def call(self, target, ret):
        if self.call_hook and self.call_hook(self, target, ret):
            return
        self.push16('s', ret); self.pc = target

    def step(self):
        self.steps += 1
        op = self.f8(); page = 0
        if op in (0x10, 0x11):
            page = op; op = self.f8()
        hi = op >> 4; lo = op & 15
        if hi in (0, 6, 7):
            if hi == 0: ea = (self.dp << 8) | self.f8()
            elif hi == 6: ea = self.idx()
            else: ea = self.f16()
            if lo == 0xE: self.pc = ea; return
            if lo in (1, 2, 5, 0xB): raise Exception('bad op %02x' % op)
            v = self.rb(ea); r = self.rmw(lo, v)
            if lo != 0xD: self.wb(ea, r)
            return
        if hi in (4, 5):
            if lo in (1, 2, 5, 0xB, 0xE): raise Exception('bad op %02x' % op)
            r0 = 'a' if hi == 4 else 'b'
            r = self.rmw(lo, getattr(self, r0))
            if lo != 0xD: setattr(self, r0, r)
            return
        if hi == 1:
            if lo in (2, 3): return
            if lo == 6: o = self.sx16(self.f16()); self.pc = (self.pc + o) & 0xffff; return
            if lo == 7:
                o = self.sx16(self.f16()); ret = self.pc; self.call((ret + o) & 0xffff, ret); return
            if lo == 9:
                a = self.a; adj = 0
                if (self.cc & self.H) or (a & 15) > 9: adj |= 6
                if (self.cc & self.C) or a > 0x99 or ((a & 0xf0) > 0x80 and (a & 15) > 9): adj |= 0x60
                r = a + adj; self.sf(self.C, r > 255 or self.cc & self.C); self.a = r & 0xff; self.nz8(self.a); return
            if lo == 0xA: self.cc |= self.f8(); return
            if lo == 0xC: self.cc &= self.f8(); return
            if lo == 0xD:
                self.a = 0xff if self.b & 0x80 else 0; self.nz16(self.d); self.sf(self.V, 0); return
            if lo in (0xE, 0xF):
                pb = self.f8(); r1, r2 = pb >> 4, pb & 15
                v1, v2 = self.tfr_get(r1), self.tfr_get(r2)
                if lo == 0xE: self.tfr_set(r1, v2); self.tfr_set(r2, v1)
                else: self.tfr_set(r2, v1)
                return
            raise Exception('bad op %02x' % op)
        if hi == 2:
            if page == 0x10:
                o = self.sx16(self.f16())
            else:
                o = self.sx8(self.f8())
            if self.cond(lo): self.pc = (self.pc + o) & 0xffff
            return
        if hi == 3:
            if lo <= 3:
                ea = self.idx()
                if lo == 0: self.x = ea; self.sf(self.Z, ea == 0)
                elif lo == 1: self.y = ea; self.sf(self.Z, ea == 0)
                elif lo == 2: self.s = ea
                else: self.u = ea
                return
            if lo == 4: self.pshs('s', self.f8()); return
            if lo == 5: self.puls('s', self.f8()); return
            if lo == 6: self.pshs('u', self.f8()); return
            if lo == 7: self.puls('u', self.f8()); return
            if lo == 9: self.pc = self.pull16('s'); return
            if lo == 0xA: self.x = (self.x + self.b) & 0xffff; return
            if lo == 0xB:
                self.cc = self.pull8('s')
                if self.cc & self.E:
                    self.a = self.pull8('s'); self.b = self.pull8('s'); self.dp = self.pull8('s')
                    self.x = self.pull16('s'); self.y = self.pull16('s'); self.u = self.pull16('s')
                self.pc = self.pull16('s'); return
            if lo == 0xD:
                r = self.a * self.b; self.d = r; self.sf(self.Z, r == 0); self.sf(self.C, r & 0x80); return
            raise Exception('bad op %02x%02x' % (page, op))
        mode = (hi - 8) & 3
        isB = hi >= 0xC
        def ea(width):
            if mode == 0:
                a = self.pc; self.pc = (self.pc + width) & 0xffff; return a
            if mode == 1: return (self.dp << 8) | self.f8()
            if mode == 2: return self.idx()
            return self.f16()
        if lo == 0xD and not isB:
            if mode == 0:
                o = self.sx8(self.f8()); ret = self.pc; self.call((ret + o) & 0xffff, ret); return
            a = ea(2); ret = self.pc; self.call(a, ret); return
        reg = 'b' if isB else 'a'
        if lo in (0, 1, 2, 4, 5, 6, 8, 9, 0xA, 0xB):
            a = ea(1); v = self.rb(a)
            r = getattr(self, reg)
            if lo == 0: setattr(self, reg, self.sub8(r, v))
            elif lo == 1: self.sub8(r, v)
            elif lo == 2: setattr(self, reg, self.sub8(r, v, self.gf(1)))
            elif lo == 4: setattr(self, reg, self.logic(r & v))
            elif lo == 5: self.logic(r & v)
            elif lo == 6: setattr(self, reg, self.logic(v))
            elif lo == 8: setattr(self, reg, self.logic(r ^ v))
            elif lo == 9: setattr(self, reg, self.add8(r, v, self.gf(1)))
            elif lo == 0xA: setattr(self, reg, self.logic(r | v))
            elif lo == 0xB: setattr(self, reg, self.add8(r, v))
            return
        if lo == 7:
            if mode == 0: raise Exception('bad op %02x' % op)
            a = ea(1); v = getattr(self, reg); self.wb(a, v); self.logic(v); return
        if not isB:
            if lo == 3:
                a = ea(2); v = self.rw(a)
                if page == 0x10: self.sub16(self.d, v)
                elif page == 0x11: self.sub16(self.u, v)
                else: self.d = self.sub16(self.d, v)
                return
            if lo == 0xC:
                a = ea(2); v = self.rw(a)
                self.sub16({0: self.x, 0x10: self.y, 0x11: self.s}[page], v); return
            if lo in (0xE, 0xF):
                st = 'y' if page == 0x10 else 'x'
                if page == 0x11: raise Exception('bad op 11%02x' % op)
                if lo == 0xE:
                    a = ea(2); v = self.rw(a); setattr(self, st, v); self.nz16(v); self.sf(self.V, 0)
                else:
                    if mode == 0: raise Exception('bad stx imm')
                    a = ea(2); v = getattr(self, st); self.ww(a, v); self.nz16(v); self.sf(self.V, 0)
                return
        else:
            if lo == 3:
                a = ea(2); v = self.rw(a); self.d = self.add16(self.d, v); return
            if lo == 0xC:
                a = ea(2); v = self.rw(a); self.d = v; self.nz16(v); self.sf(self.V, 0); return
            if lo == 0xD:
                a = ea(2); v = self.d; self.ww(a, v); self.nz16(v); self.sf(self.V, 0); return
            if lo in (0xE, 0xF):
                st = 's' if page == 0x10 else 'u'
                if lo == 0xE:
                    a = ea(2); v = self.rw(a); setattr(self, st, v); self.nz16(v); self.sf(self.V, 0)
                else:
                    a = ea(2); v = getattr(self, st); self.ww(a, v); self.nz16(v); self.sf(self.V, 0)
                return
        raise Exception('bad op %02x%02x at %04x' % (page, op, self.pc))
