#!/usr/bin/env python3
"""Memory layout of a SAM image (game flash or CPU boot EPROM), read from its own reset code.
usage: layout.py IMAGE OUT.txt [FLASH_BASE_HEX]     (game flash 4000000, boot EPROM 2000000)
The reset code copies image 0..A to SRAM, clears A..B, copies file G (size S) to 0x01000000: literals A,B,B,C,G,0x01000000,S before the word 0x01000000.
The code ends are measured: last return of the part where half of the words carry the AL condition, plus the literals it reads."""
import struct, sys
d = open(sys.argv[1], 'rb').read(); base = int(sys.argv[3], 16) if len(sys.argv) > 3 else 0x04000000
L = next(o for o in range(0x150, 0x240, 4) if struct.unpack_from('<I', d, o)[0] == 0x01000000)
A, B = struct.unpack_from('<II', d, L - 20); G = struct.unpack_from('<I', d, L - 4)[0]; S = struct.unpack_from('<I', d, L + 4)[0]
def code_end(lo, n):
    w = struct.unpack_from('<%dI' % (n // 4), d, lo); W = 64; i = 0; last = 0
    while i + W <= len(w):
        if sum(x >> 28 == 14 for x in w[i:i + W]) * 2 >= W: last = i + W
        i += 16
    def ret(x): return x in (0xE1A0F00E, 0xE12FFF1E) or (x & 0xFE108000) == 0xE8108000 or (x >> 24) == 0xEA and 0
    r = next(k for k in range(min(last + 64, len(w) - 1), 0, -1) if ret(w[k]))
    end = r
    for k in range(max(0, r - 1000), r + 1):
        if (w[k] & 0x0F7F0000) == 0x051F0000 and w[k] >> 28 != 15:
            t = k + 2 + (w[k] & 0xFFF) // 4 * (1 if w[k] & 0x800000 else -1); end = max(end, t) if t < r + 260 else end
    return 4 * (end + 1)
O, V = code_end(0, A), code_end(G, S)
v = dict(OSVAR=O, OSCOPY=A, RAMEND=B, GAMEFILE=G, GAMESIZE=S, GAMEVAR=0x01000000 + V, FLASH=base)
open(sys.argv[2], 'w').write(''.join('%s %x\n' % kv for kv in v.items())); print({k: hex(x) for k, x in v.items()})
