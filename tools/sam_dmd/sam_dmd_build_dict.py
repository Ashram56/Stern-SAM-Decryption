#!/usr/bin/env python3
"""Write the static DMD dictionary of a SAM game (from the ROM's data only): fonts, glyphs (with bitmap hex = the text mask), images (with content hash).
Usage: sam_dmd_build_dict.py GAME ROM OUTDIR   -> OUTDIR/dmd_fonts.csv, dmd_glyphs.csv, dmd_image_dict.csv"""
import sys, csv, os
import sam_dmd_lib as L
game, rom, out = sys.argv[1:4]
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
    w = csv.writer(fh); w.writerow(['image_id', 'entry_addr', 'file_off', 'width', 'height', 'format', 'flags', 'lit', 'content_sha1', 'same_content_as'])
    for i in range(c['images']):
        wd, h, fm, fl, a, m, off = G.image(i)
        k = L.sha(a) + L.sha(m); first = seen.setdefault(k, i)
        w.writerow([i, hex(0x4000000 + c['image_dir'] + 4 * i), hex(off), wd, h, fm, hex(fl), int(((a & 15) > 0)[m].sum()), L.sha(a), first if first != i else ''])
print(game, 'fonts', c['fonts'], 'images', c['images'], 'distinct', len(seen))
