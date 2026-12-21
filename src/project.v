/*
 * Copyright (c) 2024 Your Name
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

module tt_um_starhopp3r_smolgpu (
    input  wire [7:0] ui_in,    // Dedicated inputs
    output wire [7:0] uo_out,   // Dedicated outputs
    input  wire [7:0] uio_in,   // IOs: Input path
    output wire [7:0] uio_out,  // IOs: Output path
    output wire [7:0] uio_oe,   // IOs: Enable path (active high: 0=input, 1=output)
    input  wire       ena,      // Project selected
    input  wire       clk,      // 25.2 MHz pixel clock
    input  wire       rst_n     // Synchronous active-low reset
);

  localparam [7:0] VGA_BLACK = 8'h88;  // Both syncs inactive

  // (x,y) is the pixel to launch on the next rising edge.
  reg [9:0] x, y;
  reg [7:0] vga;
  wire active  = x < 10'd640 && y < 10'd480;
  wire hsync_n = !(x >= 10'd656 && x < 10'd752);
  wire vsync_n = !(y >= 10'd490 && y < 10'd492);

  // Reset picture: two zeroes in 32-pixel cells, starting at (4,3) and
  // (11,3). The corners and the entire middle segment row are unlit.
  wire [4:0] col = x[9:5];
  wire [4:0] row = y[9:5];
  wire bars = (row == 5'd3 || row == 5'd11) &&
              ((col >= 5'd5 && col <= 5'd7) || (col >= 5'd12 && col <= 5'd14));
  wire sides = (col == 5'd4 || col == 5'd8 || col == 5'd11 || col == 5'd15) &&
               ((row >= 5'd4 && row <= 5'd6) || (row >= 5'd8 && row <= 5'd10));
  wire cyan = active && (bars || sides);
  wire [2:0] bgr = {cyan, cyan, 1'b0};

  always @(posedge clk) begin
    if (!rst_n) begin
      x   <= 10'd0;
      y   <= 10'd0;
      vga <= VGA_BLACK;
    end else begin
      // Launch both Tiny VGA color planes and sync from the same coordinates.
      vga <= {hsync_n, bgr, vsync_n, bgr};
      if (x == 10'd799) begin
        x <= 10'd0;
        y <= y == 10'd524 ? 10'd0 : y + 10'd1;
      end else begin
        x <= x + 10'd1;
      end
    end
  end

  // No memory traffic in hex. Deselect must release even with clk stopped.
  assign uo_out  = ena ? vga : VGA_BLACK;
  assign uio_out = 8'hC1;                 // CS#/CE# high, SCK low
  assign uio_oe  = ena ? 8'hC9 : 8'h00;   // DQ released

  wire _unused = &{ui_in, uio_in, 1'b0};

endmodule
