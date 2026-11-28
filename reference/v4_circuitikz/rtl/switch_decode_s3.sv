// S3 schematic switch decoder. All outputs are logic-level MOS gate controls.
// Complements/gate-drive strength must be implemented by the digital library.
// This decoder does not implement analog time delays or guarantee zero skew.
// Port names with _i receive the correspondingly named outputs of the S3 top.
`default_nettype none
module switch_decode_s3 (
    input wire rst_n,
    input wire precharge_i, regenerate_i,
    input wire to_latch_i, to_integrator_i,
    input wire preset_i, initialize_i, trim_enable_i,
    input wire [1:0] tail_a_i, tail_b_i,
    input wire bank_i,
    input wire signed [9:0] trim_code_i,
    input wire [5:0] phase_i,
    output wire pc, pc_n, phi_l, phi_l_n, phi_u, phi_u_n,
    output wire h0, h0_n, h1, h1_n, w0, w0_n, w1, w1_n,
    output wire p0, p0_n, p1, p1_n,
    output wire [2:0] tail_a_en, tail_b_en, // [0]=L, [1]=M, [2]=H
    output wire act_u, act_u_n,
    output wire ent_en, ent_en_n,
    output wire [8:0] steer_p, steer_n,
    output wire dac_code_fault
);
    localparam [5:0] S_C_RESET0=6'd2, S_COMMIT=6'd48;
    wire read_enable=rst_n && (phase_i!=S_COMMIT) && (phase_i!=S_C_RESET0);
    wire tail_enable=phi_u || (phi_l && regenerate_i && !pc);
    wire signed [10:0] offset_code=11'sd256 + $signed({trim_code_i[9],trim_code_i});
    wire [8:0] d=offset_code[8:0];
    assign dac_code_fault=(trim_code_i>10'sd200)||(trim_code_i< -10'sd200);
    assign pc=!rst_n || precharge_i;
    assign phi_l=rst_n && to_latch_i;
    assign phi_u=rst_n && to_integrator_i;
    assign pc_n=~pc; assign phi_l_n=~phi_l; assign phi_u_n=~phi_u;
    assign h0=read_enable && !bank_i; assign h1=read_enable && bank_i;
    assign w0=phi_u && bank_i; assign w1=phi_u && !bank_i;
    assign p0=rst_n && (initialize_i || (preset_i && bank_i));
    assign p1=rst_n && (initialize_i || (preset_i && !bank_i));
    assign h0_n=~h0; assign h1_n=~h1; assign w0_n=~w0; assign w1_n=~w1;
    assign p0_n=~p0; assign p1_n=~p1;
    assign tail_a_en[0]=tail_enable && (tail_a_i==2'd1);
    assign tail_a_en[1]=tail_enable && (tail_a_i==2'd2);
    assign tail_a_en[2]=tail_enable && (tail_a_i==2'd3);
    assign tail_b_en[0]=tail_enable && (tail_b_i==2'd1);
    assign tail_b_en[1]=tail_enable && (tail_b_i==2'd2);
    assign tail_b_en[2]=tail_enable && (tail_b_i==2'd3);
    assign act_u=phi_u && (tail_a_i!=2'd0) && (tail_b_i!=2'd0);
    assign act_u_n=~act_u;
    assign ent_en=rst_n && trim_enable_i && phi_l && !dac_code_fault;
    assign ent_en_n=~ent_en;
    assign steer_p={9{ent_en}} & ~d;
    assign steer_n={9{ent_en}} & d;
endmodule
`default_nettype wire
