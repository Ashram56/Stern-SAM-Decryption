#!/usr/bin/env python3
"""Synthetic self-test of the detector on any SAM game (no replay needed): composes pictures with the ROM's own bitmaps and its text model
(an image of the directory + strings in several fonts, as the draw routines would place them), then checks that the detector returns the image
content and the strings. Tag: code (the model is the decoded drawing routine), not a replay. Usage: sam_dmd_selftest.py GAME ROM [n]"""
import sys, random, numpy as np
import sam_dmd_lib as L, sam_dmd_detect as D
game, rom = sys.argv[1:3]; n = int(sys.argv[3]) if len(sys.argv) > 3 else 40
G = L.Game(game, rom); fonts = G.fonts(); images, glyphs = D.build(G)
rnd = random.Random(1)
cand_img = [s for s in images if 17 <= s.w <= 127 and 8 <= s.h <= 31 and s.nlit >= 40 and s.ids[0] < G.cfg['images'] and not (s.mk > 0).any()]
good_fonts = [f for f in fonts if f['height'] >= 7 and 0x41 in f['glyphs'] and 0x30 in f['glyphs']]
words = ['SCORE', 'BALL 2', 'JACKPOT', '1,234,560', 'SHOOT AGAIN', 'EXTRA BALL', 'MODE 3', '25,000,000']
img_ok = txt_ok = img_n = txt_n = 0; un = lit = 0
for _ in range(n * 4):
    if txt_n >= n: break
    pg = np.zeros((32, 128), np.uint8)
    s = rnd.choice(cand_img); x = rnd.randint(0, 128 - s.w); y = rnd.randint(0, 32 - s.h)
    w = np.where(s.m, s.a, 0)
    # draw the image first, then the text on a cleared band elsewhere (as a score over a background)
    pg[y:y + s.h, x:x + s.w] = w
    f = rnd.choice(good_fonts); t = rnd.choice([w_ for w_ in words if all(ord(c) in f['glyphs'] for c in w_)] or ['SCORE'])
    if not all(ord(c) in f['glyphs'] for c in t): continue
    ty = rnd.choice([yy for yy in (12, 20, 28, 31) if yy - f['height'] >= 0] or [31])
    tp = np.zeros((32, 128), np.uint8); L.render_text(fonts, f['font'], t, 64, ty, 2, tp)
    ys_, xs_ = np.nonzero(tp)
    if len(ys_) and ((ys_ >= y - 1) & (ys_ < y + s.h + 1) & (xs_ >= x - 1) & (xs_ < x + s.w + 1)).any(): continue
    pg = np.where(tp > 0, tp, pg).astype(np.uint8)
    r = D.detect(pg, images, glyphs)
    img_n += 1; img_ok += any(s.ids[0] in h[0] or L.sha(h[5].a) == L.sha(s.a) for h in r['images'])
    norm = lambda z: ''.join(c for c in z if c.isalnum())
    txt_n += 1; txt_ok += norm(t) in ' '.join(norm(q[1]) for q in r['strings']).replace(' ', '')
    if norm(t) not in ' '.join(norm(q[1]) for q in r['strings']).replace(' ', ''): print('MISS', f['font'], t, [q[1] for q in r['strings']])
    lit += r['lit']; un += r['unexplained']
print('%s: image found %d/%d, text read %d/%d, unexplained %.1f %% of lit dots' % (game, img_ok, img_n, txt_ok, txt_n, 100.0 * un / max(1, lit)))
