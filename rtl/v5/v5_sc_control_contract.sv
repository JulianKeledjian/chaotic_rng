`default_nettype none
// Interface contract only. This is not the complete adaptive SC-MAC engine.
module v5_sc_control_contract (
    input  logic       clk,
    input  logic       rst_n,
    input  logic [3:0] product_bits_i,
    input  logic [3:0] product_bits_b_i,
    input  logic       reset_acc_i,
    input  logic       accumulate_i,
    input  logic       hold_i,
    output logic [3:0] z_o,
    output logic [3:0] z_b_o,
    output logic       r_a_o,
    output logic       r_a_b_o,
    output logic       e_a_o,
    output logic       e_a_b_o,
    output logic       e_h_o,
    output logic       e_h_b_o,
    output logic       protocol_fault_o
);
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            z_o <= '0;
            z_b_o <= '1;
            r_a_o <= 1'b1;
            e_a_o <= 1'b0;
            e_h_o <= 1'b0;
            protocol_fault_o <= 1'b0;
        end else begin
            z_o <= product_bits_i;
            z_b_o <= product_bits_b_i;
            r_a_o <= reset_acc_i;
            e_a_o <= accumulate_i;
            e_h_o <= hold_i;
            if ((accumulate_i && hold_i) ||
                (reset_acc_i && (accumulate_i || hold_i)) ||
                (product_bits_i !== ~product_bits_b_i))
                protocol_fault_o <= 1'b1;
        end
    end
    always_comb begin
        r_a_b_o = ~r_a_o;
        e_a_b_o = ~e_a_o;
        e_h_b_o = ~e_h_o;
    end
endmodule
`default_nettype wire
