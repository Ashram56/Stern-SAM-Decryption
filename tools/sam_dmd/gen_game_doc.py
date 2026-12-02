#!/usr/bin/env python3
"""Write docs/dmd_dictionary.md of a SAM game from its rom_data/dmd_dict/*.csv (made by sam_dmd_build_dict.py).
Usage: gen_game_doc.py GAME_REPO_DIR GAME_KEY 'Title' [replay_note_file]"""
import sys, csv, collections, os
import sam_dmd_lib as L
repo, key, title = sys.argv[1:4]
note = open(sys.argv[4]).read() if len(sys.argv) > 4 else ''
c = L.GAMES[key]
fonts = list(csv.DictReader(open(repo + '/rom_data/dmd_dict/dmd_fonts.csv')))
ims = list(csv.DictReader(open(repo + '/rom_data/dmd_dict/dmd_image_dict.csv')))
gl = list(csv.DictReader(open(repo + '/rom_data/dmd_dict/dmd_glyphs.csv')))
sz = collections.Counter((x['width'], x['height']) for x in ims)
fm = collections.Counter(x['format'] for x in ims)
dup = sum(1 for x in ims if x['same_content_as'])
kinds = dict(collections.Counter(x['kind'] for x in ims))
out = f'''# DMD dictionary of {title} and the detection method

Method common to every SAM game: `knowledge/sam_dmd_detection.md` in Stern-SAM-Decryption; tools `tools/sam_dmd/` there. Goal (owner, 2026-11-30): an LCD controller that replaces the DMD without touching the CPU, and separates the animated content (stored images, clips) from the dynamic content (scores, texts). Tags: **code** (ROM, address cited), **replay** (the ROM's own drawing code run in Unicorn ARM7, never PinMAME), **inferred**.

## Data (code)
| What | Address | Count |
|---|---|---|
| font table (0x14 bytes per entry) | 0x{0x4000000 + c["font_table"]:x} | {len(fonts)} fonts ({sum(int(f["masked"]) for f in fonts)} masked), {len(gl)} glyphs |
| image directory (u32 = flash bank << 24 | offset) | 0x{0x4000000 + c["image_dir"]:x} | {len(ims)} images, {len(ims) - dup} distinct bitmaps, formats {dict(sorted(fm.items(), key=lambda t: int(t[0])))} |
| `text_draw_str` | 0x{c["text_draw_str"]:x} | pen rule: x' = x + xoff, y' = (y - h) + yoff + 1, advance = w + spacing + xoff |
| `bitmap_draw` | 0x{c["bitmap_draw"]:x} | image id, page, x, y, palette |
Sizes: {", ".join("%sx%s: %d" % (w, h, n) for (w, h), n in sz.most_common(5))}.

Image kinds (`kind` column): {kinds}. `overlay` = formats 3 / 9 skip dots: an overlay on the page left by the previous draw, not a standalone picture (a PNG of it with the skipped dots at 0 is not what the screen shows). Glyph offsets are signed.

Files (`rom_data/dmd_dict/`, rebuilt by `python3 tools/sam_dmd/sam_dmd_build_dict.py {key} ROM rom_data/dmd_dict`, the ROM is never committed): `dmd_fonts.csv` (record address, height, spacing, masked, ranges), `dmd_glyphs.csv` (every glyph: record and bitmap address, size, offsets, lit dots, sha1, bitmap hex = the text mask), `dmd_image_dict.csv` (every image: directory entry address, file offset, size, format, content hash, first id with the same content).

## Detection
Stage A (stored images, exact, masked-mixer bits ignored, clipped sprites accepted), stage B (glyphs of every font chained into strings with the ROM's pen rule), stage C (residue: transitions, wipes, palettes): `sam_dmd_detect.py`. Full-screen images (128x32) are matched by hash alone.
{note}
'''
os.makedirs(repo + '/docs', exist_ok=True)
open(repo + '/docs/dmd_dictionary.md', 'w').write(out)
