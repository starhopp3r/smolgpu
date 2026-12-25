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

  // (x,y) is the pixel to launch on the next rising edge.
  reg [9:0] x, y;
  wire [9:0] next_y = y == 10'd524 ? 10'd0 : y + 10'd1;
  always @(posedge clk) begin
    if (!rst_n) begin
      x <= 10'd0;
      y <= 10'd0;
    end else if (x == 10'd799) begin
      x <= 10'd0;
      y <= next_y;
    end else begin
      x <= x + 10'd1;
    end
  end

  smolgpu_display display (
    .clk(clk), .rst_n(rst_n), .ena(ena), .x(x), .y(y), .next_y(next_y),
    .ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe)
  );
endmodule

// Consume one raster position per rising edge. next_y is the following
// line, including 524->0, for the flash header sent during horizontal blank.
module smolgpu_display (
    input  wire       clk, rst_n, ena,
    input  wire [9:0] x, y, next_y,
    input  wire [7:0] ui_in, uio_in,
    output wire [7:0] uo_out, uio_out, uio_oe
);
  localparam [7:0] VGA_BLACK = 8'h88;  // Both syncs inactive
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

  // Only the link's first real level and subsequent changes advance the key.
  // Both terminal profiles survive stalls and host-only resets.
  localparam [2:0] WAIT_00 = 3'd0, WAIT_25 = 3'd1, WAIT_5A = 3'd2,
                   WAIT_3C = 3'd3, RAW_LOCKED = 3'd4, EXTENDED = 3'd5;
  reg [2:0] profile;
  always @(posedge clk) begin
    if (!rst_n) profile <= WAIT_00;
    else if (qualified_event) begin
      case (profile)
        WAIT_00: profile <= event_byte == 8'h00 ? WAIT_25 : RAW_LOCKED;
        WAIT_25: profile <= event_byte == 8'h25 ? WAIT_5A : RAW_LOCKED;
        WAIT_5A: profile <= event_byte == 8'h5A ? WAIT_3C : RAW_LOCKED;
        WAIT_3C: profile <= event_byte == 8'h3C ? EXTENDED : RAW_LOCKED;
        EXTENDED: profile <= EXTENDED;
        default: profile <= RAW_LOCKED;
      endcase
    end
  end

  // Until PRESENT, the front is invalid A (black, no reads). A full fill
  // targets only B. EXIT discards the session at commit.
  localparam [1:0] HEX = 2'd0, EMPTY_FRONT_A = 2'd1, VIDEO = 2'd2;
  localparam [1:0] FREE = 2'd0, BEGIN_REQ = 2'd1, EXIT_REQ = 2'd2;
  wire commit = x == 10'd0 && y == 10'd480;
  reg [1:0] source, pending;
  reg [7:0] requested_level, visible_level;
  wire video = source == VIDEO;
  wire want_video = profile == EXTENDED && requested_level[7:4] == 4'h8 &&
                    pending == FREE && source != EMPTY_FRONT_A;
  always @(posedge clk) begin
    if (!rst_n) begin
      source          <= HEX;
      pending         <= FREE;
      requested_level <= 8'h00;
      visible_level   <= 8'h00;
    end else begin
      // Snapshot prior requests only. The link still consumes every change
      // while a boundary is pending, including on the commit edge itself.
      if (commit) begin
        visible_level <= requested_level;
        if (pending == BEGIN_REQ) source <= EMPTY_FRONT_A;
        else if (pending == EXIT_REQ) source <= HEX;
        else if (source != EMPTY_FRONT_A)
          source <= want_video ? VIDEO : HEX;
      end
      if (pending != FREE) begin
        if (commit) pending <= FREE;
      end else if (qualified_event) begin
        if (profile == EXTENDED && event_byte == 8'h90)
          pending <= BEGIN_REQ;
        else if (source != EMPTY_FRONT_A)
          requested_level <= event_byte;
        else if (event_byte == 8'h00) begin
          pending <= EXIT_REQ;
          requested_level <= 8'h00;
        end
      end
    end
  end

  // Compare against the last committed control, never intermediate levels.
  // Pause holds the playback position only; scanout continues every refresh.
  reg [9:0] slot;
  reg [1:0] phase;
  wire full_span = requested_level[3];
  wire paused = requested_level[2];
  wire [1:0] bank = requested_level[1:0];
  // One shared counter: only full span carries into the bank bits.
  wire [11:0] advanced = {slot, phase} + 12'd1;
  wire range_change = full_span != visible_level[3] ||
                      (!full_span && bank != visible_level[1:0]);
  always @(posedge clk) begin
    if (!rst_n || (commit && !want_video)) begin
      slot  <= 10'd0;
      phase <= 2'd0;
    end else if (commit) begin
      if (!video || range_change) begin
        slot  <= full_span ? 10'd0 : {bank, 8'd0};
        phase <= 2'd0;
      end else if (!paused) begin
        {slot, phase} <= full_span ? advanced : {bank, advanced[9:0]};
      end
    end
  end

  // Full fills: own one byte from its high tag through CE# release. The
  // registered select (writing) distinguishes an active write from a queue
  // entry. No other chip can be the back until swaps are supported.
  localparam [1:0] NEED_HIGH = 2'd0, NEED_LOW = 2'd1, QUEUED = 2'd2, LOCKED = 2'd3;
  reg [1:0] fill;
  reg [7:0] staged;
  reg [13:0] cursor;  // {row, byte column}, both seven bits
  reg writing;
  wire token = source == EMPTY_FRONT_A && pending == FREE && qualified_event;
  wire issue_write = x == 10'd652 && fill == QUEUED && !token;
  wire retire_write = x == 10'd676 && writing;
  wire select_back = issue_write || (writing && !retire_write);

  always @(posedge clk) begin
    if (!rst_n || (commit && pending != FREE)) begin
      cursor <= 14'd0;
      staged <= 8'd0;
      fill   <= NEED_HIGH;
    end else begin
      if (token) begin
        if (fill == NEED_HIGH && event_byte[7:4] == 4'hA && cursor[13:7] != 7'd120) begin
          staged[7:4] <= event_byte[3:0];
          fill <= NEED_LOW;
        end else if (fill == NEED_LOW && event_byte[7:4] == 4'hB) begin
          staged[3:0] <= event_byte[3:0];
          fill <= QUEUED;
        end else begin
          // Any change while busy cancels unissued work, even at x652.
          // BEGIN/EXIT above recover at commit; faults stay locked until then.
          fill <= LOCKED;
        end
      end else if (retire_write && fill == QUEUED) begin
        fill <= NEED_HIGH;
      end
      // A fault or abort cannot truncate a launched write. Retire even on
      // a coincident token, but keep the lock. Skip each row's 48-byte tail.
      if (retire_write) begin
        if (cursor[6:0] == 7'd79) cursor <= {cursor[13:7] + 7'd1, 7'd0};
        else cursor[6:0] <= cursor[6:0] + 7'd1;
      end
    end
  end

  // QPI 38, 24-bit address, one byte. Set up at select, then change on
  // falls only. Pair each even x with the following rise; keep the low
  // nibble through the final low interval at x674..675.
  reg [3:0] write_dq;
  always @* begin
    case ({x[9:1], 1'b0})
      10'd652, 10'd654: write_dq = 4'h3;
      10'd656:          write_dq = 4'h8;
      10'd662:          write_dq = {2'd0, cursor[13:12]};
      10'd664:          write_dq = cursor[11:8];
      10'd666:          write_dq = cursor[7:4];
      10'd668:          write_dq = cursor[3:0];
      10'd670:          write_dq = staged[7:4];
      10'd672, 10'd674: write_dq = staged[3:0];
      default:          write_dq = 4'd0;  // x658,660: address bits 23..16
    endcase
  end

  // The header is stable until x wraps; serialize it without a shift register.
  wire select_flash = video && ((x >= 10'd708 && next_y < 10'd480) ||
                                (x < 10'd638 && y < 10'd480));
  wire serial = select_flash && x >= 10'd708 && x < 10'd780;
  wire [31:0] header = {8'h6B, slot, next_y[8:2], 7'd0};
  // Pairs 716/717 through 778/779 send bits 31..0. The initial bit is 0.
  localparam [9:0] LAST_BIT_X = 10'd778;
  wire [4:0] bit_index = LAST_BIT_X[5:1] - x[5:1];

  // SCK is only an output. Fast through the last dummy rise at 795, then
  // two pixel periods per half-cycle from 796 across wrap to the fall at 636.
  wire fast = x >= 10'd717 && x < 10'd796;
  wire slow = x >= 10'd796 || x < 10'd636;
  wire flash_sck = select_flash && ((fast && x[0]) || (slow && x[1]));
  wire write_sck = select_back && x >= 10'd655 && x <= 10'd673 && x[0];
  wire serial_bit = serial && x >= 10'd716 && header[bit_index];
  reg flash_cs_n, sck, dq0_oe;
  reg [3:0] dq;
  always @(posedge clk) begin
    flash_cs_n <= !rst_n || !select_flash;
    writing    <= rst_n && select_back;
    sck        <= rst_n && (flash_sck || write_sck);
    dq0_oe     <= rst_n && (serial || select_back);
    dq         <= !rst_n ? 4'd0 : select_back ? write_dq : {3'd0, serial_bit};
  end

  // Sample at prior x799, then 3:4:635. The latch feeds the VGA register
  // on the next edge and keeps the last color even after CS# rises at 638.
  reg [3:0] pixel;
  always @(posedge clk) begin
    if (!rst_n) pixel <= 4'd0;
    else if (x == 10'd799 || (x < 10'd636 && x[1:0] == 2'b11))
      pixel <= flash_cs_n ? 4'd0 : {uio_in[5:4], uio_in[2:1]};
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
  wire [6:0] seg = segments(col < 5'd11 ? visible_level[7:4] : visible_level[3:0]);
  wire middle = (col >= 5'd5 && col <= 5'd7) || (col >= 5'd12 && col <= 5'd14);
  wire left_side  = col == 5'd4 || col == 5'd11;
  wire right_side = col == 5'd8 || col == 5'd15;
  wire bars = middle && ((row == 5'd3 && seg[0]) || (row == 5'd7 && seg[6]) ||
                         (row == 5'd11 && seg[3]));
  wire upper = row >= 5'd4 && row <= 5'd6 && ((left_side && seg[5]) || (right_side && seg[1]));
  wire lower = row >= 5'd8 && row <= 5'd10 && ((left_side && seg[4]) || (right_side && seg[2]));
  wire cyan = active && source == HEX && (bars || upper || lower);
  wire [2:0] hex_bgr = {cyan, cyan, 1'b0};
  // RGBI r,g,b,i: intensity supplies all three low bits. Hex bypasses RGBI.
  wire [2:0] bgr_hi = active && video ? {pixel[1], pixel[2], pixel[3]} : hex_bgr;
  wire [2:0] bgr_lo = active && video ? {3{pixel[0]}} : hex_bgr;

  always @(posedge clk) begin
    // Launch both Tiny VGA color planes and sync from the same coordinates.
    if (!rst_n) vga <= VGA_BLACK;
    else vga <= {hsync_n, bgr_lo, vsync_n, bgr_hi};
  end

  // Release even with clk stopped. RAM A stays deselected (invalid front).
  assign uo_out  = ena ? vga : VGA_BLACK;
  assign uio_out = ena ? {!writing, 1'b1, dq[3:2], sck, dq[1:0], flash_cs_n} : 8'hC1;
  assign uio_oe  = ena ? {2'b11, {2{writing}}, 1'b1, writing, dq0_oe, 1'b1} : 8'h00;

  wire _unused = &{uio_in[7:6], uio_in[3], uio_in[0], 1'b0};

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
