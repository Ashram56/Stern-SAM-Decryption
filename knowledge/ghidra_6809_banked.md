# Ghidra on banked 6809 ROMs (WPC, WPC-95, Whitestar): generic pre-analysis

**Why.** Ghidra's auto-analysis finds a function only from a direct call to it. A banked 6809 ROM breaks that three ways: the CPU sees one 16 KB bank at a time, so code in other banks is raw data; effects, lamp shows and tasks are launched through *inline far pointers* (`JSR far_call ; .dw addr ; .db bank`, `JSR task_create ; .dw id, addr ; .db bank`) that Ghidra reads as opcodes; and calls whose site carries inline arguments never turn their target into a function. On Medieval Madness 1.09c this cost about 200 functions made by hand over eight commits (1,528 to 1,736), and each wrapper length had to be measured in an emulator. Everything below is read from the ROM bytes alone: no emulator, no hand-made list.

**Tools** (`tools/ghidra_6809/`, run with `run_wpc_ghidra.sh GHIDRA_DIR ROM WORK_DIR [LABELS]`, Ghidra 11.2.1 after `install_fix.sh` (which also rebuilds the decompiler: g++, make, bison, flex), python3 + capstone):

| Step | File | What it does |
|---|---|---|
| 1 | `wpc_analyze.py` | Layout (1 MB: banks 0x00-0x3d; 512 KB: 0x20-0x3d; 128 KB: 0x38-0x3d; fixed = last 32 KB at 0x8000, empty banks skipped). Finds every fixed-area wrapper that consumes inline bytes by scanning its body (`ldx n,s ... ,x+ ... stx n,s`), and which inline offsets are code pointers (a slot = a valid far pointer to something that decodes in >= 80 % of the call sites): far call, far jump (never returns: pointer after the call, >= 5 sites), task create (offset 2 of 5 bytes). Writes `inline.csv` (with `ptr_offset` and a name) and `seeds.csv` (with the origin of each seed). Optional `--no-tables` / `--direct`. |
| 2 | `wpc_os_sig.py` | Names the OS routines common to all games: hash of the operand-wildcarded instruction stream (one level of callee shape), so the database holds no ROM byte. `build` from a ROM and a labels file, `match` writes `labels.csv`. `os_signatures/wpc95_os.json`: 26 routines built from MM 1.09c (task_sleep, far_call, task_create*, effect_start, score_add, ...). |
| 3 | `WpcSetup.java` (pre-script) | The old `MMSetup.java`, now driven by `inline.csv`: memory blocks, inline bytes marked as data first, sites disassembled, far/task pointer targets made functions. |
| 4 | `WpcSeeds.java` (post-analysis) | (a) a function at every call target of an already-decoded call; (b) code pointers stored in data tables (stride 3..24, >= 3 records), kept if the entry is already decoded code or forms a clean function; (c) gap fill: uncovered bytes right after a function, kept if they form a clean function ending on a terminator. Functions are named `call_`, `tbl_`, `gap_` so the generic passes can be filtered. |
| 5 | `WpcExport.java`, `wpc_coverage.py` | Decompile (disassembly fallback on failure), `functions.csv`, and the **coverage report** `coverage.md`: ROM bytes covered by no function and no data, split into `code?` (the whole gap decodes, ends on a terminator) and `data?`. Read it at every export: a `code?` gap is a missed entry. |

**Measured on MM 1.09c** (code, 2026-11-30; `rom_private/mm_1_09c.bin`, no labels, seeds or inline table supplied):

| | hand-made run (1,736 functions) | generic run |
|---|---|---|
| inline wrappers | 126 mapped from V1.00 + manual | 137 found; far call 8a05, far jump 8a3f, task creates 8c86 / 8cc0 / 8ce6 / 8d0c / 8d40, 8a58 found as pointer slots |
| functions | 1,736 | 5,186 (2,753 call targets, 437 gap fills, 197 table entries, rest far/task targets and Ghidra's own) |
| of the 1,736 hand-made | | **1,522 found (88 %)**; the 214 missing are almost all sub-entries inside code the run did cover (only 7 lie in a `code?` gap) |
| decompile failures | 0 | 3 (1 decompiler crash, 2 `Overlapping input varnodes`) |
| `code?` gaps left | | 112 gaps, 21 KB of 543 KB non-empty bytes |
| time | days of sessions | 1 min 50 s |

Limits, honestly: (1) the 3,600 functions beyond the hand-made set are not individually verified; spot checks are sensible code, but the generic passes are named so they can be reviewed. (2) The interpreter-style wrappers whose inline length depends on the data (`var` in `inline_calls.csv`, script bytecode) are not detected; they are still listed by hand. (3) Signatures were built from one game: cross-game matching is **not yet validated** (no T2 or LOTR ROM in the cloud session); run `wpc_os_sig.py match` on them and check the result against their `os_labels.csv`. (4) A few bytes after a wrapper that never returns, or code reached only through computed jumps, remain for the coverage report.

**Expected gain on the other games** (inferred, to be measured on the owner's PC where the ROMs are): T2 (WPC, 512 KB, 1,685 functions, 97 hand-measured wrappers, 75 labels) and LOTR (Whitestar, 128 KB, 45 labels) share this layout and the same OS family, so steps 1, 3, 4 and 5 apply as they are and replace the per-game emulator measurement of wrapper lengths and the task-entry seeding; step 2 gets better with each game added (`wpc_os_sig.py build` from the labels a game already has). Add the signatures of a game to `os_signatures/` only as hashes.
