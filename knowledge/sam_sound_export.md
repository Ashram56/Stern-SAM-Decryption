# SAM sound samples and call scripts: `export_samples.py` / `export_calls.py` (replay from the decompile)

Method from Star Trek LE 1.61, examples in `tools/sam_sound/` (Star Trek addresses and file layout: change them per ROM, find the routines by name in the decompile). Source of every rule: the decompiled routines, ROM address cited; no PinMAME audio capture. The output is a `replay` of the ROM's own sound code (`knowledge/rom_replay.md`), labelled as such.

## 1. Samples: `export_samples.py` (decode ADPCM from the decompile)
- A stream = header (u32 sample count, u16 1, u8 rate divisor, u8), then 4-bit IMA-style ADPCM from `+8`, low nibble first. Decoder = `snd_stream_decode_adpcm4` (0x25cf0) calling `ima_adpcm_decode_nibble` (0x27444): step table (89 x s32), index table (16 x s32), index clamped 0..0x58, predictor clamped to s16, both start at 0. Rate = 24000 / divisor Hz (the mixer decoders).
- Read the tables from the ROM at the addresses the decompiled routine loads (Star Trek 0x31ac0 / 0x31a80), never from a generic IMA table: check they are equal, and say so.
- One mono 16-bit WAV per stream plus a CSV (stream file offset = ROM address, sample count, rate, source routine).

## 2. Calls: `export_calls.py` (replay the sound scripts)
- A sound call selects a script (table entry = bank<<24 | offset). The script is interpreted by the voice tick (`snd_voice_script_tick` 0x25b5c): opcodes from `+7`, dispatched through a table `{handler, operand length}` (Star Trek 0x319e4); handler returns 1 = next opcode in the same tick, 2 = yield to the next tick.
- Replay the opcodes that decide timing and content: end, loop begin / end (count 0 = forever; cut at a maximum duration and note `cut`), stream open (slot, address), streams stop, delay (n ticks), wait for streams done, wait value-or-timeout (replayed as the timeout: the value comes from game code), envelope define (the end waits for the envelope).
- One tick = one mixer tick (every active stream decodes 6 samples at 24 kHz = 250 us); a stream ends in the tick where `count // 6` ticks elapsed, the script sees it on the next tick. Mix the streams opened, write **one WAV per call** and a CSV (script address, ticks, streams opened, notes).
- **Limits** (write them in the CSV notes): slot levels, routing, channel masks, group level and ducking are not replayed (unity mix); wait-on-value is the timeout; concurrent voices of different calls are not mixed together.

## 3. Rules
- **WAV files are ROM-derived and are not committed** (git-ignored `sounds/export/`); commit the scripts and the CSVs (addresses only).
- Validate against the decompile (a duration the code does not explain is a bug in the replay), not against a PinMAME recording.

## 4. Why leaf handlers needed Ghidra seeds
The opcode handlers are reached only through the table, and leaf handlers have no `push {lr}`, so neither BL nor prologue scanning finds them. `tools/ghidra_arm/seeds.py` now seeds runs of at least 8 consecutive `{code pointer, small length <= 32}` pairs inside the OS image (Star Trek: +48 seeds), then regenerate the export (see `tools/ghidra_arm/README.md`).
