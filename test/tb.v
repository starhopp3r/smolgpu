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
  reg [7:0] uio_in;
  wire [7:0] uo_out;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;

  // Python supplies independently drawn 20x15 cell pictures. Check the pins
  // here at each falling edge to avoid 100M+ Python callbacks per sweep.
  reg check_hex = 0;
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
      if (first_error == 0 && {uo_out, uio_out, uio_oe} !== {expected, 8'hC1, 8'hC9}) begin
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
      .uo_out (uo_out),   // Dedicated outputs
      .uio_in (uio_in),   // IOs: Input path
      .uio_out(uio_out),  // IOs: Output path
      .uio_oe (uio_oe),   // IOs: Enable path (active high: 0=input, 1=output)
      .ena    (ena),      // enable - goes high when design is selected
      .clk    (clk),      // clock
      .rst_n  (rst_n)     // not reset
  );

endmodule
