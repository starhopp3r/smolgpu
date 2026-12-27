`default_nettype none
`timescale 1ns / 1ps

/* This testbench just instantiates the module and makes some convenient wires
   that can be driven / tested by the cocotb test.py.
*/
module tb ();

  // Dump the signals to a FST file. You can view it with gtkwave or surfer.
  initial begin
    $dumpfile("tb.fst");
    $dumpvars(0, tb);
    #1;
  end

  // Wire up the inputs and outputs:
  reg clk;
  reg rst_n;
  reg ena;
  reg [7:0] ui_in;
  tri [7:0] uio_in;
  wire [7:0] asic_vga, asic_out, asic_oe;
`ifdef GL_TEST
  wire [7:0] uo_out = asic_vga;
  wire [7:0] uio_out = asic_out;
  wire [7:0] uio_oe = asic_oe;
`else
  // The playback-wrap and PATCH-limit diagnostics select this second DUT.
  // Same link, display and resolved bus; only raster positions come from the bench.
  reg accelerated = 0;
  reg [18:0] wrap_pos;
  wire [9:0] wrap_y = wrap_pos / 800;
  wire [9:0] wrap_x = wrap_pos % 800;
  wire [7:0] wrap_vga, wrap_out, wrap_oe;
  wire [7:0] uo_out = accelerated ? wrap_vga : asic_vga;
  wire [7:0] uio_out = accelerated ? wrap_out : asic_out;
  wire [7:0] uio_oe = accelerated ? wrap_oe : asic_oe;
  always @(posedge clk) begin
    if (accelerated) begin
      if (!rst_n || wrap_pos == 419999) wrap_pos <= 0;
      else wrap_pos <= wrap_pos + 1;
    end
  end
  smolgpu_display wrap_dut (
    .clk(clk), .rst_n(rst_n && accelerated), .ena(ena),
    .x(wrap_x), .y(wrap_y), .next_y(wrap_y == 524 ? 10'd0 : wrap_y + 10'd1),
    .ui_in(ui_in), .uo_out(wrap_vga), .uio_in(uio_in), .uio_out(wrap_out), .uio_oe(wrap_oe)
  );
`endif

  // Display Pmod (spec V3). Do not gate the ASIC pins with ena here: the
  // harness must see a failure to release. Only controls have passive bias.
  pullup (uio_in[7]), (uio_in[6]), (uio_in[0]);
  pulldown (uio_in[3]);
  reg [7:0] mcu_out = 0, mcu_oe = 0;
  reg [7:0] aux_out = 0, aux_oe = 0;  // stray programmer/second MCU
  genvar i;
  for (i = 0; i < 8; i = i + 1) begin : drivers
    assign uio_in[i] = uio_oe[i] ? uio_out[i] : 1'bz;
    assign uio_in[i] = mcu_oe[i] ? mcu_out[i] : 1'bz;
    assign uio_in[i] = aux_oe[i] ? aux_out[i] : 1'bz;
  end

  reg [3:0] flash_data = 0, ram_a_data = 0, ram_b_data = 0;
  reg flash_oe = 0, ram_a_oe = 0, ram_b_oe = 0;
  assign {uio_in[5:4], uio_in[2:1]} = flash_oe ? flash_data : 4'bz;
  assign {uio_in[5:4], uio_in[2:1]} = ram_a_oe ? ram_a_data : 4'bz;
  assign {uio_in[5:4], uio_in[2:1]} = ram_b_oe ? ram_b_data : 4'bz;
  wire [7:0] controls = uio_in & 8'hC9;
  wire [3:0] dq = {uio_in[5:4], uio_in[2:1]};
  reg [3:0] pre_dq;
  always @(posedge clk) pre_dq <= dq;

  // Python supplies independently drawn 20x15 cell pictures. Check the pins
  // here at each falling edge to avoid 100M+ Python callbacks per sweep.
  reg check_hex = 0;
  reg checking_write = 0;  // DisplayBus checks every pin in this window.
  reg [299:0] picture;
  integer hex_clocks, px, py;
  reg [7:0] expected;
  integer first_error;
  reg [23:0] failed_pins;
  reg [7:0] failed_expected;
  always @(negedge clk) begin
    if (!check_hex || !rst_n) begin
      hex_clocks = 0;
      first_error = 0;
    end else begin
      px = hex_clocks % 800;
      py = (hex_clocks / 800) % 525;
      expected = 8'h88;
      if (px >= 656 && px < 752) expected[7] = 0;
      if (py >= 490 && py < 492) expected[3] = 0;
      if (px < 640 && py < 480 && picture[20*(py/32) + px/32])
        expected = 8'hEE;
      hex_clocks = hex_clocks + 1;
      if (first_error == 0 && (uo_out !== expected ||
          (!checking_write && {uio_out, uio_oe} !== {8'hC1, 8'hC9}))) begin
        first_error = hex_clocks;  // one-based, zero means no mismatch
        failed_pins = {uo_out, uio_out, uio_oe};
        failed_expected = expected;
      end
    end
  end

  // Keep traces for directed cases without dumping the entire RTL sweep.
  reg bulk_hex = 0;
  always @(bulk_hex) begin
    if (bulk_hex) $dumpoff;
    else $dumpon;
  end

`ifndef GL_TEST
  // VGA cannot distinguish an accepted zero from reset, or count duplicate
  // events. Exercise a second instance through the link's consumer ports.
  wire link_event;
  wire [7:0] link_byte;
  reg consumed;
  reg [7:0] consumed_byte;
  smolgpu_cpu_link link_dut (
    .clk(clk), .rst_n(rst_n), .cpu_level(ui_in),
    .qualified_event(link_event), .event_byte(link_byte)
  );
  always @(posedge clk) begin
    consumed <= link_event;
    consumed_byte <= link_byte;
  end
`endif

  tt_um_starhopp3r_smolgpu user_project (
      .ui_in  (ui_in),    // Dedicated inputs
      .uo_out (asic_vga), // Dedicated outputs
      .uio_in (uio_in),   // IOs: Input path
      .uio_out(asic_out), // IOs: Output path
      .uio_oe (asic_oe),  // IOs: Enable path (active high: 0=input, 1=output)
      .ena    (ena),      // enable - goes high when design is selected
      .clk    (clk),      // clock
      .rst_n  (rst_n)     // not reset
  );

endmodule
