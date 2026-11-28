// Engineering alarms only; NOT an SP 800-90B validation or entropy estimator.
// Repetition (run-length) and 1024-bit non-overlapping window proportion
// tests on the output stream, as rtl/v4/raw_health.sv, with:
//   - programmable cutoffs (config word 15): run limit 2..127, maximum ones
//     513..1023 per 1024 (minimum = 1024 - maximum); reset 64 / 768 (= v4);
//   - a synchronous clear (reload) instead of an asynchronous reset derived
//     from logic; counters sized to their ranges.
// Revision 10: adjacent-agreement (lag-1) test, switchable (config word 26):
//   agreements b[n] == b[n-1] counted over the same 1024-bit windows; alarm if
//   outside [1024 - max, max] (max 513..1023; reset 640 = |rho| > 0.25, off).
//   RCT/APT cannot see correlation (alternating or slowly varying streams).
// The alarm latches until clear; raw monitoring continues. Both alternating
// and deterministic chaotic data can pass; see noise_monitor_r10.sv for the
// source-specific (noise-alive) check.
`default_nettype none
module rng_health_r10 (
    input wire clk, rst_n, clear_i, valid_i, bit_i,
    input wire [6:0] run_limit_i,
    input wire [9:0] max_ones_i,
    input wire agree_enable_i,
    input wire [9:0] max_agree_i,
    output logic fault_o, agree_fault_o
);
    logic previous, seen;
    logic [6:0] run_length;
    logic [9:0] position;
    logic [10:0] ones, agree;
    wire [7:0] run_next=(!seen || bit_i!=previous) ? 8'd1 : {1'b0,run_length}+8'd1;
    wire [10:0] ones_next=ones+{10'b0,bit_i};
    wire [10:0] min_ones=11'd1024-{1'b0,max_ones_i};
    wire [10:0] agree_next=agree+{10'b0,seen && bit_i==previous};
    wire [10:0] min_agree=11'd1024-{1'b0,max_agree_i};
    wire agree_bad=agree_enable_i && (agree_next<min_agree || agree_next>{1'b0,max_agree_i});
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            previous<=0; seen<=0; run_length<=0; position<=0; ones<=0; fault_o<=0;
            agree<=0; agree_fault_o<=0;
        end else if (clear_i) begin
            previous<=0; seen<=0; run_length<=0; position<=0; ones<=0; fault_o<=0;
            agree<=0; agree_fault_o<=0;
        end else if (valid_i) begin
            previous<=bit_i; seen<=1;
            run_length<=(run_next>{1'b0,run_limit_i}) ? run_limit_i : run_next[6:0];
            if (run_next>={1'b0,run_limit_i}) fault_o<=1;
            if (position==10'd1023) begin
                if (ones_next<min_ones || ones_next>{1'b0,max_ones_i}) fault_o<=1;
                if (agree_bad) begin fault_o<=1; agree_fault_o<=1; end
                ones<=0; agree<=0; position<=0;
            end else begin ones<=ones_next; agree<=agree_next; position<=position+1'b1; end
        end
    end
endmodule
`default_nettype wire
