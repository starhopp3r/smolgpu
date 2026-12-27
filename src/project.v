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
  wire [7:0] event_byte, last_level;
  smolgpu_cpu_link link (
    .clk(clk), .rst_n(rst_n), .cpu_level(ui_in),
    .qualified_event(qualified_event), .event_byte(event_byte), .last_level(last_level)
  );

  // Only the link's first real level and subsequent changes advance the key.
  // Both terminal profiles survive stalls and host-only resets.
  localparam [2:0] WAIT_00 = 3'd0, WAIT_25 = 3'd1, WAIT_5A = 3'd2,
                   WAIT_3C = 3'd3, RAW_LOCKED = 3'd4, EXTENDED = 3'd5;
  // Keep compact state codes instead of synthesising extra one-hot flops.
  (* fsm_encoding = "none" *) reg [2:0] profile;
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

  localparam [1:0] HEX = 2'd0, GRAPHICS = 2'd1, VIDEO = 2'd2;
  localparam [1:0] FREE = 2'd0, BEGIN_REQ = 2'd1, EXIT_REQ = 2'd2, PRESENT_REQ = 2'd3;
  wire commit = x == 10'd0 && y == 10'd480;
  (* fsm_encoding = "none" *) reg [1:0] source;
  reg [1:0] pending;
  // Outside graphics the link already remembers the requested level. After
  // EXIT, keep showing 00 until a fresh change: last_level may be an ignored
  // token, including one consumed on EXIT's commit edge.
  reg suppress_request;
  wire [7:0] requested_level = last_level;
  // Committed digits/video control and the staged graphics byte never overlap.
  reg [7:0] display_byte;
  wire [7:0] visible_level = display_byte;
  wire video = source == VIDEO;
  wire graphics = source == GRAPHICS;
  wire want_video = profile == EXTENDED && requested_level[7:4] == 4'h8 &&
                    pending == FREE && !graphics && !suppress_request;
  wire present;
  always @(posedge clk) begin
    if (!rst_n) begin
      source           <= HEX;
      pending          <= FREE;
      suppress_request <= 1'b0;
    end else begin
      // Snapshot prior requests only. The link still consumes every change
      // while a boundary is pending, including on the commit edge itself.
      if (commit) begin
        if (pending == BEGIN_REQ) source <= GRAPHICS;
        else if (pending == EXIT_REQ) begin
          source <= HEX;
          suppress_request <= 1'b1;
        end else if (!graphics)
          source <= want_video ? VIDEO : HEX;
      end
      if (pending != FREE) begin
        if (commit) pending <= FREE;
      end else if (qualified_event) begin
        if (profile == EXTENDED && event_byte == 8'h90)
          pending <= BEGIN_REQ;
        else if (!graphics)
          suppress_request <= 1'b0;
        else if (present)
          pending <= PRESENT_REQ;
        else if (event_byte == 8'h00)
          pending <= EXIT_REQ;
      end
    end
  end

  // Only a committed mode owns position: {row, byte column} in graphics,
  // or {unused, slot, phase} in video. A pending BEGIN cannot disturb reads.
  reg [13:0] position;
  wire [13:0] cursor = position;
  wire [9:0] slot = position[11:2];
  wire full_span = requested_level[3];
  wire paused = requested_level[2];
  wire [1:0] bank = requested_level[1:0];
  wire range_change = full_span != visible_level[3] ||
                      (!full_span && bank != visible_level[1:0]);
  wire start_video = commit && want_video && (!video || range_change);
  wire advance_video = commit && want_video && !paused;

  // Roles change only at commit. Index physical validity by chip (A=0, B=1)
  // so swapping does not destroy the previous front's history.
  reg front_b;
  reg [1:0] page_valid;
  reg ram_a_n, ram_b_n, flash_cs_n, sck;
  wire bus_idle = ram_a_n && ram_b_n && flash_cs_n && !sck;
  wire writing = front_b ? !ram_a_n : !ram_b_n;
  wire scan = graphics && page_valid[front_b];

  // QUEUED owns the staged byte and cursor through CE# release. After a
  // seek NEED_HIGH requires data; only retirement opens a run for reseek.
  localparam [3:0] NEED_HIGH = 4'd0, NEED_LOW = 4'd1, QUEUED = 4'd2, LOCKED = 4'd3,
                   NEED_C = 4'd4, NEED_D = 4'd5, NEED_E = 4'd6, NEED_F = 4'd7,
                   RUN = 4'd8, ROW_DONE = 4'd9;
  (* fsm_encoding = "none" *) reg [3:0] fill;
  reg patch;
  wire [7:0] staged = display_byte;
  wire token = graphics && pending == FREE && qualified_event;
  wire full = cursor[13:7] == 7'd120;
  wire run_complete = fill == RUN || fill == ROW_DONE;
  assign present = token && event_byte == 8'h91 && !writing &&
                   ((fill == NEED_HIGH && full) || run_complete);

  // C/E reuse A's high-nibble latch only between writes. Validate all eight
  // bits on D/F before loading either seven-bit half of the idle cursor.
  wire [7:0] field = {staged[7:4], event_byte[3:0]};
  reg [3:0] parsed;
  always @* begin
    parsed = LOCKED;
    case (event_byte[7:4])
      4'h9: if (event_byte[3:0] == 4'h2 && fill == NEED_HIGH && &page_valid) parsed = NEED_C;
      4'hC: if (fill == NEED_C || run_complete) parsed = NEED_D;
      4'hD: if (fill == NEED_D && field < 8'd120) parsed = NEED_E;
      4'hE: if (fill == NEED_E) parsed = NEED_F;
      4'hF: if (fill == NEED_F && field < 8'd80) parsed = NEED_HIGH;
      4'hA: if ((fill == NEED_HIGH && !full) || fill == RUN) parsed = NEED_LOW;
      4'hB: if (fill == NEED_LOW) parsed = QUEUED;
      default: parsed = LOCKED;
    endcase
  end
  wire issue_write = x == 10'd652 && fill == QUEUED && !token;
  wire retire_write = x == 10'd676 && writing;
  wire select_back = issue_write || (writing && !retire_write);

  // Full fills carry at 79; PATCH holds there until another seek. Video
  // carries at 127, but a bank never rolls into its neighbour.
  wire last_column = cursor[6:0] == 7'd79;
  wire end_row = retire_write && last_column && !patch;
  wire [6:0] upper_next = position[13:7] + 7'd1;
  always @(posedge clk) begin
    if (!rst_n || (commit && !want_video && (!graphics || pending != FREE)))
      position <= 14'd0;
    else if (start_video)
      position <= {2'd0, full_span ? 2'd0 : bank, 10'd0};
    else begin
      if (token && parsed == NEED_HIGH) position[6:0] <= field[6:0];  // F
      else if (end_row) position[6:0] <= 7'd0;
      else if ((retire_write && !last_column) || advance_video)
        position[6:0] <= position[6:0] + 7'd1;
      if (token && parsed == NEED_E) position[13:7] <= field[6:0];  // D
      else if (end_row || (advance_video && &position[6:0])) begin
        position[9:7] <= upper_next[2:0];
        if (end_row || full_span) position[13:10] <= upper_next[6:3];
      end
    end
  end

  always @(posedge clk) begin
    if (!rst_n || (commit && (pending == EXIT_REQ || (pending == BEGIN_REQ && !graphics)))) begin
      front_b    <= 1'b0;
      page_valid <= 2'b00;
    end else if (commit && pending == PRESENT_REQ) begin
      page_valid[!front_b] <= bus_idle;
      if (bus_idle) front_b <= !front_b;
    end else if (token && !present) begin
      // Only a clean swap can leave both valid. The first token (including
      // PATCH) consumes that eligibility until the next successful swap.
      page_valid[!front_b] <= 1'b0;
    end
  end

  always @(posedge clk) begin
    if (!rst_n || (commit && pending != FREE)) begin
      display_byte <= 8'd0;  // EXIT also commits literal 00
      patch <= 1'b0;
      fill <= rst_n && pending == PRESENT_REQ && !bus_idle ? LOCKED : NEED_HIGH;
    end else begin
      if (commit && !graphics && !suppress_request) display_byte <= requested_level;
      if (token && !present) begin
        // Busy changes cancel unissued work, never modify an active transfer.
        // BEGIN/EXIT recover at commit; other faults remain locked.
        fill <= parsed;
        if (parsed == NEED_C) patch <= 1'b1;
        if (parsed == NEED_D || parsed == NEED_F || parsed == NEED_LOW)
          display_byte[7:4] <= event_byte[3:0];
        if (parsed == QUEUED) display_byte[3:0] <= event_byte[3:0];
      end else if (retire_write && fill == QUEUED) begin
        fill <= patch ? (last_column ? ROW_DONE : RUN) : NEED_HIGH;
      end
    end
  end

  // QPI 38, 24-bit address, one byte. Set up at select, then change on
  // falls only. Pair each even x with the following rise; keep the low
  // nibble through the final low interval at x674..675.
  reg [3:0] write_dq;
  always @* begin
    // select_back confines these phases to x=652..675 (pairs 6..15,0,1).
    case (x[4:1])
      4'd6, 4'd7: write_dq = 4'h3;
      4'd8:       write_dq = 4'h8;
      4'd11:      write_dq = {2'd0, cursor[13:12]};
      4'd12:      write_dq = cursor[11:8];
      4'd13:      write_dq = cursor[7:4];
      4'd14:      write_dq = cursor[3:0];
      4'd15:      write_dq = staged[7:4];
      4'd0, 4'd1: write_dq = staged[3:0];
      default:    write_dq = 4'd0;  // x658,660: address bits 23..16
    endcase
  end

  // QPI 0B: ten 64-pixel groups. The first starts on the preceding
  // line; 800 mod 64 = 32, but the low five phase bits still line up.
  wire preline = x >= 10'd770;
  wire lead = preline ? next_y < 10'd480 :
              active && x < 10'd576 && x[5] && x[4:0] >= 5'd2;
  wire tail = active && !x[5] && x[4:0] < 5'd30;  // last tail x=576..605
  wire select_front = scan && (lead || tail);
  wire read_header = scan && lead && x[4:0] < 5'd20;
  wire read_sck = select_front && x[0] && (lead ? x[4:0] >= 5'd5 : x[4:0] < 5'd28);
  wire [6:0] read_row = preline ? next_y[8:2] : y[8:2];
  wire [3:0] group = preline ? 4'd0 : x[9:6] + 4'd1;
  reg [3:0] read_dq;
  always @* begin
    case (x[4:1])
      4'd3: read_dq = 4'hB;
      4'd6: read_dq = {2'd0, read_row[6:5]};
      4'd7: read_dq = read_row[4:1];
      4'd8: read_dq = {read_row[0], group[3:1]};
      4'd9: read_dq = {group[0], 3'd0};
      default: read_dq = 4'd0;  // opcode high and upper address nibbles
    endcase
  end

  // The header is stable until x wraps; serialize it without a shift register.
  wire select_flash = video && ((x >= 10'd708 && next_y < 10'd480) ||
                                (x < 10'd638 && y < 10'd480));
  wire serial = select_flash && x >= 10'd708 && x < 10'd780;
  // Start at phase 6 (x716): opcode, slot and row occupy phases 6..30.
  // Seven zero address bits wrap through 31,0..5, also zero at x708..715.
  wire [31:0] serial_phases = {6'd0, 8'h6B, slot, next_y[8:2], 1'b0};

  // SCK is only an output. Fast through the last dummy rise at 795, then
  // two pixel periods per half-cycle from 796 across wrap to the fall at 636.
  wire fast = x >= 10'd717 && x < 10'd796;
  wire slow = x >= 10'd796 || x < 10'd636;
  wire flash_sck = select_flash && ((fast && x[0]) || (slow && x[1]));
  wire write_sck = select_back && x >= 10'd655 && x <= 10'd673 && x[0];
  wire serial_bit = serial && serial_phases[~x[5:1]];
  reg dq0_oe, quad_oe;
  reg [3:0] dq;
  always @(posedge clk) begin
    flash_cs_n <= !rst_n || !select_flash;
    ram_a_n    <= !rst_n || !(front_b ? select_back : select_front);
    ram_b_n    <= !rst_n || !(front_b ? select_front : select_back);
    sck        <= rst_n && (flash_sck || write_sck || read_sck);
    dq0_oe     <= rst_n && (serial || select_back || read_header);
    quad_oe    <= rst_n && (select_back || read_header);
    dq         <= !rst_n ? 4'd0 : select_back ? write_dq :
                  read_header ? read_dq : {3'd0, serial_bit};
  end

  // DQ is sampled before the registered fall, never used for control.
  // Share the flash sample latch (x799, 3:4:635) with RAM's high nibble
  // (X-2, X+2, ... X+26). For group zero X-2 is on the prior line.
  wire [3:0] returned = {uio_in[5:4], uio_in[2:1]};
  wire reading = front_b ? !ram_b_n : !ram_a_n;
  wire [3:0] ram_data = reading ? returned : 4'd0;
  wire high_capture = x[1:0] == 2'd2 && (tail || (lead && x[4:0] == 5'd30));
  reg [3:0] pixel;
  reg [31:0] delayed;
  always @(posedge clk) begin
    if (!rst_n || commit) pixel <= 4'd0;
    else if (scan && high_capture) pixel <= ram_data;
    else if (video && (x == 10'd799 || (x < 10'd636 && x[1:0] == 2'b11)))
      pixel <= flash_cs_n ? 4'd0 : returned;

    // Rotate one bit every pixel instead of enabling 32 flops every 4T.
    // At X+4k append a low nibble; at X+32+4k read it BEFORE this edge's
    // rotation, after 31 shifts: bits 3..0 have reached 2,1,0,31. All eight
    // slots are refilled before use, so no clear on reset, swap or CE#.
    delayed[31:4] <= delayed[30:3];
    if (x[1:0] == 2'd0)
      delayed[3:0] <= scan && active && !x[5] ? ram_data : 4'd0;
    else
      delayed[3:0] <= {delayed[2:0], delayed[31]};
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
  wire [3:0] color = scan && x[5] ? {delayed[2:0], delayed[31]} : pixel;
  wire image = active && (video || scan);
  wire [2:0] bgr_hi = image ? {color[1], color[2], color[3]} : hex_bgr;
  wire [2:0] bgr_lo = image ? {3{color[0]}} : hex_bgr;

  always @(posedge clk) begin
    // Launch both Tiny VGA color planes and sync from the same coordinates.
    if (!rst_n) vga <= VGA_BLACK;
    // Hold the launched RAM color for four clocks as the next high arrives.
    else if (!scan || !active || x[1:0] == 2'd0)
      vga <= {hsync_n, bgr_lo, vsync_n, bgr_hi};
  end

  // Release even with clk stopped.
  assign uo_out  = ena ? vga : VGA_BLACK;
  assign uio_out = ena ? {ram_b_n, ram_a_n, dq[3:2], sck, dq[1:0], flash_cs_n} : 8'hC1;
  assign uio_oe  = ena ? {2'b11, {2{quad_oe}}, 1'b1, quad_oe, dq0_oe, 1'b1} : 8'h00;

  wire _unused = &{uio_in[7:6], uio_in[3], uio_in[0], 1'b0};

endmodule

// CPU level crossing. Consume event_byte on the rising edge indicated by
// qualified_event; do not register that indication for another cycle.
module smolgpu_cpu_link (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [7:0] cpu_level,
    output wire       qualified_event,
    output wire [7:0] event_byte,
    output reg  [7:0] last_level  // previous accepted byte until the event edge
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
