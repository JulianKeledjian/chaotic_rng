// S3 schematic companion: derived from the v2 controller source.
// New: preset remains active during U_ARM; one U_GUARD tick precedes UPDATE.
// Analog buffer/CMFB/DAC networks are external. This source has not been
// passed through an HDL simulator or a technology synthesis flow here.
`default_nettype none
module single_latch_dfe_top_s3 #(parameter integer TRAIN_SAMPLES=131072)(
    input wire clk,rst_n,
    input wire latch_p_i,latch_n_i,
    input wire feedback_enable_i,production_enable_i,
    output wire precharge_o,regenerate_o,to_latch_o,to_integrator_o,
    output wire preset_o,initialize_o,trim_enable_o,
    output wire [1:0] tail_a_o,tail_b_o,
    output wire signed [9:0] trim_code_o,
    output wire bank_o,coarse_bit_o,raw_bit_o,raw_monitor_valid_o,raw_valid_o,
    output wire calibration_done_o,control_fault_o,health_fault_o,
    output wire [63:0] weights_debug_o,
    output wire [5:0] phase_debug_o
);
    logic [5:0] phase,next_phase;
    (* ASYNC_REG="TRUE" *) logic p1,n1,p2,n2;
    logic p3,n3,q,bank;
    logic [10:0] controls;
    wire good=(p2^n2) && (p2==p3) && (n2==n3);
    wire pending,dfe_fault,learn,permit_valid;
    wire [7:0] step;
    wire [1:0] history_debug;

    localparam [5:0] S_C_RESET0=6'd2;
    localparam [5:0] S_C_RESET1=6'd3;
    localparam [5:0] S_C_ARM=6'd4;
    localparam [5:0] S_C_EVAL0=6'd5;
    localparam [5:0] S_C_EVAL1=6'd6;
    localparam [5:0] S_C_EVAL2=6'd7;
    localparam [5:0] S_C_EVAL3=6'd8;
    localparam [5:0] S_C_EVAL4=6'd9;
    localparam [5:0] S_C_EVAL5=6'd10;
    localparam [5:0] S_C_EVAL6=6'd11;
    localparam [5:0] S_C_EVAL7=6'd12;
    localparam [5:0] S_C_CAPTURE=6'd13;
    localparam [5:0] S_C_RELEASE=6'd14;
    localparam [5:0] S_E_PREP=6'd15;
    localparam [5:0] S_E_SETTLE0=6'd16;
    localparam [5:0] S_E_SETTLE1=6'd17;
    localparam [5:0] S_E_SETTLE2=6'd18;
    localparam [5:0] S_E_SETTLE3=6'd19;
    localparam [5:0] S_E_ARM=6'd20;
    localparam [5:0] S_E_EVAL0=6'd21;
    localparam [5:0] S_E_EVAL1=6'd22;
    localparam [5:0] S_E_EVAL2=6'd23;
    localparam [5:0] S_E_EVAL3=6'd24;
    localparam [5:0] S_E_EVAL4=6'd25;
    localparam [5:0] S_E_EVAL5=6'd26;
    localparam [5:0] S_E_EVAL6=6'd27;
    localparam [5:0] S_E_EVAL7=6'd28;
    localparam [5:0] S_E_EVAL8=6'd29;
    localparam [5:0] S_E_EVAL9=6'd30;
    localparam [5:0] S_E_EVAL10=6'd31;
    localparam [5:0] S_E_EVAL11=6'd32;
    localparam [5:0] S_E_CAPTURE=6'd33;
    localparam [5:0] S_E_RELEASE=6'd34;
    localparam [5:0] S_PRESET0=6'd35;
    localparam [5:0] S_PRESET1=6'd36;
    localparam [5:0] S_U_ARM=6'd37;
    localparam [5:0] S_U_GUARD=6'd38;
    localparam [5:0] S_UPDATE0=6'd39;
    localparam [5:0] S_UPDATE1=6'd40;
    localparam [5:0] S_UPDATE2=6'd41;
    localparam [5:0] S_UPDATE3=6'd42;
    localparam [5:0] S_UPDATE4=6'd43;
    localparam [5:0] S_UPDATE5=6'd44;
    localparam [5:0] S_UPDATE6=6'd45;
    localparam [5:0] S_UPDATE7=6'd46;
    localparam [5:0] S_U_RELEASE=6'd47;
    localparam [5:0] S_COMMIT=6'd48;
    localparam [5:0] S_HALT=6'd49;
    wire prepare=(phase==S_E_PREP) && !dfe_fault;
    wire capture=(phase==S_E_CAPTURE) && good && !dfe_fault;
    wire q_next=(phase==S_C_CAPTURE && good)?p2:q;
    always_comb begin
        if(phase>=S_HALT || dfe_fault) next_phase=S_HALT;
        else if(phase==S_C_CAPTURE && !good) next_phase=S_HALT;
        else if(phase==S_E_CAPTURE && (!good || !pending)) next_phase=S_HALT;
        else if(phase==S_COMMIT) next_phase=6'd2;
        else next_phase=phase+1'b1;
    end
    function automatic [10:0] controls_for(input [5:0] ph,input qb);
        begin
            case(ph)
                6'd0,6'd1:controls_for=11'd65;

                S_C_RESET0:controls_for=11'd1;
                S_C_RESET1:controls_for=11'd1;
                S_C_ARM:controls_for=11'd5;
                S_C_EVAL0:controls_for=11'd902;
                S_C_EVAL1:controls_for=11'd902;
                S_C_EVAL2:controls_for=11'd902;
                S_C_EVAL3:controls_for=11'd902;
                S_C_EVAL4:controls_for=11'd902;
                S_C_EVAL5:controls_for=11'd902;
                S_C_EVAL6:controls_for=11'd902;
                S_C_EVAL7:controls_for=11'd902;
                S_C_CAPTURE:controls_for=11'd902;
                S_C_RELEASE:controls_for=11'd0;
                S_E_PREP:controls_for=11'd1;
                S_E_SETTLE0:controls_for=11'd33;
                S_E_SETTLE1:controls_for=11'd33;
                S_E_SETTLE2:controls_for=11'd33;
                S_E_SETTLE3:controls_for=11'd33;
                S_E_ARM:controls_for=11'd37;
                S_E_EVAL0:controls_for=11'd1318;
                S_E_EVAL1:controls_for=11'd1318;
                S_E_EVAL2:controls_for=11'd1318;
                S_E_EVAL3:controls_for=11'd1318;
                S_E_EVAL4:controls_for=11'd1318;
                S_E_EVAL5:controls_for=11'd1318;
                S_E_EVAL6:controls_for=11'd1318;
                S_E_EVAL7:controls_for=11'd1318;
                S_E_EVAL8:controls_for=11'd1318;
                S_E_EVAL9:controls_for=11'd1318;
                S_E_EVAL10:controls_for=11'd1318;
                S_E_EVAL11:controls_for=11'd1318;
                S_E_CAPTURE:controls_for=11'd1318;
                S_E_RELEASE:controls_for=11'd0;
                S_PRESET0:controls_for=11'd17;
                S_PRESET1:controls_for=11'd17;
                S_U_ARM:controls_for=11'd25; // precharge + route + destination preset
                S_U_GUARD:controls_for=11'd9; // release preset; tails still OFF
                S_UPDATE0:controls_for=(qb?11'd905:11'd1673);
                S_UPDATE1:controls_for=(qb?11'd905:11'd1673);
                S_UPDATE2:controls_for=(qb?11'd905:11'd1673);
                S_UPDATE3:controls_for=(qb?11'd905:11'd1673);
                S_UPDATE4:controls_for=(qb?11'd905:11'd1673);
                S_UPDATE5:controls_for=(qb?11'd905:11'd1673);
                S_UPDATE6:controls_for=(qb?11'd905:11'd1673);
                S_UPDATE7:controls_for=(qb?11'd905:11'd1673);
                S_U_RELEASE:controls_for=11'd1;
                S_COMMIT:controls_for=11'd1;
                default:controls_for=11'd1;
            endcase
        end
    endfunction
    always_ff @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin
            phase<=0;controls<=11'd65;q<=0;bank<=0;
            p1<=0;n1<=0;p2<=0;n2<=0;p3<=0;n3<=0;
        end else begin
            phase<=next_phase;controls<=controls_for(next_phase,q_next);
            p1<=latch_p_i;n1<=latch_n_i;p2<=p1;n2<=n1;p3<=p2;n3<=n2;
            if(phase==S_C_CAPTURE && good) q<=p2;
            if(phase==S_COMMIT && !dfe_fault) bank<=~bank;
        end
    end
    calibration_manager #(.TRAIN_SAMPLES(TRAIN_SAMPLES)) calibration(
        .clk(clk),.rst_n(rst_n),.accepted_i(raw_monitor_valid_o),
        .calibrate_o(learn),.done_o(calibration_done_o),.step_o(step),.count_o());
    dfe_trim feedback(
        .clk(clk),.rst_n(rst_n),.prepare_i(prepare),.capture_i(capture),
        .coarse_i(q),.raw_i(p2),.calibrate_i(learn),.step_i(step),
        .feedback_enable_i(feedback_enable_i),
        .production_enable_i(production_enable_i && !health_fault_o),
        .trim_code_o(trim_code_o),.pending_o(pending),.fault_o(dfe_fault),
        .raw_bit_o(raw_bit_o),.monitor_valid_o(raw_monitor_valid_o),
        .output_valid_o(permit_valid),.weights_debug_o(weights_debug_o),
        .history_debug_o(history_debug));
    raw_health health(.clk(clk),.rst_n(rst_n),.valid_i(raw_monitor_valid_o),
                      .bit_i(raw_bit_o),.fault_o(health_fault_o));
    assign precharge_o=!rst_n || controls[0];
    assign regenerate_o=rst_n && controls[1];
    assign to_latch_o=rst_n && controls[2];
    assign to_integrator_o=rst_n && controls[3];
    assign preset_o=rst_n && controls[4];
    assign trim_enable_o=rst_n && controls[5];
    assign initialize_o=rst_n && controls[6];
    assign tail_a_o=rst_n?controls[8:7]:2'd0;
    assign tail_b_o=rst_n?controls[10:9]:2'd0;
    assign bank_o=bank;assign coarse_bit_o=q;assign phase_debug_o=phase;
    assign control_fault_o=dfe_fault || phase==S_HALT;
    assign raw_valid_o=permit_valid && production_enable_i &&
                       !control_fault_o && !health_fault_o;
endmodule
`default_nettype wire

