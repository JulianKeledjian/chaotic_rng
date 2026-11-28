// Noise-alive (S-curve) monitor. A source-specific online test: it checks
// that the entropy comparator still resolves thermal noise, which the
// statistical health tests cannot (chaotic or deterministic data pass them).
//
// digital_correction_r10 makes every 2^p-th post-training acquisition a probe:
// its DAC code is the normal correction +/-DELTA codes, alternating sign, and
// the decision is excluded from the output, history and learning. A positive
// code lowers the probability of a one, so with noise sigma and residual
// threshold error r:
//   P(1 | -DELTA) - P(1 | +DELTA) = Phi((r+DELTA)/sigma) - Phi((r-DELTA)/sigma)
// which is ~0.68 for DELTA = sigma, -> 1 if the noise vanishes and -> 0 if the
// comparator ignores the DAC (stuck, disconnected, wrong polarity: < 0).
// After 2^q probes of each sign, diff = ones(-DELTA) - ones(+DELTA) must lie in
// [lo, hi] * 2^q / 16; otherwise a sticky alarm. Config word 24:
//   [3:0] p (2..15), [9:4] DELTA (1..63 codes), [13:10] q (1..10),
//   [17:14] lo, [21:18] hi (sixteenths, lo <= hi).
`default_nettype none
module noise_monitor_r10 (
    input wire clk, rst_n, clear_i, enable_i,
    input wire probe_valid_i, probe_sign_i, probe_bit_i,  // sign 1: +DELTA
    input wire [23:0] config_i,
    output logic fault_o,
    output logic signed [11:0] last_diff_o
);
    wire [3:0] q=config_i[13:10], lo=config_i[17:14], hi=config_i[21:18];
    logic [10:0] ones_plus, ones_minus;
    logic [11:0] probes;                       // probes in this window, both signs
    wire [11:0] last=(12'd2 << q)-1'b1;         // 2 * 2^q probes per window
    wire [15:0] lo_scaled=({12'b0,lo} << q) >> 4, hi_scaled=({12'b0,hi} << q) >> 4;
    wire signed [12:0] low_limit=$signed({1'b0,lo_scaled[11:0]});
    wire signed [12:0] high_limit=$signed({1'b0,hi_scaled[11:0]});
    wire [10:0] plus_next=ones_plus+{10'b0,probe_sign_i && probe_bit_i};
    wire [10:0] minus_next=ones_minus+{10'b0,!probe_sign_i && probe_bit_i};
    wire signed [12:0] diff_next=$signed({2'b0,minus_next})-$signed({2'b0,plus_next});
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ones_plus<=0; ones_minus<=0; probes<=0; fault_o<=0; last_diff_o<=0;
        end else if (clear_i) begin
            ones_plus<=0; ones_minus<=0; probes<=0; fault_o<=0; last_diff_o<=0;
        end else if (enable_i && probe_valid_i) begin
            if (probes==last) begin
                last_diff_o<=diff_next[11:0];
                if (diff_next<low_limit || diff_next>high_limit) fault_o<=1;
                ones_plus<=0; ones_minus<=0; probes<=0;
            end else begin
                ones_plus<=plus_next; ones_minus<=minus_next; probes<=probes+1'b1;
            end
        end
    end
endmodule
`default_nettype wire
