#!/usr/bin/env python3
"""Evaluate the reference detector on the frames and the draw log of a game's replay (the ROM's own drawing code run in Unicorn: replay, not a capture).
Usage: sam_dmd_eval.py GAME ROM REPO_DIR [max_frames_per_effect] [out.csv]
Per frame: lit dots, dots left unexplained, strings read. Against the log (draws.csv): of the text calls whose pixels are still visible in the frame
(re-rendered by sam_dmd_lib.render_text and compared), how many are read back as the same string at the same place; of the logged image draws that
are still visible, how many are found as the same bitmap content at the same place."""
import sys, os, csv, glob, numpy as np
import sam_dmd_lib as L, sam_dmd_detect as D

game, rom, repo = sys.argv[1:4]
maxf = int(sys.argv[4]) if len(sys.argv) > 4 else 3
G = L.Game(game, rom); fonts = G.fonts()
images, glyphs = D.build(G)
s32 = lambda v: int(v) - (1 << 32) if int(v) >= 1 << 31 else int(v)
tot = dict(frames=0, lit=0, un=0, txt_vis=0, txt_ok=0, img_vis=0, img_ok=0, str_read=0, str_logged=0)
rows = []
for d in sorted(glob.glob(repo + '/dmd/deffs/deff_*')):
    if not os.path.exists(d + '/frames.npz') or not os.path.exists(d + '/draws.csv'): continue
    frames = np.load(d + '/frames.npz')['frames']
    draws = list(csv.DictReader(open(d + '/draws.csv')))
    nf = len(frames); pick = sorted(set(np.linspace(0, nf - 1, min(nf, maxf)).astype(int)))
    for fi in pick:
        fr = frames[fi]
        if not fr.any(): continue
        r = D.detect(fr, images, glyphs)
        tot['frames'] += 1; tot['lit'] += r['lit']; tot['un'] += r['unexplained']
        read = {(t[1], t[2], t[3]) for t in r['strings']}; tot['str_read'] += len(read)
        for dr in [x for x in draws if x['frame'] != '' and int(x['frame']) == fi]:
            if dr['kind'] == 'text':
                x, y, font, fl = s32(dr['x']), s32(dr['y']), int(dr['p5']), int(dr['p6'])
                pg = L.render_text(fonts, font, dr['arg'], x, y, fl)
                if not pg.any(): continue
                vis = (pg > 0) & (pg < 16)
                if (fr[vis] == pg[vis]).all():
                    tot['txt_vis'] += 1
                    norm = lambda z: ''.join(ch for ch in z if ch.isalnum())
                    got = ' '.join(norm(t[1]) for t in r['strings'])
                    words = [norm(w) for w in dr['arg'].split() if norm(w)]
                    ok = all(w in got for w in words)
                    tot['txt_ok'] += ok
                    if not ok: rows.append((os.path.basename(d), int(fi), 'text_missed', dr['arg'], font, [t[1] for t in r['strings']][:5]))
            else:
                iid = int(dr['arg']); x, y = s32(dr['x']), s32(dr['y'])
                if iid >= G.cfg['images']: continue
                w, h, fm, fl, a, m, off = G.image(iid)
                x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, 128), min(y + h, 32)
                if x0 >= x1 or y0 >= y1: continue
                sub = a[y0 - y:y1 - y, x0 - x:x1 - x]; sm = m[y0 - y:y1 - y, x0 - x:x1 - x] & ((sub >> 4) == 0) & ((sub & 15) > 0)
                if sm.sum() < 20: continue
                if ((fr[y0:y1, x0:x1][sm]) == (sub[sm] & 15)).all():
                    tot['img_vis'] += 1
                    hit = any(iid in hh[0] or any(L.sha(hh[5].a) == L.sha((a & 15).astype(np.uint8)) for _ in [0]) for hh in r['images'])
                    tot['img_ok'] += hit
print({k: v for k, v in tot.items()})
print('unexplained %.1f %% of lit dots; text visible %d read %d; images visible %d found %d' % (100.0 * tot['un'] / max(1, tot['lit']), tot['txt_vis'], tot['txt_ok'], tot['img_vis'], tot['img_ok']))
for r_ in rows[:25]: print(r_)
