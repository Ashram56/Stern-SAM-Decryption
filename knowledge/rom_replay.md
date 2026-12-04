# ROM replay: running the ROM's own code is a source, a PinMAME capture is not

**Owner rule (Vincent, 2026-11-30), refining the STRICT RULE point 4.** Executing the ROM's own code in a CPU emulator (Unicorn, or an equivalent that only executes instructions: Qiling, a hand-written 6809 / ARM core) and logging what the code does (calls to lamp, coil, sound and DMD routines, writes to I/O, RAM it reads and writes) is an accepted source. It is the ROM talking: every logged value is produced by the ROM's instructions, so it can cite the address that produced it. Label it **`replay`**.

It stays distinct from a **capture**: a PinMAME / MAME run of a whole emulated machine (its frames, renders, traces, audio) is still forbidden as a source, last resort only, after an impasse and with Vincent's prior approval in `docs/pinmame_waivers.md`. The line: in a replay you supply the stubs and the state and you can say why each output appeared; in a capture the emulator's hardware model produces it.

## What a replay must record

- **Tool and entry**: the script (path in the repository), the ROM (SHA1), the entry address and the instruction budget.
- **State**: everything set before the run: RAM words written (with the code address that reads them), registers, the stubs and their return values, the RNG draw, the fake tick. A replay without its state is not reproducible and does not count.
- **Cited addresses**: each logged call with the ROM address of its call site.
- **Label**: `replay` in the `source` column or key, or in the first lines of a text file (`source: replay, tools/replay_x.py, entry 3a:4a1b`). `check_strict_rule.py` accepts a declared source that starts with `replay` and names no PinMAME / MAME; anything else it flags as before.

## Limits (write them next to the data)

1. **One path per run.** A replay follows the branches its state and stubs select; paths not taken are not shown. Sweep the state (every mode, every random draw, every adjustment value that the code tests) or say which paths were not run.
2. **The state is yours.** OS stubs (`task_sleep`, task create, switch scan, IRQ timing) are your model of the OS; a wrong stub gives a plausible wrong trace. Decompile the stubbed routine and cite it.
3. **No hardware behaviour**: timing from real timers and interrupts, analog sound, DMD refresh and anything a chip does on its own are outside a replay. Use the code's own constants (tick length from the timer setup), not measurements.
4. **Concurrency**: tasks that interleave on the real machine run one at a time here unless you implement the scheduler; say which.
5. **Confirm, do not replace, the decompile**: a replay value is kept when the decompiled routine explains it; a value the code cannot explain is a bug in the replay.

Examples already in the repository's method: [decode_tricks_and_method.md](decode_tricks_and_method.md) section 1 (one routine in Unicorn, forced RNG, simulated game state).

## Lessons from the Tron effect-timing replay (2026-12-04, Tron Legacy; game-agnostic)

1. **Log every variant of an OS call, not the one you know.** A first call log followed `snd_play` only and made ten effects look silent; the ROM also calls `snd_play2`, `snd_play_arg`, `snd_play_after` and `snd_play_chain` (list the OS API's wrappers from the decompile before the run: every function whose body ends in the same resolve routine). Check a log against the decompile by grepping the sound ids an effect uses (`grep "(0x10a" decompile`), not by trusting the absence of a call.
2. **A call missing from a replay is a state question, not a reason to keep the capture.** For each missing call find the guard in the decompile: the caller's argument (the effect's `task+0x30`; run it with each value, `--set 0x30=K`), a random draw (`FUN_0000c6d4(n)` = n percent; the game rolls it and a reference run's draw is forced from the trace), or a loop index. Tron's deff 112 plays 0x100 / 0x102 / 0x104 by argument; a capture that only saw one value had the game play it for all three.
3. **Random-clip effects: run each variant.** Force `random_below(n)` to K and log the first text draw and the last sound per K (`--rng K`); the text of a clip effect comes at the clip's length, so a table of 12 runs replaces a capture-fitted constant for every variant, and the clip pace (3 or 4 ticks a picture) comes from the same run's frame timing.
4. **The emulator's tick is not the ROM's.** The ROM counts 0x40 timer interrupts of 250 us per OS tick (16.000 ms); a PinMAME run of the same game steps ticks at about 16.26 ms and not even constantly. Take lengths and offsets in ticks from the replay, and run trace tests at the reference's pace (an environment variable for the game's tick), never fit the ROM's tick to the capture.
5. **A lamp-effect start is not a plain call.** The effect starter (Tron `leff_start` 0x87ac) refuses a new effect when a running one shares a lamp group or coil group with higher priority (or equal priority without the "replaceable" flag), stops the lower ones it overlaps, and the ending of an effect that owns a group sets the lamp-rules refresh flag. Model it from the ROM's effect table (record per effect: lamp group, coil group, flags, priority), not from flashers seen in captures; empty effect functions end at once and claim nothing.
6. **Long replay jobs must be started with the harness's own background mode.** Processes started with `nohup ... &` from a tool call died every time the MCP servers reconnected (three times in one session, each costing about 20 minutes of runs); the same command started with the tool's `run_in_background` survived. Split a replay by deff range into one process per core, write one output file per process, merge afterwards, and make the tool resumable by range.
