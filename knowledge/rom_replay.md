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

## A whole SAM machine in Unicorn (from Shrek 1.41, 2027-01-02)
The ROM runs from its reset vector to attract, a free-play game, bonus, match and back, with no stub of the OS: only the interrupts and the board are supplied. Results: 79 lamp effects, 162 display effects, 143 rule values compared with the sheets.

- **Interrupts**: the 4 kHz tick every 250 us (vector 0x18, handler number from the interrupt controller at 0xfffff090), the sound FIQ, and the mains zero-cross bit at 60 Hz (without it the boot waits). When the scheduler spins on the OS tick, skip to the next tick: a game second costs about 0.1 s.
- **Board**: switch matrix answered at the strobe, flash bank register remapped, and a small table model: a coil edge moves the ball (trough, ejects, drop targets). Switches that act when they **open** (Shrek castle guard: record +0xe = 0x800) need the closed state first.
- **Start a game**: free play through the ROM's own `adj_set`, balls in the trough, START pressed. Save the state after the boot, in the lane and in play: every check then starts in 1 s.
- **Unit of the score**: compare deltas of the score on a few shots with the sheet before trusting any value. A value of the sheets missing in a run is first a scenario problem: wait for the intro, validate the playfield (the first hit of a ball refreshes the rules before the handler runs).
- **Forced and natural starts are complementary**: starting each effect alone covers all of them, but effects that read their caller's argument or the state show zeros; re-run the rule scenarios and record what the game starts itself (texts, lamps owned).
- **Find the routine of each lamp**: hook the OS lamp primitives and give each write to the last entered function that calls the lamp library (the return address is wrong: gcc tail-calls them). Compare with the rule table.

Unicorn pitfalls: an `until` address inside an already translated block is missed (return to a fixed trap page instead); mapping memory or clearing the code cache inside a hook crashes (map every region before the run); a code hook fires on a predicated instruction even when its condition is false; do not edit a script while its `spawn` workers start.
