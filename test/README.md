# smolgpu pin tests

`test.py` checks the raster and host link. `test_display_bus.py` checks the
[spec V3](../docs/spec.md#verification-plan) display bus models and handoff.

`tb.v` resolves the actual ASIC enables, controller, stray programmer and three
memory drivers onto `uio_in`. Leave undriven DQ at Z. `display_bus.py` decodes
rising SCK edges and launches data on falls. Call `await bus.tick()` once per
pixel with the controller released to observe the ASIC. The returned `pre_dq`
is from before the pixel edge; `dq`, VGA, outputs and enables are settled after
it. Set the expected source and physical front independently. Compare decoded
frames and retired writes against separate golden images, not `device.image`:
that image can already contain the payload before CE# release.

The controller generates the test transactions while the ASIC is deselected.
QE is a fixture setting, not flash programming. The delay sweeps replay enable
transitions, not analog waveforms. Missing returns are unconstrained, not
internal misses. The controller tests alone do not exercise ASIC scanout.

## Paused flash scanout (V3/V4, issue #6)

`test_flash_scanout` in `test_flash.py` sends `00 25 5A 3C 84` and checks
slot zero. The flash model decodes the ASIC's actual pins. A separate source
image (`random.Random(0x6B84)` with directed edges and a color ramp) and a
literal Tiny VGA palette check all 307,200 active pixels. The controller's
waveform is an expectation only; the controller never drives this test.

The RTL and gate runs below each decoded 480 flash-only `6B` reads per
refresh, four reads per address from `000000` to `003B80` in steps of `80`
hex. Select at prior x=708, `CB` through 779, `C9` from 780; 32 serial and
eight dummy clocks at 2T, then 160 quad clocks at 4T (nominal 12.6 and
6.3 MHz). The first and last captures at x=799 and 635 were `1` and `B` on
all normal lines. The last color persisted through 639 after release at 638.
No blank-target reads. The second refresh injects missing data on line 0,
corruption on line 1 and deliberately narrow first/last capture windows on
line 2. Only active RGB is unconstrained for missing data. The test also
checks return to literal `2A`, reset and stopped-clock deselection in each
bus phase. This does **not** establish electrical margins or vendor support
for an SCK rate change while selected (research F1.4). Playback is #7.

Reproduce with the RTL and gate commands below. Each writes `flash.csv`
(decoded reads, including fault cases) and `flash.ppm` (first refresh,
one pin-derived pixel per block) under `sim_build/rtl/` or `sim_build/gl/`.
The two runs produced byte-identical files. Local evidence in `.tapeloop/runs/`:

- `20261222T121527Z-test/reports/tb.vcd`: before implementation, first
  select stayed idle at (708,524) on `129e57b`.
- `20261222T121743Z-test` and `20261222T123758Z-gl-test`: Icarus 13.0,
  cocotb 2.1.0, 9/9 RTL and 8/8 gate tests passed.
- `tt_synth` before/after (`20261222T121215Z-synth`, `20261222T123542Z-synth`):
  568 → 760 cells, 8661.7188 → 10960.488 µm² of estimated cell area
  (+192 cells, +2298.7692 µm²). These are synthesis estimates, not utilisation.
- `20261222T123619Z-harden`: 938 cells, 41.971% utilisation for this
  increment, not the complete Target A design.

## Autonomous playback (V4/V8, issue #7)

`test_playback.py` uses `rgbi.pattern(slot)` with a three-nibble slot marker
and, for complete frames, two final codes from `random.Random(0x6B07 + slot)`.
The flash model serves packed bytes by the decoded `6B` addresses. The VGA
checker uses the original pixels, not the packed flash or DUT state. Each
complete video refresh checks 480 reads, 307,200 active pixels, sync and
blanking. No RAM selection, writes or mixed slots were observed.

**Top pins, RTL and gates.** `test_playback_controls` exercises `80`…`8F`.
Compare `sim_build/{rtl,gl}/playback.csv` (16,800 reads in 35 video
refreshes) and the pin-derived `playback-NNNN.ppm` images alongside them.
`NNNN` is the zero-based refresh index. Slot × refresh count, in order
(decimal slots; bracketed events aren't additional video refreshes):

```text
0×4  1×2  [hex 2A]  0×2  512×7  513×1  256×4  257×1  768×3
0×5  1×3  0×1  [graphics, EXIT]  768×1  [B reset, unlock]  512×1
```

Held `80` advanced without host changes. A short `2A` did not restart;
a displayed `2A` did. `82` qualifying at commit waited another refresh.
`86` froze phases 1 and 3 without stopping reads. `87` → `8D` changes range
while paused at slot 768, phase 1; the slot marker and the timing of the
next advance check that both reset. Bank 1 and slot 1 started at `400000`
and `004000`. The test deliberately schedules some changes
within a refresh; this is not a host pacing or device timing measurement.

**Accelerated RTL only.** `test_playback_wrap` drives raster positions on a
second `smolgpu_display`, not the top's counters. It skips from the first
line's idle tail to commit and then to prefetch, never changing playback
state. `sim_build/rtl/wrap.csv` recorded 5,122 first-line markers: bank 1
(`81`) slots 256…511 four times each then 256, and full span (`88`) slots
0…1023 four times each then 0. Both sides of each wrap were scanned in full
without a jump between them. The final `FFFB80` read covered `FFFBCF`,
including the last two rendered codes. The four complete images are saved
as `wrap-NNNN.ppm` beside the CSV. This is not a full-duration pin run.

Initial runs under `.tapeloop/runs/` (Icarus 13.0, cocotb 2.1.0), before
strengthening the paused range change and retaining the images. The fixture
seed above is independent of cocotb's per-run seed in `reports/results.xml`:

- `20261223T115102Z-test`: before playback, `80` left CS# high at (708,524).
- `20261223T120548Z-test`: before limiting carry to full span, bank 1's
  wrap failed on address bit 23 at x=732. Both failures saved `reports/tb.vcd`.
- `20261223T121356Z-test`: full RTL 11/11, cocotb seed `1798028037`.
- `20261223T125641Z-harden` → `20261223T125822Z-gl-test`: gate 9/9,
  cocotb seed `1798030703`. The accelerated wrap and isolated CPU link
  instances are RTL-only. Reproduce with the commands below.

## Back writes and full fills (V5–V7, issue #8)

`test_writes.py` uses the top pins throughout, with prepared QPI RAMs and
an invalid front A. The falling-edge checker in `tb.v` checks VGA and idle
bus pins between transactions. During each expected write it keeps checking
VGA while `DisplayBus` decodes the resolved bus and the test compares every
pixel period against `Controller.waveform`. The controller never drives.
No front reads, flash traffic, PRESENT or visible swap in these trials.

Reproduce with the RTL and gate commands below. The runs produced identical
`sim_build/{rtl,gl}/back_service.csv` and `sim_build/{rtl,gl}/full_fill.csv`
for each test across the two models. Times restart per trial at the first
active origin after the BEGIN hold. `qualified_T` is inferred from pin timing
(E+5); `retired_T` counts through the observed CE# release. Chip `80` is the
RAM B select mask. The decoded writes were all `38`, 10 clocks, OE `FF` from
x=652, final fall at 674 and CE# high with OE `C9` at 676.

- `test_back_service`: trials 1–3 wrote `1B` twice each. Qualification at
  x=651/652/653 gave 25/824/823T to retirement. Trial 4 exercised all 525
  consecutive opportunities. This stress stream and the abort/fault probes
  deliberately change levels earlier than software should. BEGIN, EXIT and
  a busy high tag cancelled at 651/652 but left the original write intact
  at 653. A new high tag faulted at 675/676 but worked at 677. Sampled reset
  at 652/656/664/673/675 did not count as retirement.
- `test_full_fill`: independent initial pages and RGBI data from
  `random.Random(0x3808)`. Holds of 52T/1009T for `An`/`Bn` at 39,682 ps/T
  swept all 800 latencies (25…824T, 12 times each). Exactly 9,600 writes,
  80 bytes per 128-byte row × 120 rows, ending at `003BCF`. Both the idle
  sentinel and the 9,601st attempt left the bus idle. RAM A and all RAM B
  padding matched their original values.

**Conditional budget** ([F4.4](../docs/research.md#f4-4)): with <1T transition
spread and ≤7T from settled pins to qualification, 824+7 = 831T, or 32.9762 µs
at 25.2 MHz. A 40 µs settled hold requires ≥20.775 MHz for this path alone;
at the all-symbol dwell floor of 21.00035 MHz it costs 39.5708 µs. Allow
additional uncertainty separately, including the fastest host's pin timing.
These are bounds under the model, not measured clock or electrical margins.

Local evidence under `.tapeloop/runs/`, starting at `5ff94e1`:

- `20261224T133709Z-test` and `20261224T133805Z-test`: both tests first
  observed idle instead of RAM B selection at x=652 (`reports/tb.vcd`).
- `20261224T134555Z-test` (RTL 13/13) and `20261224T144051Z-gl-test`
  (gates 11/11): Icarus 13.0, cocotb 2.1.0, seeds 1798119956 and 1798123251.
- `tt_synth` before/after (`20261224T133417Z-synth`, `20261224T143811Z-synth`):
  857 → 1,131 cells, 12,099.9312 → 16,258.0446 µm² estimated cell area
  (+274 cells, +4,158.1134 µm²). Not a placed utilisation measurement.
- `20261224T143836Z-harden`: 1,423 cells, 62.463% utilisation. OpenROAD
  raised the placement target from 0.6000 to 0.6300 for this increment.

## Front scanout and PRESENT (V5–V7, issue #9)

`test_front.py` drives the top pins on a continuous raster. `random.Random(0x0B09)`
seeds two independent RAMs and the B pixels, with directed first and last
color ramps. A uses the complementary codes so a stale pixel cannot match.
The controller waveforms are expectations only. The resolved RAM models
respond to the actual selects, SCK and decoded addresses. Reproduce with the
commands below. Local outputs are in `sim_build/{rtl,gl}/`:

- `test_prime_and_present` → `prime.csv`. Empty, half and queued work stay
  black without reads. RTL also rejects 9,599 retirements, a 9,601st attempt
  and PRESENT at x=675 or 676 of the final write. Both runs accept x=677
  after exactly 9,600 retirements and ignore early payload and coincident EXIT.
  These B uploads stress one write per line, not normal software holds.
- `test_front_scanout` → `front_b_fill.csv`, `front.csv` and `front-NN.ppm`
  (one observed pixel per 4×4 block). A free commit-edge `91` waits one
  refresh; holding it does not repeat the swap. B stays visible for 26
  refreshes, including A's implicit origin fill (52T/1009T). PRESENT at
  x=15, y=240 during a B read freezes A. A is then visible for three
  refreshes, including an abandoned one-byte replacement of B. Both page
  shadows include padding. No memory copy or clear is expected at swap.
- The two CSVs from `test_front_scanout` and all 29 images matched byte for
  byte between RTL and gates. Each refresh checked **4,800** front-only
  `0B` reads (28 clocks each), every resolved 2T sample and every VGA pixel.
  Chip `80` is B, `40` is A. First select x=770, first high x=798, output
  x=0. A diagnostic inverts the first group's returns at 1T and restores
  them for 2T. The last `003BC8`…`003BCF` read ends at 606; its buffered
  tail persists through 639. The pin tests do not inject an internally busy
  commit or establish external timing margins.

Evidence under `.tapeloop/runs/` from base `b2a6127`:

- `20261225T053458Z-test`, `20261225T055710Z-test`: first failed on idle
  instead of B select, then on black instead of index 1 at (4,0), respectively
  (`reports/tb.vcd`).
- `20261225T055947Z-test` (15/15 RTL, seed 1798178388), `20261225T073232Z-gl-test`
  (13/13 gates, seed 1798183953), Icarus 13.0.
- `tt_synth` (`20261225T072812Z-synth`): 1,438 cells, 20,057.436 µm²
  estimated cell area, up 307 cells and 3,799.3914 µm² from #8. This is not
  placed utilisation. `20261225T072850Z-harden` reports 1,807 cells and
  77.141% utilisation; OpenROAD raised the placement target from 0.6000 to
  0.7800 and disabled the non-default rule on `clknet_0_clk` for congestion.
  These results cover this increment, not the complete Target A design.

## Area regression before PATCH (V4–V7)

`test_mode_handoff` in `test_playback.py` runs on the top pins at RTL and
at gates. Without resetting between modes, start at flash slot 768, BEGIN,
then hold each high tag across a refresh commit. Check `DE` and `12` at
addresses 0 and 1 on RAM B, including the write waveform across HS. EXIT
must suppress a coincident `82` through later commits. A fresh `2A` at a
free commit must wait one refresh; then a new `82` selects slot 512. This
is a boundary stress test, not a host dwell measurement. `handoff.csv` and
`handoff-0000.ppm` cover the first movie refresh; the test also checks the
first line of the returning bank. The existing full fills, two-page scanout,
wrap and fault probes remain separate.

For a local area comparison, use `bec0e90` as the #9 baseline. Preserve
the 1×1 floorplan, 60% configured placement density, 20 ns constraint and
hold margins. Compare `tt_synth` cell area, not only cell count. After a
full RTL run, compare the harden's GPL-0019 utilisation **and** the final
`design__instance__utilization__stdcell` in `runs/wokwi/final/metrics.csv`.
The latter includes clock and timing repairs; check `design__instance__count__hold_buffer`
in particular since the bit-rotating delay has short flop-to-flop paths.

## PATCH and page history (V6–V8, issue #10)

`test_patch.py` starts `test_patch_vectors` and `test_page_history` separately
from reset on the top pins. The QPI models start with independent bytes from
`random.Random(0x9210)`. Each test primes black B then black A (9,600 retired
writes each), ending with A visible. Holds are 52T for ordinary tags, 1009T
for `Bn` and at least 504010T for the graphics boundaries at 39,682 ps/T.
The front is scanned continuously while the back changes. No partner reads:
C/E use the high-nibble latch only before a write or after retirement. D/F
check the full field before changing the idle cursor. Neither seek tags nor
payload can change a queued or in-flight byte.

- `vectors`: literal [spec streams](../docs/spec.md#verification-plan) retired
  B `001693=F0`, A `003BCF=12`, B `001693=00`. Each single byte sufficed for
  PRESENT. The white pixel at (35,45) did not change its partner or neighbor;
  the last two codes on A remained stored through B's erase.
- `history`: the [ADR 0002](../docs/adr/0002-split-pairs.md) 16×16 moves
  at x=0,16,32,48 retired 128,128,256,256 bytes. Each expected picture was
  drawn on black, not by replaying the erases. A fifth update on B used 516
  bytes: write and erase columns 78–79, then two overlapping 32-wide objects
  in reverse row order (colors from seed `0x9211`). Last retirement wins.
- `test_patch_limits` is RTL-only. Like `test_playback_wrap`, it jumps the
  **display DUT's raster inputs**, not its state. It uses 8T changes, actual
  x652…676 writes and a first-burst check after commit. It rejects PATCH with
  zero or one valid page, row 120/128, column 80/128, reordered fields, empty
  runs, overrun, a trailing seek and nested PATCH. Recovery uses BEGIN and
  a complete replacement. This is not a host timing or full raster test.

Reproduce with the commands below. For each of `vectors` and `history`, see
`sim_build/{rtl,gl}/` for `*-prime-b.csv`, `*-writes.csv` (from the first
B origin, including A's fill), `*-reads.csv`, `*-pages.csv` (both complete
15,360-byte comparisons including padding, with digests) and `*-NN.ppm`
(VGA pins, one sample per verified 4×4 block). All eight CSVs and 66 images
matched byte for byte between RTL and gates. Local evidence under
`.tapeloop/runs/`, base `a0e2b51`:

- `20261226T102243Z-test`, `20261226T103540Z-test`: before PATCH, idle pins
  instead of B selection at refresh 25, y=475, x=652 (`reports/tb.vcd`).
- `20261226T112633Z-test` (19/19, seed 1798284393) and
  `20261226T140756Z-gl-test` (16/16, seed 1798294077), Icarus 13.0.
- `tt_synth` before/after (`20261226T101948Z-synth`, `20261226T133253Z-synth`):
  1,028 → 1,149 cells, 14,910.021 → 16,437.2166 µm² estimated cell area
  (+121 cells, +1,527.1956 µm²), 145 → 148 flops. Not placed utilisation.
- `20261226T140534Z-harden`: 1,495 cells, 64.475% global-placement utilisation.
  OpenROAD adjusted its target from 0.6000 to 0.6500 for this run.

## Fault lock and recovery (V3, V5–V7, issue #11)

**Continuous top pins, RTL and gates.** `test_exit_recovery` in `test_patch.py`
first checks that an unknown startup profile cannot be repaired by replaying
just the key. Model the host's reset level at the pins; this isn't a CPU
co-simulation. After unlocking, deliberately change to `00` or `01` during
pending BEGIN, drain, then drive `01 → 00 → 90` (ADR 0001). The four holds
are 839744, 64, 519872 and at least 740000 clocks. Prime B and A from seed
`0x9210`, present the white dot on B, then retire `12` on A at `003BCE`
before changing a high tag without its low partner. Require three flips,
19,202 decoded writes and no fourth flip: compare two further complete
refreshes of B. `recovery-00-*` and `recovery-01-*` in `sim_build/{rtl,gl}/`
use the same CSVs, page comparisons and pin-derived PPMs as #10. The existing
`test_back_service`, `test_prime_and_present`, `test_graphics_entry_exit`,
`test_flash_scanout`, `test_playback_controls` and `test_mode_handoff` cover
the complementary continuous-raster cases, including video ↔ graphics via
BEGIN and EXIT. The 9,599/9,601 and negative final-byte timing runs are RTL only.

**Accelerated RTL.** `fault_bus.py` uses the second display DUT in `tb.v`.
It jumps *raster inputs* while idle and uses deliberately early 8T symbols,
not host pacing. It never deposits page validity or parser state. Every
replacement sends all 9,600 bytes through the link. Check the resolved write
waveform, CE# retirement, the first read burst after each probed commit and
both complete page shadows including padding. In `sim_build/rtl/` the CSVs
retain decoded bytes, page digests, rejected trial counts and flips inferred
from read selects. Counts describe checked outcomes, not internal flags.

| Test | CSV | Seed | Coverage |
|---|---|---|---|
| `test_patch_limits` | `patch-limits.csv` | `9210` | Unprimed, range, order, overrun, trailing seek and nested PATCH |
| `test_fault_lock` | `fault-lock.csv` | `FA11` | Interrupted fields, changed high, low alone, held repeats, stalls and BEGIN replacement |
| `test_event_priorities` | `priorities.csv` | `0652` | Separate x651/652/653 and x675/676/677 trials; free and pending requests at commit −1/0/+1 |
| `test_bus_interruptions` | `interruptions.csv` | `0B38` | Reset and stopped-clock deselection by RAM phase; floating DQ, wrong page returned, then correct DQ |
| `test_internal_faults` | `injection.csv` | `0B6B` | Diagnostic injection **only**: busy commit, RAM and flash misses |

Only the last test forces internal conditions: low `bus_idle` at PRESENT
commit, low `reading` while real RAM returns arrive, then low `select_flash`
for a scheduled line. Require no busy flip or retry, black on internal misses
and correct scanout on the next line. A missing device instead leaves active
RGB unconstrained; the pin checks still require sync, blanking, bus outputs,
addresses and directions. None of these tests establish electrical margins.

The RTL on `3f1c083` already implements the lock and priority rules. Local
negative controls (reverted, **not RTL failures**) retained `reports/tb.vcd`
under `.tapeloop/runs/<run>/`:

- `20261228T095745Z-test`, `20261228T101729Z-test`: omit a duplicate high or
  shift cancellation one edge late; the checker caught selection at x652.
- `20261228T105224Z-test`: omit neutral `01` after an ignored `00`; graphics
  stayed black at the first lit pixel of the expected hex `00`.
- `20261228T110452Z-test`: omit the model's x673 mutation or allow an idle
  commit during injection; the page shadow or front select disagreed.
- `20261229T005855Z-test`: remove `92` from the isolated unprimed `92 A6 B7`
  trial; a write appeared. A deliberate assertion with the clock stopped
  also returned through cleanup without hanging.

`20261228T102143Z-test` recorded a harness error, not a negative control:
the hex-only reset bypassed the ownership monitor. The recovery test now
samples reset with `DisplayBus.tick()` before any write.

## Offline RGBI tools (V8, issue #5)

Use Python 3.9+ and FFmpeg with `scale=...:reset_sar=1` on `PATH` for media.
The fixtures in `rgbi.py` need only the Python standard library. These tests
are separate from `make` and do not establish RTL or gate-level results.

From `test/`, run `python3 -m unittest -v test_rgbi`. Recorded with Python
3.15.3, FFmpeg 8.1.2 and `random.Random(0x52474249)` for the random page,
RGBI frame and RGB24 samples. The media tests use temporary files only.

```text
test_flash_manifest (test_rgbi.Offline.test_flash_manifest) ... ok
test_media_frames (test_rgbi.Offline.test_media_frames) ... ok
test_patch_encoding (test_rgbi.Offline.test_patch_encoding) ... ok
test_quantization (test_rgbi.Offline.test_quantization) ... ok
test_rgbi_roundtrip (test_rgbi.Offline.test_rgbi_roundtrip) ... ok
test_timestamp_rounding (test_rgbi.Offline.test_timestamp_rounding) ... ok

Ran 6 tests in 0.937s

OK
```

### Build a flash image

Save a manifest beside the source files. For independent 256-slot banks:

```json
{
  "banks": {
    "0": {"source": "movie.mp4"},
    "2": {"source": "frames/%04d.png", "framerate": 30, "start_number": 1001,
          "fill": "hold", "dither": "ordered"}
  }
}
```

Or use `{"span": {"source": "movie.mp4"}}` for all 1,024 slots. For a
contiguous numbered sequence, give its input `framerate` and optionally
`start_number` (otherwise FFmpeg searches indices 0–4 for the first file).
For video, omit both to use stream timestamps. FFmpeg rebases timestamps
to zero, rounds to the nearest 15 fps slot, fits the display aspect into
160×120 square pixels and pads with black.
Quantization minimizes squared RGB error against RGB222 × 85, preferring
the lowest code. `dither` defaults to `none`; `ordered` adds the same
4×4 Bayer offset (`4*rank - 30`) to all channels, clamped to 0…255, in
logical pixel coordinates on every frame.

```sh
python3 pack_media.py /path/to/clips.json /tmp/smolgpu-preview
```

Use a **new directory outside Git**. `flash.bin` is headerless, 16 MiB
starting at offset zero. Clips repeat modulo their converted length unless
`fill` is `hold` (extend the final frame). Omitted banks are black; an
oversized clip is rejected, not truncated. `report.json` gives image and
range SHA-256 checksums, byte offsets and lengths, converted frame counts
and durations before and after filling. Each `slot-*.ppm` previews the
first slot of a range, decoded from packed bytes.

### Reuse in pin tests and host fixtures

```python
import rgbi

frame = rgbi.pattern(257)  # 19,200 row-major codes; x=1..3 on row 0 mark the slot
slot = rgbi.pack_slot(frame)  # e.g. bus.flash.image.update(enumerate(slot, 257*16384))
assert rgbi.decode_slot(slot) == frame
page = rgbi.pack_ram(frame, bytes([0xa5]) * rgbi.PAGE_BYTES)  # copy; preserve padding
payload = rgbi.ram_payload(page)  # 9,600 untagged bytes for a full fill
ppm = rgbi.preview(rgbi.decode_ram(page))
tokens = rgbi.encode_patch([(45, 19, b'\xf0')])  # 92 C2 DD E1 F3 AF B0 91
```

`pack_media.media_frames(path)` also yields frames for either packer. Keep
an independent page per physical RAM. PATCH takes `(row, byte column,
packed bytes)` runs, not x coordinates: supply **both** partner colors from
the intended back image. Tokens include PATCH and PRESENT, not pacing or
priming. Apply the [host holds](../docs/spec.md#host-and-commit-timing)
and use PATCH only after priming B then A. See [ADR 0002](../docs/adr/0002-split-pairs.md).

## How to run

To run the RTL simulation:

```sh
make -B
```

To run gatelevel simulation, first harden your project and copy `../runs/wokwi/results/final/verilog/gl/{your_module_name}.v` to `gate_level_netlist.v`.

Then run:

```sh
make -B GATES=yes
```

If you wish to save the waveform in VCD format instead of FST format, edit tb.v to use `$dumpfile("tb.vcd");` and then run:

```sh
make -B FST=
```

This will generate `tb.vcd` instead of `tb.fst`.

## How to view the waveform file

Using GTKWave

```sh
gtkwave tb.fst tb.gtkw
```

Using Surfer

```sh
surfer tb.fst
```
