// All correction arithmetic, including stochastic integration, is digital.
// Modes: 0 bypass, 1 four fast features, 2 fast + binary block averages,
// 3 fast + stochastic replay of the same four disjoint history bands.
// CONTROL bits 8:7 select the mode-3 coefficient-stream generator (in-silicon
// SC experiments, all bit-exact in the implementation twin):
//   0 LFSR state < code comparator;
//   1 unbuffered 16-stage MUX chain c[i+1] = lfsr[i] ? code[i] : c[i];
//   2 the same chain with a flip-flop after every MUX: stage i takes
//     lfsr[15-i] (lfsr[i] would hand every stage the same shifted bit), and 16
//     fill clocks precede the 2^W counted clocks. 3 is rejected by rng_config_r10.
// Coefficients and learning steps are signed Q8 DAC-code units. Slow weights
// are limited to +/-64 codes; SC maps them onto bipolar streams at scale 64.
// History resets to Boolean one (bipolar +1), the behavioural model's
// convention (model/include/model.h History); see docs/MODEL_IMPLEMENTATION.md.
//
// Revision 8 options (all off at reset; docs/AUDIT_2026-11.md):
//   CONTROL 11:10 output bit: 0 raw, 1 coarse q, 2 raw XOR q (learning and
//                 history always use the raw entropy decision);
//   CONTROL 13    slow-path overlap: the mode-2/3 slow term for acquisition
//                 n+1 is computed from E_CAPTURE(n) onwards (its inputs do not
//                 change before CALC_START), pausing while quiet_i is high;
//                 bit-identical results, only the CALC latency changes;
//   CONTROL 16    clamp a saturating weight or code and flag it instead of
//                 halting;
//   CONTROL 18    noise-alive probes (config word 24): every 2^p-th
//                 post-training acquisition adds +/-DELTA codes, alternating;
//                 its decision goes to noise_monitor_r10 only, not to the output,
//                 history, learning or sample count;
//   CONTROL 22:19 background adaptation 2^k: after training, the normal LMS
//                 update is applied on every 2^k-th accepted sample, and the
//                 output stays eligible.
// The constant weight w0 is bounded at +/-127 codes (+/-32512 Q8, the 16-bit
// limit); w1..w3 at +/-100 codes, slow weights at +/-64 codes.
`default_nettype none
module digital_correction_r10 (
    input wire clk, rst_n, reload_i, start_i, capture_i, coarse_i, raw_i, quiet_i,
    input wire [767:0] config_i,
    output wire busy_o,
    output logic pending_o, fault_o, saturation_o,
    output logic signed [9:0] trim_o,
    output logic raw_o, coarse_o, monitor_valid_o, eligible_o, trained_o,
    output logic probe_valid_o, probe_sign_o, probe_bit_o,
    output wire [127:0] weights_o,
    output wire [63:0] seeds_o,
    output logic [15:0] samples_o,
    output wire [61:0] history_o,
    output wire [27:0] sums_o
);
    wire [22:0] control=config_i[0 +: 23];
    wire [1:0] generator=control[8:7];
    wire [1:0] mode=control[1] ? control[6:5] : 2'd0;
    wire [1:0] out_select=control[11:10];
    wire overlap=control[13] && mode>=2;
    wire hold_on_saturation=control[16];
    wire monitor_enable=control[18];
    wire [3:0] background_log2=control[22:19];
    wire [7:0] fast_step=config_i[24 +: 8], slow_step=config_i[48 +: 8];
    wire [3:0] window_log2=config_i[72 +: 4];
    wire [15:0] train_samples=config_i[96 +: 16];
    wire [3:0] probe_log2=config_i[24*24 +: 4];
    wire [5:0] probe_delta=config_i[24*24+4 +: 6];
    logic signed [15:0] weight [0:7];
    logic [15:0] lfsr [0:3];
    logic [61:0] history;
    logic signed [6:0] sums [0:3];
    logic [3:0] fast_features;
    logic [12:0] tick, window_length;
    logic [1:0] lane;
    logic signed [31:0] fast_saved, slow_acc, slow_result;
    logic signed [31:0] fast_sum, binary_product, sc_delta, slow_term, combined, rounded;
    logic signed [31:0] learned [0:7];
    logic [16:0] threshold [0:3];
    logic [3:0] coefficient_bit, product_bit, replay;
    logic [16:0] chain [0:3];
    logic [15:0] code [0:3], pipe [0:3], pipe_next [0:3];
    logic [4:0] fill;
    logic engine, engine_done, fast_wait, engine_step, engine_last;
    logic probe, probe_sign, probe_now, probe_sign_now, probe_select, probe_sign_select;
    logic [15:0] acquisitions, accepted;
    logic learning, training, warmed, background, over;
    logic signed [10:0] code_base, code_out;
    integer j;
    assign busy_o=engine || fast_wait;
    function automatic [15:0] advance(input [15:0] state);
        advance={state[14:0],state[15]^state[13]^state[12]^state[10]};
    endfunction
    // Signed division by 2^s, rounded to nearest with ties away from zero.
    // Truncation toward zero shrinks every slow update on the 16/32-sample
    // windows and slows their learning relative to the reference model.
    function automatic signed [31:0] round_shift(input signed [31:0] value, input integer s);
        logic signed [31:0] magnitude;
        begin
            magnitude=(value<0) ? -value : value;
            magnitude=(magnitude+(32'sd1 <<< (s-1))) >>> s;
            round_shift=(value<0) ? -magnitude : magnitude;
        end
    endfunction
    function automatic signed [31:0] extend(input signed [15:0] value);
        extend={{16{value[15]}},value};
    endfunction
    function automatic signed [15:0] bound(input integer k);
        bound=(k==0) ? 16'sd32512 : (k<4) ? 16'sd25600 : 16'sd16384;
    endfunction
    // Replayed history bit of each band: lags 3..6, 7..14, 15..30, 31..62.
    wire [3:0] band0=history[5:2];
    wire [7:0] band1=history[13:6];
    wire [15:0] band2=history[29:14];
    wire [31:0] band3=history[61:30];
    always_comb begin
        training=(samples_o<train_samples);
        learning=training && ((mode!=0 && control[3]) || (mode>=2 && control[4]));
        warmed=(samples_o>=((mode>=2)?16'd62:16'd2));
        background=(background_log2!=0) && !training &&
                   ((accepted & ((16'd1 << background_log2)-1'b1))==16'd0);
        probe_now=monitor_enable && !learning && warmed &&
                  ((acquisitions & ((16'd1 << probe_log2)-1'b1))==((16'd1 << probe_log2)-1'b1));
        probe_sign_now=acquisitions[probe_log2];
        probe_select=start_i ? probe_now : probe;
        probe_sign_select=start_i ? probe_sign_now : probe_sign;
        window_length=13'd1 << window_log2;
        fast_sum=extend(weight[0]);
        fast_sum=fast_sum+(history[0] ? extend(weight[1]) : -extend(weight[1]));
        fast_sum=fast_sum+(history[1] ? extend(weight[2]) : -extend(weight[2]));
        fast_sum=fast_sum+(coarse_i ? extend(weight[3]) : -extend(weight[3]));
        // One shared multiplier, four cycles, power-of-two normalization.
        binary_product=$signed(weight[4+{30'b0,lane}])*$signed(sums[lane]);
        binary_product=binary_product >>> (2+{30'b0,lane});
        replay[0]=band0[tick[1:0]]; replay[1]=band1[tick[2:0]];
        replay[2]=band2[tick[3:0]]; replay[3]=band3[tick[4:0]];
        sc_delta=0;
        for (integer k=0;k<4;k=k+1) begin
            threshold[k]=17'd32768+($signed({weight[k+4][15],weight[k+4]}) <<< 1);
            // threshold[16] is set only at +16384 (full scale): the stream is all ones.
            chain[k][0]=1'b0;
            for (integer i=0;i<16;i=i+1)
                chain[k][i+1]=lfsr[k][i] ? threshold[k][i] : chain[k][i];
            code[k]=threshold[k][16] ? 16'hffff : threshold[k][15:0];
            pipe_next[k][0]=lfsr[k][15] & code[k][0];
            for (integer i=1;i<16;i=i+1)
                pipe_next[k][i]=lfsr[k][15-i] ? code[k][i] : pipe[k][i-1];
            case (generator)
                2'd1: coefficient_bit[k]=threshold[k][16] | chain[k][16];
                2'd2: coefficient_bit[k]=pipe_next[k][15];
                default: coefficient_bit[k]=({1'b0,lfsr[k]}<threshold[k]);
            endcase
            product_bit[k]=~(coefficient_bit[k]^replay[k]);
            sc_delta=sc_delta+(product_bit[k]?32'sd1:-32'sd1);
        end
        // Slow term completed in this cycle by the engine.
        if (mode==3) slow_term=((slow_acc+sc_delta) <<< 14) >>> window_log2;
        else slow_term=slow_acc+binary_product;
        engine_step=engine && !(overlap && quiet_i);
        engine_last=engine_step && ((mode==2) ? (lane==2'd3) :
                                   (fill==0 && tick==window_length-1'b1));
        if (mode<2) combined=(mode==0)?32'sd0:fast_sum;
        else combined=(start_i ? fast_sum : fast_saved)+
                      ((start_i && engine_done) ? slow_result : slow_term);
        if (combined>=0) rounded=(combined+32'sd128) >>> 8;
        else rounded=-(((-combined)+32'sd128) >>> 8);
        over=(rounded>200 || rounded< -200);
        code_base=over ? ((rounded>0) ? 11'sd200 : -11'sd200) : rounded[10:0];
        code_out=code_base;
        if (probe_select) code_out=probe_sign_select ? code_base+$signed({5'b0,probe_delta})
                                                     : code_base-$signed({5'b0,probe_delta});
        if (code_out>11'sd200) code_out=11'sd200;
        if (code_out< -11'sd200) code_out=-11'sd200;
        for (integer k=0;k<8;k=k+1) begin
            learned[k]=extend(weight[k]);
            if (k<4) begin
                if (raw_i==fast_features[k]) learned[k]=learned[k]+{24'b0,fast_step};
                else learned[k]=learned[k]-{24'b0,fast_step};
            end else begin
                // Binary feature used for adaptation even in stochastic mode.
                // Multiplication by raw polarity is an exact sign selection.
                learned[k]=round_shift($signed({1'b0,slow_step})*$signed(sums[k-4]),k-2);
                if (!raw_i) learned[k]=-learned[k];
                learned[k]=learned[k]+extend(weight[k]);
            end
        end
    end
    task automatic finish_code;
        begin
            pending_o<=1;
            if (over && !hold_on_saturation) begin
                trim_o<=0; fault_o<=1; saturation_o<=1; pending_o<=0;
            end else begin
                trim_o<=code_out[9:0];
                if (over) saturation_o<=1;
            end
        end
    endtask
    task automatic restart_engine;
        begin
            engine<=1; engine_done<=0; slow_acc<=0; tick<=0; lane<=0;
            fill<=(mode==3 && generator==2) ? 5'd16 : 5'd0;
        end
    endtask
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            engine<=0; engine_done<=0; fast_wait<=0; pending_o<=0; fault_o<=0; saturation_o<=0;
            trim_o<=0; raw_o<=0; coarse_o<=0; monitor_valid_o<=0; eligible_o<=0; trained_o<=0;
            probe_valid_o<=0; probe_sign_o<=0; probe_bit_o<=0; probe<=0; probe_sign<=0;
            acquisitions<=0; accepted<=0;
            history<={62{1'b1}}; samples_o<=0; fast_features<=0;
            fast_saved<=0; slow_acc<=0; slow_result<=0; tick<=0; lane<=0; fill<=0;
            for (j=0;j<8;j=j+1) weight[j]<=0;
            for (j=0;j<4;j=j+1) begin
                lfsr[j]<=16'h1; sums[j]<=(7'sd4 <<< j); pipe[j]<=0;
            end
        end else begin
            monitor_valid_o<=0; eligible_o<=0; probe_valid_o<=0;
            if (reload_i) begin
                engine<=0; engine_done<=0; fast_wait<=0;
                pending_o<=0; fault_o<=0; saturation_o<=0; trim_o<=0;
                probe<=0; probe_sign<=0; acquisitions<=0; accepted<=0;
                history<={62{1'b1}}; samples_o<=0; tick<=0; lane<=0; slow_acc<=0;
                for (j=0;j<8;j=j+1) weight[j]<=config_i[(16+j)*24 +: 16];
                for (j=0;j<4;j=j+1) begin
                    lfsr[j]<=config_i[(5+j)*24 +: 16]; sums[j]<=(7'sd4 <<< j);
                end
                if (overlap) restart_engine();   // first slow term from the reload state
            end else if (!fault_o) begin
                if ((start_i && (fast_wait || pending_o || capture_i || (!overlap && engine))) ||
                    (capture_i && (!pending_o || fast_wait || (!overlap && engine)))) fault_o<=1;
                else begin
                    // Slow engine: one lane (mode 2) or one stochastic clock (mode 3).
                    if (engine_step) begin
                        if (mode==2) begin
                            slow_acc<=slow_acc+binary_product;
                            if (lane!=2'd3) lane<=lane+1'b1;
                        end else begin
                            for (j=0;j<4;j=j+1) begin
                                lfsr[j]<=advance(lfsr[j]);
                                if (generator==2) pipe[j]<=pipe_next[j];
                            end
                            if (fill!=0) fill<=fill-1'b1;  // pipelined chain filling
                            else begin
                                slow_acc<=slow_acc+sc_delta;
                                if (!engine_last) tick<=tick+1'b1;
                            end
                        end
                        if (engine_last) begin
                            engine<=0;
                            if (!overlap || fast_wait || start_i) begin
                                finish_code(); fast_wait<=0;
                            end else begin
                                slow_result<=slow_term; engine_done<=1;
                            end
                        end
                    end
                    if (start_i) begin
                        fast_features<={coarse_i,history[1:0],1'b1};
                        fast_saved<=fast_sum; probe<=probe_now; probe_sign<=probe_sign_now;
                        if (mode<2) finish_code();
                        else if (!overlap) begin
                            engine<=1; slow_acc<=0; tick<=0; lane<=0;
                            fill<=(mode==3 && generator==2) ? 5'd16 : 5'd0;
                        end else if (engine_done) begin
                            finish_code(); engine_done<=0;
                        end else if (!engine_last) fast_wait<=1;
                    end else if (capture_i) begin
                        pending_o<=0;
                        acquisitions<=acquisitions+1'b1;
                        if (probe) begin
                            probe_valid_o<=1; probe_sign_o<=probe_sign; probe_bit_o<=raw_i;
                        end else begin
                            raw_o<=(out_select==2'd1) ? fast_features[3] :
                                   (out_select==2'd2) ? (raw_i ^ fast_features[3]) : raw_i;
                            coarse_o<=fast_features[3];
                            monitor_valid_o<=1;
                            eligible_o<=!learning && warmed;
                            trained_o<=!learning;
                            accepted<=accepted+1'b1;
                            if (samples_o!=16'hffff) samples_o<=samples_o+1'b1;
                            history<={history[60:0],raw_i};
                            sums[0]<=sums[0]+(history[1]?7'sd1:-7'sd1)-(history[5]?7'sd1:-7'sd1);
                            sums[1]<=sums[1]+(history[5]?7'sd1:-7'sd1)-(history[13]?7'sd1:-7'sd1);
                            sums[2]<=sums[2]+(history[13]?7'sd1:-7'sd1)-(history[29]?7'sd1:-7'sd1);
                            sums[3]<=sums[3]+(history[29]?7'sd1:-7'sd1)-(history[61]?7'sd1:-7'sd1);
                            for (j=0;j<8;j=j+1) begin
                                if ((learning || background) &&
                                    ((j<4 && mode!=0 && control[3]) ||
                                     (j>=4 && mode>=2 && control[4]))) begin
                                    if (learned[j]>extend(bound(j))) begin
                                        weight[j]<=bound(j);
                                        saturation_o<=1;
                                        if (!hold_on_saturation) fault_o<=1;
                                    end else if (learned[j]< -extend(bound(j))) begin
                                        weight[j]<=-bound(j);
                                        saturation_o<=1;
                                        if (!hold_on_saturation) fault_o<=1;
                                    end else weight[j]<=learned[j][15:0];
                                end
                            end
                        end
                        if (overlap) restart_engine();
                    end
                end
            end
        end
    end
    assign history_o=history;
    genvar g;
    generate
        for (g=0;g<8;g=g+1) begin: weights
            assign weights_o[16*g +: 16]=weight[g];
        end
        for (g=0;g<4;g=g+1) begin: state_readback
            assign seeds_o[16*g +: 16]=lfsr[g];
            assign sums_o[7*g +: 7]=sums[g];
        end
    endgenerate
endmodule
`default_nettype wire
