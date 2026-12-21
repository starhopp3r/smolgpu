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
internal misses. These checks do not establish actual power-up, electrical
margins, vendor guarantees or ASIC scanout.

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
