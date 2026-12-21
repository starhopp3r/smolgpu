# Research: smolgpu on one IHP tile

Researched 2026-12-21 (Deep) for `tt_um_starhopp3r_smolgpu`, `ihp-sg13cmos5l`, 1×1 tile, run clock 25.2 MHz. Based on: the 49 decisions in `docs/spec.md` and `.tapeloop/grilling.json`, `GLOSSARY.md` and ADRs 0001–0004. Section numbers refer to the supplied engineering brief; the local records carry the decisions.

## Summary

The reference memories have the intended command formats and the nominal pixel schedule separates front reads from back writes, but a feasible schedule is not a routed or electrical result. Keep Target A and verify host pacing, clock generation, cold-start ownership, return-path hold, flash cadence and combined fit before relying on it.

## Brief

- **Recommendation:** retain fixed RGBI, paired RAM pixels eight positions apart and host-managed pages. The proposed 36 scan-data bits plus registered VGA output permit streaming without a frame or line store. At x=606 the last front read ends; write x=652…676; next prefetch x=770. Normalize across x wrap, not just x modulo 64 (F3.1–3).
- **Memory:** reference RAM QPI `0B` takes 28 clocks per 8 B, `38` takes 10 per byte. RAM samples 2T after launch on the edge scheduling the next fall: minimum path hold is critical. Flash SPI `6B` with QE takes 40 fast and 160 slow clocks per active line. A rate change under one select is not expressly guaranteed (F1.1–4). Do not assume an enabled 22 pF clock link meets a 15 pF load condition.
- **Board:** keep link isolation independent of firmware. Verify actual pull-ups, cold ramp and driver release through discovery and selection; explicitly reset under running clocks. A custom 100.8 MHz ÷4 is a documented nominal path on reference RP2350B, not a stock firmware guarantee. Configure after selection under reset and check at the pins. The 20 ns hardening constraint is not an external interface budget (F2.1–8).
- **Host:** at nominal 10 MHz, paired immediate outputs can be 6.8 µs apart, but adjacent changed OUTs can be 1.9 µs apart. Enforce ≥2 µs / 40 µs / 20 ms from actual output edges with tolerance. Exercise ignored EXIT and the recovery `01 → 00 → 90` in ADR 0001 (F4.1–3).
- **Comparisons:** on CMOS5L, a 1×1 VGA clock used 1,284 logic cells at 68.0%, Glyph Mode HD 1,462 at 52.9%. Neither runs this bus. The 1×1 RLE player used 1,559 at 81.3% on **SG13G2**, not CMOS5L (F6.1–2). No prior design establishes fit here.

Claims, not evidence: all external figures, prior metrics and schedule calculations. No smolgpu simulation, synthesis, hardening, CI, board operation or physical measurement was performed. Only a combined 1×1 implementation can meet the target.

## Prior designs

| Design | Shuttle, PDK | Tile size | Logic cells | Utilisation | Timing at its clock | Figures from |
|---|---|---|---|---|---|---|
| RLE Video Player | ttihp25a, ihp-sg13g2 (another PDK: not directly comparable) | 1x1 | 1,559 | 81.3% | setup +4.59 ns, hold +0.11 ns at 25 ns | published in the shuttle repository's stats; layout cross-check: logic cells equal (1559), logic area within 0.00%, core area within 0.00%, [TinyTapeout/tinytapeout-ihp-25a@8f03a20](https://github.com/TinyTapeout/tinytapeout-ihp-25a/tree/8f03a20558afcb161b08e86bfad029688b105f2a/projects/tt_um_MichaelBell_rle_vga), read 2026-12-12 |
| Glyph Mode HD | ttihp0p4, ihp-sg13cmos5l | 1x1 | 1,462 | 52.9% | setup -1.48 ns, hold +0.12 ns at 15 ns | published in the shuttle repository's stats; layout cross-check: logic cells equal (1462), logic area within 0.00%, core area within 0.00%, [TinyTapeout/tinytapeout-ihp-0p4@dae4c4e](https://github.com/TinyTapeout/tinytapeout-ihp-0p4/tree/dae4c4eaf3a404a4ba5ecf4cd8b65d01e85294a2/projects/tt_um_glyph_mode_hd), read 2026-12-12 |
| JA Achtung Compact | ttsky26c, sky130A (another PDK: not directly comparable) | 1x1 | 1,223 | 90.6% | setup +5.22 ns, hold +0.03 ns at 20 ns | published in the shuttle repository's stats; layout cross-check: logic cells equal (1223), logic area within 0.00%, core area within 0.00%, [TinyTapeout/tinytapeout-sky-26c@30c4fad](https://github.com/TinyTapeout/tinytapeout-sky-26c/tree/30c4fad4948e83e235ef47cce73258b3e00bd328/projects/tt_um_ja_achtung_1x1), read 2026-12-11 |
| VGA clock | ttihp0p4, ihp-sg13cmos5l | 1x1 | 1,284 | 68.0% | setup +10.91 ns, hold +0.11 ns at 20 ns | published in the shuttle repository's stats; layout cross-check: logic cells equal (1284), logic area within 0.00%, core area within 0.00%, [TinyTapeout/tinytapeout-ihp-0p4@dae4c4e](https://github.com/TinyTapeout/tinytapeout-ihp-0p4/tree/dae4c4eaf3a404a4ba5ecf4cd8b65d01e85294a2/projects/tt_um_vga_clock), read 2026-12-12 |

Harden one locally for a like-for-like comparison: `/harden-prior mattvenn/ttihp0p4-vga-clock@a30e49fc3c6ea6cfeedc5e3c30a8b10410e771aa` (asks once; never run unasked).

Logic cells exclude fill, decap, tap, endcap and antenna cells; utilisation is logic area divided by core area. Dates in the rows are those returned for the prior figures; this run consulted them on 2026-12-21. They are not measurements of smolgpu.

## Options

| Option | Area | Speed | Pins | Effort | Risk |
|---|---|---|---|---|---|
| Agreed split pairs and complete byte writes | 32 delayed bits + 4 high bits | 28 SCK/group; 10/write | Existing 8 BIDIR | Two packers, per-page history | Same-edge hold and stale tails |
| Adjacent pairs and indexed FIFO | 8 nibble slots plus selectors | Same deadlines only with old-head bypass on collision | Same | Replace RAM mapping and vectors | Relative x=28 slot alias |
| Stage entire group | 64 bits plus bypass | Last capture +28, too late to wait for it at x0 | Same | Move fetch or bypass | More buffering alone cannot fix deadline |
| GPU partner read-modify-write | Read staging and merge | Even a one-byte read would add 14 clocks if legal, before turnaround | Same | New request and pacing | Does not fit the agreed 24T write slot |
| Fixed-fast flash bursts | Additional buffering or headers | Avoids speed change but no validated schedule | Same | Reschedule prefetch and models | Extra storage and select gaps |
| ASIC RAM initializer | Extra state and protocol handling | Longer startup | Same | Warm recovery in RTL | Does not solve cold bias or voltage |

Recommendation: keep the agreed first option and preselection MCU initialization subject to F1–F3. Compare storage sharing only once lifetimes are proved. Alternatives require review, not automatic fallback. After measured failure optimize the large blocks; B/C/D remain separate diagnostics as in the glossary.

## Requirements checklist

- [ ] Match actual RAM suffix, flash marking, QE and clock strap to the [Pmod BOM](https://github.com/mole99/qspi-pmod/releases/download/v2.2/bom.csv) and F1.1. Verify actual power and bias before connecting.
- [ ] Meet [AP Rev 2.7](https://www.apmemory.com/en/downloadFiles/032411212009597427) pp. 10–12, 17–21, 24, 26–27: cold ramp, independent reset/QPI, burst length, CE#, drive, return and disable limits. Verify mode retention after handoff.
- [ ] Check [Winbond Rev F](https://www.mouser.com/datasheet/2/949/w25q128jv_revf_03272018_plus-1489608.pdf) PDF pp. 10, 17, 32, 62–67: startup, SPI QE, lane release and both SCK rates. Do not let B’s ASIC program flash.
- [ ] Verify [carrier](https://github.com/TinyTapeout/tt-demo-pcb/blob/bbf3dd1f771d5aed249b07ddf130b3ddc8261d60/README.md), [Tiny VGA](https://github.com/mole99/tiny-vga/blob/a081ae634119aae719237aee5c6b5e53549d1c81/README.md), independent power, isolation and no MCU contention per ADR 0003. Verify reset on every selection.
- [ ] Measure B clock and output alignment against [VGA reference](https://projectf.io/posts/video-timings-vga-720p-1080p/) and ADR 0004, host timings against F4 and ADR 0001. Keep CPU first-stage exceptions separate from timed memory DQ.
- [ ] Exercise all three modes on one design; retain per-corner setup/hold, routing, warnings, actual physical decks and CI precheck separately. Local [configuration](../src/config.json) disables KLayout DRC and XOR; absence is not a pass.

## Limits

Board B: one ttihp27a CMOS5L tile, template estimate about 202×155 µm, 60% placement target and 20 ns hardening constraint ([manifest](../info.yaml), [config](../src/config.json)). The run-clock placeholder 0 is awaiting `/to-spec`. Nominal T=39.68254 ns; 800×525×60=25.2 MHz. Neither pad rating nor operating margin can be inferred from these values. See F2 and F3.4.

| Conditional budget | Scheduled window at nominal T | What still must fit |
|---|---|---|
| RAM read/write CE# low | 60T=2.381 µs / 24T=0.952 µs | Grade, reset truncation and clock stop (F1.3) |
| RAM consecutive reads high | 4T=158.73 ns | Pin skew, output turn-off and new driver enable |
| RAM final rise → CE# high | 3T=119.05 ns | Compare read tail >79.37+5.5 ns and pin skew |
| RAM output fall → capture | 2T=79.37 ns | Maximum round trip; minimum path against next fall at capture |
| Flash output fall → capture | 3T=119.05 ns | Maximum round trip; next fall 1T later |
| Flash read deselect gap | 70T=2.78 µs | CS# high, device release and next header |

For setup subtract worst clock-to-SCK, output mux/pad/package, board flight, device clock-to-valid, return flight, input pad/mux, register setup and uncertainty from the available interval. For hold add minimum next-fall delay, device minimum hold and earliest return delay to the next-edge separation; subtract local hold and adverse skew/uncertainty. Check SCK versus outgoing data, CS# and OE separately at both ends. No sum of unspecified terms is treated as zero.

### Memory logic levels (F1.8)

| Reference part | Supply | VIH min / VIL max | VOH min / VOL max and conditions |
|---|---|---|---|
| APS6404L-3SQR | VDD 2.7–3.6 V | VDD−0.4 V / 0.4 V | 0.8 VDD at −0.2 mA / 0.2 VDD at +0.2 mA |
| W25Q128JV | VCC 2.7–3.6 V | 0.7 VCC / 0.3 VCC | VCC−0.2 V at −100 µA / 0.2 V at +100 µA |

Compare MCU and ASIC separately in both directions over rail tolerances and total load. At 3.3 V nominal the RAM requires ≥2.9 V high into the RAM but guarantees only ≥2.64 V high out at the stated current. Compare each to its **own** receiver, not to the opposite direction on the same part. Check the flash read rail against the actual programming rail as well as its absolute operating range.

### Physical paths and ownership (round 2)

| B path, bit 0 first | Logical verification | Assembly verification |
|---|---|---|
| UI | `CPU_D0…CPU_D7` ← same output bit on A; test walking ones and zeros | J11 input vs J13 output on reference carrier; inspect orientation and segment jumpers on both boards, buffer power and Ioff |
| UO | `R1 G1 B1 VSYNC_N R0 G0 B0 HSYNC_N`; 1 is MSB | Tiny VGA buffered inputs, local power, check cable and channel significance |
| UIO | `FLASH_CS_N DQ0 DQ1 SCK DQ2 DQ3 RAM_A_CE_N RAM_B_CE_N` | J12 BIDIR; verify all three select links, CK strap, noncontiguous nibble, idle bias and RAM A/B scratch isolation |

Derived masks: selects bits 7,6,0 high give `C1`; add SCK bit 3 to the **enable** mask for `C9`, DQ0 bit 1 for `CB`, or all DQ bits (`36` hex) for `FF`. OE `00` releases every pin; it does not actively drive `C1`. Do not assume clocked logic can release a stopped clock. Require the deselection path to mask drive without another edge and verify physical mux/pulls. Neither MCU nor the buffer may drive into an unpowered board.

1. Cold: keep the CPU link disabled and control supply ramp and pull states before discovery. No bus traffic until both RAM and flash conditions hold. Isolate externally if discovery, default biases, or a stopped clock cannot satisfy these states.
2. Deselect and confirm no active ASIC/ROM output before acquiring BIDIR. Exercise all noncontiguous pins with the other devices deselected; reset each RAM separately, verify flash and QE, enter QPI separately and test distinct out-of-frame patterns. Never use A’s initialization to infer B’s state.
3. Stop programming engines, idle selects and clock, release MCU UI/UIO including `uio_oe_pico=0`, check pulls and manual input mode, switches off. Select with explicit reset and running clock, ensure no pre-reset drive glitch. Enable the isolator with both systems reset, B released first, A zero ≥16 B clocks (one refresh manually), then release A away from its active edge.
4. Stop or drain while clocks run, reset B if A cannot issue a stop, observe selects high, isolate, deselect before MCU reacquisition. Warm known-QPI recovery uses quad `F5` before SPI initialization; unknown state calls for controlled cold start. Treat any interrupted write as destructive. See F1.5–6 and F2.2–6.

Not published: the actual GF26d→buffer→ttihp27a loaded DC and timing margins are not supplied by the [GF manifest](https://github.com/TinyTapeout/tinytapeout-gf-26d/blob/c9c685542e80d506b1b263d2d756cf5e6ea22126/.gitmodules) or [IHP cell model](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13cmos5l/libs.ref/sg13cmos5l_io/lib/sg13cmos5l_io_slow_1p08V_3p0V_125C.lib). The [board schematic](https://raw.githubusercontent.com/TinyTapeout/tt-demo-pcb/bbf3dd1f771d5aed249b07ddf130b3ddc8261d60/doc/tt-etr-dbv3.pdf) and [Pmod layout](https://github.com/mole99/qspi-pmod/blob/250aee2c4e1e92606529e1285b97740970104465/qspi-pmod.kicad_pcb) cannot identify the installed straps, buffer or powered-off paths. Obtain the shuttle pad choice, guaranteed VOH/VOL versus VIH/VIL at load, extraction and isolator OE/Ioff data; measure both power orders, bias, loading, ringing, threshold crossings, jitter and skew on the assembled boards.

## Testing

1. Replace the single `reg` return in [test/tb.v](../test/tb.v) **during implementation** with a resolved bus and explicit monitor of each driver, including both MCUs during simulated handoff. Use [AEther RAM](https://github.com/dwbarber/AEther/blob/0d968d8156d2c488319953e1796646c07df907ea/third_party/psram_model/rtl/aps6404l.v) and [flash model](https://github.com/bartpleiter/FPGC-reference/blob/ce0a140a1b1bee5173c525cb39c51d0234bc054e/Hardware/FPGA/Verilog/Modules/Memory/W25Q128JV.v) as behavioral references, subject to licence review. Cross-check against manufacturer diagrams, not the DUT. Exercise bad modes, missing devices, reset at each phase, turn-on/off and both same-value and opposite-value contention. Assert zero or one select, OE C9/CB/FF/00 and idle C1.
2. Record pre-edge return data separately from settled registered output ([cocotb timing](https://docs.cocotb.org/en/stable/timing_model.html)). Reconstruct 307,200 active pixels and all blank intervals independently using [Project F](https://projectf.io/posts/video-timings-vga-720p-1080p/). Test x798 and x799 prefetch on y524, group overlap, x606/638 through 639, y479 to blank, first/last address, 4×4 repetition, all colors, 256 literals including key collisions, reset 88 then 00, cyan EE. No lookup from implementation counters.
3. Use the [page vectors](adr/0002-split-pairs.md) and [timing decisions](adr/0004-raster-schedules.md). Seed independent random RAM contents and padding, check 9,599/9,600/9,601 retires, B then A then B/A/B/A, bad tags, overflow, trailing seek, repeated high and identical tokens, late aborts and busy requests. Compare unmodified bytes and both images after each commit. Verify x651/652/653 and before/on/after commit, bank 255→0 relative wrap, 1023→0 span, pause, effective-range changes, slot every four unpaused refreshes, 480 flash or 4,800 RAM reads. Black only on internal invalidity; corrupt external data cannot control sync or ownership.
4. Drive the [submitted CPU](https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/src/project.v) with separate flash and simulation gate model. Check [recovery](adr/0001-level-link.md), HALT/HLT/DEBUG, 12 or more phase offsets, clock tolerance, input skew and actual symbol holds. Run the full no-reset demo in the [decision record](spec.md) plus video→graphics and sustained per-page history through loop wrap. Compare pin video and transaction logs, not just CPU writes. Save seeds, commands, pin images, errors, min/max service times, waveforms and code size/PC range. Label any replay or missing end-to-end run distinctly. Use focused gates for each mode and both swaps.

### Independent oracles and fixture budgets (round 2)

- Hex: mask bits `gfedcba` for `0…F` are proposed as `3F 06 5B 4F 66 6D 7D 07 7F 6F 77 7C 39 5E 79 71` (F5.3). Coordinates relative to (128,96) and (352,96), in 32-pixel cells: a/g/d occupy columns 1–3 on rows 0/4/8; f/b at columns 0/4 rows 1–3, e/c at 0/4 rows 5–7. All other cells black. Check `00`, `2A`, `80`, `bA`, `FF`. Cyan RGB222 (0,3,3) means `EE` including inactive sync, **not** an RGBI code (intensity is shared); drive literal color separately. In reset `88` is blank, not the first visible `00`.
- Hold each partial prefix through a commit and expect its literal. First nonzero, `00→01`, mismatch or zero mid-key must keep `80` literal. Exact `00→25→5A→3C` still shows `3C`, then `80` plays; `82→86` freezes bank 2, `88` plays full span. A-only reset supplies a zero but cannot change B’s startup profile. Extended `C0…FF` stays literal outside graphics. Repeat `00` ignored during pending PRESENT, then test the drain/`01` recovery.
- Images: normalize display aspect ratio before centering in black, square pixels, 15 fps, ordered input. Test non-square pixels and round-trip both layouts with moving corners, diagonals, alternating pixels and all 16 codes. Quantize using squared RGB error to `(85*(2r+i),85*(2g+i),85*(2b+i))`, lowest code on ties. Test no dither and fixed ordered dither; no random frame-to-frame noise. Independent nibble index within 16 pixels is `sx[3:0]` in flash vs `{sx[2:0],sx[3]}` in RAM. Verify the exact [ADR 0002 vectors](adr/0002-split-pairs.md), including `0F 81 → 0,F,8,1`, slot 1 at `004000`, bank 1 at `400000` and `FFC000+3BCF=FFFBCF`. Zero flash padding including rows 120–127; preserve RAM padding. Bank/span 256/1024 slots give 17.067/68.267 s nominally. Reject overflow by default; repeat short clips modulo length or explicitly hold last; unused banks black. Check per-bank offsets, lengths, durations, checksum and previews from independent decoders. Keep large generated images out of Git.
- Host: use pinned assembler as a future cross-check, including leading `1025 6300 105A 6300 103C 6300 1080 6300 6400` for start-and-halt. Interactive code masks `IN` by `0x0F` and adds `0x80`; repeated levels never restart playback. Only unpaused commits advance phase; repeated paused `86` freezes both slot and phase while VGA and flash reads continue. Report both clock counts and pin dwell. Do not treat predicted binary length, periods or simulator playback as a board test.

| Fault or boundary | Expected consequence to test |
|---|---|
| Valid byte ready before, on, after x652 | Take only pre-existing pending data. Exact or later arrival waits a line. |
| Abort before x652 vs after launch | Discard unissued work; once launched hold original RAM, address and byte through x676 unless reset. At exactly x652 recommend cancellation before issue. |
| PRESENT while writing | Reject before retirement, preserve front and invalidate affected back. At x676 recommend pre-edge busy still rejects; after retirement accept only a complete valid page/patch. |
| Valid PRESENT just before, on or after commit | Before: flip once at that boundary if idle. On or after: next commit. If bus active at requested commit, cancel and fault, no flip. A front read at request alone is not a fault. |
| New event while boundary pending | No replay of an early event or repeated level. Recommend consuming a coincident event when already pending; test separately from a new request on an otherwise free commit edge. |

Exact same-edge priorities labelled recommendations are not new agreements; settle explicitly at `/to-spec`. Other outcomes follow the draft. Re-run recovery and cutoff tests if priority changes.

## Pitfalls

- x modulo 64 alone is wrong across a line boundary. Neither CE# release nor next header invalidates the current buffered pixels. Cursor storage must not be borrowed on an uncommitted mode request.
- A level already ignored during a pending transition is not replayed. Direct switch polling can expose intermediate banks. CPU-only reset does not re-arm the startup key.
- MCU input mode can include pulls. Discovery and mux switching are active operations. Pulling CE# high is not the same as forcing clock/data low through ramp.
- A device model that advances memory on a data edge is not a scoreboard for retirement. A float or two agreeing drivers can hide bus mistakes.

## Risks

**Blockers before relying on hardware:** identify assemblies and firmware; establish startup bias, mode recovery and break-before-make, obtain pad and board timing bounds, verify flash rate switching and actual B clock. **Implementation risks:** parser and mux area, same-edge capture hold, missed first pixels, invalid front reads and host pacing. **Acceptance risks:** combined routing and gate tests, effective object rate, actual load and physical reset/handoff behavior remain unmeasured.

## Findings

### F1. Device standards — round 1

- <a id="f1-1"></a>**F1.1** (claim) (decision: reference identities) [v2.2 BOM](https://github.com/mole99/qspi-pmod/releases/download/v2.2/bom.csv) lists “W25Q128JVSIM” and “APS6404L-3SQR-SN”. [Winbond Rev F](https://www.mouser.com/datasheet/2/949/w25q128jv_revf_03272018_plus-1489608.pdf) PDF pp. 75,77 maps “W25Q128JVSIM 25Q128JVSM”; [TT](https://tinytapeout.com/guides/configure-flash-qspi-pmod/) also names that marking. [AP Rev 2.7](https://www.apmemory.com/en/downloadFiles/032411212009597427) pp. 7,26 identifies SN as standard −40…+85 °C. Both references use 2.7–3.6 V. Not fitted-part confirmation.
- <a id="f1-2"></a>**F1.2** (claim) (read by OCR) (decision: RAM burst schedule) [AP Rev 2.7](https://www.apmemory.com/en/downloadFiles/032411212009597427) pp. 11–12,19–20,27: “Quad CMD, Quad Addr/IO”, “QPI Write 'h02 or 'h38”. QPI `0B` 2+6+4+16=28, `38` 2+6+0+2=10. The address diagram's 24-bit label used OCR; [older AP diagram](https://cdn.sparkfun.com/assets/0/a/3/d/e/APS6404L_3SQR_Datasheet.pdf) pp. 16–19 shows “23:20 … 3:0” and “7:4 3:0”. [Independent RAM model](https://github.com/dwbarber/AEther/blob/0d968d8156d2c488319953e1796646c07df907ea/third_party/psram_model/rtl/aps6404l.v) distinguishes QPI four waits from SPI eight.
- <a id="f1-3"></a>**F1.3** (claim) (decision: electrical timing bounds) (one source: only AP specifies guaranteed limits for this RAM) [AP](https://www.apmemory.com/en/downloadFiles/032411212009597427) pp. 12,19,24,26–28 gives “data will be available tACLK after the falling edge of CLK”, recommended “tCHD > tACLK+t CLK”. At 12.6 MHz the proposed tail exceeds this nominally. CE# high ≥18 ns, low ≤8 µs standard or ≤3 µs extended; select setup/hold 2.5/3 ns, DQ setup/hold 2/2 ns. Clock-to-valid 2–5.5 ns, output hold ≥1.5 ns, disable ≤5.5 ns. Check “System max CL 15pF”, clock 20–80% transition ≤1.5 ns, VIH ≥VDD−0.4 V, VIL ≤0.4 V. Clarify “0.45 0.55 t CLK(min)” for slow-clock duty. Rev 2.3 p. 23 lists 4 µs extended; Rev 2.7 p. 28 “Revised tCEM value from 4us to 3us @105C”. Use the applicable current grade.
- <a id="f1-4"></a>**F1.4** (claim) (decision: flash cadence) (one source: only Winbond sets AC guarantees; model is not authorization to change rate) [Winbond Rev F](https://www.mouser.com/datasheet/2/949/w25q128jv_revf_03272018_plus-1489608.pdf) PDF pp. 10,22,32,64–67: `6B` needs “eight ‘dummy’ clocks after the 24-bit address”, release before first data fall. Mode 0, MSB first; “Clock high or Clock low must be more than or equal to 45%Pc. Pc = 1/fc(max).” D.C. to 104/133 MHz depending on supply; 39.68/79.37 ns nominal half-periods exceed the minimum. No explicit mid-CS# rate-change guarantee found. Output valid ≤6 ns, hold ≥1.5 ns, disable ≤7 ns, CS# setup/hold 3/3 ns and high ≥10 ns for reads, input setup/hold 1/2 ns, 30 pF AC condition. Align starts to four bytes; 128 B stride does. Last rise x634, sample x635, fall x636, CS# high x638.
- <a id="f1-5"></a>**F1.5** (claim) (decision: preparation sequence) [AP](https://www.apmemory.com/en/downloadFiles/032411212009597427) pp. 10–11,17,20–21,27 requires “150μs and user-issued RESET Operation”, CE# tracking VDD within 200 mV, CLK and data low during ramp and wait. Separate SPI `66`, `99` without intervening commands on that chip; ≥50 ns reset recovery; 100 ns gaps are a candidate guard, not a specified minimum. Serial `35` enters QPI, quad `F5` exits. [Winbond](https://www.mouser.com/datasheet/2/949/w25q128jv_revf_03272018_plus-1489608.pdf) pp. 10,13,17,22,26–27,62,75 requires CS# tracking supply, ≥20 µs before select and ≥5 ms before writes (characterized). M suffix “QE = 0 (programmable)” vs [TT guide](https://tinytapeout.com/guides/configure-flash-qspi-pmod/) “enabled by default on all first-party QSPI Pmods”: factory IC and provisioned assembly are different. Verify SR2 bit 1; before QE, IO3 low during selection can assert HOLD. RAM ramp bias and flash operation are different phases. Vendors alone specify each part’s limits.

### F2. Carrier limits — round 1

- <a id="f2-1"></a>**F2.1** (claim) (decision: wiring and bias) [Tiny VGA](https://github.com/mole99/tiny-vga/blob/a081ae634119aae719237aee5c6b5e53549d1c81/README.md) says “R1, G1, B1 are the most significant bits” and “VCC must be 3V3”. The [carrier](https://github.com/TinyTapeout/tt-demo-pcb/blob/bbf3dd1f771d5aed249b07ddf130b3ddc8261d60/README.md) provides separate headers. Use positions 1–4,7–10 for signals; 5/11 ground; leave 6/12 open **between boards only**. The VGA PCB uses a 74LVC245 input buffer. [QSPI README](https://github.com/mole99/qspi-pmod/blob/250aee2c4e1e92606529e1285b97740970104465/README.md) says “a 1k resistor pulls up the chip's `/CS`”; [v2.2 PCB](https://github.com/mole99/qspi-pmod/blob/250aee2c4e1e92606529e1285b97740970104465/qspi-pmod.kicad_pcb) says “10k” on all three selects. Inspect the assembly. Its optional “22pF” C7 alone exceeds the 15 pF condition in [AP](https://www.apmemory.com/en/downloadFiles/032411212009597427) if connected on the applicable net. No matching CLK/DQ pull network identified there.
- <a id="f2-2"></a>**F2.2** (decision: isolation and reset) (one source: only the pinned firmware defines this sequence) [Discovery](https://github.com/TinyTapeout/tt-micropython-firmware/blob/f2e54ebe45083b6f8ddb3192c042a450c2b8809e/src/ttboard/boot/rom.py) can “drive ui_in to the desired address”; [pins](https://github.com/TinyTapeout/tt-micropython-firmware/blob/f2e54ebe45083b6f8ddb3192c042a450c2b8809e/src/ttboard/pins/pins.py) says “leave in* as inputs” in manual mode but also configures pulls. [Mux code](https://github.com/TinyTapeout/tt-micropython-firmware/blob/f2e54ebe45083b6f8ddb3192c042a450c2b8809e/src/ttboard/project_mux.py) “Disable (selecting project 0)” may briefly enable ROM. The [first-encounter reset](https://github.com/TinyTapeout/tt-micropython-firmware/blob/f2e54ebe45083b6f8ddb3192c042a450c2b8809e/src/ttboard/demoboard.py) can precede PWM. Do not substitute this for sampled reset under a running clock.
- <a id="f2-3"></a>**F2.3** (claim) (decision: clock source) [Firmware](https://github.com/TinyTapeout/tt-micropython-firmware/blob/f2e54ebe45083b6f8ddb3192c042a450c2b8809e/src/ttboard/demoboard.py) distinguishes “Requested {freqHz}Hz clock, actual: {actual_freq}Hz”. Its even-divider search suggests 101 MHz / 4 = 25.25 MHz as a candidate, not a measurement or accepted substitution. [Project F](https://projectf.io/posts/video-timings-vga-720p-1080p/) gives “640 656 752 800 480 490 492 525 -HSync -VSync” and 25.2 MHz for exact nominal 60 Hz. Qualify exact generation separately.

### F3. Architecture — round 1

- <a id="f3-1"></a>**F3.1** (claim) (decision: streaming datapath) (one source: this is original arithmetic from the agreed schedules) [ADR 0004](adr/0004-raster-schedules.md): at X+4k−2 latch high, at X+4k show high and append low, at X+32+4k show the old head then shift. Next header X+34 overlaps the lows. First high x798 survives the wrap; 800 mod 64 = 32, so use explicit next-Y and transaction phase. Last group starts 576, final low captured 604, retained until 636…639. Flash sample at 4i−1 drives 4i…4i+3. Neither mode tolerates an unaccounted extra output stage.
- <a id="f3-2"></a>**F3.2** (claim) (decision: service contract) (one source: conditional arithmetic from [ADR 0004](adr/0004-raster-schedules.md), not a measured implementation) 606→652 leaves 46T; 676→770 leaves 94T. Qualification at 651/652/653 gives 25/824/823T to retirement absent extra latency. Nominal 824T=32.70 µs leaves 7.30 µs of the 40 µs hold for other latency, skew and tolerance. 31,500 opportunities/s; full minimum symbol budget 9,600×42 µs +20 ms=423.2 ms. Aligned erase+draw 256×42 µs +128×2 µs +2 µs +20 ms=31.010 ms. Neither includes actual CPU work or commit quantization. Each scan source needs 80×480×60=2,304,000 useful B/s, not merely 15 frames of unique data per second.
- <a id="f3-3"></a>**F3.3** (decision: ownership) (one source: the project’s exact overlap and parser protocol are unique) [ADR 0002](adr/0002-split-pairs.md): never borrow the shifter for the next RAM header. Reuse the 14-bit cursor for seeks only when idle, range-check full fields before narrowing, `(120,0)` is a completion sentinel not an address. Share movie slot only across committed mode changes. Compare [JA’s stale read protection](https://github.com/venusjoel/JA-Achtung-Compact/blob/cc7e27cf8b6ed68f67b82b5f175ee356e20405eb/src/display_streamer.v) and [Bell’s bypass](https://github.com/MichaelBell/tt07-rle-vga/blob/0bfa627d4491c6dadd1711ebced96b92c7f88681/src/spi_buffer.sv) “empty ? data_in : fifo”; neither verifies this design.
- <a id="f3-4"></a>**F3.4** (claim) (decision: storage trade-off) [IHP LEF](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lef/sg13cmos5l_stdcell.lef) and [Liberty](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib) give illustrative dfrbpq_1 “area : 48.9888” and mux2_1 “area : 18.144” µm². One such DFF per bit gives 36×48.9888≈1,764 µm² versus 640×48.9888≈31,353 µm² before addressing. Illustrations only: no mapper selection, buffers, clocks, placement or routing. [Project F line buffer](https://github.com/projf/projf-explore/blob/dd212c2e5e0e0d8bdcf93ba077630dbfd49ae708/lib/display/linebuffer_simple.sv) uses “.DEPTH(LEN)”. [TT](https://tinytapeout.com/competitions/jane-street-tt-protocol-emulator/) quotes [Jane Street](https://blog.janestreet.com/protocol-emulator-asic-competition/) “about 1K logic cells per tile”; one rough estimate, not independent measurements. [Generic memory guidance](https://tinytapeout.com/specs/memory/) does not specify CMOS5L capacity.

### F4. Host pitfalls — round 1

- <a id="f4-1"></a>**F4.1** (claim) (decision: interoperability revision) [GF26d manifest](https://github.com/TinyTapeout/tinytapeout-gf-26d/blob/c9c685542e80d506b1b263d2d756cf5e6ea22126/projects/tt_um_starhopp3r_smolcpu/commit_id.json) pins [smolcpu](https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/info.yaml) at `151d1e12de17c2d105b1e61c5ae21326ff2835eb`, [listing](https://tinytapeout.com/chips/ttgf26d/tt_um_starhopp3r_smolcpu) “Clock: 10000000 Hz”. Submitted design, not observed silicon.
- <a id="f4-2"></a>**F4.2** (claim) (decision: symbol timing) (one source: submitted CPU RTL and pin tests share an owner; no independent die trace) [RTL](https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/src/project.v) “A fresh MOV, LDI or OUT can retire on the trailing fall of bit 48.” [Tests](https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/test/test.py) “a continued OUT retires two edges after the CS release.” Fresh→continued OUT: 64+1+2−48=19 A clocks, 1.9 µs. Two fresh LDI/OUT pairs: 68 clocks, 6.8 µs. The [report](https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/docs/program-verification.md) “the continuation took 20 if ordinary” uses a different endpoint. [Issue 16](https://github.com/starhopp3r/smolcpu/issues/16) “48 clocks per flash fetch” is incomplete versus the [listing](https://tinytapeout.com/chips/ttgf26d/tt_um_starhopp3r_smolcpu) “ends after exactly 64 uninterrupted pulses” for pairs. Test both. Demand more than the nominal 20/400/200,000 A clocks where tolerances require it.
- <a id="f4-3"></a>**F4.3** (claim) (decision: host fixtures) (one source: published behavior and listings originate with smolcpu’s author) [ISA](https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/docs/spec.md) distinguishes HLT from external boundary HALT. DEBUG overrides OUT with PC even at halt. [Assembler](https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/tools/assemble.py) “WORD_CAPACITY = 0x1000”, big-endian; use `0x17 + 0x13`. [Counter](https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/test/programs/counter.asm) “40 x 255 delay iterations”; [report](https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/docs/program-verification.md) calculates 1,065,772 cycles =106.5772 ms and a “97-clock functional bound” to halt, not a board guarantee. [Listing](https://tinytapeout.com/chips/ttgf26d/tt_um_starhopp3r_smolcpu) asks reset “across two complete cycles” with running clock. Verify ADR 0001 recovery and two software variants without modifying A.

### F5. Verification — round 1

- <a id="f5-1"></a>**F5.1** (decision: device oracles) [AEther RAM](https://github.com/dwbarber/AEther/blob/0d968d8156d2c488319953e1796646c07df907ea/third_party/psram_model/rtl/aps6404l.v) “wait_n = qpi ? 4 : 8” and `T_KOH`, `T_HZ` match the intended kind of [AP](https://www.apmemory.com/en/downloadFiles/032411212009597427) transaction; [wrapper](https://github.com/dwbarber/AEther/blob/0d968d8156d2c488319953e1796646c07df907ea/third_party/psram_model/rtl/qspi_pmod.v) “The flash (CS0) is not modelled here”. [Calypso](https://github.com/teiram/calypso-ports/blob/747f971655c32fe5481ac8c9347411f2191e7465/common/psram/sim/psram_model.v) instead uses `EB` six waits. [Flash model](https://github.com/bartpleiter/FPGC-reference/blob/ce0a140a1b1bee5173c525cb39c51d0234bc054e/Hardware/FPGA/Verilog/Modules/Memory/W25Q128JV.v) checks QE and `output_byte_quad`, uses falling edges and disable delays. Explicit QE and independent bus assertions are necessary.
- <a id="f5-2"></a>**F5.2** (decision: monitor ordering) [cocotb](https://docs.cocotb.org/en/stable/timing_model.html) warns downstream values “will not have updated” at edge notification; at ReadOnly “All signals and variables will have their final values”. Check the launched VGA pixel then, not the prior pixel. Use [Project F](https://projectf.io/posts/video-timings-vga-720p-1080p/) timings and independent per-chip byte shadows as in [AEther](https://github.com/dwbarber/AEther/blob/0d968d8156d2c488319953e1796646c07df907ea/tb/qpi_phy/cocotb_phy.py) “shadow[(cs, a + i)] = b”.

### F6. Prior art — round 1

- <a id="f6-1"></a>**F6.1** (claim) [VGA clock RTL](https://github.com/mattvenn/ttihp0p4-vga-clock/blob/a30e49fc3c6ea6cfeedc5e3c30a8b10410e771aa/src/tt_vga_clock.v) “assign uio_oe = 8'b0” at requested 31.5 MHz and [Glyph](https://github.com/jar/ttihp0p4_glyph_mode_hd/blob/4e2bdd0fe0953afe09fb8f1bacd062f229187493/src/tt_um_glyph_mode_hd.v) “glyphs_rom glyphs” at 25.175 MHz lack active shared memory. Glyph has negative setup at its own 15 ns target. Same PDK, different workload and shuttle. Compare table, not old “167x108” manifest comments.
- <a id="f6-2"></a>**F6.2** (claim) [RLE player](https://github.com/MichaelBell/tt09-rle-vga/blob/f432bf60b6c9c29653fb6a307d741fc6c26792f1/src/project.v) ties “qspi_ram_a_select = 1'b1” and uses [different sync](https://github.com/MichaelBell/tt09-rle-vga/blob/f432bf60b6c9c29653fb6a307d741fc6c26792f1/src/vga.sv) at 24 MHz. [JA](https://github.com/venusjoel/JA-Achtung-Compact/blob/cc7e27cf8b6ed68f67b82b5f175ee356e20405eb/src/tt_um_ja_achtung_1x1.v) “actual_qspi_we = vblank & game_req & game_we” uses one RAM, monochrome output and a 50 MHz input divided by two. Neither supports inferring combined fit.

### Additional findings — round 2

- <a id="f1-6"></a>**F1.6** (claim) (decision: legal burst boundaries) [AP](https://www.apmemory.com/en/downloadFiles/032411212009597427) pp. 1,11–13,19–21: “byte-addressable”, “Default setting is Linear Burst”, “All Reads & Writes must be completed by raising CE# high immediately afterwards”. Aligned 8-byte reads cannot cross a 32-byte wrap or 1,024-byte page: stride 128, start a multiple of 8, final start `3BC8`, last byte `3BCF`. One-byte writes also cannot cross. `0B` QPI 66 MHz and linear writes 84 MHz are ceilings, not minimum-length guarantees. [AEther](https://github.com/dwbarber/AEther/blob/0d968d8156d2c488319953e1796646c07df907ea/tb/qpi_phy/cocotb_phy.py) exercises lengths including 1, not a silicon guarantee. [Zephyr](https://github.com/zephyrproject-rtos/zephyr/blob/0b2eef3fa26e079cbc33f09088ba6bdafaa8abfd/drivers/memc/memc_mspi_aps6404l.c) notes “The device keeps QPI mode across a host reset”; its “APS6404L_HALF_SLEEP_ENTER 0xC0” differs from AP “Wrap Boundary Toggle 'hC0”. Do not import that command. Winbond Rev F p. 22 allows ending reads “after any clocked bit”, not a guarantee for a malformed clock pulse.
- <a id="f2-4"></a>**F2.4** (claim) (read by OCR) (decision: physical wiring) [TT rev 3.2 schematic p.1](https://raw.githubusercontent.com/TinyTapeout/tt-demo-pcb/bbf3dd1f771d5aed249b07ddf130b3ddc8261d60/doc/tt-etr-dbv3.pdf) “PMOD host (female) headers, using digilent's numbering” corroborates the [VGA pin positions](https://github.com/mole99/tiny-vga/blob/a081ae634119aae719237aee5c6b5e53549d1c81/README.md) and [QSPI bus](https://github.com/mole99/qspi-pmod/blob/250aee2c4e1e92606529e1285b97740970104465/qspi-pmod.kicad_pcb). “uo_out0 JP1 1 2 R20 510” suggests additional segment loading. Inspect JP1–8. For v2.2 use 10 kΩ as reference only: PCB, [BOM](https://github.com/mole99/qspi-pmod/releases/download/v2.2/bom.csv) and schematic outweigh README, not actual inspection.
- <a id="f2-5"></a>**F2.5** (claim) (one source: IHP owns cell characterization) [Slow I/O Liberty](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13cmos5l/libs.ref/sg13cmos5l_io/lib/sg13cmos5l_io_slow_1p08V_3p0V_125C.lib) gives separate data and OE enable/disable arcs. Example 4 mA cell “max_capacitance : 12” pF; this is not the selected pad or a TT rating. “voltage_map (iovdd, 3)” vs “voh : 3.3” is not a DC load guarantee.
- <a id="f2-6"></a>**F2.6** (claim) (decision: clock and handoff candidates) [Pi SDK](https://github.com/raspberrypi/pico-sdk/blob/079c6f39023649b154152db30f1d781e884879bc/src/rp2_common/hardware_clocks/clocks.c) “vco_freq / (post_div1 * post_div2)” suggests 12 MHz ×84 /5 /2 = 100.8 MHz then four ticks, two high, two low. At 126 MHz, five integer ticks give 40/60 duty, not 50%. [TT firmware](https://github.com/TinyTapeout/tt-micropython-firmware/blob/f2e54ebe45083b6f8ddb3192c042a450c2b8809e/src/ttboard/demoboard.py) can repeat its clock search during selection. Check PLL limits and overrides. [Reference ROM](https://github.com/TinyTapeout/tt-support-tools/blob/a329b99ef7e38e8c7953c06e2a02fb94bf67dbdd/rom/tt_um_chip_rom.v) “assign uio_oe = 8'h00” agrees with [IHP26a](https://github.com/TinyTapeout/tinytapeout-ihp-26a/blob/e487f6be831aa2b1c80ae5f4b192f09f833de0e2/projects/tt_um_chip_rom/tt_um_chip_rom.v); both TT, not proof of 27a mux or carrier behavior.
- <a id="f4-4"></a>**F4.4** (claim) (decision: conditional CDC budget) [AMD](https://docs.amd.com/r/en-US/ug974-vivado-ultrascale-libraries/XPM_CDC_ARRAY_SINGLE) assumes bits “independent with no required relationship”; [CDC discussion](https://fpgacpu.ca/fpga/CDC_Bit_Synchronizer.html) says latency “can vary between 1 and 3 cycles”. Assuming monotone changes, spread <T, latency 1…3T and no prolonged metastability, mixed samples span <3T. Allow 7T from settled pins through fourth-sample consumption, independently gate reset fill and first-real validity. These are conditional hypotheses, not guaranteed IHP bounds. With no extra latency, require B frequency ≥max(16/2 µs, (824+7)/40 µs, (420000+7)/20 ms)=21.00035 MHz for dwell alone, not VGA. At nominal rate 831T≈32.98 µs and 420007T≈16.67 ms. At slow B add any pipeline clocks and input uncertainty; fast A must schedule at least ceil(max A Hz × (required hold + pin uncertainty)) cycles. Check actual skew, constrained stage 1→2, first-stage fanout, tolerance and continuous clock; DQ is timed separately.
- <a id="f4-5"></a>**F4.5** (claim) (decision: program budget) (one source: hand count of the supplied §8 fixture under the [pinned assembler](https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/tools/assemble.py) rules) 65 words through both black pages + 4×10 control words + 6×16×18 row words + 19 tail = 1,852 words (indices 0…1851). Predicted OUT instructions: 5 +38,400 +2 +8 +96×20 +3=40,338. Loop alternative: erase old groups 2/3 even on initially black pages, then 0/1, with four new draws; 65+40+8×16×18+1=2,410 words with one jump, before instrumentation. Delay loops use counted ADDI/JNZ and preserve position via generated code. Brief predicts 773.49 ms between full requests and 37.11/47.56 ms per draw/erase+draw request; not traced here. At 60 Hz a 47.56 ms spacing can straddle two or three refresh intervals depending on phase, not proof of ≥15/s. Verify loop discontinuity, delays and path-dependent fetch pairing.
- <a id="f5-3"></a>**F5.3** (decision: independent visual oracles) [TM1637 reference](https://github.com/avishorp/TM1637/blob/3cca19607013c49f6708b7f492765fea835431ca/TM1637Display.cpp) “XGFEDCBA” and “0b01111100, // b” provide mask convention, not VGA geometry. [FFmpeg filters](https://ffmpeg.org/ffmpeg-filters.html) describe frame-rate conversion by “duplicating or dropping frames as necessary” and aspect-aware scaling where “the input DAR is taken into account”. Check installed support for `reset_sar=1`, fit within 160×120 before padding, avoid stretching non-square sources. The palette, masks selected for this project, padding rules and cross-layout vectors are project oracles, not a property of FFmpeg.

### Additional findings — round 3

- <a id="f1-7"></a>**F1.7** (claim) (read by OCR) (decision: turnaround into reads) [AP Fig. 14](https://www.apmemory.com/en/downloadFiles/032411212009597427) p. 19 “High-Z” (OCR), [older Fig. 13](https://cdn.sparkfun.com/assets/0/a/3/d/e/APS6404L_3SQR_Datasheet.pdf) p. 16 and [AEther](https://github.com/dwbarber/AEther/blob/0d968d8156d2c488319953e1796646c07df907ea/third_party/psram_model/rtl/aps6404l.v) agree on a wait interval. [Winbond](https://www.mouser.com/datasheet/2/949/w25q128jv_revf_03272018_plus-1489608.pdf) PDF p. 32: “the IO pins should be high-impedance prior to the falling edge of the first data out clock.” Its [model](https://github.com/bartpleiter/FPGC-reference/blob/ce0a140a1b1bee5173c525cb39c51d0234bc054e/Hardware/FPGA/Verilog/Modules/Memory/W25Q128JV.v) enables on the negedge before data-valid delay. Simulate immediate drive at RAM X−4 after release X−12 (8T≈317.46 ns), flash x796 after x780 (16T≈634.92 ns), also sweep earlier enable and later ASIC release. These are protocol separations, not guaranteed contention margins. At the device require latest ASIC release before earliest device drive, including skew; at the next header require latest device disable before earliest ASIC drive. Credit neither tKOH nor data-valid delay toward OE margin.
- <a id="f2-7"></a>**F2.7** (claim) (decision: exact clock candidate) [Reference schematic p.2](https://raw.githubusercontent.com/TinyTapeout/tt-demo-pcb/bbf3dd1f771d5aed249b07ddf130b3ddc8261d60/doc/tt-etr-dbv3.pdf) identifies “RP2350B” and “12.0MHz”. [RP2350 datasheet](https://datasheets.raspberrypi.com/rp2350/rp2350-datasheet.pdf) PDF pp. 529,976 gives “750 MHz-1600 MHz”, FBDIV 63…133 at 12 MHz and postdividers 1…7, “Set period of 4 cycles (0 to 3 inclusive)”. [Pi PLL SDK](https://github.com/raspberrypi/pico-sdk/blob/079c6f39023649b154152db30f1d781e884879bc/src/rp2_common/hardware_pll/pll.c) corroborates /5 /2. Candidate: reference divider 1, feedback 84, VCO 1008 MHz, /5 /2, normal (not phase-correct) PWM divider 1 TOP=3 CC=2, 25.2 MHz nominal 50% duty. [Firmware](https://github.com/TinyTapeout/tt-micropython-firmware/blob/f2e54ebe45083b6f8ddb3192c042a450c2b8809e/src/ttboard/demoboard.py) invokes its PWM helper in the selection callback; prevent overrides and apply custom settings after selection with safe reset held, verify every time. [Linux DRM](https://github.com/torvalds/linux/blob/ffc253263a1375a65fa6c9f62a893e9767fbebfa/drivers/gpu/drm/drm_edid.c) “25175, 640, 656, 752, 800, 0, 480, 490, 492, 525” with negative sync independently corroborates [Project F](https://projectf.io/posts/video-timings-vga-720p-1080p/). 25.175 MHz gives ≈59.94 Hz; the 1001/1000 alternate rounds to 25,200 kHz. No measured clock retention or monitor claim.
- <a id="f2-8"></a>**F2.8** (decision: preselection access and deselection) (one source: Tiny Tapeout controls both mux and firmware) [27a tree](https://api.github.com/repos/TinyTapeout/tinytapeout-ihp-27a/git/trees/main) identified mux `7c96bba11fcc9f0926e276c397cb2293961ed35d`. [Row](https://github.com/TinyTapeout/tt-multiplexer/blob/7c96bba11fcc9f0926e276c397cb2293961ed35d/rtl/tt_mux.v) “ena & (addr == addr_match)” and [controller](https://github.com/TinyTapeout/tt-multiplexer/blob/7c96bba11fcc9f0926e276c397cb2293961ed35d/rtl/tt_ctrl.v) “assign pull = ~side_ena[i]” with zero ties provide clock-independent logical deselection. Test the DUT’s `00/C1/88` OE/data/VGA requests separately from mux outputs, which need not forward inactive values. [Firmware pins](https://github.com/TinyTapeout/tt-micropython-firmware/blob/f2e54ebe45083b6f8ddb3192c042a450c2b8809e/src/ttboard/pins/pins.py): manual “self.uio_in.byte_write = None” is **not** the programmer path. OE write/readback uses `platform.write_uio_outputenable` / `platform.read_uio_outputenable`; `platform.read_uio_byte` reads data, not OE. Require a separately verified GPIO/PIO writer for all lanes while deselected. [Board config](https://github.com/TinyTapeout/tt-micropython-firmware/blob/f2e54ebe45083b6f8ddb3192c042a450c2b8809e/src/ttboard/demoboard.py) may restore Pico OE; both configured value branches show `self.uio_in[i] = 1`. Disable automatic writes before selection, recheck `uio_oe_pico=0` and bias. Do not rely on config for lows or high-Z.
- <a id="f4-6"></a>**F4.6** (claim) (decision: reproducible host timing) (one source: CPU author RTL, pin tests and earlier timing report; no independent physical trace) [RTL](https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/src/project.v) “Never speculate over a control decision or wrap; no third word.” [ISA](https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/docs/spec.md) “Jump if Z=0”. [Earlier report](https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/docs/program-verification.md) revision `e343844` uses 52 clocks ordinary, “Each saves 36 clocks” per eligible pair, hence 68 per paired send. Below is a hand model, not execution. Assume 10 MHz continuous, no wrap, HALT/DEBUG low, ordinary branch cost for both outcomes. Recheck against the pinned submission and [pin tests](https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/test/test.py).

| Fixture block | A clocks from the supplied program structure |
|---|---:|
| Settle: outer count 10, each inner 255 ADDI/JNZ decrement pairs plus outer decrement pair | 52+10×(256×104+16)=266,452 |
| Run n bytes: count setup then 17 instructions/byte including two sends, five delay pairs, data-loop decrement pair, three pair savings | 52+n×(17×52−3×36)=52+776n |
| Fill: 120 rows of run(80), row decrement pairs; first count pairs with row count | 16+120×(52+80×776+104)=7,468,336 |
| Square: 16 rows each with four address sends and run(8) | 16×(4×68+52+8×776)=104,512 |
| PRESENT→PRESENT, full | 266,452+7,468,336+68=7,734,856 (773.4856 ms) |
| Draw only / erase and draw | 266,452+136+{1,2}×104,512=371,100 / 475,612 (37.1100 / 47.5612 ms) |
| Four sustained erase/draw requests plus one jump | 4×475,612+52=1,902,500 (190.25 ms) |

Modelled holds: consecutive paired sends 68 clocks, interior Bn 776−68=708, settled PRESENT→PATCH 266,520. For a fresh count LDI paired with the first high LDI, the high OUT pairs with the low LDI, then the low OUT pairs with the delay LDI. That Bn retires at +48 of its 68-clock pair. After 12 ordinary words (five delay pairs and one byte-counter pair), the next An retires at +67 of its pair: (68−48)+12×52+67=**711** clocks, not 712. The extra clock in the earlier estimate counted to the next fetch instead of the OUT edge. A count already fetched as a continuation need not cause this alignment. These are conditional predictions for this generator, not universal minima or a trace of every boundary. The loop gives ≈21.0 **requests**/s; count distinct visible commits separately. A or B tolerance, changed control flow, delay constants or branch placement require retiming every hold, PC range and phase sweep.

- <a id="f1-8"></a>**F1.8** (claim) (decision: reference DC comparison) [AP Rev 2.7 p.26 table 9](https://www.apmemory.com/en/downloadFiles/032411212009597427) specifies “(IOH=-0.2mA) 0.8 VDD” and “(IOL=+0.2mA) 0.2 VDD”. [Winbond Rev F PDF pp.61,63](https://www.mouser.com/datasheet/2/949/w25q128jv_revf_03272018_plus-1489608.pdf) specifies “IOH = -100 µA VCC - 0.2”, “IOL = 100 µA 0.2”; read supply “should not exceed ±10% of the programming (erase/write) voltage.” See Limits for directions, thresholds and currents. Each vendor specifies only its own part; these are not TT driver guarantees.

## Checks

A fresh researcher reread primary sources on 2026-12-21, 12 steps for 19 figure groups. Numbers below refer to the links and PDF viewer pages in the findings. Confirmed means the source or conditional arithmetic agreed, **not** device or project validation.

| # | Finding and figure | Verdict |
|---|---|---|
| 1 | F1.1 BOM pp.1–2; Winbond p.77; AP p.7 | Confirmed JVSIM marking JVSM, two SN RAMs, three 10 kΩ and 22 pF option; actual assembly unknown. |
| 2 | F1.2, F1.6 AP pp.1,11–13,19–20 | Confirmed 24-bit address (diagram OCR), QPI 28/10 clocks, linear default, 1,024 B page and 32 B wrap. No explicit minimum length confirmed. |
| 3 | F1.3 AP pp.12,19,24,27–28 | Confirmed 66/84 MHz qualifications, high 18 ns, low 8/3 µs, select 2.5/3 ns, data 2/2 ns, valid 2–5.5 ns, hold 1.5 ns, disable 5.5 ns, 1.5 ns transition and 15 pF. Nominal tail exceeds recommendation. Slow duty notation unresolved. |
| 4 | F1.4 Winbond pp.22,32,64–67 | Confirmed `6B`, 24+8 address/waits, 40+160 schedule, 104/133 MHz supply-dependent, 45% Pc, 30 pF test, 6/1.5/7 ns valid/hold/disable, 3/3/10 ns select, 1/2 ns data. No rate-change assurance. |
| 5 | F1.5 AP pp.10–11,17,20–21,27 | Confirmed 150 µs wait, 200 mV tracking, `66/99`, 50 ns recovery, `35/F5`; 100 ns is project guard. |
| 6 | F1.5 Winbond pp.10,13,17,26–27,32,62,75 | Confirmed programmable QE S9 default zero for M, 20 µs select and 5 ms write startup characterized only. |
| 7 | F1.7 AP p.19 and Winbond p.32 | Confirmed 8T/16T schedule separations only. RAM High-Z diagram OCR, earliest low-Z unguaranteed. |
| 8 | F1.8 AP p.26 | Confirmed 2.7–3.6 V, VDD−0.4/0.4 V inputs, 0.8/0.2 VDD outputs at stated ±0.2 mA. |
| 9 | F1.8 Winbond pp.61,63 | Confirmed 2.7–3.6 V, 0.7/0.3 VCC inputs, VCC−0.2/0.2 V outputs at stated ±100 µA. Added programming/read rail condition. |
| 10 | F2.4 schematic pp.1–2 | Confirmed J11–13 signal/ground/supply positions, JP1–8 with 510 Ω, RP2350B 12 MHz. Initial OCR caution retained; check found text too. |
| 11 | F2.7 RP2350 pp.529,976–979 | Confirmed 1008 MHz within PLL range, /5 /2 then /4 in normal PWM, 25.2 MHz nominal, not stock retention. |
| 12 | F2.7 Project F | Confirmed 640/656/752/800, 480/490/492/525 negative sync, 25.2 vs 25.175 MHz. |
| 13 | F2.8 firmware pins.py | Clarified: OE readback is `read_uio_outputenable`; data is `read_uio_byte`. Manual mode alone does not prove release. |
| 14 | F3.2 ADRs 0001, 0002, 0004 | Confirmed arithmetic: 480/4,800 reads, 46/94T gaps, 25/824/823T service, 31,500 slots/s, 2,304,000 B/s, 423.2/31.010 ms budgets. |
| 15 | F4.1 GF26d listing | Confirmed 10 MHz, two reset cycles and `11 2A 63 10 64 00`. |
| 16 | F4.2 submitted pin tests/RTL | Confirmed fall 48 vs 64+1+2 gives 19 clocks, paired sends 68. |
| 17 | F4.3 earlier CPU report | Confirmed 1,065,772 counter cycles calculated, 97-clock halt bound, 52/68 model. Historical, not silicon. |
| 18 | F4.5–6 submitted RTL and fixture arithmetic | **Different:** 711 not 712 for first misaligned Bn, interior 708. Confirmed 12-bit PC, settle 266,452, 773.4856/37.1100/47.5612 ms intervals and four moves in 190.25 ms under model assumptions. |
| 19 | F5.3 TM1637 XGFEDCBA | Confirmed all 16 masks in Testing, not VGA geometry. |

Not separately checked in this pass: original assembled size or executable generator, actual clock stability, exact carrier identity, real CPU traces, tolerance envelope, and physical fit. The manifest, assembler and counter sources read in round 1 were not independently reread; the check used the listing, RTL, pin tests and historical report.

## Conflicts with what we agreed

No required value changed. F4.2 identifies a noncompliant host sequence, not a requirement to accept every possible OUT sequence. F2.3 identifies a potential default clock mismatch, not permission to alter 25.2 MHz. The specific carrier and generator remain unconfirmed. F1.3, F1.5, F2.1 and F4.2 distinguish revision, provisioning and endpoint disagreements.

## Open questions

Not published in the [Winbond Rev F timing and instruction text](https://www.mouser.com/datasheet/2/949/w25q128jv_revf_03272018_plus-1489608.pdf) or located through a second-revision search ([alternate document](https://5.imimg.com/data5/SELLER/Doc/2024/1/375969176/RU/SN/VX/2829924/w25q128jvsiq.pdf) not readable): explicit assurance for a 12.6→6.3 MHz change during `6B`. Request written vendor confirmation and characterize across conditions. The model is not certification.

Not published as an explicit guarantee in [AP Rev 2.7](https://www.apmemory.com/en/downloadFiles/032411212009597427) or the [independent model](https://github.com/dwbarber/AEther/blob/0d968d8156d2c488319953e1796646c07df907ea/third_party/psram_model/rtl/aps6404l.v): slow-clock duty interpretation, exceptions to the 15 pF condition, exact interrupted-write effects or a stated minimum length explicitly covering both transfers. Seek AP confirmation and scope actual waveforms. Use prompt CE# termination and invalidate after interruption.

Not published: guaranteed earliest low-Z across conditions was not found in [AP pp. 19,22,27](https://www.apmemory.com/en/downloadFiles/032411212009597427) or [Winbond pp. 32,65–67](https://www.mouser.com/datasheet/2/949/w25q128jv_revf_03272018_plus-1489608.pdf); the independent models in F1.7 encode ordering, not a guarantee. Ask both vendors about high-Z during dummy clocks, then verify the assembly. The [27a mux](https://github.com/TinyTapeout/tt-multiplexer/blob/7c96bba11fcc9f0926e276c397cb2293961ed35d/rtl/tt_ctrl.v) and [firmware](https://github.com/TinyTapeout/tt-micropython-firmware/blob/f2e54ebe45083b6f8ddb3192c042a450c2b8809e/src/ttboard/pins/pins.py) do not guarantee the assembled power-up waveform, physical pad release, actual pulls, reliable preselection programming or post-selection jitter. Require the operator’s exact revisions, programmer path review and instrumented interlock and clock tests; if handoff fails reopen initialization and the read budget.

Still needed: explicit priority decisions marked above, actual traces, effective update rate, routed fit and hardware qualification.

## Angles left out

None. All six were investigated; round 1 verification and prior-art reports were cut short after partial findings.

## Documents not read

Winbond DTR Rev B and Tiny VGA BOM CSV: document parser reported Docker not running. Used JV Rev F and PCB text instead. Remote IHP SRAM LEF and its directory returned HTTP 404; no macro capacity assumption used. Round 2: alternate Winbond PDF parser offline, Cummings CDC PDF unreadable via Firecrawl. Some carrier/firmware lookups were budget-limited. Round 3: firmware util/platform.py URL returned 404, GPIOMapTTDBv3 implementation refused at track cap.

## Method

Deep research. Interim after two rounds: 6×20 then 4×10 steps available; 58 searches, 110 reads, 84 distinct sources from 27 origins, 6 documents, 7 failed reads and 11 budget refusals; 27 of 300 credits used, 273 cap credits left, 26 minutes. Round 1 verification and prior-art tracks returned partial notes at cutoff. The reviewer identified 11 gaps across electrical limits, ownership and clock, burst and cadence, CDC, host, offline and visual oracles and parser priority. Round 2 revisited these with library, board, MCU, vendor and verification sources. Round 2 reviewer identified six remaining gaps: exact clock and independent raster, MCU control and stopped-clock mux, earliest DQ drive and host path budgets. Round 3 used four 10-step tracks for those questions; cumulative 63 searches, 146 reads, 94 distinct sources from 30 origins, 7 documents, 8 failed reads and 12 budget refusals, 30 credits used, 270 cap credits left, 36 minutes. The final reviewer flagged three gaps: first-byte dwell, paused repeats, and missing reference DC limits. The independent check reconciled 711 versus 712 using the OUT edge, the test oracle now explicitly freezes paused repeats, and F1.8 adds both vendors’ DC tables. Actual traces and loaded compatibility remain open. Gathering stopped because **the 3 rounds are done**. The independent check used 12/12 steps. Final totals: 3 rounds, 14 tracks, 63 searches, 166 reads, 94 distinct sources from 30 origins, 7 documents, 8 failed reads and 12 requests refused at budget. At 47 minutes, 33 of 300 credits used, 267 run credits left (303 of the initial 336 monthly credits by subtraction). Two-origin evidence is preferred; same-owner models and reprints do not independently guarantee vendor limits. Single-source and project-derived findings are marked.

## Sources

### Round 3: clock and raster

- https://github.com/raspberrypi/pico-sdk/blob/079c6f39023649b154152db30f1d781e884879bc/src/rp2_common/hardware_pll/include/hardware/pll.h — read 2026-12-21 (repository file)
- https://github.com/raspberrypi/pico-sdk/blob/079c6f39023649b154152db30f1d781e884879bc/src/rp2_common/hardware_pwm/include/hardware/pwm.h — read 2026-12-21 (repository file)
- https://datasheets.raspberrypi.com/rp2350/rp2350-datasheet.pdf — read 2026-12-21 (document)
- https://github.com/raspberrypi/pico-sdk/blob/079c6f39023649b154152db30f1d781e884879bc/src/rp2_common/hardware_pll/pll.c — read 2026-12-21 (repository file)
- https://github.com/torvalds/linux/blob/ffc253263a1375a65fa6c9f62a893e9767fbebfa/drivers/gpu/drm/drm_edid.c — read 2026-12-21 (repository file)

### Round 3: mux and ownership

- https://github.com/TinyTapeout/tinytapeout-ihp-27a/blob/main/.gitmodules — read 2026-12-21 (repository file)
- https://api.github.com/repos/TinyTapeout/tinytapeout-ihp-27a/git/trees/main — read 2026-12-21 (page)
- https://github.com/TinyTapeout/tt-multiplexer/blob/7c96bba11fcc9f0926e276c397cb2293961ed35d/rtl/tt_mux.v — read 2026-12-21 (repository file)
- https://github.com/TinyTapeout/tt-multiplexer/blob/7c96bba11fcc9f0926e276c397cb2293961ed35d/rtl/tt_ctrl.v — read 2026-12-21 (repository file)

### Round 3: turnaround and host timing

- https://github.com/persimmonsai/axi-qspi/blob/3098cf54894f3ecd680561b456cf28a561cc7c89/src/spi_flash_model.sv — read 2026-12-21 (repository file)

The host timing track revisited the submission sources listed under Host pitfalls.

### Round 2: pad limits and wiring

- https://api.github.com/repos/IHP-GmbH/IHP-Open-PDK/contents/ihp-sg13cmos5l/libs.ref?ref=e73adb4045731ddec21634146d536380057f6a26 — read 2026-12-21 (page)
- https://github.com/IHP-GmbH/IHP-Open-PDK/blob/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13cmos5l/libs.ref/sg13cmos5l_io/lib/sg13cmos5l_io_slow_1p08V_3p0V_125C.lib — read 2026-12-21 (repository file)
- https://api.github.com/repos/IHP-GmbH/IHP-Open-PDK/git/trees/187b2e19db91df13a8c72ba7bf16f7965f7ae7f9?recursive=1 — read 2026-12-21 (page)
- https://github.com/TinyTapeout/tinytapeout-gf-26d/blob/c9c685542e80d506b1b263d2d756cf5e6ea22126/.gitmodules — read 2026-12-21 (repository file)
- https://raw.githubusercontent.com/TinyTapeout/tt-demo-pcb/bbf3dd1f771d5aed249b07ddf130b3ddc8261d60/doc/tt-etr-dbv3.pdf — read 2026-12-21 (document)

### Round 2: clock and handoff

- https://github.com/raspberrypi/pico-sdk/blob/079c6f39023649b154152db30f1d781e884879bc/src/rp2_common/hardware_clocks/clocks.c — read 2026-12-21 (repository file)
- https://github.com/TinyTapeout/tt-support-tools/blob/a329b99ef7e38e8c7953c06e2a02fb94bf67dbdd/rom/tt_um_chip_rom.v — read 2026-12-21 (repository file)
- https://github.com/TinyTapeout/tinytapeout-ihp-26a/blob/e487f6be831aa2b1c80ae5f4b192f09f833de0e2/projects/tt_um_chip_rom/tt_um_chip_rom.v — read 2026-12-21 (repository file)

### Round 2: memory modes

- https://github.com/zephyrproject-rtos/zephyr/blob/0b2eef3fa26e079cbc33f09088ba6bdafaa8abfd/drivers/memc/memc_mspi_aps6404l.c — read 2026-12-21 (repository file)

### Round 2: host and independent oracles

- https://docs.amd.com/r/en-US/ug974-vivado-ultrascale-libraries/XPM_CDC_ARRAY_SINGLE — read 2026-12-21 (page)
- https://fpgacpu.ca/fpga/CDC_Bit_Synchronizer.html — read 2026-12-21 (page)
- https://ffmpeg.org/ffmpeg-filters.html — read 2026-12-21 (page)
- https://github.com/avishorp/TM1637/blob/3cca19607013c49f6708b7f492765fea835431ca/TM1637Display.cpp — read 2026-12-21 (repository file)

### Lead and memory standards

- https://www.apmemory.com/en/downloadFiles/032411212009597427 — read 2026-12-21 (document)
- https://www.mouser.com/datasheet/2/949/w25q128jv_revf_03272018_plus-1489608.pdf — read 2026-12-21 (document)
- https://github.com/starhopp3r/smolcpu/blob/59e32adb63607175ced8a04c7c99143fa56d279e/docs/research.md — read 2026-12-21 (repository file)
- https://raw.githubusercontent.com/mole99/qspi-pmod/250aee2c4e1e92606529e1285b97740970104465/qspi-pmod.pdf — read 2026-12-21 (document)
- https://api.github.com/repos/mole99/qspi-pmod/git/trees/250aee2c4e1e92606529e1285b97740970104465?recursive=1 — read 2026-12-21 (page)
- https://github.com/mole99/qspi-pmod/releases — read 2026-12-21 (page)
- https://github.com/mole99/qspi-pmod/releases/download/v2.2/bom.csv — read 2026-12-21 (document)
- https://tinytapeout.com/guides/configure-flash-qspi-pmod/ — read 2026-12-21 (page)
- https://cdn.sparkfun.com/assets/0/a/3/d/e/APS6404L_3SQR_Datasheet.pdf — read 2026-12-21 (document)
- https://github.com/murkyshelf/fpga_dev_board/blob/9158451daaf644a4104273aaef23a63f0e08a333/pcb_files/fpga_dev_board/lib/W25Q128JVSIM_TR/Quadcept/W25Q128JVSIM_TR.xml — read 2026-12-21 (repository file)

### Carrier and limits

- https://github.com/TinyTapeout/tt-micropython-firmware/blob/f2e54ebe45083b6f8ddb3192c042a450c2b8809e/src/ttboard/demoboard.py — read 2026-12-21 (repository file)
- https://github.com/mole99/qspi-pmod/blob/250aee2c4e1e92606529e1285b97740970104465/README.md — read 2026-12-21 (repository file)
- https://github.com/TinyTapeout/tt-demo-pcb/blob/bbf3dd1f771d5aed249b07ddf130b3ddc8261d60/README.md — read 2026-12-21 (repository file)
- https://github.com/mole99/tiny-vga/blob/a081ae634119aae719237aee5c6b5e53549d1c81/README.md — read 2026-12-21 (repository file)
- https://github.com/TinyTapeout/tt-micropython-firmware/blob/f2e54ebe45083b6f8ddb3192c042a450c2b8809e/src/ttboard/pins/pins.py — read 2026-12-21 (repository file)
- https://github.com/TinyTapeout/tt-micropython-firmware/blob/f2e54ebe45083b6f8ddb3192c042a450c2b8809e/src/ttboard/project_mux.py — read 2026-12-21 (repository file)
- https://github.com/mole99/qspi-pmod/blob/250aee2c4e1e92606529e1285b97740970104465/qspi-pmod.kicad_pcb — read 2026-12-21 (repository file)
- https://github.com/mole99/tiny-vga/blob/a081ae634119aae719237aee5c6b5e53549d1c81/pcb/tiny-vga.kicad_pcb — read 2026-12-21 (repository file)
- https://github.com/TinyTapeout/tt-micropython-firmware/blob/f2e54ebe45083b6f8ddb3192c042a450c2b8809e/src/ttboard/boot/rom.py — read 2026-12-21 (repository file)
- https://github.com/TinyTapeout/tt-micropython-firmware/blob/f2e54ebe45083b6f8ddb3192c042a450c2b8809e/src/ttboard/pins/gpio_map.py — read 2026-12-21 (repository file)

### Architecture

- https://tinytapeout.com/competitions/jane-street-tt-protocol-emulator/ — read 2026-12-21 (page)
- https://github.com/IHP-GmbH/IHP-Open-PDK/blob/e73adb4045731ddec21634146d536380057f6a26/.gitmodules — read 2026-12-21 (repository file)
- https://github.com/IHP-GmbH/IHP-Open-PDK/blob/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lef/sg13cmos5l_stdcell.lef — read 2026-12-21 (repository file)
- https://github.com/IHP-GmbH/IHP-Open-PDK/blob/e73adb4045731ddec21634146d536380057f6a26/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib — read 2026-12-21 (page)
- https://tinytapeout.com/specs/memory/ — read 2026-12-21 (page)
- https://github.com/projf/projf-explore/blob/dd212c2e5e0e0d8bdcf93ba077630dbfd49ae708/lib/display/linebuffer_simple.sv — read 2026-12-21 (repository file)
- https://github.com/venusjoel/JA-Achtung-Compact/blob/cc7e27cf8b6ed68f67b82b5f175ee356e20405eb/info.yaml — read 2026-12-21 (repository file)
- https://github.com/venusjoel/JA-Achtung-Compact/blob/cc7e27cf8b6ed68f67b82b5f175ee356e20405eb/src/display_streamer.v — read 2026-12-21 (repository file)
- https://github.com/MichaelBell/tt07-rle-vga/blob/0bfa627d4491c6dadd1711ebced96b92c7f88681/info.yaml — read 2026-12-21 (repository file)
- https://github.com/MichaelBell/tt07-rle-vga/blob/0bfa627d4491c6dadd1711ebced96b92c7f88681/src/spi_buffer.sv — read 2026-12-21 (repository file)
- https://github.com/MichaelBell/tt07-rle-vga/blob/0bfa627d4491c6dadd1711ebced96b92c7f88681/src/spi.v — read 2026-12-21 (repository file)
- https://blog.janestreet.com/protocol-emulator-asic-competition/ — read 2026-12-21 (page)

### Host pitfalls

- https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/info.yaml — read 2026-12-21 (repository file)
- https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/src/project.v — read 2026-12-21 (repository file)
- https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/README.md — read 2026-12-21 (repository file)
- https://tinytapeout.com/chips/ttgf26d/tt_um_starhopp3r_smolcpu — read 2026-12-21 (page)
- https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/tools/assemble.py — read 2026-12-21 (repository file)
- https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/docs/spec.md — read 2026-12-21 (repository file)
- https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/test/programs/counter.asm — read 2026-12-21 (repository file)
- https://github.com/starhopp3r/smolcpu/issues/16 — read 2026-12-21 (page)
- https://github.com/TinyTapeout/tinytapeout-gf-26d/blob/c9c685542e80d506b1b263d2d756cf5e6ea22126/projects/tt_um_starhopp3r_smolcpu/commit_id.json — read 2026-12-21 (repository file)
- https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/docs/program-verification.md — read 2026-12-21 (repository file)
- https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/docs/out-pair-trial.md — read 2026-12-21 (repository file)
- https://github.com/starhopp3r/smolcpu/blob/151d1e12de17c2d105b1e61c5ae21326ff2835eb/test/test.py — read 2026-12-21 (repository file)

### Verification

- https://github.com/teiram/calypso-ports/blob/747f971655c32fe5481ac8c9347411f2191e7465/common/psram/sim/psram_model.v — read 2026-12-21 (repository file)
- https://github.com/bartpleiter/FPGC-reference/blob/ce0a140a1b1bee5173c525cb39c51d0234bc054e/Hardware/FPGA/Verilog/Modules/Memory/W25Q128JV.v — read 2026-12-21 (repository file)
- https://github.com/dwbarber/AEther/blob/0d968d8156d2c488319953e1796646c07df907ea/tb/qpi_phy/cocotb_phy.py — read 2026-12-21 (repository file)
- https://github.com/dwbarber/AEther/blob/0d968d8156d2c488319953e1796646c07df907ea/tb/psram_model_smoke/tb_top.sv — read 2026-12-21 (repository file)
- https://docs.cocotb.org/en/stable/timing_model.html — read 2026-12-21 (page)
- https://projectf.io/posts/video-timings-vga-720p-1080p/ — read 2026-12-21 (page)
- https://github.com/dwbarber/AEther/blob/0d968d8156d2c488319953e1796646c07df907ea/tools/fetch_third_party.sh — read 2026-12-21 (repository file)
- https://github.com/dwbarber/AEther/blob/0d968d8156d2c488319953e1796646c07df907ea/third_party/psram_model/README.md — read 2026-12-21 (repository file)
- https://github.com/dwbarber/AEther/blob/0d968d8156d2c488319953e1796646c07df907ea/third_party/psram_model/rtl/aps6404l.v — read 2026-12-21 (repository file)
- https://github.com/dwbarber/AEther/blob/0d968d8156d2c488319953e1796646c07df907ea/third_party/psram_model/rtl/qspi_pmod.v — read 2026-12-21 (repository file)
- https://github.com/dwbarber/AEther/blob/0d968d8156d2c488319953e1796646c07df907ea/third_party/psram_model/tb/tb_directed.v — read 2026-12-21 (repository file)

### Prior designs

- https://github.com/TinyTapeout/tinytapeout-ihp-25a/blob/8f03a20558afcb161b08e86bfad029688b105f2a/projects/tt_um_MichaelBell_rle_vga/stats/metrics.csv — read 2026-12-21 (repository file)
- https://github.com/TinyTapeout/tinytapeout-ihp-0p4/blob/dae4c4eaf3a404a4ba5ecf4cd8b65d01e85294a2/projects/tt_um_glyph_mode_hd/stats/metrics.csv — read 2026-12-21 (repository file)
- https://github.com/TinyTapeout/tinytapeout-sky-26c/blob/30c4fad4948e83e235ef47cce73258b3e00bd328/projects/tt_um_ja_achtung_1x1/stats/metrics.csv — read 2026-12-21 (repository file)
- https://github.com/jar/ttihp0p4_glyph_mode_hd/blob/4e2bdd0fe0953afe09fb8f1bacd062f229187493/info.yaml — read 2026-12-21 (repository file)
- https://github.com/MichaelBell/tt09-rle-vga/blob/f432bf60b6c9c29653fb6a307d741fc6c26792f1/info.yaml — read 2026-12-21 (repository file)
- https://github.com/jar/ttihp0p4_glyph_mode_hd/blob/4e2bdd0fe0953afe09fb8f1bacd062f229187493/src/config.json — read 2026-12-21 (repository file)
- https://github.com/MichaelBell/tt09-rle-vga/blob/f432bf60b6c9c29653fb6a307d741fc6c26792f1/src/config.json — read 2026-12-21 (repository file)
- https://github.com/venusjoel/JA-Achtung-Compact/blob/cc7e27cf8b6ed68f67b82b5f175ee356e20405eb/src/config.json — read 2026-12-21 (repository file)
- https://github.com/venusjoel/JA-Achtung-Compact/blob/cc7e27cf8b6ed68f67b82b5f175ee356e20405eb/src/tt_um_ja_achtung_1x1.v — read 2026-12-21 (repository file)
- https://github.com/MichaelBell/tt09-rle-vga/blob/f432bf60b6c9c29653fb6a307d741fc6c26792f1/src/project.v — read 2026-12-21 (repository file)
- https://github.com/jar/ttihp0p4_glyph_mode_hd/blob/4e2bdd0fe0953afe09fb8f1bacd062f229187493/src/tt_um_glyph_mode_hd.v — read 2026-12-21 (repository file)
- https://github.com/TinyTapeout/tinytapeout-ihp-0p4/blob/dae4c4eaf3a404a4ba5ecf4cd8b65d01e85294a2/projects/tt_um_vga_clock/stats/metrics.csv — read 2026-12-21 (repository file)
- https://github.com/MichaelBell/tt09-rle-vga/blob/f432bf60b6c9c29653fb6a307d741fc6c26792f1/src/vga.sv — read 2026-12-21 (repository file)
- https://github.com/mattvenn/ttihp0p4-vga-clock/blob/a30e49fc3c6ea6cfeedc5e3c30a8b10410e771aa/info.yaml — read 2026-12-21 (repository file)
- https://github.com/mattvenn/ttihp0p4-vga-clock/blob/a30e49fc3c6ea6cfeedc5e3c30a8b10410e771aa/src/config.json — read 2026-12-21 (repository file)
- https://github.com/mattvenn/ttihp0p4-vga-clock/blob/a30e49fc3c6ea6cfeedc5e3c30a8b10410e771aa/src/tt_vga_clock.v — read 2026-12-21 (repository file)
