# SAM: default-display deffs, and table seeds that are code fragments

Two lessons from Star Trek LE 1.61 (addresses are that ROM's; find the same routines by name in another SAM ROM).

## 1. Bit 0 of a deff descriptor = "default display"
- A display effect (deff) descriptor has a flag bit 0: **default display**. `deff_start_ex` remembers the deff id when the bit is set, and `deff_stop` restarts that remembered deff once the running one ends. So the background screen of a mode comes back by itself; it is not started again by game code.
- Consequence for reading the rules: **a default-display deff has no direct `deff_start` caller**, and a "no gameplay caller" search will wrongly mark it unused (Star Trek: deffs 0xdb and 0xdd..0xe1 looked dead for this reason, at first).
- Who chooses it: a **lampshow table evaluated through `rules_refresh_request`** (Star Trek: function 0x010082d8, table 0x040d581c; one record per state, the record picks the deff). To find the rule behind a default screen, read that table and the evaluating function, not the callers of `deff_start`.
- Replay note (`knowledge/rom_replay.md`): in a replay, run the evaluator with the state set, otherwise the default display never appears.

## 2. Seed pass: do not create a function for a code fragment
`tools/ghidra_arm/seeds.py` seeds code pointers found in data tables. Some of those are not functions but **switch cases and loop labels inside a larger function**. Seeded as functions they decompile with `unaff_` / `in_stack_` variables and duplicate code of their parent (Star Trek: 993 of 1,404 anonymous functions; e.g. 0x01052804 inside 0x010527a0).
Rule for the pass (tested on Star Trek, 1,235 addresses dropped, 4,424 functions left, 169 anonymous):
- **Skip a seed that has no prologue (`push {..., lr}`), no call to it (no BL / B to it), and lies in the body of an earlier function.**
- **Exception: keep the targets of thunk stubs** (`thunk_FUN_*`; 28 on Star Trek, e.g. 0x000014ec): they are real callees reached through the thunk, so they pass the rule even without a prologue.
- Read a remaining fragment as part of its parent's decompile.
Status: the skip rule is in the Star Trek session's `STSetup.java` and its list `rom_data/fragment_seeds.csv` (address, parent) but **not yet committed** (checked 2026-12-02): port the code to `tools/ghidra_arm/STSetup.java` when it is.
