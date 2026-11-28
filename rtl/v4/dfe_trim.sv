// Four-tap, fixed-point decision-feedback trim for the ENTROPY phase only.
// Coefficients: signed 16-bit Q8 DAC-code units. DAC LSB is set by analog bias.
// Sum uses 20 bits. DAC range +/-200 codes; coefficient range +/-25600 Q8 units.
// Positive trim is SUBTRACTED from the analog decision drive.
`default_nettype none
module dfe_trim (
    input  wire clk, rst_n,
    input  wire prepare_i, capture_i,
    input  wire coarse_i, raw_i,
    input  wire calibrate_i, feedback_enable_i, production_enable_i,
    input  wire [7:0] step_i,
    output logic signed [9:0] trim_code_o,
    output logic pending_o, fault_o,
    output logic raw_bit_o, monitor_valid_o, output_valid_o,
    output wire [63:0] weights_debug_o,
    output wire [1:0] history_debug_o
);
    logic signed [15:0] w [0:3];
    logic [1:0] history;
    logic [3:0] features;
    logic learn_saved, permit_saved;
    logic [7:0] step_saved;
    logic signed [19:0] sum_w, rounded;
    logic signed [16:0] update_w [0:3];
    integer i;

    always_comb begin
        sum_w = {{4{w[0][15]}},w[0]};
        if (history[0]) sum_w = sum_w + {{4{w[1][15]}},w[1]};
        else            sum_w = sum_w - {{4{w[1][15]}},w[1]};
        if (history[1]) sum_w = sum_w + {{4{w[2][15]}},w[2]};
        else            sum_w = sum_w - {{4{w[2][15]}},w[2]};
        if (coarse_i)   sum_w = sum_w + {{4{w[3][15]}},w[3]};
        else            sum_w = sum_w - {{4{w[3][15]}},w[3]};
        // Symmetric round-to-nearest, ties away from zero. No unsigned negation.
        if (sum_w >= 0) rounded = (sum_w + 20'sd128) >>> 8;
        else rounded = -(((-sum_w) + 20'sd128) >>> 8);
        for (integer k=0; k<4; k=k+1) begin
            if (raw_i == features[k])
                update_w[k] = $signed({w[k][15],w[k]}) + $signed({9'd0,step_saved});
            else
                update_w[k] = $signed({w[k][15],w[k]}) - $signed({9'd0,step_saved});
        end
    end

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            for (i=0; i<4; i=i+1) w[i] <= 16'sd0;
            history <= 2'b01; features <= 4'b0011;
            learn_saved<=0; permit_saved<=0; step_saved<=0;
            trim_code_o<=0; pending_o<=0; fault_o<=0;
            raw_bit_o<=0; monitor_valid_o<=0; output_valid_o<=0;
        end else begin
            monitor_valid_o<=0; output_valid_o<=0;
            if (!fault_o) begin
                if (prepare_i && capture_i) begin
                    fault_o<=1; pending_o<=0;
                end else if (prepare_i) begin
                    if (pending_o) begin
                        fault_o<=1; pending_o<=0;
                    end else if (feedback_enable_i &&
                                ((rounded>20'sd200)||(rounded< -20'sd200))) begin
                        fault_o<=1; pending_o<=0;
                    end else begin
                        trim_code_o <= feedback_enable_i ? rounded[9:0] : 10'sd0;
                        features <= {coarse_i,history[1],history[0],1'b1};
                        learn_saved <= calibrate_i;
                        permit_saved <= production_enable_i;
                        step_saved <= step_i;
                        pending_o <= 1;
                    end
                end else if (capture_i) begin
                    if (!pending_o) fault_o<=1;
                    else begin
                        raw_bit_o<=raw_i; monitor_valid_o<=1;
                        output_valid_o<=!learn_saved && permit_saved;
                        history<={history[0],raw_i}; pending_o<=0;
                        if (learn_saved) begin
                            for (i=0; i<4; i=i+1) begin
                                if (update_w[i]>17'sd25600) begin
                                    w[i]<=16'sd25600; fault_o<=1;
                                end else if (update_w[i]< -17'sd25600) begin
                                    w[i]<= -16'sd25600; fault_o<=1;
                                end else w[i]<=update_w[i][15:0];
                            end
                        end
                    end
                end
            end
        end
    end
    genvar j;
    generate for (j=0; j<4; j=j+1) begin: debug_coefficients
        assign weights_debug_o[16*j +: 16]=w[j];
    end endgenerate
    assign history_debug_o=history;
endmodule
`default_nettype wire
