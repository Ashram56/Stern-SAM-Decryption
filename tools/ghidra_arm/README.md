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
