# SAM: default-display deffs, and table seeds that are code fragments

Two lessons from Star Trek LE 1.61 (addresses are that ROM's; find the same routines by name in another SAM ROM).

## 1. Bit 0 of a deff descriptor = "default display"
- A display effect (deff) descriptor has a flag bit 0: **default display**. `deff_start_ex` remembers the deff id when the bit is set, and `deff_stop` restarts that remembered deff once the running one ends. So the background screen of a mode comes back by itself; it is not started again by game code.
- Consequence for reading the rules: **a default-display deff has no direct `deff_start` caller**, and a "no gameplay caller" search will wrongly mark it unused (Star Trek: deffs 0xdb and 0xdd..0xe1 looked dead for this reason, at first).
- Who chooses it: a **lampshow table evaluated through `rules_refresh_request`** (Star Trek: function 0x010082d8, table 0x040d581c; one record per state, the record picks the deff). To find the rule behind a default screen, read that table and the evaluating function, not the callers of `deff_start`.
- Replay note (`knowledge/rom_replay.md`): in a replay, run the evaluator with the state set, otherwise the default display never appears.

## 2. Seed pass: table seeds that are code fragments (finding observed; the fix is NOT validated)
Finding (observed on Star Trek, 1,235 rows in the session's `rom_data/fragment_seeds.csv`, address and parent function): the data-table seed pass of `tools/ghidra_arm/seeds.py` seeds addresses that are switch cases or loop labels inside a larger function. `STSetup.java` then creates a function there: the parent is cut and the fragment decompiles with `unaff_` / `in_stack_` variables (993 of the 1,404 anonymous `FUN_` functions). Working rule until a fix is proven: read the parent's decompile, not the fragment's.

**Failed experiment (reverted):** skipping every seed with no prologue, no call and lying in the body of an earlier function removed 28 functions that carry names (real functions entered by a tail branch, not only thunk targets). So that rule is wrong as stated.

**Safer variant, inferred, not run:** skip a fragment seed only when (a) it is not in the names / signatures lists and (b) its address is inside the body of the previous function as computed by a first pass; regenerate and **compare the set of named functions before and after: it must be identical**. Until that comparison passes, do not change `STSetup.java` or the committed export.
