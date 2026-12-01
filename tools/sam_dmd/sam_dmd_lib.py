#!/usr/bin/env python3
"""Common reader of the DMD data of a Stern SAM ROM (AT91 ARM7, 128 x 32 dots, 4 bits per dot): image directory, image decoders,
font table, glyphs, and a re-implementation of the ROM's text routine, for the dictionary and the detector (knowledge/sam_dmd_detection.md).

Everything here is read from the ROM's data with the layouts decoded from each game's decompile (tag: code). The ROM is never committed.
Layout common to the three SAM games decoded so far (Iron Man, Spider-Man VE, Star Trek LE): the font table (N x 0x14 bytes) is immediately
followed by the image directory (u32 entries = flash bank << 24 | offset in the bank; bank size 0x800000).
  font entry  +0 ranges ptr (pairs min,max, ends at min = 0), +4 glyph table ptr, +8 u16 height, +10 s16 spacing, +12 u32 masked, +16 u32 flash bank
  glyph record: 12 bytes (u32 bitmap, s32 xoff, s32 yoff) in Iron Man and Spider-Man; 8 bytes (u32, s16, s16) in Star Trek
  image header: +0 u32, +4 u32 (flags), +8 u16 width, +10 u16 height, +12 u8 format, data from +13.
Drawing a string (text_draw_str; IM 0x250b0, SM 0x2386c, ST 0x22f88): x' = x + xoff, y' = (y - bitmap height) + yoff + 1,
advance = bitmap width + spacing + xoff; alignment: flags bit 1 = centred (x - width/2), bit 2 = right (x + 1 - width), else left."""
import struct, hashlib
import numpy as np

BANK = 0x800000
GAMES = {
    # name: font table, font count, glyph record size, image directory, image count (the directory follows the font table), ROM file
    'iron_man': dict(font_table=0x125190, fonts=30, glyph_rec=12, image_dir=0x1253e8, images=0x1d95,
                     text_draw_str=0x250b0, bitmap_draw=0x276ac, bitmap_draw_masked=0x27758, rom='IM21860V.BIN'),
    'spider_man_ve': dict(font_table=0x12805c, fonts=28, glyph_rec=12, image_dir=0x12828c, images=5795,
                          text_draw_str=0x2386c, bitmap_draw=0x25a84, bitmap_draw_masked=None, rom='SPD101VE.BIN'),
    'star_trek_le': dict(font_table=0x1293d0, fonts=31, glyph_rec=8, image_dir=0x12963c, images=0x21ac,
                         text_draw_str=0x22f88, bitmap_draw=0x2519c, bitmap_draw_masked=None, rom='st_161h.bin'),
    'transformers_pro': dict(font_table=0x123478, fonts=27, glyph_rec=8, image_dir=0x123694, images=10212,
                             text_draw_str=0x21878, bitmap_draw=0x23d28, bitmap_draw_masked=None, rom='tf_180.bin'),
}


def u32(d, o): return struct.unpack_from('<I', d, o)[0]


def fileoff(entry): return (entry >> 24) * BANK + (entry & 0xffffff)


def decode_bitmap(d, o):
    """decode the bitmap whose header is at file offset o -> (w, h, fmt, flags, px[h][w] uint8, written[h][w] bool) or None.
    Formats (loaders read in each game's decompile): 0 raw; 7 RLE; 1 RLE column-major; 12 packed nibbles low first;
    9 signed RLE (skip = not written); 3 signed RLE column-major."""
    w, h, f = struct.unpack_from('<HHB', d, o + 8)
    flags = u32(d, o + 4)
    n = w * h
    wr = None
    if f == 0:
        out = bytearray(d[o + 13:o + 13 + n])
    elif f in (1, 7):
        out = bytearray(); p = o + 13
        while True:
            c = d[p]; p += 1
            if c == 0: break
            k, t = c >> 2, c & 3
            if t == 0: out += d[p:p + k]; p += k
            elif t == 1: out += bytes(k)
            elif t == 2: out += bytes([15]) * k
            else: out += bytes([d[p]]) * k; p += 1
    elif f in (3, 9):
        out = bytearray(); wr = bytearray(); p = o + 13
        while True:
            c = d[p]; p += 1
            if c == 0: break
            if c >= 128: out += bytes(256 - c); wr += bytes(256 - c)
            else: out += d[p:p + c]; wr += b'\x01' * c; p += c
    elif f == 12:
        out = bytearray()
        for b in d[o + 13:o + 13 + (n + 1) // 2]: out += bytes([b & 15, b >> 4])
        out = out[:n]
    else:
        return None
    if len(out) != n: return None
    a = np.frombuffer(bytes(out), np.uint8)
    m = np.ones(n, bool) if wr is None else np.frombuffer(bytes(wr), np.uint8).astype(bool)
    if f in (1, 7, 3, 9) and f in (1, 3):      # column-major streams
        a = a.reshape(w, h).T.copy(); m = m.reshape(w, h).T.copy()
    else:
        a = a.reshape(h, w); m = m.reshape(h, w)
    return w, h, f, flags, a, m


class Game:
    def __init__(self, name, rom_path):
        self.name = name; self.cfg = GAMES[name]
        self.d = open(rom_path, 'rb').read()
        self._img = {}; self._fonts = None

    def image(self, i):
        if i not in self._img:
            e = u32(self.d, self.cfg['image_dir'] + 4 * i)
            self._img[i] = decode_bitmap(self.d, fileoff(e)) + (fileoff(e),)
        return self._img[i]

    def fonts(self):
        """list of dicts: height, spacing, masked, bank, ranges, glyphs {char: (bitmap tuple, xoff, yoff)}"""
        if self._fonts is not None: return self._fonts
        d, c = self.d, self.cfg; out = []
        for i in range(c['fonts']):
            e = c['font_table'] + 20 * i
            rp, gp, h, sp, mk, bank = struct.unpack_from('<IIHhII', d, e)
            base = bank * BANK
            rng = []; p = base + rp
            while d[p]: rng.append((d[p], d[p + 1])); p += 2
            chars = [ch for a, b in rng for ch in range(a, b + 1)]
            gl = {}
            for k, ch in enumerate(chars):
                if c['glyph_rec'] == 12: u, xo, yo = struct.unpack_from('<Iii', d, base + gp + 12 * k)
                else: u, xo, yo = struct.unpack_from('<Ihh', d, base + gp + 8 * k)
                bm = decode_bitmap(d, fileoff(u))
                gl[ch] = (bm, xo, yo, fileoff(u), base + gp + c['glyph_rec'] * k)
            out.append(dict(font=i, entry=e, height=h, spacing=sp, masked=int(mk != 0), bank=bank, ranges=rng, glyphs=gl))
        self._fonts = out
        return out


def blit(page, bm, x, y, key=None):
    """draw a decoded bitmap on a page (uint8 [32][128]) clipped; key = transparent byte value (0xff for masked fonts); returns drawn rect"""
    w, h, f, fl, a, m = bm[:6]
    x0, y0 = max(x, 0), max(y, 0); x1, y1 = min(x + w, 128), min(y + h, 32)
    if x0 >= x1 or y0 >= y1: return None
    sub = a[y0 - y:y1 - y, x0 - x:x1 - x]; sm = m[y0 - y:y1 - y, x0 - x:x1 - x]
    sel = sm if key is None else (sm & (sub != key))
    page[y0:y1, x0:x1][sel] = sub[sel]
    return (x0, y0, x1, y1)


def text_layout(font, s, x, y, flags):
    """glyph placements (char, x, y) of text_draw_str: x/y of the pen at the baseline, flags bit 1 centre, bit 2 right"""
    gl = font['glyphs']; sp = font['spacing']
    def width(sx):
        cur = sx; lo = hi = sx
        for ch in s:
            g = gl.get(ord(ch))
            if g is None: continue
            bm, xo, yo = g[0], g[1], g[2]
            lo = min(lo, cur + xo); hi = max(hi, cur + xo + bm[0]); cur += bm[0] + sp + xo
        return max(hi, cur) - lo
    if flags & 2: x = x - width(x) // 2
    elif flags & 4: x = x + 1 - width(x)
    out = []; cur = x
    for ch in s:
        g = gl.get(ord(ch))
        if g is None: continue
        bm, xo, yo = g[0], g[1], g[2]
        out.append((ch, cur + xo, (y - bm[1]) + yo + 1, g))
        cur += bm[0] + sp + xo
    return out


def render_text(game_fonts, font, s, x, y, flags, page=None):
    if page is None: page = np.zeros((32, 128), np.uint8)
    f = game_fonts[font]
    for ch, gx, gy, g in text_layout(f, s, x, y, flags):
        blit(page, g[0], gx, gy, 0xff if f['masked'] else None)
    return page


def sha(a): return hashlib.sha1(np.ascontiguousarray(a).tobytes()).hexdigest()[:16]
