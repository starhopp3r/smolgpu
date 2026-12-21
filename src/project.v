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

  wire qualified_event;
  wire [7:0] event_byte;
  smolgpu_cpu_link link (
    .clk(clk), .rst_n(rst_n), .cpu_level(ui_in),
    .qualified_event(qualified_event), .event_byte(event_byte)
  );

  // A simultaneous event updates the request, not this commit's snapshot.
  wire commit = x == 10'd0 && y == 10'd480;
  reg [7:0] requested_hex, visible_hex;
  always @(posedge clk) begin
    if (!rst_n) begin
      requested_hex <= 8'h00;
      visible_hex   <= 8'h00;
    end else begin
      if (qualified_event) requested_hex <= event_byte;
      if (commit) visible_hex <= requested_hex;
    end
  end

  // One decoder, shared by the two digits. Bits 6..0 are g..a.
  function [6:0] segments;
    input [3:0] digit;
    begin
      case (digit)
        4'h0: segments = 7'h3F;
        4'h1: segments = 7'h06;
        4'h2: segments = 7'h5B;
        4'h3: segments = 7'h4F;
        4'h4: segments = 7'h66;
        4'h5: segments = 7'h6D;
        4'h6: segments = 7'h7D;
        4'h7: segments = 7'h07;
        4'h8: segments = 7'h7F;
        4'h9: segments = 7'h6F;
        4'hA: segments = 7'h77;
        4'hB: segments = 7'h7C;
        4'hC: segments = 7'h39;
        4'hD: segments = 7'h5E;
        4'hE: segments = 7'h79;
        4'hF: segments = 7'h71;
        default: segments = 7'h00;
      endcase
    end
  endfunction

  // Cell origins (4,3) and (11,3); the corners are always black.
  wire [4:0] col = x[9:5];
  wire [4:0] row = y[9:5];
  wire [6:0] seg = segments(col < 5'd11 ? visible_hex[7:4] : visible_hex[3:0]);
  wire middle = (col >= 5'd5 && col <= 5'd7) || (col >= 5'd12 && col <= 5'd14);
  wire left_side  = col == 5'd4 || col == 5'd11;
  wire right_side = col == 5'd8 || col == 5'd15;
  wire bars = middle && ((row == 5'd3 && seg[0]) || (row == 5'd7 && seg[6]) ||
                         (row == 5'd11 && seg[3]));
  wire upper = row >= 5'd4 && row <= 5'd6 && ((left_side && seg[5]) || (right_side && seg[1]));
  wire lower = row >= 5'd8 && row <= 5'd10 && ((left_side && seg[4]) || (right_side && seg[2]));
  wire cyan = active && (bars || upper || lower);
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

  wire _unused = &{uio_in, 1'b0};

endmodule

// CPU level crossing. Consume event_byte on the rising edge indicated by
// qualified_event; do not register that indication for another cycle.
module smolgpu_cpu_link (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [7:0] cpu_level,
    output wire       qualified_event,
    output wire [7:0] event_byte
);
  // Only the second flop uses the first flop's output. Flush both samples
  // at reset with validity bits, not a special value on the data path.
  (* async_reg = "true" *) reg [7:0] cpu_meta, cpu_sync;
  reg [1:0] valid;
  always @(posedge clk) begin
    cpu_meta <= cpu_level;
    cpu_sync <= cpu_meta;
    valid <= rst_n ? {valid[0], 1'b1} : 2'b00;
  end

  // If the pins settle for E, the consumer sees valid samples at E+2..E+5.
  // Count prior identical whole bytes, saturating at three.
  reg [7:0] candidate;
  reg [1:0] count;
  wire same = cpu_sync == candidate;
  always @(posedge clk) begin
    candidate <= cpu_sync;
    if (!rst_n || !valid[1])
      count <= 2'd0;
    else if (!same || count == 2'd0)
      count <= 2'd1;
    else if (count != 2'd3)
      count <= count + 2'd1;
  end

  // Preserve the last accepted byte across glitches. A real initial 00
  // must emit an event even though the reset picture is already 00.
  reg have_level;
  reg [7:0] last_level;
  assign event_byte = cpu_sync;
  assign qualified_event = rst_n && count == 2'd3 && same &&
                           (!have_level || cpu_sync != last_level);
  always @(posedge clk) begin
    if (!rst_n) begin
      have_level <= 1'b0;
      last_level <= 8'h00;
    end else if (qualified_event) begin
      have_level <= 1'b1;
      last_level <= event_byte;
    end
  end
endmodule
