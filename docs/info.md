## How it works

smolgpu displays the byte held by smolcpu as two bright cyan hexadecimal digits on black. The display runs from its own 25.2 MHz clock. It generates 640 by 480 VGA at a nominal 60 Hz, with negative sync. A stopped CPU can leave a result on screen or a movie playing.

The eight inputs carry a level, not a strobe. After synchronization, four identical samples qualify the first byte and each change. Repeating the same byte has no effect. The display commits prior requests at the start of vertical blanking, never halfway through a picture. There is no acknowledgement.

- **Raw:** All 256 bytes are literal. Only the exact startup sequence `00 25 5A 3C` unlocks extended operation. A mismatch locks raw until the display is reset. The key bytes themselves display literally.
- **Extended:** `80` through `8F` control playback. Bits 1:0 select one of four banks, bit 2 pauses and bit 3 selects the whole flash, ignoring the bank. `90` enters graphics. Other bytes outside graphics are literal.
- **Graphics:** `90` starts a full hidden-page upload. For each byte, send `An` with the high nibble, then `Bn` with the low nibble. `91` presents a complete update. The old front becomes the new back without copying. Once both pages are valid, `92` starts a patch. Send `Cn Dn` for row 0 to 119, `En Fn` for byte column 0 to 79 (high nibble first for both), then one or more byte pairs. Seek again before crossing a row. `00` exits to extended hex. Video and graphics are mutually exclusive.

Both image modes expand each 160 by 120 source pixel to a 4 by 4 block. Color bits from high to low are red, green, blue and intensity. Intensity supplies the low bit of all three output channels. Each row uses 80 bytes at a 128-byte stride. Flash pairs adjacent pixels, left first. Each eight-byte RAM group pairs pixels 0 and 8, 1 and 9, through 7 and 15, with the earlier pixel in the high nibble.

## How to test

**Hex without a CPU or display memory**

1. With power off and the host disconnected, attach Tiny VGA and a monitor. Leave the bidirectional header empty. Set `CPU_D0` through `CPU_D7` low. Power up, select smolgpu under reset and verify a 25,200,000 Hz clock.
2. Hold reset low for at least two complete running cycles and release away from a rising edge. Expect black during reset, then cyan `00`. Leave each test value stable for at least 20 ms.
3. Raise only `CPU_D0` to show `01` and lock raw. Then set only `CPU_D1`, `CPU_D3` and `CPU_D5` high for `2A`. Set only `CPU_D7` high for literal `80`. No memory select should go low.

**Linked operation**

1. Test the boards separately first. Keep the link disabled during power changes, discovery and programming. Board A runs unmodified smolcpu from its own program flash. Board B runs smolgpu. Use a fresh linked startup for each program; resetting A alone cannot unlock B.
2. For image tests, prepare B's memories with its controller while the ASIC is deselected. Verify fitted-device startup waits and pin bias first. From known SPI, reset each RAM separately with `66` then `99` in separate transactions. Verify the movie image at flash offset zero and leave flash in SPI with quad enable set. Send serial `35` to each RAM and verify independent scratch patterns in QPI. Use a controlled cold start if the memory modes are unknown. Resetting the display alone does not reset them.
3. Stop programming, idle all selects high and `SCK` low, and release the controller drivers before selecting B under reset. Check B's switches are off, neither controller drives the link or display bus, and B's clock is correct after selection. Hold both boards in reset with running clocks for at least two cycles each. Keep A's debug and halt switches off. Enable the link, release B first and keep A at zero for at least 16 display clocks (allow one refresh manually). Release A away from its rising clock edge.
4. Run a program that sends `25 5A 3C` after the initial `00`. All changing bits of a byte must settle within less than one display clock of the first transition. Allow at least 16 stable display clocks and at least 2 microseconds per symbol. Hold each graphics `Bn` for at least 40 microseconds. Hold `90`, `91`, `00` and any value that must be seen for at least 20 ms. Early changes during a pending transition are ignored, not queued.
5. For video, send `80` and halt A. Expect bank 0 to continue at 15 frames/s, four refreshes per slot. Each bank contains 256 headerless 16 KiB slots, with zero padding to 128 rows. In a separate running program, try `82` for bank 2, `86` to pause it and `88` for the full 1,024-slot loop. Repeating a level does not restart playback.
6. For graphics, send `90`, then `A0 B0` 9,600 times and `91` to present a black RAM B. Repeat just the fill and `91` for RAM A. Send `92 C2 DD E1 F3 AF B0 91` to patch RAM B at row 45, byte column 19. Look for a white block at logical (35,45); (43,45) stays black. Track each physical page separately. A detected error keeps the old picture. Restart with `90` and a full fill or send `00` to exit. For uncertain graphics state in the extended profile, wait 20 ms, send `01`, then `00`, then `90` with the holds above and prime both pages again.
7. Before shutdown, exit to hex or reset B with its clock running. Verify all selects high. Disable the link before changing power and deselect B before the controller takes back the bus. For known QPI, use a verified quad `F5` to return each RAM to SPI before warm reinitialization.

## External hardware

- Tiny VGA Pmod and VGA monitor on B's output header. In bit order 0 to 7: `R1`, `G1`, `B1`, `VSYNC_N`, `R0`, `G0`, `B0`, `HSYNC_N`. Bit 1 of each color is the most significant.
- For image modes, a compatible three-select Tiny Tapeout QSPI Pmod with 16 MiB flash and two PSRAMs on B's bidirectional header: `FLASH_CS_N`, `DQ0`, `DQ1`, `SCK`, `DQ2`, `DQ3`, `RAM_A_CE_N`, `RAM_B_CE_N`. All selects are active low. Check the actual parts, pull-ups, clock load, turnaround and flash clock-rate change before relying on playback or graphics.
- For linked tests, a separately powered GF180 smolcpu board and a normally disabled, powered-off-safe tri-state buffer. Connect A's output bits 0 through 7 straight through the buffer to `CPU_D0` through `CPU_D7`, respectively. Verify voltage compatibility, orientation and driver release first. Share ground, **not VCC**. Never use a cable that joins the two supply rails.
