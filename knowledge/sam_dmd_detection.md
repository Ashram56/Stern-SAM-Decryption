# Detecting what a Stern SAM DMD shows, from its signal (and what a bus spy adds)

Goal (owner, 2026-11-30): an LCD controller that replaces the DMD of a SAM machine **without touching the CPU or its code**, and that tells the *animated* content (stored images, clips, transitions) from the *dynamic* content (scores, counters, texts). Same question as for WPC (Medieval Madness: `docs/dmd_dictionary.md` in that repository); this page is the SAM version and the method common to all SAM games. Tags: **code** (ROM / decompile, address cited), **replay** (the ROM's own drawing code run in Unicorn ARM7 with OS stubs, `knowledge/rom_replay.md`; never a PinMAME capture), **inferred**.

Tools: `tools/sam_dmd/` (`sam_dmd_lib.py` reader and text model, `sam_dmd_detect.py` reference detector, `sam_dmd_eval.py` measure). Per-game pages (addresses, counts, figures) are in each game's repository (`docs/dmd_dictionary.md`).

## 1. What SAM sends to the DMD (differs from WPC and Whitestar)
- Like WPC, SAM sends **no drawing commands**: the ARM7 draws the whole picture itself into RAM pages and hardware shifts them out. Pages: 30 x 0x1000 bytes at **0x01080000** (EBI CS3, external SRAM), **128 x 32, one byte per dot** (not bit planes as on WPC). `knowledge/sam_hardware/cpu_board_interfaces.csv`.
- Low nibble = level (0-15). High nibble = **mask for the mixer**: the hardware shows, per dot, `(bg & mask) | (fg & ~mask)` of the two pages selected by the registers **0x01100020 (foreground) / 0x01100022 (background)**, written once per OS tick by the flip routine (Iron Man 0x23f64 `dmd_show_pages`). The mixer rule is the hardware's, not in the ROM (tag inferred; it is what lets a bar scroll over a clip).
- So what the LCD receives is the mixed 4-bit picture; masked dots carry the other page's content, which a detector must not compare.

## 2. Why exact recognition works
Everything drawn comes from a **closed set of ROM data**: (1) bitmaps of the image directory (`bitmap_draw`, with the flash bank register 0x02580000), (2) glyph bitmaps of the font table drawn by `text_draw_str`, (3) procedural fills, page copies and transitions. No scaling, no anti-aliasing: pixels are exact copies, so a controller matches exactly instead of statistically.

Layout common to the three games decoded (Iron Man IM21860V, Spider-Man VE SPD101VE, Star Trek LE 1.61), code:
| | Iron Man | Spider-Man VE | Star Trek LE |
|---|---|---|---|
| font table (N x 0x14) | 0x125190 x 30 | 0x12805c x 28 | 0x1293d0 x 31 |
| image directory (follows the font table; u32 = bank<<24 or offset, bank = 0x800000) | 0x1253e8, 7573 | 0x12828c, 5795 | 0x12963c, 8620 |
| glyph record | 12 bytes | 12 bytes | 8 bytes (u32, s16, s16) |
| `text_draw_str` | 0x250b0 | 0x2386c | 0x22f88 |
| `bitmap_draw` | 0x276ac (masked 0x27758) | 0x25a84 | 0x2519c |
Image header: +8 width, +10 height, +12 format (0 raw, 7 RLE, 1 RLE by columns, 12 nibbles, 9 / 3 signed RLE with skipped dots = not written), data from +13. All images and glyphs of the three games decode to exactly width x height (0 failures). Pen rule of `text_draw_str`: x' = x + xoff, y' = (y - height) + yoff + 1, advance = width + spacing + xoff; flag bit 1 centres, bit 2 right-aligns.

## 3. The detector (reference, `tools/sam_dmd/`)
Input: one 128 x 32 picture, levels 0-15. Stages, same idea as the MM detector:
- **A, stored images.** Every distinct bitmap of the directory is a sprite; anchor voting finds candidate positions, then the written dots (zeros of opaque blits included) are compared, ignoring the masked bits; sprites clipped by the screen edge (a bar sliding in) are matched on their visible part. A hit gives the image id(s) (several ids share a bitmap), hence the animation frame.
- **B, text.** The glyph bitmaps of every font are sprites (identical bitmaps of several fonts / characters are alternatives); hits are chained into strings with the ROM's own pen rule (same font, same baseline, next x = pen + xoff). `O`/`0`, `I`/`l` are resolved by neighbours. Output: font, string, rectangle = the text mask.
- **C, residue.** Lit dots no sprite explains: transitions (`dmd_transition`), wipes, scrolls, procedural fills, sprites drawn through a palette. These need the previous picture or the bus.

Measures (2026-11-30):
- **Replay, Iron Man** (`sam_dmd_eval.py`, 117 pictures, one per effect; ground truth = the replay's draw log `dmd/deffs/deff_NNN/draws.csv`: tick, image id or string, page, x, y, font, flags, caller address, frame): 94.8 % of the still-visible text draws read back (2441 / 2574), 97.4 % of the still-visible image draws found (260 / 267), 10.6 % of the lit dots left to stage C.
- **Synthetic self-test, all three games** (`sam_dmd_selftest.py`: an image of the directory plus a string drawn with the decoded text model, 25 trials each; tag code, not a replay): Iron Man images 25/25, text 25/25; Spider-Man VE 25/25, 24/25; Star Trek LE 19/25, 24/25 (misses: images whose content is mostly a repeated pattern; a number with commas in two fonts).
- Not measured yet on Spider-Man and Star Trek frames: the replay (draw log) is not ported to them.

## 4. Dynamic content on SAM: where it lives
Scores are in **NVRAM (external, EBI CS1, 0x02100000-0x0211ffff)**, e.g. Iron Man player 1 at 0x021109e4, read by `FUN_00020bd4` (code). Strings are formatted on the ARM stack (`text_printf_msg` 0x24f08: `vsprintf` into a 128-byte buffer) and drawn with `text_draw_str`. Task variables live in the on-chip SRAM (remapped to 0x0).

## 5. Bus spy on a SAM board: what it adds
The CPU is an AT91 ARM7 (not a 6809), so the WPC analysis (6809 bus, 2 MHz E clock) does not carry over. What a read-only tap can see is the **EBI** (external bus: flash 0x04000000/0x04800000, NVRAM 0x02100000, DMD page SRAM 0x01080000, ASIC/CPLD registers 0x01100000, 0x02400000, sound 0x0109f000) -- not the on-chip SRAM, not instruction fetches from internal memory.
| | DMD signal only | EBI snoop (write-only) |
|---|---|---|
| Final picture | yes (mixed, 4-bit) | rebuilt from the writes to the pages and the two page registers; **both pages before the mix**, so the mask nibble is known |
| Which image | by exact sprite match | no id on the bus (the id is in on-chip RAM and in `bitmap_draw`'s registers); but the **flash reads of the bitmap bytes** (0x04800000 window + bank register 0x02580000 writes) identify the image directory entry by address: exact id, before the blit ends (inferred, to measure) |
| Text, scores | glyph match, exact for ROM fonts | glyph bitmaps are also read from flash (address = glyph record); the **score words in NVRAM** (e.g. 0x021109e4) are on the bus: exact digits without pixels |
| Transitions / wipes | pixels only | the transition routine's table (Iron Man 0x040b4a2c) is read from flash: identifies which one runs |
| State off screen (mode, ball, credits, sound, coils, lamps) | none | NVRAM variables, IO board bus 0x02400020, sound registers: yes if addresses known |
Rates (code + emulator, `cpu_board_interfaces.csv`): about 243 000 page accesses per second in game, 62 flips per second, flash bank writes 4-19 000 per second: modest for an RP2040 PIO or FPGA, but the EBI is 32-bit multiplexed with 26+ address lines at MCK/2: more pins than an RP2040 offers; an FPGA is the realistic tap. 3.3 V logic (AT91): no level shifting problem, unlike the 5 V 6809 bus (inferred; schematic not in the repository).
**Verdict (inferred).** Start output-only (dictionary + detector, non-invasive); the stage C residue (transitions, palettes) and off-screen state are what the tap would add, and on SAM it is cheaper than on WPC because bitmaps and scores sit on the external bus. Do not tap on-chip SRAM variables: not reachable.

## 6. Rebuild
```
python3 tools/sam_dmd/sam_dmd_build_dict.py iron_man ROM rom_data/dmd_dict      # static dictionary
python3 tools/sam_dmd/sam_dmd_selftest.py iron_man ROM 25                      # any game
python3 tools/sam_dmd/sam_dmd_eval.py iron_man ROM <game repo> 1               # needs the replay output dmd/deffs/*/{frames.npz,draws.csv}
```
Last updated 2026-11-30 (created from the Iron Man replay; Spider-Man and Star Trek dictionaries built statically, replay log still to port).
