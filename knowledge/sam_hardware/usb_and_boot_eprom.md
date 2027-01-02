# SAM CPU board: USB host chip firmware and boot EPROM

Found on Shrek 1.41 (Stern 2008) and the boot EPROMs 01.02 to 03.10. Fact tags inline.

- **The USB host controller has firmware inside the game ROM** (code): the OS uploads two banks to an AT43USB380 (name from the manual's parts list, external) and waits for the answer `GOOD`. Shrek: 8,564 bytes at 0x56be0 and 6,500 bytes at 0x55278, upload routine 0x0104227c. The words are 16 bits; no instruction set for this chip was found in the sources reached. List it in the boards inventory of every SAM game: it is an independent processor whose firmware is in the ROM, so the "no firmware" exception does not cover it by itself. Only the USB service menus and the update use it.
- **The boot EPROM is a stand-alone USB updater** (code): DIP switch 8 ON runs it; it erases the game flash and programs it from a USB key. The game never reads it, so no game needs a particular version; take the newest (03.10) unless the flash chips of the board say otherwise. Same layout as a game image (OS part, second part copied to 0x01000000), so the same Ghidra pipeline exports it.

## Differences of a 2008 image from later SAM games (code, Shrek 1.41)
Glyph records of 8 bytes; image formats 8 and 10 in use; 15 sound opcodes; lamp bit maps are MSB first: lamp n is bit 7 - ((n - 1) & 7) of byte (n - 1) >> 3. Check these before reusing a reader written for a later game.
