#!/usr/bin/env python3
"""Reference DMD detector for a Stern SAM game (knowledge/sam_dmd_detection.md): input = one 128 x 32 picture, levels 0-15 (what the DMD shows after
the hardware mixer); output = the stored images and the strings (font, text, rectangle) that the ROM's drawing routines produced it from.
Stage A  stored images: exact match of the ROM's decoded bitmaps (written dots only) at every position, with a tolerance for overdraw.
Stage B  text: the glyph bitmaps of the 28-31 fonts as sprites, then chained into strings with the ROM's own pen rule (text_draw_str).
Stage C  what is left (lit dots no sprite explains): transitions, wipes, scrolls, clipped sprites, procedural drawing; reported as a mask.
Pure numpy; the dictionary is rebuilt from the ROM (never stored)."""
import numpy as np, collections
import sam_dmd_lib as L


class Sprite:
    __slots__ = ('kind', 'ids', 'w', 'h', 'a', 'm', 'mk', 'anch', 'alts', 'nlit', 'care')

    def __init__(self, kind, a, m, ident):
        """a = bitmap bytes, m = written dots. Low nibble = level, high nibble = mask for the SAM mixer dot = (bg & mask) | (fg & ~mask):
        the masked bits show the other page, so they are not compared; a 0xff byte is a transparent dot of the masked blit (not compared either)."""
        self.kind = kind; self.ids = [ident]; self.h, self.w = a.shape
        self.mk = (a >> 4).astype(np.uint8); self.a = (a & 15).astype(np.uint8); self.m = m
        self.care = (~self.mk) & 15
        ys, xs = np.nonzero(m & (self.a > 0) & (self.mk == 0)); self.nlit = len(ys); a = self.a
        k = min(14, len(ys)); sel = np.linspace(0, len(ys) - 1, k).astype(int) if k else []
        self.anch = [(int(ys[i]), int(xs[i]), int(a[ys[i], xs[i]])) for i in sel]


SPACE = {}
TINY = {}


def build(game, min_lit_image=20, with_glyphs=True):
    """-> (images: list of Sprite (distinct contents), glyphs: list of Sprite)"""
    byhash = {}; images = []
    for i in range(game.cfg['images']):
        w, h, f, fl, a, m, off = game.image(i)
        a2 = np.where(m, a, 0).astype(np.uint8)
        key = (a2.shape, L.sha(a2), L.sha(m))
        if key in byhash: byhash[key].ids.append(i); continue
        s = Sprite('image', a2, m, i)
        if s.nlit >= min_lit_image: images.append(s); byhash[key] = s
    glyphs = []; gh = {}
    SPACE.clear(); TINY.clear()
    for f in game.fonts():
        g = f['glyphs'].get(32)
        if g: SPACE[f['font']] = (g[0][0], g[1], f['spacing'])
    if with_glyphs:
        for f in game.fonts():
            for ch, (bm, xo, yo, off, rec) in f['glyphs'].items():
                w, h, fmt, fl, a, m = bm
                mm = m & (a != 0xff) if f['masked'] else m
                a2 = np.where(mm, a, 0).astype(np.uint8)
                if not ((a2 & 15) > 0).any(): continue                # blank glyph (space)            # blank glyph (space)
                key = (a2.shape, L.sha(a2), L.sha(mm))
                alt = (f['font'], ch, xo, yo, f['spacing'])
                if key in gh: gh[key].alts.append(alt); continue
                s = Sprite('glyph', a2, mm, key); s.alts = [alt]; gh[key] = s; glyphs.append(s)
                if s.nlit < 3: TINY.setdefault(f['font'], []).append(s)
        # an image whose dots are a glyph bitmap is found as a glyph (the font bitmaps are also directory images in some games)
        images = [im for im in images if (im.a.shape, L.sha(im.a | (im.mk << 4)), L.sha(im.m)) not in gh]
    return images, glyphs


def find(frame, s, tol=0.97, minvote=0.7, overhang=True):
    """positions (x, y, score) where sprite s is in frame, score = share of its written dots (visible part) equal. With overhang the sprite may be
    clipped by the screen edges (a sprite sliding in or out): at least 25 % of its width / height and 12 lit dots must be visible."""
    H, W = frame.shape
    if not s.anch: return []
    mx = min(s.w - max(2, s.w // 4), s.w) if overhang and s.w >= 12 else 0
    my = min(s.h - max(2, s.h // 4), s.h) if overhang and s.h >= 12 else 0
    if s.w > W + 2 * mx or s.h > H + 2 * my: return []
    P = np.full((H + 2 * my, W + 2 * mx), 255, np.uint8); P[my:my + H, mx:mx + W] = frame
    ny, nx = P.shape[0] - s.h + 1, P.shape[1] - s.w + 1
    if ny <= 0 or nx <= 0: return []
    votes = np.zeros((ny, nx), np.int16); ins = np.zeros((ny, nx), np.int16)
    for ay, ax, v in s.anch:
        reg = P[ay:ay + ny, ax:ax + nx]
        votes += (reg == v); ins += (reg != 255)
    ys, xs = np.nonzero((ins >= min(4, len(s.anch))) & (votes >= np.ceil(minvote * ins)))
    out = []
    nw = int(s.m.sum())
    for y, x in zip(ys, xs):
        sub = P[y:y + s.h, x:x + s.w]
        vis = s.m & (sub != 255)
        nv = int(vis.sum())
        if nv < 0.2 * nw: continue
        if nv < nw and (vis & (s.a > 0) & (s.mk == 0)).sum() < 20: continue
        sc = float((((sub ^ s.a) & s.care) == 0)[vis].sum()) / nv
        if sc >= tol: out.append((int(x) - mx, int(y) - my, sc))
    return out


def detect(frame, images, glyphs, tol=0.97, min_glyph_lit=3):
    """-> dict(images=[(ids, x, y, w, h)], strings=[(font, text, x, y, w, h)], explained=bool mask, unexplained=int lit dots left)"""
    lit = frame > 0
    expl = np.zeros_like(lit)
    img_hits = []
    cand = []
    for s in images:
        for x, y, sc in find(frame, s, tol): cand.append((s.nlit, s, x, y))
    cand.sort(key=lambda t: -t[0])
    for n, s, x, y in cand:                      # biggest first; keep a hit that explains new lit dots
        reg = (s.a > 0) & s.m & (s.mk == 0)
        cx0, cy0, cx1, cy1 = max(x, 0), max(y, 0), min(x + s.w, 128), min(y + s.h, 32)
        r = reg[cy0 - y:cy1 - y, cx0 - x:cx1 - x]
        new = (r & ~expl[cy0:cy1, cx0:cx1]).sum()
        if new >= max(3, 0.3 * r.sum()):
            expl[cy0:cy1, cx0:cx1] |= r; img_hits.append((s.ids, x, y, s.w, s.h, s))
    # B: glyph hits (box-exact on the written dots), best first, then chained
    gh = []
    for s in glyphs:
        if s.nlit < min_glyph_lit: continue
        for x, y, sc in find(frame, s, 1.0, overhang=False): gh.append((s.nlit, s, x, y))
    gh.sort(key=lambda t: -t[0])
    taken = np.zeros_like(lit); gl = []
    for n, s, x, y in gh:
        gl.append((s, x, y))
    add_tiny(frame, gl)
    strings, regs = chain(gl, lit.shape)
    expl |= regs
    un = int((lit & ~expl).sum())
    return dict(images=img_hits, strings=strings, explained=expl, unexplained=un, lit=int(lit.sum()))


def add_tiny(frame, gl):
    """punctuation and other glyphs of 1-2 dots (. , ' : -) cannot be searched alone (they match everywhere): they are only looked for at the
    place the pen rule predicts after a glyph already found, and then the next one after it"""
    seen = {(id(s), x, y) for s, x, y in gl}
    i = 0
    while i < len(gl):
        s, x, y = gl[i]; i += 1
        for alt in s.alts:
            pen = (x - alt[2]) + s.w + alt[4] + alt[2]; base = y + s.h - alt[3] - 1
            for t in TINY.get(alt[0], ()):
                for ta in t.alts:
                    if ta[0] != alt[0]: continue
                    tx = pen + ta[2]; ty = base - t.h + ta[3] + 1
                    if tx < 0 or ty < 0 or tx + t.w > frame.shape[1] or ty + t.h > frame.shape[0]: continue
                    sub = frame[ty:ty + t.h, tx:tx + t.w]
                    if (((sub ^ t.a) & t.care) == 0)[t.m].all() and (id(t), tx, ty) not in seen:
                        seen.add((id(t), tx, ty)); gl.append((t, tx, ty))


def chain(gl, shape=(32, 128)):
    """glyph hits -> strings with the ROM's pen rule (text_draw_str): next glyph x = pen + xoff, pen += width + spacing + xoff, same baseline
    (y + h - yoff - 1), one font. A bitmap shared by several fonts / characters is resolved by the longest consistent chain; identical bitmaps
    inside a font (O / 0, I / l) by the neighbours (digits next to digits). Returns (font, text, x, y, w, h)."""
    n = len(gl); used = [False] * n; out = []
    def nxt_hits(i, alt, pen, base):
        res = []
        for j in range(n):
            if used[j] or j == i: continue
            s2, x2, y2 = gl[j]
            for a2 in s2.alts:
                if a2[0] == alt[0] and x2 == pen + a2[2] and y2 + s2.h - a2[3] - 1 == base: res.append((j, a2))
        return res
    # starts: hits sorted by baseline then x; try every font alternative of the start, keep the longest chain
    cands = []
    for i, (s, x, y) in enumerate(gl):
        if s.nlit < 3: continue
        for alt in s.alts:
            base = y + s.h - alt[3] - 1
            chain_ = [(i, alt)]; seen = {i}; pen = (x - alt[2]) + s.w + alt[4] + alt[2]
            while True:
                nh = [h for h in nxt_hits(i, alt, pen, base) if h[0] not in seen]
                gap = None
                if not nh and alt[0] in SPACE:                      # a space: the pen advances, nothing is drawn
                    sw, sxo, ssp = SPACE[alt[0]]
                    nh = [h for h in nxt_hits(i, alt, pen + sw + ssp + sxo, base) if h[0] not in seen]
                    gap = pen + sw + ssp + sxo
                if not nh: break
                j, a2 = nh[0]
                chain_.append((j, a2 if gap is None else (a2[0], ord(' ') * 0 + a2[1], a2[2], a2[3], a2[4], True))); seen.add(j)
                pen = (gl[j][1] - a2[2]) + gl[j][0].w + a2[4] + a2[2]
            cands.append((sum(gl[j][0].nlit for j, _ in chain_), -base, chain_))
    cands.sort(key=lambda c: -c[0])
    occ = np.zeros(shape, bool)
    for ln, _, ch_ in cands:
        if any(used[j] for j, _ in ch_): continue
        # chain must not start inside another chain: require the first hit not to be preceded by a free hit at the predicted pen (longest-first handles it)
        if len(ch_) == 1 and gl[ch_[0][0]][0].nlit < 3: continue
        text = []
        for j, a2 in ch_: text.append((' ' if len(a2) > 5 else '') + chr(a2[1]))
        txt = ''.join(text)
        core = txt.replace(' ', '')
        if len(core) >= 3 and sum(c in '"_.,\'-:!`' for c in core) > 0.5 * len(core): continue     # pattern of tiny glyph hits, not text
        if len(core) >= 4 and len(set(core)) == 1 and gl[ch_[0][0]][0].nlit < 6: continue
        reg = np.zeros(shape, bool)
        for j, _ in ch_:
            s_, x_, y_ = gl[j]
            reg[y_:y_ + s_.h, x_:x_ + s_.w] |= (s_.a > 0) & s_.m & (s_.mk == 0)
        if (reg & occ).sum() > 0.3 * reg.sum(): continue          # overlaps a longer chain already kept (a masked glyph inside a bigger letter)
        occ |= reg
        for j, _ in ch_: used[j] = True
        txt = resolve(txt)
        xs = [gl[j][1] for j, _ in ch_]; ys = [gl[j][2] for j, _ in ch_]
        x1 = max(gl[j][1] + gl[j][0].w for j, _ in ch_); y1 = max(gl[j][2] + gl[j][0].h for j, _ in ch_)
        out.append((ch_[0][1][0], txt, min(xs), min(ys), x1 - min(xs), y1 - min(ys)))
    return out, occ


def resolve(txt):
    """O / 0 look-alikes (same bitmap in a font): look at the nearest unambiguous characters on both sides (skipping spaces , .):
    digits around -> 0, letters around -> O, none -> 0"""
    r = list(txt); skip = ' ,.'
    for k, c in enumerate(r):
        if c not in 'O0': continue
        votes = []
        for step in (-1, 1):
            j = k + step
            while 0 <= j < len(r) and (r[j] in skip or r[j] in 'O0'): j += step
            if 0 <= j < len(r): votes.append(r[j])
        dig = sum(v.isdigit() for v in votes); let = sum(v.isalpha() for v in votes)
        r[k] = 'O' if let > dig else '0'
    return ''.join(r)
