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
