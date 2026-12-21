# smolgpu

VGA coprocessor for smolcpu with hex output, double-buffered graphics and flash video.

One routed 1×1 IHP design must continuously drive 640×480 VGA at nominal 60 Hz from unmodified smolcpu’s one-way byte link, showing memory-free hex, tear-free partial graphics on two PSRAMs or autonomous 15 fps flash playback even after CPU halt, both image modes at 160×120 in 16 colors.

This is the **Target A specification**, not a test result. See the [glossary](../GLOSSARY.md). Protocol bytes and masks are hexadecimal; coordinates, counts and rates are decimal. Board A is the GF180 host; Board B is this display project. RAM A and RAM B are both on Board B.

## Pinout

Directions are relative to `tt_um_starhopp3r_smolgpu`. Board A output bit i connects through the isolator to Board B input bit i. The other headers follow Tiny VGA and the **three-select** TT QSPI Flash/PSRAM Pmod, not generic quad SPI (research [F2.1](research.md#f2-1), a claim). `_N` denotes active low. Color bit 1 is the MSB.

| Verilog port bit | info.yaml pin | Label | Direction | Meaning |
|---|---|---|---|---|
| `ui_in[0]` | `ui[0]` | `CPU_D0` | Input | CPU level bit 0, LSB |
| `ui_in[1]` | `ui[1]` | `CPU_D1` | Input | CPU level bit 1 |
| `ui_in[2]` | `ui[2]` | `CPU_D2` | Input | CPU level bit 2 |
| `ui_in[3]` | `ui[3]` | `CPU_D3` | Input | CPU level bit 3 |
| `ui_in[4]` | `ui[4]` | `CPU_D4` | Input | CPU level bit 4 |
| `ui_in[5]` | `ui[5]` | `CPU_D5` | Input | CPU level bit 5 |
| `ui_in[6]` | `ui[6]` | `CPU_D6` | Input | CPU level bit 6, not HALT |
| `ui_in[7]` | `ui[7]` | `CPU_D7` | Input | CPU level bit 7, MSB, not DEBUG |
| `uo_out[0]` | `uo[0]` | `R1` | Output | Red weight 2 |
| `uo_out[1]` | `uo[1]` | `G1` | Output | Green weight 2 |
| `uo_out[2]` | `uo[2]` | `B1` | Output | Blue weight 2 |
| `uo_out[3]` | `uo[3]` | `VSYNC_N` | Output | Vertical sync, low for two lines |
| `uo_out[4]` | `uo[4]` | `R0` | Output | Red weight 1 |
| `uo_out[5]` | `uo[5]` | `G0` | Output | Green weight 1 |
| `uo_out[6]` | `uo[6]` | `B0` | Output | Blue weight 1 |
| `uo_out[7]` | `uo[7]` | `HSYNC_N` | Output | Horizontal sync, low for 96 clocks |
| `uio_out[0]` | `uio[0]` | `FLASH_CS_N` | Output when selected | Low selects local flash for read |
| `uio_in[1]` / `uio_out[1]` | `uio[1]` | `DQ0` | Bidirectional | Lane 0, also serial flash MOSI |
| `uio_in[2]` / `uio_out[2]` | `uio[2]` | `DQ1` | Bidirectional | Lane 1 |
| `uio_out[3]` | `uio[3]` | `SCK` | Output when selected | Shared memory clock, idle low |
| `uio_in[4]` / `uio_out[4]` | `uio[4]` | `DQ2` | Bidirectional | Lane 2 |
| `uio_in[5]` / `uio_out[5]` | `uio[5]` | `DQ3` | Bidirectional | Lane 3, quad nibble MSB |
| `uio_out[6]` | `uio[6]` | `RAM_A_CE_N` | Output when selected | Low selects physical RAM A |
| `uio_out[7]` | `uio[7]` | `RAM_B_CE_N` | Output when selected | Low selects physical RAM B |
| `clk` | — | — | Input | Board B pixel clock, rising edge |
| `rst_n` | — | — | Input | Sample low to reset Board B |
| `ena` | — | — | Input | High when selected; low releases BIDIR |

No spare header pins. Ignore unused input paths; assign every output and enable deterministically, with unused data bits zero. `uio_oe[i]=1` drives bit i; zero releases it. The quad nibble from MSB to LSB uses bits **5, 4, 2, 1** in both directions.

| Project phase | `uio_oe` | Ownership |
|---|---|---|
| Deselected, even with clock stopped | `00` | All eight released; request `uio_out=C1`, `uo_out=88` locally |
| Selected, sampled reset or idle | `C9` | `uio_out=C1`: all selects high, SCK low, DQ released |
| Serial flash opcode and address | `CB` | Also drive DQ0 only |
| Quad RAM opcode, address and write data | `FF` | Drive all four DQ |
| Dummy clocks and quad returns | `C9` | ASIC drives only selects and SCK; selected memory supplies return data |

## Interface

### Ownership, selection and reset

1. Keep separate USB supplies, program storage, clocks and resets. Use a normally disabled, powered-off-safe tri-state link, short signals and common ground. Reference connector signals are 1–4, 7–10 in bit order, grounds 5/11; leave VCC 6/12 **open between boards**, not on local Pmods. Verify actual pin orientation, levels, load and bias first. Isolate through discovery, programming, reconfiguration and loss of either supply (research [F2.4](research.md#f2-4), a claim, read by OCR).
2. For image modes, B’s management controller prepares B’s display bus **before** ASIC selection. Check cold ramp and CE#/CS# tracking before traffic. Verify RAM CLK and DQ stay low through the reference ≥150 µs power-up wait. Check the fitted parts’ select and programming delays independently. From known SPI, issue separate `66`, `99` frames to each RAM without intervening commands to that chip. Test ≥100 ns select-high guards between and after reset frames, not as a substitute for fitted-part limits. Program and verify each board’s own flash at offset zero with its own programmer. Keep B flash in SPI with QE verified, not QPI. Enter QPI with serial `35` on each RAM separately; check distinct scratch patterns outside the pages with `38` and `0B`. Leave both in QPI (research [F1.5](research.md#f1-5), a claim).
3. Stop programmer peripherals, idle selects high and SCK low, then release **every** host driver before selection. Verify external select pull-ups and independent control of DQ and selects; manual input mode alone is not proof of release. Prevent automatic firmware overrides; check both MCUs, B switches off, manual inputs and zero Pico BIDIR enables during operation. Only the selected ASIC initiates display transfers. Break before make with SCK low and at most one select low. Hex has no transactions. Video never selects RAM; graphics never selects flash (research [F2.8](research.md#f2-8)).
4. With running clocks hold A reset for ≥2 complete A cycles, HALT and DEBUG inputs low. Select B under reset; hold B reset through ≥2 complete pixel cycles. After ownership checks, enable the link with both reset. Release B first, hold A at zero ≥16 B clocks (one refresh manually), then release A away from its rising edge. The first active B edge launches (0,0). Reset black `88` is followed by one complete **visible hex 00** raster, even if the first real sample is nonzero.
5. B reset aborts transfers, returns the bus to idle, resets raster, qualification, startup profile and playback phase, discards parser state, pending requests, write and prefetch validity, and invalidates both pages. Interrupted writes may have changed bytes. Deselect masks drive without waiting for another clock; the shuttle may not forward the local idle values. Reset on every selection; never infer memory mode from ASIC reset. A-only reset changes the CPU level, not B’s startup profile.
6. Stop via EXIT or a committed nonmedia level before halting A, or reset B with clock running if A cannot send. Allow A’s boundary halt to drain before stopping its clock. Verify all selects high, isolate before power changes and deselect before MCU reacquisition. From **known** RAM QPI, use verified quad `F5` to return to SPI before reinitializing. For unknown state use controlled cold start, then verify handoff again (research [F1.5](research.md#f1-5), a claim) (research [F1.6](research.md#f1-6), a claim).

### CPU level and visible state

The CPU level is a persistent asynchronous byte, not a write pulse. There is no ACK, checksum, readback or timeout. Two identical OUTs produce one observable level. Decode every qualified event at pixel-clock speed; separately snapshot the visible source, digits, front, slot and phase at **commit**, the edge (0,480). Freeze them for the next active raster. A free commit uses requests from before its edge; a new event on that edge can affect only a later commit. BEGIN, PRESENT and EXIT freeze their accepted request until commit. While one is pending, consume and ignore further changes, **including on its commit edge**; a held ignored token never executes later.

| Context | Level or sequence | Result |
|---|---|---|
| Startup | First real `00`, then distinct `25 → 5A → 3C` | Arm then unlock extended profile only on this exact sequence. Show each partial match and `3C` literally if committed. Ignore repeats. |
| Startup mismatch | First real nonzero, wrong change or return to zero mid-key | Lock raw until B reset. Send `01` after initial idle to force lock. No timeout. |
| Raw locked | `00…FF` | Literal hex, even for command values, with or without the memory Pmod. |
| Extended, outside graphics | `80…8F` | Autonomous flash video: bits 1:0 bank, bit 2 pause, bit 3 full span ignoring bank. |
| Extended, outside graphics | `90` | Request fresh graphics at commit. |
| Extended, outside graphics | All other values | Literal hex, including `3C`, `91`, `92`, `C0…FF`. Leaving video at commit resets playback phase. |
| Inside graphics | Changed symbols only | Interpret only the graphics grammar below. No accidental source selection. |

**Hex.** Draw two bright cyan RGB222 (0,3,3) digits on black, high nibble left, leading zero. With sync inactive, lit=`EE`, unlit=`88`. Cyan bypasses RGBI. In 32-pixel cells, place 5×9 digits at (128,96) and (352,96). Horizontal a/g/d occupy columns 1–3 on rows 0/4/8; vertical f/b occupy columns 0/4 on rows 1–3 and e/c on rows 5–7. Other cells are black. For `0…9 A b C d E F`, mask bits 6…0 = g…a: `3F 06 5B 4F 66 6D 7D 07 7F 6F 77 7C 39 5E 79 71` (research [F5.3](research.md#f5-3)).

**Video.** Entering or changing effective range selects its first slot (256 × bank or zero) and phase zero, even if paused. Otherwise each unpaused commit advances the two-bit phase; 3→0 advances one slot modulo the selected range. Pause freezes phase and slot, not reads or sync. Repeats never restart. `82` plays bank 2, `86` pauses it, `88` plays full span. To restart, commit a nonmedia level for a displayed frame before reselecting. A sub-frame stop can be missed. Direct switch polling on A maps its inputs 0–3 to the low nibble; intermediate levels from bounce can take effect. A separate start-and-HLT program must leave video running.

### Image layouts

Both modes cover 160×120 logical pixels, each held for 4×4 physical pixels. For active (x,y), `sx=floor(x/4)`, `sy=floor(y/4)`. Index bits 3…0 are r,g,b,i. Output channel codes are `2r+i`, `2g+i`, `2b+i`: 16 distinct colors. Each frame has 9,600 useful bytes. Addresses are 24-bit byte addresses, MSB first.

| Property | Flash | Each PSRAM |
|---|---|---|
| Extent | 16 MiB, four 4 MiB banks of 256 slots; 1,024 slots total | One page at byte zero, 15,360 bytes allocated |
| Rows | 128 × 128 bytes per 16 KiB slot; zero padding, including rows 120–127 | 120 × 128 bytes, leave 48 padding bytes per row untouched |
| Payload | Columns 0–79, adjacent pixels, even x high | Ten aligned groups per row, eight bytes each |
| Address | `16384 × slot + 128 × sy + floor(sx/2)` | `128 × sy + 8 × g + k`, `g=floor(sx/16)`, `k=sx mod 8` |
| Nibbles | Left then right | High = x `16g+k`, low = x `16g+k+8` on the same row |
| Indices `0…F` | `01 23 45 67 89 AB CD EF` | `08 19 2A 3B 4C 5D 6E 7F` |

Flash is headerless, with no end marker or embedded palette. Bank/full-span loops last nominally 256/15 and 1,024/15 seconds. The offline packer takes ordered frames, normalizes pixel aspect before fitting at 15 fps, letterboxes in black and quantizes by minimum squared RGB error against the channel codes ×85, lowest index on ties. Support no dither or fixed ordered dithering, one full clip or a bank manifest, repeat modulo length or explicit last-frame hold, black unused banks and reject overflow by default. Provide independent decoders, previews, offsets, lengths, durations, checksum, separate PSRAM helpers and bounds-checked patch encoding. Generate media locally (research [F5.3](research.md#f5-3)).

### Graphics grammar and page ownership

All tokens require a fresh qualified change. Each `n` is one hex nibble. The front is read-only; write only the back. Initially neither physical page is trusted. An invalid front means black RGB with valid sync and no reads; uploads remain possible.

| Token | Preconditions and effect |
|---|---|
| `90` BEGIN | At fresh entry commit set front=A, back=B, both invalid. Within graphics abort unfinished work, retain front and at commit restart a **full** replacement at (row 0, byte column 0). |
| `An Bn` WRITE | High then low nibble of one complete byte. `A1 BB A1 BB` writes `1B` twice. After a swap an `An` at clean ready starts an implicit full fill at the origin. No GPU partner merge. |
| `92` PATCH | Only at clean ready with both pages valid. Enter immediately, require SET_ADDR next. |
| `Cn Dn En Fn` SET_ADDR | PATCH only. Row high then low, byte column high then low. Check untruncated fields, row 0–119, column 0–79. No write before all four tags validate. |
| `91` PRESENT | Complete full fill or nonempty completed patch only, no partial field, trailing seek, write pending/in flight or fault. A front read at request is allowed. Freeze exactly one request. |
| `00` EXIT | Abort unfinished work. At commit display hex `00`, invalidate both pages, return to extended levels. Hold EXIT through its boundary before video or re-entry. |

- **Retirement:** lock chip, address, cursor and byte while pending or active. Advance only on CE# release. Full fills increment through column 79, skip padding, start the next row at zero and stop at sentinel (120,0), exactly 9,600 retires. Never issue the sentinel. No seek or PATCH during a full fill. Present B first, then A; B is visible during A’s fill.
- **Runs:** every seek requires data. Auto-increment within its row only. After column 79 require another seek or PRESENT. Allow disjoint runs, backward seeks and rewrites between completed writes; last retired value wins. One retired byte suffices. The host must supply both colors and restore the previous object on the **physical page being edited**, often two presentations old.
- **Swap:** at commit require the display bus idle. Mark the completed page valid, toggle once, drop stale prefetch, reset parser to clean ready and preserve the old front’s contents and validity as back. No copy or clear. A busy commit cancels the swap and faults; never flip mid-frame.
- **Fault lock:** a stall alone never faults, even mid-field. An invalid sequence, bad range, overflow, PRESENT with empty or incomplete work, or a new data/address/PATCH/PRESENT token while a write is pending or active inhibits swaps and invalidates the affected back, not the front. Discard unissued work; finish any active transaction unchanged unless reset. Outside a pending boundary, BEGIN and EXIT are abort controls even in fault lock. Recover with BEGIN and a full valid replacement, or EXIT then re-prime both. No guarantee of detecting every lost or repeated token.
- **Edge priority:** sampled reset overrides transactions. An abort or fault qualifying exactly at x=652 cancels the queued write **before** assertion; once launched it finishes. At x=676 the previous busy state still rejects PRESENT, even as the byte retires. At x=677 normal eligibility resumes **if no fault occurred**. These are separate from the pending-commit rule above.
- **Ambiguous EXIT:** if already extended but state is uncertain, drain ≥20 ms, send `01` ≥2 µs, `00` ≥20 ms, then `90` ≥20 ms and re-prime. `01` deliberately faults graphics or may briefly show hex outside it; it makes zero a fresh change even if a prior `00` was ignored. For unknown profile coordinate reset and unlock again. See [ADR 0001](adr/0001-level-link.md).

## Timing

**Run clock:** `info.yaml` sets `clock_hz: 25200000` on Board B. **Hardening target:** the digital flow configuration’s `CLOCK_PERIOD` stays **20 ns** on `clk`. These are distinct requirements, not measured results. One rising-edge domain, no internally generated clocks. All coordinates below denote the pixel launched from the pre-increment position. One pixel period T ≈39.68254 ns. Verify actual frequency, duty, jitter and retention after each selection; a firmware request is not a measurement (research [F2.3](research.md#f2-3), a claim) (research [F2.7](research.md#f2-7), a claim).

| Axis | Active | Front porch | Low sync | Back porch | Total |
|---|---|---|---|---|---|
| x, pixel clocks | 0–639 | 640–655 | 656–751 | 752–799 | 800 |
| y, lines | 0–479 | 480–489 | 490–491 | 492–524 | 525 |

Advance y on x wrap; line rate 31.5 kHz, 420,000 clocks per 60 Hz refresh. Register color and sync together; force RGB black throughout blanking. Never stop the raster for CPU, memory or pause. A known internal miss blacks the affected pixels and recovers next line. Missing, wrongly configured or corrupt memory can supply arbitrary colors; do not infer presence. Returned DQ must never influence control.

### Host and commit timing

Synchronize each CPU bit through two B flops. Stage one feeds only stage two. Flush reset fill, keep the previous qualified level through changes, and accept the first valid whole byte (even zero) or a changed byte on the fourth consecutive identical valid second-stage sample. No hardware switch debounce on B. For the nominal test convention, if the first stage first captures a settled word at edge E, stage two has it after E+1 and the consumer samples at E+2…E+5. Event processing is on the last sample, not a later refresh. Under the conditional synchronization model allow up to 7T from settled pins, not a metastability guarantee (research [F4.4](research.md#f4-4), a claim).

| At Board B pins | Minimum hold | Nominal B periods, rounded up |
|---|---:|---:|
| Ordinary symbol, including PATCH, each address tag, `An` | 2 µs | 51 |
| Every `Bn` before any change, even PRESENT | 40 µs | 1,008 |
| `90`, `91`, `00` boundary commands or any level that must show | 20 ms | 504,000 |

Require transition spread <1T and ≥16T settled per intended symbol in addition to software holds. No multi-bit atomicity under arbitrary skew or metastability. Check fast A against slow B including uncertainty; adjacent OUTs are not generally safe (research [F4.2](research.md#f4-2), a claim). A retained request waits 1…420,000 clocks from event to commit, then 45 lines (36,000 clocks) to next active origin. Shorter-lived ordinary levels can be superseded. Holds guarantee a commit opportunity at nominal timing, not instantaneous display.

### Display bus schedule to verify

Use one registered set of outputs and enables. Present MSB first ahead of rises, change subsequent output bits on falls; SCK is an output, never an internal clock source. DQ is a timed pixel-domain input, not an asynchronous CPU level. Constrain DQ and the stage-one to stage-two paths; limit asynchronous link exceptions to CPU inputs reaching the first flops. Prepare target line Y=y+1 on y=0…478 and Y=0 on y=524. Do not start **next-line** fetches on y=479…523. Re-read every physical line including vertical repeats, using the target row across wrap. In the tables `a:s:b` means inclusive sequence from a to b in steps of s.

**Flash only:** SPI mode 0, QE, `6B` 1-1-4, address `16384 × slot + 128 × floor(Y/4)`. Both RAM selects stay high. One CS# assertion covers 40 clocks at 12.6 MHz then 160 at 6.3 MHz; rate change at the dummy/data boundary must not create a runt pulse (research [F1.4](research.md#f1-4), a claim).

| Pixel edge | Action |
|---|---|
| Prior x=708 | Assert flash CS# with SCK low; drive opcode bit 7 on DQ0. |
| Prior 717:2:779 | 32 rises for opcode and 24-bit address; update on 718:2:778. |
| Prior 780, 781:2:795 | Fall and release DQ0 at 780; eight dummy rises, falls 782:2:796. Fall 796 launches first nibble. |
| Prior 798 then Y 2:4:634 | 160 data rises. Fall at Y 0:4:636. Last useful nibble launched at 632. |
| Prior 799 then Y 3:4:635 | Sample DQ, 3T after launch and 1T before next fall. |
| Y 0:4:636, 638 | Emit prior sample, hold four pixels. Deassert CS# low-clock at 638; last color survives through 639. |

**Valid front only:** QPI `0B` 4-4-4, address `128 × floor(Y/4) + 8g`. Ten groups per active line; X=64g, g=0…9. Each 8-byte burst uses 28 SCK cycles at 12.6 MHz. All offsets are pixel periods relative to X; negative group-zero offsets use the prior line. No flash selection (research [F1.2](research.md#f1-2), a claim, read by OCR).

| Offset | Action |
|---|---|
| −30 | Assert front CE# low, SCK low, first nibble ready. |
| −27, −25; −23:2:−13 | Clock opcode `0,B`, then six address nibbles. |
| −12; −11:2:−5 | Fall and release DQ; four dummy rises. Fall −4 launches first high. |
| −3:2:+27 | Sixteen data rises; data launches on falls −4:2:+26. |
| −2:2:+28 | Capture each nibble 2T after launch, on the edge scheduling the next fall. |
| +30 | Release CE# at SCK low. Earliest next assertion +34. |

Latch high at X+4k−2, display it at X+4k while appending low to the 32-bit shifter. Display the old head then shift at X+32+4k, k=0…7. Hold each color four clocks. Keep buffered pixels across deselection and the next header. Group zero selects at prior x=770, captures high at 798, emits at 0; 800 is not a multiple of 64. Last front read ends x=606, last group still displays through 639 (research [F3.1](research.md#f3-1), a claim).

**Back writes:** at most one queued byte and one opportunity per line, all 525 lines in graphics. QPI `38`, 10 SCK cycles at 12.6 MHz, no dummy. Flash and front remain deselected.

| x | Action |
|---|---|
| 652 | If previously pending and not cancelled, assert back CE#, SCK low, drive all DQ. A newly qualified byte waits a line. |
| 655,657; 659:2:669 | Opcode `3,8` then six address rises. |
| 671,673; 674 | High and low data rises; final fall. |
| 676 | Deassert CE#, release DQ, retire byte. |

Qualification at x=651/652/653 gives 25/824/823T to retirement in an otherwise idle writer. Worst scheduled 824T ≈32.70 µs, plus qualification and any additional latency for the pin-to-retire budget. Check the 40 µs hold at tolerance. Do not conflate 31,500 nominal opportunities/s, measured full redraws, committed object moves, 15 fps playback and 60 Hz refresh (research [F3.2](research.md#f3-2), a claim).

### External timing obligations

Budget setup at maximum round-trip delay and hold against the **earliest** next transition. Include register delay, TT mux, both pads, package, board, device, capture, clock skew and uncertainty. Check first and last data, select, slew, SCK high/low, data setup/hold and OE separately. RAM capture coincides with scheduling the next fall: no extra hold cycle. Nominal RAM CE# low read/write is 60T/24T, shortest inter-read high 4T, final rise to release 3T; compare against the fitted grade (research [F1.3](research.md#f1-3), a claim). Verify latest ASIC turn-off precedes earliest device drive, then latest device release precedes next driver. The nominal 8T RAM and 16T flash release-to-first-launch gaps are **not** guaranteed enable margins (research [F1.7](research.md#f1-7), a claim, read by OCR).

## Tile budget

Hard limit: `tiles: "1x1"`, one prepurchased IHP `ihp-sg13cmos5l` tile on `ttihp27a`. No larger template option is authorized. Stream from external storage, share one raster, seven-segment decoder, RGBI decoder, source mux and bus driver. Budget a four-bit high latch, 32-bit delayed half, one staged byte, 14-bit cursor, two page validities, parser and control state, ten-bit slot and two-bit phase. Compare reuse of slot/cursor only across committed mode changes and reuse seek storage only when idle (research [F3.3](research.md#f3-3)).

Measure baseline raster/link/hex, flash, RAM scanout, fills and PATCH incrementally. Optimize measured bottlenecks without removing qualification, safety or required behavior. Storage examples are not capacity guarantees (research [F3.4](research.md#f3-4), a claim). Neither the same-process VGA designs nor different-process memory examples establish fit (research [F6.1](research.md#f6-1), a claim) (research [F6.2](research.md#f6-2), a claim). Only hardening the combined design establishes physical area and route results.

If optimized A fails, report **target unmet** and measured deficit. Separate diagnostic builds only: B full uploads without PATCH, C 160×120 four-color graphics, D 80×60 four-color graphics. Retain hex, video and double buffering; recalculate layout, bounds, scheduling, software and vectors per variant. No fallback engines in the final chip. Missing tools mean **unverified**. Ask before any change to Target A.

## Verification plan

The DUT is the existing top `tt_um_starhopp3r_smolgpu`, driven at its pins through the template cocotb/Icarus harness. Use a resolved shared bus with three independent device models, separate driver enables and per-chip golden images. Compare pre-edge DQ capture values and settled post-edge RGB/sync with an independent software renderer, never internal raster state (research [F5.1](research.md#f5-1)) (research [F5.2](research.md#f5-2)).

| ID | Exercise | Pass condition |
|---|---|---|
| V1 | Reset, `ena`, raster and hex with empty BIDIR | `88` on sampled reset, then full `00` image. Check 420,000 clocks, all porches, 96-clock HS, two-line VS, 307,200 active pixels, black blanking, cyan masks for 256 literals including `00 2A 80 BA FF`. No select pulses. Deselection immediately requests OE `00`, bus `C1`, VGA `88` even without clock. |
| V2 | Host crossing and profiles | Sweep skew, glitches, clock phase/tolerance, first zero vs fill, nonzero first, partial key, zero mid-key, mismatch, forced lock, correct unlock, held/repeated OUTs, A-only reset, DEBUG, HALT and HLT. Fewer than four equal valid stage-two samples cannot qualify. Check all bytes under raw lock and extended `C0…FF` literals. |
| V3 | Preparation and bus ownership | Model or separately check cold SPI, both resets, QE, individual QPI entry, scratch isolation, warm recovery and handoff. Assert at most one select, exact OE masks, SCK idle low, and no overlapping drivers even for equal bits. Sweep delays, skew, wrong modes and missing devices. No front or flash writes. Internal misses black out affected pixels; external corruption never perturbs sync or controls. |
| V4 | Flash video | Decode 480 reads/refresh, address, 32 serial + 8 dummy + 160 quad clocks, all 16 colors and every 4×4 block. Probe y524→0, y479→blank, x799, x635…639. Test four refreshes/slot, relative 255→0 and full 1023→0 wrap, `82/86/88`, pause, resume, unchanged controls, ignored bank bits, range change while paused and restart. |
| V5 | Valid front and back service | No invalid-front reads. Check 4,800 reads/valid refresh including repeats; 28 clocks/group, x770/798 wrap, final `003BC8…003BCF`, old low half through x639. Check 10 clocks/write and all 525 opportunities, x651/652/653 latencies, x652 cancellation vs x653 abort, x675/676 rejection and clean x677 acceptance. |
| V6 | Priming and PATCH | From random independent pages, reject premature 9,599 and overflow attempt 9,601; require exactly 9,600 retired bytes per prime. First B visible, then A. Check vectors below, all untouched bytes and padding, backward and repeated seeks, last-writer wins, overlapping objects and no stale trails. |
| V7 | Fault containment and atomicity | Reject unprimed/empty PATCH, reordered/incomplete tags, changed duplicate high, missing partner, low alone, seek without data, row 120 (`C7 D8`), column 80 (`E5 F0`), busy and overrun. Probe commit ±1 edge with and without pending work; exactly one legal flip, none on busy commit. Test ignored held EXIT, `01` recovery, BEGIN replacement, stalls, abort, reset and deselection in each bus phase. No stale swap or mixed frame. |
| V8 | Offline tools | Round-trip the same synthetic frame through both layouts and compare every pixel, corners, alternating codes, diagonals and frame numbers. Check flash `0F 81` → `0,F,8,1`, slot 1 `004000`, bank 1 `400000`, last useful byte `FFFBCF`, padding, aspect ratio, order, repeat/hold, overflow, deterministic quantization and previews. |
| V9 | Host interoperability and combined run | Use the submitted GF26d CPU with simulation-only clock-gate model and separate host flash, actual assembled programs, clocks and at least 12 initial phase offsets. Require the trace below, continuous sync, no reset, correct pin dwell and separately video→graphics re-entry. Record PC range, size ≤4,096 words, intervals and visible moves across sustained loop wrap. |
| V10 | Gate-level and physical checks | On one unchanged hardened Target A netlist repeat focused pin regressions for all three modes and both swap directions. Require routing without unresolved errors, nonnegative setup and hold at required corners, no unexplained unconstrained paths, reviewed clock exceptions, slew, capacitance, fanout, antenna, DRC and LVS. Report actual decks and warnings; CI precheck is separate. |

**Coverage boundaries.** V5 and V7 use separate trials to place qualified events on adjacent edges, including deliberately early symbols. For a queued byte, an abort at x=651 or 652 must prevent any select pulse; at x=653 the original transaction must retire. Test recovery with the wire already holding either `00` or `01`. For conditions not normally reachable at the pins (such as a busy bus at commit or an internal fetch miss), report assertions or diagnostic fault injection separately from normal pin traces. Do not treat a disconnected memory as an internal miss.

**Directed PATCH sequence.** Begin each row after the previous swap, initially two black valid pages and front A. Apply normal symbol holds.

| Stream | Expected result |
|---|---|
| `92 C2 DD E1 F3 AF B0 91` | B `001693=F0`; (35,45) white, (43,45) black, (36,45) unchanged. |
| `92 C7 D7 E4 FF A1 B2 91` | A `003BCF=12`; (151,119) index 1, (159,119) index 2. White remains stored only on B. |
| `92 C2 DD E1 F3 A0 B0 91` | B `001693=00`; compare every byte against separate page histories. |

**Host fixtures.** Pin the read-only reference to `151d1e12de17c2d105b1e61c5ae21326ff2835eb` (research [F4.1](research.md#f4-1), a claim). Assemble high-byte first at offset zero. Smoke bytes `11 2A 63 10 64 00` must leave `2A` visible after HLT; stock counter must traverse `00…FF` (nominal calculated dwell 106.5772 ms at 10 MHz, not a board result). Separately run start-and-halt bank zero and direct switch polling (research [F4.3](research.md#f4-3), a claim).

**Combined acceptance.** Supply startup zero, unlock **before** computing `17+13=2A` in hex, show the result, BEGIN, present two full black pages B then A. On logical rows 48…63 draw a white 16×16 object at x=0 then 16 on B then A (128 bytes each); next erase B’s x=0 and draw x=32, erase A’s x=16 and draw x=48 (256 bytes each). Present after each move. EXIT to `00`, play bank 0, show `2A` and halt. No RAM writes after EXIT. Measure ≥15 **visible** aligned moves/s as a separate goal on a sustained history-preserving loop; report an actual shortfall independently of functional success, flash rate and redraw rate. Compare predictions against traces, not as substitute evidence (research [F4.5](research.md#f4-5), a claim) (research [F4.6](research.md#f4-6), a claim).

Retain revisions, tools, commands, seeds, failing waveforms, pin-derived images, decoded bus logs, service extrema, holds, faults, swap counts and physical reports. Label replay-only windows and outstanding full co-simulation explicitly. Digital models do not simulate analog metastability, actual board loading, rail sequencing, monitor tolerance or silicon behavior; these need separate constraints, measurements and hardware qualification.

## Out of scope

No CPU, ISA, loader or CPU memory changes. No on-chip frame/line store, live MCU rendering, GPU pixel merge/readback, memory-free square, overlay, concurrent video and drawing, flash copy/programming by the ASIC, audio, filesystem, codecs, HDMI, 3D, second tile or submission. Diagnostic variants cannot satisfy acceptance.

## Research

Brief of 2026-12-21 in [docs/research.md](research.md). Findings are not simulation or physical evidence. No agreed target changed.

- **Open — Flash:** obtain vendor confirmation and characterize switching 12.6→6.3 MHz within one selected read (research [F1.4](research.md#f1-4), a claim).
- **Open — RAM:** verify slow-clock duty, edge/load conditions, legal eight-byte reads, one-byte writes and interrupted transactions on the fitted grade (research [F1.6](research.md#f1-6), a claim).
- **Open — Turnaround:** establish earliest device drive through dummy clocks, minimum hold and latest disable at both ends; valid-data delay is not enable delay (research [F1.7](research.md#f1-7), a claim, read by OCR).
- **Open — Electrical:** identify actual boards, grades, firmware, select bias, clock capacitor, segment jumpers and isolator. Check the optional 22 pF SCK connection against the reference RAM’s 15 pF load condition (research [F2.1](research.md#f2-1), a claim). Verify both power orders, thresholds, loads and output timing rather than importing unrelated pad limits (research [F1.8](research.md#f1-8), a claim) (research [F2.5](research.md#f2-5), a claim).
- **Open — Handoff:** qualify cold bias, preselection GPIO access, release through discovery and reselection, clock accuracy and jitter. If handoff fails, revisit the initialization owner and read budget (research [F2.2](research.md#f2-2)) (research [F2.6](research.md#f2-6), a claim).
- **Open — Evidence:** actual CPU traces, dwell margins, visible rate, pin timing, combined route, gate tests and board validation remain outstanding. The three event-priority questions are resolved below.

## Decisions and assumptions

The interview entries below preserve their original wording. References to blank labels, zero run-clock placeholder and the example harness describe the **interview baseline**; Pinout and Timing above define the current contract. Section numbers in that record refer to the original engineering brief.

### Interview record

- **Agreed — Purpose and use: Which existing project is the display end?** smolgpu by Nikhil Raghavendra, a VGA display coprocessor for smolcpu, top tt_um_starhopp3r_smolgpu.
- **Agreed — Purpose and use: How should stock programs keep all 256 literal levels while one chip also runs graphics and movies? §4: show prefixes literally, first qualified 00 then distinct changes 25→5A→3C unlock, no timeout. A mismatch or first nonzero locks raw until B reset. 01 forces lock.** Reset-only 00→25→5A→3C. [ADR 0001](adr/0001-level-link.md) (research [F4.3](research.md#f4-3), a claim)
- **Agreed — Inputs, outputs and pins: Which ports are available?** Eight ui_in inputs, eight uo_out outputs and eight uio_in/out/oe bidirectional pins (1 drives); clk, active-low rst_n and ena are separate.
- **Agreed — Inputs, outputs and pins: Are there existing labels to preserve?** All 24 labels are blank.
- **Agreed — Inputs, outputs and pins: Which memory pinout fits three selects?** QSPI Flash/PSRAM uses uio bits 0…7 as CS0 SD0 SD1 SCK SD2 SD3 CS1 CS2, not the generic quad SPI entry. (research [F2.1](research.md#f2-1), a claim)
- **Agreed — Inputs, outputs and pins: What is Tiny VGA’s order?** uo bits 0…7 are R1 G1 B1 VS R0 G0 B0 HS. (research [F2.1](research.md#f2-1), a claim)
- **Agreed — Inputs, outputs and pins: Use §3 as one wiring plan? Bits 0…7: A.uo[i] → B.ui[i] CPU_D0…CPU_D7; B.uo R1 G1 B1 VSYNC_N R0 G0 B0 HSYNC_N (1=MSB); B.uio FLASH_CS_N DQ0 DQ1 SCK DQ2 DQ3 RAM_A_CE_N RAM_B_CE_N. _N active low, no spare pins.** Straight byte and both standard Pmods. [ADR 0003](adr/0003-memory-handoff.md) (research [F2.4](research.md#f2-4), a claim, read by OCR)
- **Agreed — Inputs, outputs and pins: How should A→B stay isolated during discovery, power changes and reconfiguration? Separate USB, common ground, no VCC bridge. Confirm levels, B switches off and both MCUs released before enabling.** Normally disabled tri-state buffer. [ADR 0003](adr/0003-memory-handoff.md) (research [F2.2](research.md#f2-2))
- **Agreed — Inputs, outputs and pins: How to share B’s bus? §3: one registered driver, idle-low SCK, MSB first, DQ[3:0]=uio[5,4,2,1]. OE C9 idle/reset/dummy/read (idle out C1), CB serial flash header, FF quad RAM header/write, 00 deselected. One active select maximum; break before make with SCK low.** §3 phase masks and released DQ. [ADR 0003](adr/0003-memory-handoff.md) (research [F1.7](research.md#f1-7), a claim, read by OCR)
- **Agreed — Behaviour and protocol: How is a CPU symbol qualified?** Two B flops per CPU bit; only stage 2 feeds logic. Flush reset fill, accept four identical valid byte samples, emit first valid even 00 then changes only. No switch debounce on B. [ADR 0001](adr/0001-level-link.md) (research [F4.4](research.md#f4-4), a claim)
- **Agreed — Behaviour and protocol: How do DQ captures differ?** DQ is a timed pixel-domain capture for color only. No CPU synchronizer on DQ; restrict asynchronous link exceptions to CPU first stages. (research [F4.4](research.md#f4-4), a claim)
- **Agreed — Behaviour and protocol: When do source, front, digits and movie slot change? Decode at pixel speed, commit prior requests at (0,480); same-edge event waits one commit. Freeze visible state per frame; pending BEGIN/PRESENT/EXIT ignores early changes without replay.** Snapshot at (0,480). [ADR 0004](adr/0004-raster-schedules.md)
- **Agreed — Behaviour and protocol: Which memory-free result view for smoke 2A, stock 00…FF and extended nonmedia bytes? §5 high nibble left, leading zero, seven-segment A b C d E F, 32 px cells, 5×9 at (128,96) and (352,96) on black.** Bright cyan §5 digits. (research [F5.3](research.md#f5-3))
- **Agreed — Behaviour and protocol: Which shared 16-color encoding for both 160×120 images scaled 4×4? RGBI bits 3…0 r,g,b,i give R={r,i}, G={g,i}, B={b,i}.** Fixed RGBI
- **Agreed — Behaviour and protocol: Which extended levels outside graphics? §4: 80–8F bits 1:0 bank, 2 pause, 3 full span ignoring bank. Enter/change effective range at first slot phase 0 even paused. Advance per four unpaused commits; freeze phase on pause. Repeats never restart; leave for one committed frame to restart.** Bank, pause and full span
- **Agreed — Behaviour and protocol: Which flash layout? §6: 16 MiB in four 4 MiB banks, 256 slots each; adjacent high-left pixels, 80+48 bytes/row, 128 rows, zero padding. Address (slot<<14)|(sy<<7)|(sx>>1), no header.** Padded 16 KiB slots. [ADR 0002](adr/0002-split-pairs.md)
- **Agreed — Behaviour and protocol: Who supplies partner pixels? §7: one frame per RAM at 0, 120 rows stride 128, bytes 0–79 only. Group g column 8g+k stores x=16g+k high, x+8 low, k=0…7. Host tracks each physical page.** Complete split-pair bytes and host history. [ADR 0002](adr/0002-split-pairs.md) (research [F3.1](research.md#f3-1), a claim)
- **Agreed — Behaviour and protocol: How to prime? 90 BEGIN at commit starts front A/back B invalid, black until first swap. Fill B then A; An Bn high/low, skip padding, advance at CE# release; full PRESENT requires 9,600 retired bytes. BEGIN inside preserves front.** §4 tagged fills; implicit full at origin after swap. (research [F3.3](research.md#f3-3))
- **Agreed — Behaviour and protocol: How to update hidden pixels? 92 PATCH only clean with both valid. C D E F tag row high/low then byte column high/low, range 0–119 and 0–79 before truncation. An Bn writes, nonempty runs, no wrap after 79, reseek or PRESENT. Last completed write wins.** Multiple addressed byte runs per PRESENT. [ADR 0002](adr/0002-split-pairs.md) (research [F3.3](research.md#f3-3))
- **Agreed — Behaviour and protocol: How to handle 91 PRESENT? Require complete full or nonempty finished patch, no incomplete token, write or fault. Front reads allowed at request; freeze back, require idle at commit, flip once, mark valid, flush prefetch and retain old front as back.** Cancel and fault on busy commit. [ADR 0002](adr/0002-split-pairs.md)
- **Agreed — Behaviour and protocol: Malformed, busy, overflow or abandoned uploads: preserve front, invalidate affected back, discard unissued work, finish active transaction unchanged unless reset. Outside pending transitions 90 restarts full, 00 EXIT commits hex 00, clears validity and restores extended levels.** Fault lock until BEGIN or EXIT. [ADR 0001](adr/0001-level-link.md)
- **Agreed — Clock and reset: Is the run clock set?** clock_hz is currently 0, a placeholder.
- **Agreed — Clock and reset: What is the hardening constraint?** Keep existing CLOCK_PERIOD 20 ns on clk separate from the board run clock. It is a target, not measured timing.
- **Agreed — Clock and reset: How is reset sampled?** Sample active-low rst_n with B’s clock running and release safely; use one rising-edge domain, no generated internal clocks.
- **Agreed — Clock and reset: Clock for exact nominal 60 Hz? §5: 25,200,000 Hz, one pixel/rise. Active/front/sync/back x 640/16/96/48, y 480/10/2/33. Launch preincrement (x,y), negative sync, aligned registered RGB and black blanking.** 25.2 MHz, 800×525. [ADR 0004](adr/0004-raster-schedules.md) (research [F2.7](research.md#f2-7), a claim)
- **Agreed — Clock and reset: B reset aborts bus, drops requests and validity, resets prefix and phase. ena=0 requests OE 00, idle C1 and VGA 88 even without clk. Reset every selection and re-prime; A-only reset never re-arms B. What should appear first?** Black 88 in reset, then full raw 00 frame. (research [F2.8](research.md#f2-8))
- **Agreed — Speed: No-ACK pacing? Spread <1 B clock, settled ≥16 B clocks/symbol. Hold ≥2 µs ordinary, ≥40 µs after each Bn, ≥20 ms for 90/91/00 or any level that must display; measure at pins under tolerances.** 2 µs / 40 µs / 20 ms minima. [ADR 0001](adr/0001-level-link.md) (research [F4.2](research.md#f4-2), a claim) (research [F4.4](research.md#f4-4), a claim)
- **Agreed — Speed: Which flash schedule to verify? §6 SPI QE 6B+24-bit address, 8 dummy, 160 quad nibbles/line. Prior x708 select, rises 717…779, release 780, dummy 781…795, fall 796, data rises 798 then 2…634, sample 799 then 3…635, output 0…636 step 4, deselect 638. Prepare y524,0…478.** §6 switch 12.6→6.3 MHz mid-read. [ADR 0004](adr/0004-raster-schedules.md) (research [F1.4](research.md#f1-4), a claim)
- **Agreed — Speed: Which PSRAM scan schedule to verify? §7 QPI 0B, 2+6+4+16 clocks at 12.6 MHz per 8 bytes. X=0…576 step 64; CE# X−30…+30, release DQ −12, capture −2…+28 step 2. First group prior x770, high x798; ten groups per valid line.** §7 28 clocks and 32-bit delayed half. [ADR 0004](adr/0004-raster-schedules.md) (research [F1.2](research.md#f1-2), a claim, read by OCR) (research [F3.1](research.md#f3-1), a claim)
- **Agreed — Speed: Back write service? §7 one pending byte, x652 takes only previously queued data on all 525 lines. QPI 38 2+6+0+2 rises 655…673, fall 674, retire CE# high 676. Lock chip, cursor and data. Exact cutoff waits a line.** One slot per line, 824 clocks worst scheduled latency. [ADR 0004](adr/0004-raster-schedules.md) (research [F1.2](research.md#f1-2), a claim, read by OCR) (research [F3.2](research.md#f3-2), a claim)
- **Agreed — Area and tile size: Which tile is budgeted?** One prepurchased 1×1 on ttihp27a, IHP digital ihp-sg13cmos5l. Larger template sizes are outside the budget.
- **Agreed — Area and tile size: What to share within Target A? One raster, color decoder, mux and registered bus driver; 4-bit high latch, 32-bit shifter, byte stage and 14-bit cursor. Reuse seek storage and compare slot/cursor sharing only with disjoint lifetimes.** Measure increments and share where proven. (research [F3.3](research.md#f3-3)) (research [F3.4](research.md#f3-4), a claim)
- **Agreed — Area and tile size: What to do with extended C0–FF outside graphics?** Keep literals; omit optional square
- **Agreed — How it will be tested: What harness exists?** test/tb.v instantiates the actual top; cocotb 2.1.0 and Icarus are configured. The current 100 kHz adder example is not a display test.
- **Agreed — How it will be tested: How to prove §10 pin correctness? Independent 307,200 pixels, 96-clock HS, 2-line VS, all literals/colors, 524→0. Three resolved device models, OE, skew, contention, 480 flash or 4,800 valid RAM reads/refresh. Check internal misses black; absent devices can give arbitrary colors.** Pin-derived frames and independent bus models. (research [F5.1](research.md#f5-1)) (research [F5.2](research.md#f5-2))
- **Agreed — How it will be tested: How to test faults? §10 from black front A: B[001693]=F0 (35,45 white; 43,45 black), A[003BCF]=12, B[001693]=00. Check untouched pages/padding, 9599/9600/9601, row 120/col 80, malformed runs, resets, stalls and ±1 cycle at x652 and commit.** Directed vectors plus randomized histories. [ADR 0002](adr/0002-split-pairs.md) (research [F5.2](research.md#f5-2))
- **Agreed — How it will be tested: Combined proof? One unchanged DUT without reset: unlock, computed 2A, black B then A, patches B/A/B/A with 128/128/256/256 bytes at x=0/16/32/48 rows 48…63, EXIT 00, bank 0, 2A HLT. Separately video→graphics and sustained loop measuring ≥15 visible moves/s goal vs fills, flash fps and refresh.** Real CPU co-sim and focused gates in all modes. (research [F4.1](research.md#f4-1), a claim) (research [F4.5](research.md#f4-5), a claim)
- **Agreed — Showing it working on the demo board: Who initializes B’s chips? §12: verified cold SPI, separate 66 then 99 per RAM, flash SPI QE, serial 35 per RAM to QPI, verify scratch and isolation. Stop programmer and idle selects, release drivers before ASIC takes bus; no live MCU service.** B management controller before ASIC selection. [ADR 0003](adr/0003-memory-handoff.md) (research [F1.5](research.md#f1-5), a claim) (research [F2.8](research.md#f2-8))
- **Agreed — Showing it working on the demo board: How to restore warm memory modes? Reclaim bus with ASIC deselected only. Known QPI may use verified quad F5 before normal initialization. Never guess an unknown mode.** Recover known QPI; cold start if unknown. (research [F1.5](research.md#f1-5), a claim) (research [F1.6](research.md#f1-6), a claim)
- **Agreed — Showing it working on the demo board: How to reproduce §12 linked start/stop? Standalone checks, A DEBUG/HALT low, A reset ≥2 running cycles. Enable link with both reset after ownership check. Release B first; A zero ≥16 B clocks then release safely. Drain or reset B, verify selects high and isolate before power loss.** Interlocked manual start with one refresh margin. [ADR 0003](adr/0003-memory-handoff.md) (research [F4.3](research.md#f4-3), a claim)
- **Agreed — Showing it working on the demo board: How should A sample video switches? Inputs 1:0 bank, 2 pause, 3 full span; 80 OR low nibble. Repeated levels do not restart. Separate start-and-HLT demo.** Direct polling with documented bounce. (research [F4.3](research.md#f4-3), a claim)
- **Agreed — Showing it working on the demo board: Which host fixtures? §8 upstream assembler, stock smoke/counter, ADDI 17+13, playback halt, switch control, combined within 4096 words. Report binary size, PC range, OUT timing and visible rates.** Procedural fills and generated per-page motion. (research [F4.5](research.md#f4-5), a claim) (research [F4.6](research.md#f4-6), a claim)
- **Agreed — Showing it working on the demo board: Which offline tools? §8 normalized aspect 15 fps letterbox, nearest RGB222×85 squared RGB error, low-code ties. Bank manifest or span, repeat or explicit hold, unused black, reject overflow. Independent decoders, previews, checksum, RAM and patch helpers.** Deterministic nearest; optional ordered dithering. (research [F5.3](research.md#f5-3))
- **Agreed — Risks and unknowns: Which GPIO limits are missing?** Installed pin guidance provides no official IHP CMOS5L or GF180 GPIO limits. Do not borrow SKY130 values or assume 3.3 V compatibility. (research [F2.5](research.md#f2-5), a claim) (research [F1.8](research.md#f1-8), a claim)
- **Agreed — Risks and unknowns: What coverage must be distinguished?** RUN_KLAYOUT_DRC and RUN_KLAYOUT_XOR are 0 locally; disabled decks are not zero violations. CI precheck is separate.
- **Agreed — Risks and unknowns: Which revisions to research? §3 candidates: three-select TT QSPI Pmod with 25Q128JVSM and two APS6404L-3SQR, Tiny VGA, GF180 A and IHP B. Carrier, firmware, suffix/grade, straps and clock capacitor affect margins.** Reference parts; fitted hardware unconfirmed. (research [F1.1](research.md#f1-1), a claim)
- **Agreed — Risks and unknowns: How to gate feasibility? Research commands, CE#, turnaround, flash cadence, MCU handoff, CPU dwell and architecture. Require simulation for schedules, routed checks for fit and timing, separate external budgets and board measurements.** Keep schedules provisional pending independent evidence
- **Agreed — Out of scope: What diagnostic work is useful if optimized Target A fails? No second tile, on-chip frame or line store, live MCU rendering, overlay, concurrent movie and drawing, flash copy, codecs, audio, HDMI, 3D or submission. No weaker result counts as A.** §11 isolate costs with separate B→C→D diagnostics
- **Agreed — Behaviour and protocol: How should software force a fresh EXIT when an ignored 00 may still be on the wires? Assume known extended profile, unknown graphics parser state. Drain ≥20 ms first.** Send neutral 01 then 00 before 90. [ADR 0001](adr/0001-level-link.md)

### Completion decisions

- **Agreed — Issue priority:** cancel before x=652 issue on a coincident fault or abort; no write select pulse for discarded work.
- **Agreed — Retirement priority:** a PRESENT coincident with x=676 retirement faults as busy. The completed byte is not permission to swap.
- **Agreed — Pending commit priority:** an existing request owns the whole commit edge. Consume a coincident symbol without replay.
- **Assumed — B reset duration:** hold low for at least two complete running B cycles after selection to ensure sampled reset. Release away from the rising edge.
- **Assumed — Qualification latency:** consume valid stage-two samples on successive rising edges using pre-edge state. This makes cutoff tests reproducible; check the conditional 7T budget separately (research [F4.4](research.md#f4-4), a claim).
- **Assumed — Segment masks:** use the g…a masks above to make the agreed seven-segment forms independently testable (research [F5.3](research.md#f5-3)).
- **Assumed — Verification boundary:** test the top-level pins in both RTL and gate simulations because all required user behavior is externally visible.
