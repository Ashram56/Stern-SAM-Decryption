"""Synthetic checks of tools/ghidra_6809/wpc_analyze.py and wpc_os_sig.py (no ROM needed)."""
import os, sys, unittest, tempfile, importlib.util
T = os.path.join(os.path.dirname(__file__), '..', 'tools', 'ghidra_6809')
try:
    import capstone  # noqa
except ImportError:
    capstone = None

sys.path.insert(0, T)

def mod(name):
    import importlib
    m = importlib.import_module(name)
    return {k: getattr(m, k) for k in dir(m)}

def synth():
    d = bytearray(b'\xff' * 0x80000); fx = 0x80000 - 0x8000
    def put(a, bs): d[fx + a - 0x8000:fx + a - 0x8000 + len(bs)] = bytes(bs)
    # wrapper 0x8100: 1 inline byte (pshs x; ldx 2,s; lda ,x+; stx 2,s; puls x,pc)
    put(0x8100, [0x34, 0x10, 0xae, 0x62, 0xa6, 0x80, 0xaf, 0x62, 0x35, 0x90])
    # far call 0x8200: 3 inline bytes (addr16, bank)
    put(0x8200, [0x34, 0x10, 0xae, 0x62, 0xec, 0x81, 0xe6, 0x80, 0xaf, 0x62, 0x35, 0x90])
    # callers in the fixed area and a target function in bank 0x20 at 0x4010 (rts after 3 instructions)
    code = []
    for k in range(4): code += [0xbd, 0x82, 0x00, 0x40, 0x10, 0x20, 0xbd, 0x81, 0x00, 0x05]
    put(0x9000, code + [0x39])
    d[0x10:0x16] = bytes([0x86, 0x01, 0xc6, 0x02, 0x4f, 0x39])
    return bytes(d)

@unittest.skipIf(capstone is None, 'capstone missing')
class WpcTools(unittest.TestCase):
    def test_wrappers_and_pointer_slots(self):
        a = mod('wpc_analyze'); R = a["Rom"](synth()); wr = a['inline_wrappers'](R)
        self.assertEqual(wr[0x8100][0], 1); self.assertEqual(wr[0x8200][0], 3)
        sites = a['call_sites'](R, wr); slots, seeds = a['pointer_slots'](R, wr, sites)
        self.assertIn((0x8200, 0), slots); self.assertNotIn((0x8100, 0), slots)
        self.assertIn((0x20, 0x4010), seeds)

    def test_os_signature_ignores_operands(self):
        s = mod('wpc_os_sig'); d1 = bytearray(synth()); d2 = bytearray(synth()); fx = 0x80000 - 0x8000
        body = [0x96, 0x10, 0x97, 0x11, 0xb6, 0x12, 0x34, 0xb7, 0x12, 0x35, 0x86, 0x05, 0x39]
        for d, v in ((d1, 0x10), (d2, 0x20)):
            b = list(body); b[1] = v; b[3] = v + 1; d[fx + 0x1000:fx + 0x1000 + len(b)] = bytes(b)
        R1, R2 = s['Rom'](bytes(d1)), s['Rom'](bytes(d2))
        self.assertEqual(s['sig_at'](R1, 0x9000), s['sig_at'](R2, 0x9000))

if __name__ == '__main__': unittest.main()
