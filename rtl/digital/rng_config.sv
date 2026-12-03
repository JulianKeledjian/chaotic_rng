// Configuration is frozen while COMMIT is pending, then applied atomically
// at a sequencer idle/bank boundary. Every commit reloads coefficients/seeds,
// clears history/training and rearms digital fault monitors.
// Revision 8: 32 configuration words (shadow 0x10..0x2F, active 0x30..0x4F),
// each stored at its defined field width only (word_mask). A write that sets
// any undefined bit is remembered per word ("wide") and makes COMMIT reject,
// exactly as the full-width compare did. Readback returns the stored fields.
// Words 27..31 are reserved: writes are rejected (revision 12: 28..31).
// Revision 9: word 25 = fold one-shot {[3:1] trim, [0] enable} (FOLD_TIMER,
// docs/AUDIT_2026-11.md §10); reset: enabled, trim 4 (nominal).
// Revision 10: word 25 bit 4 = comparator power gate (reset 0); word 26 =
// adjacent-agreement test {[10] enable, [9:0] max agreements 513..1023},
// reset 0x280 (640, disabled).
// Revision 11 (ID 0x43520B): pipelined correction and sequencer for a 20 MHz
// clock; registers, reset values and results unchanged (digital_correction.sv).
// Revision 12 (ID 0x43520C): word 27 = mu control (docs/AUDIT_2026-11.md §19):
// [4:0] fine fold-time trim (reset 16 = revision 11), [9:5] fold-current steering
// code, [10] steering enable, [11] bias select (0 = resistor start, as revision 11;
// 1 = bandgap / external reference current), [12] reference select (0 = bandgap,
// 1 = VREF_EXT pin). Reset 0x000010 reproduces revision 11. Word 28 = coarse-offset
// trim: [9:0] signed code (-256..255), [10] enable, [11] auto-calibrate at each start,
// [15:12] log2 decisions per step (0..8); reset 0 (off). Register 0x06 reads the live
// coarse trim {[11] active, [10] calibrated, [9:0] code}.
// Revision 13 (ID 0x43520D, docs/PROPOSAL_FOLD_OFFSET.md): word 29 = peak trim: [7:0] signed
// code for q = 0, [15:8] for q = 1 (-127..127; -128 rejected), [16] enable, [17] auto-calibrate
// the peak codes, [18] auto-calibrate mu (fold-timer trims) at each start. Word 30 = calibration
// targets: [7:0] peak (trim-DAC codes above the coarse zero), [15:8] signed second-fold target,
// [19:16] log2 decisions per step (0..8). Register 0x07 reads the live peak codes {[17] active,
// [16] calibrated, [15:8] q = 1, [7:0] q = 0}; 0x08 the live timer trims {[9] calibrated and
// applied, [8] calibrated, [7:5] coarse, [4:0] fine}. Calibration with the no-map baseline
// (CONTROL 12) is rejected. Word 31 = peak trim codes for folds that read bank 1 ([7:0] q = 0,
// [15:8] q = 1; word 29's codes serve folds that read bank 0); register 0x09 reads them back.
`default_nettype none
module rng_config (
    input wire clk, rst_n, write_i,
    input wire [6:0] address_i,
    input wire [23:0] data_i,
    output logic [23:0] readback_o,
    input wire safe_i,
    input wire [23:0] status_i, samples_i, monitor_i,
    input wire [11:0] ctrim_i,
    input wire [17:0] ptrim_i,
    input wire [15:0] ptrim1_i,
    input wire [9:0] mucal_i,
    input wire [127:0] weights_i,
    input wire [63:0] seeds_i,
    input wire signed [9:0] trim_i,
    output logic [767:0] config_o,
    output logic pending_o, reload_o, config_fault_o,
    output logic [7:0] generation_o
);
    localparam integer WORDS=32, USED=32;
    // Bits stored per word. Everything else must be written as zero.
    function automatic [23:0] word_mask(input integer i);
        case (i)
            0:            word_mask=24'h7fffff; // CONTROL 22:0
            1,2:          word_mask=24'h0000ff; // learning steps
            3:            word_mask=24'h00000f; // WINDOW_LOG2
            13:           word_mask=24'hffffff; // four 6-bit tail codes
            14:           word_mask=24'h7fffff; // CALC_CYCLES, coarse run cutoff
            15:           word_mask=24'h01ffff; // RCT cutoff, APT max ones
            24:           word_mask=24'h3fffff; // noise-alive monitor
            25:           word_mask=24'h00001f; // fold one-shot power gate, trim, enable
            26:           word_mask=24'h0007ff; // agreement test enable, max agreements
            27:           word_mask=24'h001fff; // rev 12: ref/bias select, steering, fine trim
            28:           word_mask=24'h00ffff; // rev 12: coarse-offset trim and calibration
            29:           word_mask=24'h07ffff; // rev 13: peak trim codes, enable, calibration
            30:           word_mask=24'hffffff; // rev 13: calibration targets, decisions per step, branch skew
            31:           word_mask=24'h00ffff; // rev 13: peak trim codes, folds reading bank 1
            4,5,6,7,8,9,10,11,12,16,17,18,19,20,21,22,23:
                          word_mask=24'h00ffff;
            default:      word_mask=24'h000000; // reserved
        endcase
    endfunction
    logic [23:0] shadow [0:WORDS-1];
    logic [WORDS-1:0] wide;
    logic valid_config;
    integer i;
    wire [4:0] shadow_index=address_i[4:0]-5'h10;   // 0x10..0x2F -> 0..31
    wire [4:0] active_index=address_i[4:0]-5'h10;   // 0x30..0x4F -> 0..31
    wire shadow_address=(address_i>=7'h10 && address_i<=7'h2f);
    always_comb begin
        // Field checks on the stored (narrowed) values, plus the per-word
        // record of undefined bits written.
        valid_config = (wide==0) &&
            (shadow[0][8:7]!=2'd3) && (shadow[0][11:10]!=2'd3) &&
            !(shadow[0][12] && shadow[0][11:10]!=2'd0) &&         // no-map has no coarse bit
            (shadow[3]>=5 && shadow[3]<=12) &&
            (shadow[9]>=8) && (shadow[10]>=1) && (shadow[11]>=1) && (shadow[12]>=1) &&
            (shadow[13][5:0]!=0) && (shadow[13][11:6]!=0) &&
            (shadow[13][17:12]!=0) && (shadow[13][23:18]!=0) &&
            (shadow[14][22:16]!=7'd1) &&                           // coarse run cutoff: 0 off, 2..127
            (shadow[15][6:0]>=7'd2) && (shadow[15][16:7]>=10'd513) &&
            (shadow[24][3:0]>=4'd2) && (shadow[24][9:4]!=0) &&
            (shadow[24][13:10]>=4'd1 && shadow[24][13:10]<=4'd10) &&
            (shadow[24][17:14]<=shadow[24][21:18]) &&
            (shadow[26][9:0]>=10'd513) &&                          // agreement band
            (shadow[28][15:12]<=4'd8) &&                           // rev 12: at most 2^8 decisions per step
            ($signed(shadow[28][9:0])>=-10'sd256) && ($signed(shadow[28][9:0])<=10'sd255) &&
            (shadow[29][7:0]!=8'h80) && (shadow[29][15:8]!=8'h80) &&      // rev 13: -127..127
            !(shadow[0][12] && (shadow[29][17] || shadow[29][18])) &&     // no calibration without the map
            (shadow[30][19:16]<=4'd8) &&
            (shadow[31][7:0]!=8'h80) && (shadow[31][15:8]!=8'h80);
        for (integer j=5; j<=8; j=j+1)
            if (shadow[j]==0) valid_config=0;
        if ($signed(shadow[16][15:0])>16'sd32512 || $signed(shadow[16][15:0])< -16'sd32512)
            valid_config=0;
        for (integer j=17; j<24; j=j+1) begin
            if (j<20) begin
                if ($signed(shadow[j][15:0])>16'sd25600 ||
                    $signed(shadow[j][15:0])< -16'sd25600) valid_config=0;
            end else if ($signed(shadow[j][15:0])>16'sd16384 ||
                         $signed(shadow[j][15:0])< -16'sd16384) valid_config=0;
        end
        readback_o=0;
        if (shadow_address)
            readback_o=shadow[shadow_index];
        else if (address_i>=7'h30 && address_i<=7'h4f)
            readback_o=config_o[active_index*24 +: 24];
        else if (address_i>=7'h50 && address_i<=7'h57)
            readback_o={8'b0,weights_i[(address_i-7'h50)*16 +: 16]};
        else if (address_i>=7'h58 && address_i<=7'h5b)
            readback_o={8'b0,seeds_i[(address_i-7'h58)*16 +: 16]};
        else case (address_i)
            7'h00: readback_o=24'h43520d;
            7'h01: readback_o=status_i;
            7'h02: readback_o={14'b0,generation_o,config_fault_o,pending_o};
            7'h03: readback_o=samples_i;
            7'h04: readback_o={{14{trim_i[9]}},trim_i};
            7'h05: readback_o=monitor_i;
            7'h06: readback_o={12'b0,ctrim_i};            // rev 12: live coarse trim
            7'h07: readback_o={6'b0,ptrim_i};             // rev 13: live peak trim codes
            7'h08: readback_o={14'b0,mucal_i};            // rev 13: live fold-timer trims
            7'h09: readback_o={8'b0,ptrim1_i};            // rev 13: live peak codes, folds reading bank 1
            default: readback_o=0;
        endcase
    end
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            config_o<=0; pending_o<=0; reload_o<=0;
            config_fault_o<=0; generation_o<=0; wide<=0;
            for (i=0;i<WORDS;i=i+1) shadow[i]<=0;
            // Reset bank = behavioural model's nominal operating point (see
            // docs/MODEL_IMPLEMENTATION.md): binary multiscale mode 2, 30 uV
            // learning steps at 0.328 mV/code (23 Q8) and 4096 training samples.
            shadow[0]<=24'h42; // stopped, feedback enabled, binary multiscale mode
            shadow[1]<=23; shadow[2]<=23; shadow[3]<=8; shadow[4]<=4096;
            shadow[5]<=24'h001ace; shadow[6]<=24'h00beef;
            shadow[7]<=24'h005317; shadow[8]<=24'h00cafe;
            // 10 MHz clock with the 3.333 pF storage banks (clock option (b),
            // docs/AUDIT_2026-11.md): UPDATE = 1 clock (100 ns), EVAL 8, SETTLE 2,
            // PRESET 4 (the 3.3 pF bank presets to within 3 uV in 400 ns).
            // Revision 7 (2 ns fixture clock, 200 fF): 256 / 64 / 3 / 100.
            shadow[9]<=8; shadow[10]<=2; shadow[11]<=1; shadow[12]<=4;
            // Tail codes {ta[2:0]=AH,AM,AL; tb[2:0]=BH,BM,BL}: coarse AH/BL,
            // entropy AM/BM, fold AH/BL (q=1; mirrored for q=0) as revision 7,
            // and a balanced (M/M) first fold: at 10 MHz the UPDATE=1 map
            // (slope 1.54) escapes from the INIT preset without it.
            shadow[13]<=24'h4a14a1;
            shadow[15]<=24'h018040;  // RCT 64, APT max 768 of 1024 (min 256)
            shadow[24]<=24'h3d1898;  // monitor: every 2^8, delta 9, 2^6 pairs, band 4..15/16
            shadow[25]<=24'h000009;  // fold one-shot on, trim 4, comparator always biased
            shadow[26]<=24'h000280;  // agreement test off, max 640 of 1024
            shadow[27]<=24'h000010;  // rev 12: fine trim 16, no steering, resistor bias (= rev 11)
            // rev 13: peak trim on with the typical codes (+28: peak about 50 mV, as revision 12),
            // calibration off; targets 31 codes = 50 mV peak, -20 codes = second fold at mu 1.6 (post-layout),
            // at the post-layout trim-DAC scale (1.6 mV per code at the coarse comparison; the
            // schematic reads 0.625: results/rev13), 16 decisions per step
            shadow[29]<=24'h011c1c;
            shadow[30]<=24'h54ec1f;
            shadow[31]<=24'h001c1c;  // rev 13: the same reset codes for folds reading bank 1
        end else begin
            reload_o<=0;
            if (pending_o && safe_i) begin
                for (i=0;i<WORDS;i=i+1) config_o[i*24 +: 24]<=shadow[i];
                pending_o<=0; reload_o<=1; generation_o<=generation_o+1'b1;
            end
            if (write_i) begin
                if (pending_o) config_fault_o<=1;
                else if (address_i==7'h02) begin
                    if (data_i==1 && valid_config) begin
                        pending_o<=1; config_fault_o<=0;
                    end else config_fault_o<=1;
                end else if (shadow_address) begin          // revision 13: all 32 words are used
                    for (i=0;i<USED;i=i+1)
                        if (shadow_index==5'(i)) begin
                            shadow[i]<=data_i & word_mask(i);
                            wide[i]<=|(data_i & ~word_mask(i));
                        end
                end else config_fault_o<=1;
            end
        end
    end
endmodule
`default_nettype wire
