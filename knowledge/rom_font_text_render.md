# Rendering ROM-font text on a replayed DMD image (SAM)

Method note from Star Trek LE (ROM 1.61), for any SAM game whose replay (`knowledge/rom_replay.md`) produces DMD frames and where text must be redrawn (centred, restyled, HD). Source of the formats: the decompiled `text_draw_str` / `text_width` (Star Trek 0x00022f88 / 0x00022b88; the addresses differ per ROM, find them by their callers, see `tools/sam_dmd/sam_dmd_lib.py` `GAMES`).

## Font data
- **Glyph record = 8 bytes**: `{offset u32, dx s16, dy s16}` (the top byte of the u32 is the flash bank; 0 in every Star Trek font).
- **Glyph bitmap**: width s16 at `+8`, height s16 at `+0xa` (read as the vertical offset by the draw routine), raw pixels one byte per pixel from `+0xd` (header size, format byte at `+0xc`). Value `0xff` is the **transparent key** for masked fonts (the font entry's mask flag); other values are the grey level.
- **y is the baseline**: the glyph is drawn at `y - [bitmap+0xa] + dy + 1`.
- **Advance** = glyph width + font spacing (font entry `+0xa`) + `dx`.
- Alignment of the original call (centre / right) uses `text_width`, the sum of the advances.

## Redrawing text over a replay frame
1. **Neutralise the original draw by emptying the string** (write 0 at the first byte of the string the code passes to the draw routine, at the hook on its entry). Do **not** skip the call by moving the PC: the routine's side effects (flash bank selection, RAM) must still run, and a PC jump leaves the stack and registers wrong.
2. Log the call's arguments (x, y, font index, flags, string) at the hook, with the call-site address.
3. **Centre from `text_width` computed as max - min of the pixel extents**, not the sum of advances: the last glyph's trailing spacing otherwise shifts the line by half the spacing.
4. Draw with the same glyph rule (baseline, dx, dy, mask key) on the frame buffer you keep.
5. **Validate frame by frame against the replay** with the original draw left in: for the same state the redrawn text must be identical pixel for pixel (a mismatch is a wrong rule, not noise). Only then switch the original draw off and restyle.

Limits: only text drawn through the font routine; text blitted as part of an image stays an image (`docs/dmd_images.md` of the game).
