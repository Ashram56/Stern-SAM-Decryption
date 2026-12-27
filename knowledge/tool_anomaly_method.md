# Tool anomaly: find the cause upstream, fix the tool, document the fix

Owner rule (Vincent, 2026-12-01), for Ghidra, Unicorn and any tool that generates code or traces. When something abnormal forces manual research (a function missing from the export, a `bad instruction` warning, a trace that contradicts the code), find the cause first. If the tool is responsible, fix the tool, regenerate, document the fix, and only then read the rest by hand.

1. **Check the status of the decompile**: is the function present, are there `bad instruction` / `Control flow` warnings, which export file are you grepping (a hand-fixed export and an automatic union can differ 4x in function count)?
2. **Is the tool to blame?** Compare the tool's input tables with the code.
3. **Fix the tool and regenerate**, do not hand-patch the output.
4. **Document the fix** (game repo `docs/`, and here if it holds for other machines).

## Worked case: wrong inline-argument length (Medieval Madness 1.09c, 2026-12-01)
- Symptom: `3a:6bfc..6c91` missing from the export, a bogus function in the middle of a routine, 329 warnings in the automatic export.
- Cause: the table of inline-argument lengths (`rom_data/<ver>/inline_calls.csv`) gave `8aed,9` and `8b08,15`, carried over from another ROM version by an address mapper (confidence `interp`). The code says 3 bytes (`leau 3,u` in the wrapper). Ghidra marked 6 bytes of real code as data after every call, and the disassembler of the game repo did the same.
- Lesson: an inline length mapped from another version is a guess. Read the wrapper's tail (`leau N,u`, `stu n,s`, or `puls` of the return address) before exporting, and re-run the export after any change. Applies to every WPC / Whitestar game with inline-argument wrappers (see [ghidra_6809_banked.md](ghidra_6809_banked.md)).

### The generic cause and the fix (tools/ghidra_6809/wpc_analyze.py)
The wrong lengths came from the **generic static scan itself** (`inline_wrappers`), not only from a mapped table:
1. a wrapper that far-calls with inline arguments (`jsr 8a05 ; .dw ; .db`) had those 3 data bytes disassembled as code (`40 37 39` = `pulu ...`), adding phantom bytes to its length (MM 1.09c: `8aed` 9 instead of 3, `8b08` 15 instead of 3, `8bea` 10 instead of 4). Fix: `inline_wrappers(R, known)` skips the inline bytes of nested wrappers already measured and the main loop repeats until the lengths are stable;
2. the scan ran on past the `puls ..,pc` that ends an ordinary function and into the next one (MM `d79a`, an ordinary function with 22 plain calls, was reported as a 5-byte inline wrapper: 22 sites had 5 bytes of real code hidden as data). Fix: stop at `puls ...pc` before the return-address pointer is loaded.

`tools/ghidra_6809/inline_len_replay.py` checks any `inline.csv` by replay (label `replay`): it runs each wrapper on `tools/ghidra_6809/m6809.py` (own 6809 interpreter) with nested calls skipped and measures how far the return address advances. On MM 1.09c all 126 hand-checked rows agree after the fix, except far-call/jump wrappers (control leaves, length read in the code) and entries in the middle of a body. Run it after every change to `wpc_analyze.py`, on every machine.

### Second round: wiped code, invented switch cases, RAM functions (WpcSeeds.java)
After the inline lengths were fixed, 162 functions of the MM 1.09c export still ended in `halt_baddata()`. Causes and fixes, all generic (`tools/ghidra_6809/WpcSeeds.java`):
1. **A rejected gap or table seed wiped real code.** The flow of a seed rejected by the sanity check ran into code already decoded, and `clearListing(body)` erased that code too (MM 2a:4fd5 kept 12 bytes of 130). Now only the gap, or what was not decoded before the round, is cleared. This one change took the count from 162 to 61.
2. **Computed jumps (`jmp [a,y]`) got invented switch cases** from the words after an unbounded table (MM 3f:b0c9: 73 bogus cases; 44 more `caseD_*` functions at RAM addresses). `WPC_FLOW_OVERRIDES` (one address) and `WPC_INDIRECT_JMP_AS_CALL=1` (all of them) make the jump a call-return; the real targets come from the table seeds. Functions whose entry lies in uninitialized memory are dropped before the export.
3. A call into RAM / ASIC space (garbage decoded as code) no longer creates a function.
Result on MM 1.09c: 162 → 19 functions with `halt_baddata()`, 5,378 functions decompiled. Check method: count `halt_baddata();` and `pcode error` lines of `ghidra.log` before and after any change to the Ghidra scripts.

## Third fix: wrappers local to a switched bank
`inline_wrappers` only scanned `jsr` targets in the fixed area (>= 0x8000). A wrapper inside a switched bank (MM 1.09c 3a:4eb0, 3 inline bytes) was missed and its argument bytes were decoded as code. `bank_local_wrappers()` scans, per bank, in-bank `jsr` targets (>= 2 calls, `ld[xuy] n,s` within the first 3 instructions, `st[xuy] n,s`); `inline.csv` gets a `bb:aaaa` row and `WpcSetup.java` applies it only to `jsr` inside that bank. The 3-instruction limit removes false positives (a function with a local pointer such as 38:52f9). Re-run on every banked ROM (LOTR, T2).

## Fourth fix: tail functions made by `jmp` into the middle of a function (`WPC_MERGE_TAILS`)
Symptom: a function that fails with "Overlapping input varnodes" whose first instructions use `[s+n]` of a frame it never built (`ldy 10,s`, `leas 4,s`; MM 1.09c 39:5644). Cause: a `jmp` from another function into its tail makes the gap pass create a second function, whose decompilation cannot see the caller's stack frame (the caller fails too). Fix: `WPC_MERGE_TAILS=file` (lines `TAIL ENTRY`, e.g. `BANK39::5644 BANK39::5496`): `WpcSeeds.java` removes both functions and rebuilds ENTRY so its body follows the jump. Result on MM 1.09c: 39:5496 + 39:5644 decompile as one function. Find candidates: functions with `decompiled = false` whose entry is the target of a `jmp` located in another function.

## Fifth fix: "Low-level Error: Overlapping input varnodes" (retry with D, X, Y, U parameters)
Symptom: a function whose first instruction is a `PSHS` of A / B (inputs) and that also uses D, X, U fails to decompile with `Low-level Error: Overlapping input varnodes` although no single instruction mixes overlapping registers (probe: `ghidra_overlap_probe.java` in the MM repository). Fix in `WpcExport.java`: on that exact message, `setCustomVariableStorage(true)` and `replaceParameters` with the whole registers D, X, Y, U, then decompile again; the text carries a `retry:` comment. MM 1.09c: 31:5040 and 39:41f2 now decompile (0 failures out of 5,419). The instruction that triggers the overlap was not isolated; the parameters are a modelling choice, not ROM facts.

## Rule: no manual reading before the tool fix has been tried (owner, 2026-12-01)
Aucune lecture manuelle (désassemblage, listing de repli, décodage à la main) tant que la correction de Ghidra (ou de l'outil générateur) n'a pas été tentée. Ordre obligatoire: message exact de l'outil → construction en cause → correction de l'outil (cspec / SLEIGH, déclaration inline, override de flux, fusion de queue, retry d'export) → régénération → documentation ici → lecture du résultat. Le listing de repli n'est admis qu'après une tentative de correction documentée et échouée, avec l'indication de ce qui a échoué. Cas d'école: MM 1.09c 31:5040 / 39:41f2 / 39:5644 lus à la main le 1/12 avant que `WPC_MERGE_TAILS` et le retry `D,X,Y,U` n'existent; tout ce qui a été conclu sur le repli doit être revalidé sur la décompilation corrigée.

## Sixth fix: far more functions from the same ROM (Lord of the Rings, Whitestar 6809, 2026-12-27)
The game CPU export went from 1,194 functions with 67 failures to 2,956 with 0 failures (44 bad-instruction warnings left). It had missed the START button handler. Causes, in the order that paid most:
1. **Declare the inline arguments before any disassembly.** Setting the data bytes and the fall-through site by site, after the vectors were disassembled, came too late for every call the flow had already passed: its operands were code. Pass 1: mark the argument bytes of every inline OS call as data. Pass 2: disassemble each call alone and set its fall-through. Pass 3: follow the flow.
2. **Seed every handler that only a table reaches** (switch handlers, task entries, routines of the audit walk). Drop a seed that has no static caller and whose decompile runs into a bad instruction: it is data. Never seed a RAM or IO address.
3. **A dispatcher followed by its own table never comes back**: set `FlowOverride.CALL_RETURN` on its call sites (service menu dispatcher, 47 sites; warnings 573 to 270 with the scheduler fix).
4. **The scheduler's jump into the next task** has no bounded table, and the decompiler inlined invented targets into 446 functions: the same override on that one instruction.
Scripts: Lord-of-the-rings-Decryption `tools/ghidra/LotrSetup.java`, `tools/cpu_seeds_from_audit.py`. Expect the same four causes on any banked 6809 game.
