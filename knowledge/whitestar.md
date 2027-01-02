# Whitestar (6809 CPU board, 6809 display board, ARM7 sound board): taking a second game apart

*Résumé (FR).* Ce qu'un deuxième jeu Whitestar a appris : même système d'exploitation à des adresses décalées, l'effet n'est pas ce qui circule
sur le bus, et le rejeu des deux cartes donne les textes et le dessin séparés, sans rien effacer à la main.

Measured on Ripley's Believe It or Not! (CPU 3.20, display 3.00), compared with Lord of the Rings. Addresses are examples: find yours.
Ghidra and the 6809 method: [wpc_6809.md](wpc_6809.md), [ghidra_6809_fix.md](ghidra_6809_fix.md), [ghidra_6809_banked.md](ghidra_6809_banked.md).

## 1. What two games share (code)
- **Sound firmware.** `bios.u8` is byte for byte the same file in both games: compare the hash first, the decompile carries over. Only the small script ROM
  (`u7`) and the samples are the game's.
- **CPU operating system.** Same routines at shifted addresses. Match each routine to its twin, then check the number of inline argument bytes in the code of
  the routine itself (it moves its own return address). Far call: 3 bytes (address, bank). Task sleep: 1. Task start: 4 or 5.
- **Display firmware.** Same structure, other addresses.
- The CPU's bank register is `$3200`; banks sit at 0x4000-0x7FFF, the top 32 KB are fixed.

## 2. The effect number is not on the bus (code)
The CPU holds a table of effects (193 records of 5 bytes in the example). The display board never receives that number. It receives bytes:
an opcode, an object number, parameters. Example: `9B nn ...` shows display object `nn`, `9C` ends the scene.
- One effect sends several objects in a row; one object serves several effects. Keep **two tables**, effects and objects, and a third for the senders.
- To recognise a scene from outside the board, the object is the key. For a few objects one parameter byte also changes the picture (a continent, a multiplier):
  sweep each byte the object reads and compare the pictures.
- Each object's record says what happens when the same number is sent again (restart, or only refresh the values).
- Some objects are never sent by the CPU, and some effects have no launcher: list both, do not drop them.

## 3. Replaying both boards (replay)
Two 6809 cores running the two ROMs, joined by the bus latch, are enough: no emulator of the machine. About 50 times real time in C++.
- **Find the one routine that draws characters on the display board and hook it.** In the example a single routine draws every character. Logging its
  arguments gives each text, its box and its font, with no image recognition.
- **Then run the same object a second time with that routine skipped.** The result is the drawing alone, including the dots under the text.
- Trap: for still pictures the board may draw the text once into a background page and copy that page on every frame. The hook then fires before the frame it
  belongs to, and the log looks empty. Follow the copied pages too.
- Trap: a few big numbers are drawn as pictures, not characters. They stay in the "drawing alone" run.
- Trap: the two runs can slip by one frame. Match frames by likeness, not by index.
- Free play needs its checksum as well as its setting; put balls in the trough before starting a game.
- Values shown by an object asked for directly are mostly 00: a text box measured that way is a **minimum**.

## 4. Order that worked
1. Hash every file against the games already decoded.
2. Profile file for the Ghidra script (inline arguments, far call, menu dispatchers); no game address in the script.
3. Walk from the vectors and every code-pointer table; each seed carries its reason.
4. Zero Ghidra failures is not coverage: also count the bytes nobody explains (0.57 % CPU, 5.08 % display in the example).
5. Bus opcodes, objects, effects, senders; then the replay.
6. Export the C with the meaning of inline arguments as comments (which effect, sound or coil a call names): it is what makes rules readable.

Last updated 2027-01-02.

## 5. Closing the "unexplained bytes" list

The goal is not zero bytes: a ROM keeps dead code, unused texts and pictures. It is **no byte without a class**, in a CSV: pointed by a table, text, picture, script, table, dead code, unreachable, filler.

- **First fix the walker, then classify** (code). Three causes hid live bytes: raw sprites have 2 to 4 planes stored one behind the other while the header gives the size of one; a task's end routine is pushed on its
  stack **byte by byte**, so no 16-bit reference to it exists; a script can be put into a task that already runs (`ldy #script`, store at the task's script field), not only given at its start.
- **Record the first reader of each ROM byte in the replay** (address and PC), starting after the power-up checksum, which reads everything. A byte read has its explanation; a byte never read proves nothing.
- **Record the routines that run** too: some "routines with no reference" do run; the others split into "address written somewhere" and "written nowhere" (inferred: dead).
- Full-screen pictures that follow each other with no remainder and no pointer are a **dropped animation**: render the sheet, the owner will want to see it.

Control games worth having besides one per rule: every award of a grid (force all of a line but one item, let the ROM award it), every result of a random draw (the draw depends on the instant: fork the same state with
different waits until each result has come out), the end of each mode, and four players. While a timed mode waits, pulse a harmless switch every few seconds, or the ROM starts its ball search.

## 6. Controls of the common WPC tool, ported (e4c10ff, 2027-01-02)

The Whitestar scripts are not the WPC ones, so "the common tool was updated" says nothing about a Whitestar export: port the **controls**, export again, compare with `wpc_export_diff.py`.

- **Empty routines: the answer is not always the carry.** After the carry, try the registers the routine writes, in the order Y, X, U, D, B, A: a table lookup (`ldy b,y ; rts`) then shows its pointer and every caller shows where it
  reads and writes. Declare it with `updateFunction(..., CUSTOM_STORAGE, ...)` in one call; `setReturn` alone on a void routine is ignored for X, Y and U.
- **ARM sound firmware: instructions decoded but held by no function.** The prologue scan (`stmfd sp!`) misses leaf routines reached through the script opcode table. Make a function at each start, and drop the ones that run
  into bytes that do not decode. Any game that ships the same sound firmware has the same gap: check its export.
- List the comments the decompiler drops (merged statements) after the routine, or an annotated argument goes missing without notice.
- **6809 instruction fix (d485bfb) checked on a Whitestar ROM:** `install_fix.sh full` ends with `0 opcodes differ`, 0 failed routines on both 6809 boards. About 70 CPU routines hold one of the seven corrected instructions, most of them DAA; the far larger number of changed routines is BHI / BLS, now written as one comparison. `wpc_signed_sites.py` assumes the WPC banks: on Whitestar take the sites from the export's own instruction list. The sound board is an ARM: not concerned.
- **Decompiler fix (aa45905) checked on the same ROM:** it builds and the two 6809 boards export with 0 failed routines. Only 8 CPU and 2 DMD routines changed: the cspec used here already had `<deadcodedelay space="register" delay="2"/>`, added earlier because of zeros of this kind (inferred: it hid part of the bug). In `cuts.csv`, `conditional branch folded` is mostly tests written as an expression; read first the routines with the header `Condition decided by a constant`. Two harmless causes: a byte read in ROM, and a memory test (write, then read back).
