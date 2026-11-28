// Training samples are never exported as production data.
// Calibration completion is NOT entropy validation: external approval is required.
`default_nettype none
module calibration_manager #(
    parameter integer TRAIN_SAMPLES=131072,
    parameter integer COUNT_W=(TRAIN_SAMPLES<2)?1:$clog2(TRAIN_SAMPLES+1)
)(
    input wire clk,rst_n,accepted_i,
    output wire calibrate_o,done_o,
    output logic [7:0] step_o,
    output logic [COUNT_W-1:0] count_o
);
    assign calibrate_o=(count_o<TRAIN_SAMPLES);
    assign done_o=!calibrate_o;
    always_comb begin
        if (count_o<TRAIN_SAMPLES/2) step_o=8'd13;
        else if (count_o<(3*TRAIN_SAMPLES)/4) step_o=8'd3;
        else step_o=8'd1;
    end
    always_ff @(posedge clk or negedge rst_n)
        if(!rst_n) count_o<='0;
        else if(accepted_i && calibrate_o) count_o<=count_o+1'b1;
endmodule
`default_nettype wire
