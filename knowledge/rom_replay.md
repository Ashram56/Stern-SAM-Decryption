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
