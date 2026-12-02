# Ghidra for a SAM (ARM7) ROM: tail calls, table entries, no manual decompilation

Owner rule (2026-12-01): a function that is missing, fails or is badly decompiled is fixed by **correcting Ghidra and regenerating the export**, never by reading raw disassembly in its place.

Defects found on Transformers Pro 1.80 (tf_180) and what fixes each (`FixTailCalls.java`, `TfExport.java`, `table_entries.py`):
1. **Tail calls.** `pop {..., lr}` then `b function` is read as a plain jump: the callee's body is inlined (the OS `task_sleep` appeared as scheduler code in 21+ functions) or the call is lost, and a task body reads as broken. Fix: every unconditional `b` to the entry of another function gets the flow override CALL_RETURN (574 on tf_180). The seeds are the function entries of a first export (`grep -o '^// ==== [0-9a-f]\{8\}'`).
2. **Entries referenced only by tables** (timer tasks, callbacks, effect functions): no function exists, so the export lacks them. `table_entries.py` lists code pointers found in the ROM data; `TF_EXTRA` creates the functions (88 + 159 label entries on tf_180).
3. **Literal pools read as code and wrong constants**: the OS and game blocks are created read-only (the loads fold to constants).
4. **No-return halts** are flagged by hand (`setNoReturn` at the halt loops). Check that no other function carries the "Subroutine does not return" warning mid-body (tf_180: 13 warnings, all vectors and halt loops): the auto "non-returning" analysis can otherwise truncate callers (Star Trek: use `-noanalysis` and clear the flags with its ClearNoReturn.java).

Pipeline (the default analysis then identifies parameters; the script is first a preScript with argument `-`, then `TfExport.java` is the postScript):
```
TF_ROM=rom.bin TF_SEEDS=seeds.txt TF_EXTRA=extra.txt TF_NAMES=names.txt \
 analyzeHeadless PROJDIR NAME -import rom.bin -processor ARM:LE:32:v4t -scriptPath tools/ghidra_arm \
 -preScript FixTailCalls.java - -postScript TfExport.java OUT.c
```
`PROJDIR` must exist. Memory map constants in `FixTailCalls.java` (OS block 0..0x30aa0, game code at 0x01000000 = file 0x40000, halt addresses) are tf_180's: edit them for another ROM. Verify the export: 0 "decompile failed", 0 "bad instruction", callee bodies no longer inlined. Result on tf_180: 3,276 functions.

## Variant from Star Trek LE (flash image at 0x04000000): `-noanalysis`
`STSetup.java` (3 passes: disassemble all seeds; CALL_RETURN on every unconditional `b`, condition field AL, `(word & 0xF0000000) == 0xE0000000`, whose single target is another seed; create the functions with `setNoReturn(false)`), `ClearNoReturn.java` (clears the remaining non-returning flags from a list) and `seeds.py` (seeds also from data-table pointers to code: 5,470 functions instead of 4,026). Run `analyzeHeadless` with **`-noanalysis`**: otherwise the "Non-returning Functions" analyzer marks every function called as a tail call non-returning and cuts all its callers (2,774 false "Subroutine does not return" on Star Trek). On tf_180 the default analysis after the CALL_RETURN pre-script gave only 13 such warnings (vectors and halt loops); check the count on every new ROM and switch to `-noanalysis` when it is higher. Files from the Star Trek session, untested here.
`ClearNoReturn.java` (postScript) clears every no-return flag, then sets it only at the addresses of `noreturn.tsv` (real halts: infinite loop, nothing after the call; Star Trek 0x1d8, 0x118a8, 0x118ac); without it the bytes after the call (a literal pool) give "bad instruction". `seeds.py` also seeds data-table words that point to code (neighbours in the table at +-4..72 bytes; target = 4 plausible ARM instructions, at least 3 with condition AL; reject a target whose first word is not AL or whose next word is a `push {..lr}` prologue: that is a literal-pool word placed just before the function): 3,978 to 5,331 seeds on Star Trek. A disassembler check is only to validate seeds, never to read a function. Memory blocks are read-only (`setWrite(false)`) in STSetup too.

## Read-only blocks: keep RAM variables writable (from Star Trek)
Mapping the whole OS and game image read-only makes Ghidra fold reads of RAM variables stored inside those ranges into constants (the current-task pointer, so task fields `+0x30/+0x34` appear as literals) and gives "Read-only address is written" warnings (1,471 on Star Trek). Split the image: code read-only, variable area writable and not executable (Star Trek: OS 0..0x2fe5c RO + OSVAR 0x2fe5c..0x339e8 RW; GAME 0x01000000..0x01061800 RO + GAMEVAR after it; recompute the bounds per ROM from the addresses of those warnings). On tf_180 the OS block ends at 0x30aa0 and the RAM variables (0x31468, 0x314b0 ...) lie outside any block: 0 such warnings, nothing to split; check the count on every new ROM.

## Second seeding pass from the decompile: `seeds_from_decompile.py`
Code pointers passed only to task / hook registration calls (`task_spawn`, `task_create*`, `event_hook_add`, `*handler_add`, `deff_start_wait_end*`) are literal-pool pointers with no BL to them, so Ghidra creates no function there and the export shows `&UNK_<addr>`. `seeds_from_decompile.py --rom ROM --export export.c --seeds seeds.tsv` appends each such address (aligned, first instruction condition AL) as `entry_<addr>`; regenerate the export and repeat until it adds 0 (Star Trek: 169 entries). `STSetup.java` now carries the Star Trek memory split (code read-only, OS and game variable areas writable, see above).

`seeds.py` also seeds OS handler tables made of `{code pointer, small operand length}` pairs (runs of 8+ pairs, length <= 32; Star Trek: the sound opcode table 0x319e4, 48 leaf handlers with no `push {lr}`). Method: `knowledge/sam_sound_export.md`.
