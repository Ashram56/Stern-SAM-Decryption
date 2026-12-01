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
