#!/usr/bin/env python3
"""Write the static DMD dictionary of a SAM game (from the ROM's data only): fonts, glyphs (with bitmap hex = the text mask), images (with content hash).
Usage: sam_dmd_build_dict.py GAME ROM OUTDIR [REPLAY_DIR]  (REPLAY_DIR = a repo with dmd/deffs/*/draws.csv: adds the effects that draw each image)   -> OUTDIR/dmd_fonts.csv, dmd_glyphs.csv, dmd_image_dict.csv"""
import sys, csv, os
import sam_dmd_lib as L
game, rom, out = sys.argv[1:4]
replay = sys.argv[4] if len(sys.argv) > 4 else None
import glob, collections
used = collections.defaultdict(set)
if replay:
    for p in glob.glob(replay + '/dmd/deffs/*/draws.csv') + glob.glob(replay + '/dmd/deffs/deff_001/page_*/draws.csv'):
        eff = p.split('/dmd/deffs/')[1].split('/')[0].replace('deff_', '')
        for r in csv.DictReader(open(p)):
            if r['kind'].startswith('image'): used[int(r['arg'])].add(eff)
os.makedirs(out, exist_ok=True)
G = L.Game(game, rom); c = G.cfg
with open(out + '/dmd_fonts.csv', 'w', newline='') as fh:
    w = csv.writer(fh); w.writerow(['font', 'record_addr', 'height', 'spacing', 'masked', 'flash_bank', 'ranges', 'glyphs'])
    for f in G.fonts():
        w.writerow([f['font'], hex(0x4000000 + f['entry']), f['height'], f['spacing'], f['masked'], f['bank'], ' '.join('%02x-%02x' % r for r in f['ranges']), len(f['glyphs'])])
with open(out + '/dmd_glyphs.csv', 'w', newline='') as fh:
    w = csv.writer(fh); w.writerow(['font', 'char', 'record_file_off', 'bitmap_file_off', 'width', 'height', 'format', 'xoff', 'yoff', 'lit', 'sha1', 'bitmap_hex'])
    for f in G.fonts():
        for ch, (bm, xo, yo, off, rec) in sorted(f['glyphs'].items()):
            wd, h, fm, fl, a, m = bm
            w.writerow([f['font'], ch, hex(rec), hex(off), wd, h, fm, xo, yo, int(((a & 15) > 0)[m].sum()), L.sha(a), a.tobytes().hex()])
seen = {}
with open(out + '/dmd_image_dict.csv', 'w', newline='') as fh:
    w = csv.writer(fh); w.writerow(['image_id', 'entry_addr', 'file_off', 'width', 'height', 'format', 'flags', 'written_dots', 'lit', 'kind', 'content_sha1', 'same_content_as', 'drawn_by_effects'])
    for i in range(c['images']):
        wd, h, fm, fl, a, m, off = G.image(i)
        k = L.sha(a) + L.sha(m); first = seen.setdefault(k, i)
        lit = int(((a & 15) > 0)[m].sum()); wr = int(m.sum())
        # formats 3 and 9 skip dots (not written): such an entry is an OVERLAY on the page left by the previous draw, not a standalone picture
        kind = 'overlay' if wr < wd * h else ('blank' if lit == 0 else 'image')
        w.writerow([i, hex(0x4000000 + c['image_dir'] + 4 * i), hex(off), wd, h, fm, hex(fl), wr, lit, kind, L.sha(a), first if first != i else '', ' '.join(sorted(used.get(i, ()), key=lambda z: (len(z), z))) if replay else 'n/a'])
print(game, 'fonts', c['fonts'], 'images', c['images'], 'distinct', len(seen))
