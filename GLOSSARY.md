# smolgpu

A fixed-function VGA display coprocessor for unmodified smolcpu. Protocol numbers are hexadecimal; coordinates, counts and rates are decimal unless explicitly marked.

## Language

### System

**Target A**:
One routed 1×1 IHP netlist containing memory-free hex, double-buffered partial graphics and autonomous video. Diagnostic builds B (full uploads only), C (160×120 four-color graphics) and D (80×60 four-color graphics) are not substitutes.
_Avoid_: confusing targets with board names

**Board A**:
The GF180 smolcpu host, with its own program flash, data RAM, reset, supply and independent clock. Its eight outputs carry the **CPU level**; its input switches 7 and 6 are DEBUG and HALT, not data wiring.
_Avoid_: RAM A

**Board B**:
The IHP display board, with its own power, reset and **pixel clock**, Tiny VGA output and optional display-local memory Pmod. Only the hex demonstration works without that Pmod.
_Avoid_: RAM B

**Display bus**:
The three-select QSPI Pmod on **Board B**. The flash is read-only to the ASIC; **RAM A** and **RAM B** alternate roles, not wires.
_Lives in_: `uio[7:0]`; DQ3…DQ0 are bits 5,4,2,1; SCK bit 3; active-low flash/RAM A/RAM B selects bits 0,6,7

**Handoff**:
Transfer of exclusive **display bus** ownership from B’s management controller to B’s ASIC after initialization and driver release. It does not transfer control of A’s memories.

**Flash SPI with QE**:
Flash command mode with quad output enabled: one lane for opcode and address, four for returning data (1-1-4). Not RAM QPI.

**RAM QPI**:
Per-PSRAM mode using four lanes for opcode, address and payload (4-4-4). A B reset is not a device-mode reset.

### Host protocol

**CPU level**:
Persistent output value from **Board A**. Two OUT instructions writing the same value do not create a second observable change.
_Unit_: 8 bits, `00`…`FF`
_Lives in_: `A.uo_out[7:0]` → `B.ui_in[7:0]`

**Symbol**:
One intended **CPU level** held stable on the wires. Software minima are 2 µs ordinarily, 40 µs after `Bn`, 20 ms for `90`, `91`, `00` boundary commands or any level that must display.
_Avoid_: OUT count, RAM write

**Qualified event**:
The first valid byte (including zero) or a changed byte after four identical valid second-stage samples. This is not guaranteed atomic under arbitrary skew.
_Unit_: one event per accepted change, not one per refresh

**Raw profile**:
Literal two-digit bright cyan hex, high nibble left, with no display bus transactions. First real zero arms the startup key; mismatch locks all 256 literals until B reset.

**Extended profile**:
Interpretation enabled only by `00 → 25 → 5A → 3C` at startup. Outside a **graphics session**, `80`…`8F` control playback, `90` enters graphics and all other levels are hex, including `C0`…`FF`.

**Graphics session**:
Latched interpretation of qualified changes as commands or fields until EXIT or B reset. Fields never select a movie or leak into hex.

**Token**:
One **qualified event** interpreted by the graphics parser. `An Bn` carries one complete packed byte, not two **writes**.
_Unit_: one 8-bit value; `n` is one 4-bit nibble

**BEGIN**:
`90`, a request to enter graphics or restart a full hidden-page replacement. Only fresh entry sets both pages invalid; replacing a page does not erase the visible image.

**PATCH**:
`92`, start addressed, nonempty byte runs on a valid **back** when both physical pages are primed. Runs do not wrap to the next row.

**SET_ADDR**:
Ordered `C D E F` tags for row high/low then byte-column high/low. A seek needs following data; it does not itself write.
_Unit_: row 0…119, **byte column** 0…79, checked before narrowing

**Write**:
A complete byte transfer to the **back**. A pending byte is not retired until its transaction ends with CE# high.
_Unit_: 8 payload bits, two **tokens**, one occupied write opportunity
_Avoid_: CPU OUT, symbol

**PRESENT**:
`91`, a request to freeze a completed **back** for exactly one **swap**. A request is not itself a visible update.

**EXIT**:
`00` in graphics, abandoning the session and both page validities for extended hex `00` at **commit**. Outside graphics, zero is a literal.

**Fault lock**:
A detected malformed or unsafe transfer prevents presentation and invalidates the affected **back**, retaining the **front**. BEGIN or EXIT recovers; there is no acknowledgement or checksum.

### Pictures and memory

**Logical pixel**:
One source color replicated into a 4×4 physical block in either image mode.
_Unit_: `sx` 0…159, `sy` 0…119; one 4-bit **RGBI** code

**RGBI**:
Shared fixed 16-color code `r g b i` from bit 3 to bit 0. The RGB222 output channels are `ri`, `gi`, `bi` with intensity as each low bit.
_Unit_: index `0`…`F`; channels 0…3, scaled by 85 for 8-bit previews

**Frame**:
One complete source image, not a scan of the monitor. A displayed frame may survive many **refreshes**.
_Unit_: 160×120 logical pixels, 9,600 useful bytes

**RAM A**:
Physical display PSRAM selected by `RAM_A_CE_N` on **Board B**. Initially assigned invalid **front**, second to be primed.
_Lives in_: select `uio[6]`

**RAM B**:
Physical display PSRAM selected by `RAM_B_CE_N` on **Board B**. Initially assigned invalid **back**, first to be primed.
_Lives in_: select `uio[7]`

**Page**:
One physical PSRAM framebuffer starting at byte zero. Each of 120 rows uses 80 bytes of a 128-byte stride; 48 padding bytes remain untouched.
_Unit_: 15,360 allocated bytes, last useful address `0x003BCF`
_Avoid_: flash bank, device-internal page

**Front**:
The read-only display role of one physical **page**. An invalid front shows black with sync, without reads.

**Back**:
The other physical **page**, the only permitted write destination. Its previous image can differ from the front; software tracks history per physical chip.

**Prime**:
Establish one page’s validity by presenting a complete 9,600-byte upload. Fresh sessions prime B then A before any PATCH.

**Swap**:
One atomic exchange of **front** and **back** at an eligible **commit**, without copying or clearing the old front.

**Group**:
Sixteen horizontally consecutive logical pixels in one RAM scan burst. Eight bytes pair positions k and k+8 within the group, high nibble first.
_Unit_: group 0…9, k 0…7, 64 physical pixels

**Byte column**:
Horizontal RAM byte index `8g+k` in a row, not an x coordinate. It contains logical pixels `16g+k` and `16g+k+8`.
_Unit_: 0…79, 7 bits; 7 row bits plus 7 column bits form a 14-bit cursor, row 120 denotes full completion

**Flash bank**:
One independently looping range in the 16 MiB display flash. Selection uses bits 1:0 of the video level.
_Unit_: bank 0…3, 4 MiB or 256 slots each
_Avoid_: RAM page

**Slot**:
One headerless flash **frame** with adjacent pixels high-left, 128 rows of 128 bytes including zero padding. Slot zero begins at byte zero.
_Unit_: 16 KiB, 10-bit index 0…1023
_Avoid_: write opportunity

**Full span**:
Playback over all 1,024 **slots** regardless of bank bits, requested by control bit 3. Changing ignored bank bits does not restart playback.

**Playback phase**:
Position within four unpaused refreshes of one **slot**. Control bit 2 pauses both slot and phase, not scanout.
_Unit_: 2 bits, 0…3

### Timing and evidence

**Pixel clock**:
The external B run clock that advances the raster. Its nominal period is not the 20 ns hardening constraint.
_Unit_: 25,200,000 Hz, one pixel period T ≈ 39.68 ns
_Lives in_: `clk` on **Board B**

**Refresh**:
One complete VGA raster including blanking. `(x,y)` denotes the output pixel launched at an edge before incrementing counters.
_Unit_: 800×525 periods, x 0…799, y 0…524; 640×480 active, nominal 60 Hz

**Commit**:
The `(0,480)` edge selecting prior requested state for the next visible raster. An otherwise eligible event on that edge is too late for that snapshot.
_Unit_: once per **refresh**

**Write opportunity**:
The reserved interval starting at x=652 on any of 525 lines for one previously pending **write**, ending at x=676. An event at x=652 misses that cutoff.
_Unit_: one byte maximum per line; scheduled upper bound 824 T after qualification before extra latency

**Visible update rate**:
Committed moves per second for the aligned 16×16 object after priming. Measure separately from PRESENT spacing, full redraws, 15 fps video and the 60 Hz raster.
_Unit_: goal ≥15 visible moves/s, not an achieved result
