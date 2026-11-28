// All correction arithmetic, including stochastic integration, is digital.
// Modes: 0 bypass, 1 four fast features, 2 fast + binary block averages,
// 3 fast + stochastic replay of the same four disjoint history bands.
// CONTROL bits 8:7 select the mode-3 coefficient-stream generator (in-silicon
// SC experiments, all bit-exact in the implementation twin):
//   0 LFSR state < code comparator;
//   1 unbuffered 16-stage MUX chain c[i+1] = lfsr[i] ? code[i] : c[i];
//   2 the same chain with a flip-flop after every MUX: stage i takes
//     lfsr[15-i] (lfsr[i] would hand every stage the same shifted bit), and 16
//     fill clocks precede the 2^W counted clocks. 3 is rejected by rng_config.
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
//                 its decision goes to noise_monitor only, not to the output,
//                 history, learning or sample count;
//   CONTROL 22:19 background adaptation 2^k: after training, the normal LMS
//                 update is applied on every 2^k-th accepted sample, and the
//                 output stays eligible.
// The constant weight w0 is bounded at +/-127 codes (+/-32512 Q8, the 16-bit
// limit); w1..w3 at +/-100 codes, slow weights at +/-64 codes.
//
// Revision 11 pipelining (timing only; same bits, same clocks at system level):
//   * The slow term is computed by a background engine that restarts at every
//     capture and reload, as the overlap engine always did, and like it pauses
//     while quiet_i is high. Without overlap, a timing-only engine reproduces
//     the revision-10 engine: busy, the LFSR readback (seeds) and the finish
//     clock. The slow sum is ready before it is needed.
//   * Engine datapath: each step's addend (the four-lane stochastic delta, or
//     the mode-2 lane product) is registered and accumulated on the next clock.
//     The mode-2 product is formed from two registered partial products
//     (sums[2:0] and sums[6:3]), then added and shifted.
//   * The finished code is built in registered stages from state that is
//     constant between captures: the fast sums for both coarse values (1);
//     fast + slow sum, with a still-pending mode-2 lane product as a third
//     operand (2); round, saturate, probe and clamp (3). The finish clock only
//     selects one of two registered codes with the coarse bit. The stages hold
//     while quiet_i is high.
//   * Slow and combined sums are 22-bit: exact for any 16-bit weights and 7-bit
//     window sums (|fast| < 2^17, |slow| < 2^20).
//   * The slow LMS step magnitudes are registered (their inputs change at capture).
// Counting only clocks with quiet_i low, the finished code is ready 4 clocks
// after the engine's last step or after a capture/reload (modes 0/1). The
// sequencer leaves at least 3 such clocks between a capture or reload and the
// next CALC_START (no-map after a reload with PRESET 1), and the background
// engine also steps in CALC_START, so every finish lands on its revision-10
// clock. A faster protocol (module-level tests) only delays the finish until the
// code is ready. With overlap the late-engine finish moves by up to 4 clocks:
// CALC_WAIT = max(1, engine + 4 - A) (the twin models this).

`default_nettype none
module digital_correction (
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
    logic [15:0] lfsr [0:3], slow_lfsr [0:3];
    logic [61:0] history;
    logic signed [6:0] sums [0:3];
    logic [3:0] fast_features;
    logic [12:0] window_length;
    // Background slow engine (computes the slow sum).
    logic slow_engine, slow_step_en, slow_last;
    logic [12:0] tick;
    logic [1:0] lane;
    logic [4:0] fill;
    logic signed [31:0] sc_delta;
    logic signed [21:0] slow_acc, addend, lane_product, slow_a, slow_b;
    logic signed [18:0] partial_low, partial_low_next;    // weight * sums[2:0]
    logic signed [19:0] partial_high, partial_high_next;  // weight * sums[6:3]
    logic [1:0] partial_lane;
    logic partial_valid, addend_valid, slow_ready;
    // Revision-10 engine clocks without overlap (busy, LFSR readback, finish).
    logic timing_engine, timing_step, timing_last;
    logic [12:0] timing_tick;
    logic [1:0] timing_lane;
    logic [4:0] timing_fill;
    logic fast_wait, coarse_saved;
    // Finish pipeline, index = coarse bit.
    logic signed [17:0] fast_base, fast_next [0:1], fast_pipe [0:1];
    logic signed [21:0] combined_pipe [0:1], rounded;
    logic signed [10:0] code_next [0:1], code_pipe [0:1], code_base;
    logic [1:0] over_next, over_pipe;
    logic stage1_valid, stage2_valid, code_valid;
    wire state_update=reload_i || capture_i;
    logic signed [15:0] lms_step [0:3];
    logic signed [31:0] learned [0:7];
    logic [16:0] threshold [0:3];
    logic [3:0] coefficient_bit, product_bit, replay;
    logic [16:0] chain [0:3];
    logic [15:0] code [0:3], pipe [0:3], pipe_next [0:3];
    logic probe, probe_sign, probe_now, probe_sign_now;
    logic [15:0] acquisitions, accepted;
    logic learning, training, warmed, background;
    integer j;
    assign busy_o=(overlap ? slow_engine : timing_engine) || fast_wait;
    function automatic [15:0] advance(input [15:0] state);
        advance={state[14:0],state[15]^state[13]^state[12]^state[10]};
    endfunction
    // Signed division by 2^s, rounded to nearest with ties away from zero.
    // Truncation toward zero shrinks every slow update on the 16/32-sample
    // windows and slows their learning relative to the reference model.
    // sign(v)*floor((|v|+2^(s-1))/2^s) = floor((v+2^(s-1)-[v<0])/2^s): one adder.
    function automatic signed [31:0] round_shift(input signed [31:0] value, input integer s);
        round_shift=(value+(value<0 ? (32'sd1 <<< (s-1))-32'sd1 : (32'sd1 <<< (s-1)))) >>> s;
    endfunction
    function automatic signed [31:0] extend(input signed [15:0] value);
        extend={{16{value[15]}},value};
    endfunction
    function automatic signed [17:0] extend18(input signed [15:0] value);
        extend18={{2{value[15]}},value};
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
        window_length=13'd1 << window_log2;
        // Stage 1 input: the four fast features for coarse = 0 and 1 (exact in
        // 18 bits for any 16-bit weights).
        fast_base=extend18(weight[0]);
        fast_base=fast_base+(history[0] ? extend18(weight[1]) : -extend18(weight[1]));
        fast_base=fast_base+(history[1] ? extend18(weight[2]) : -extend18(weight[2]));
        fast_next[1]=fast_base+extend18(weight[3]);
        fast_next[0]=fast_base-extend18(weight[3]);
        // Background engine: one shared multiplier, four cycles, power-of-two
        // normalization (mode 2), or one stochastic clock (mode 3). The
        // product weight*sums = weight*sums[2:0] + 8*weight*sums[6:3] (exact).
        partial_low_next=$signed(weight[4+{30'b0,lane}])*$signed({1'b0,sums[lane][2:0]});
        partial_high_next=$signed(weight[4+{30'b0,lane}])*$signed(sums[lane][6:3]);
        lane_product=(22'(partial_low)+(22'(partial_high) <<< 3)) >>> (2+{20'b0,partial_lane});
        // The slow sum is complete once the engine and its partial products are
        // done (mode 2 may still hold the last lane product in addend).
        slow_ready=!slow_engine && !partial_valid && !(mode==3 && addend_valid);
        replay[0]=band0[tick[1:0]]; replay[1]=band1[tick[2:0]];
        replay[2]=band2[tick[3:0]]; replay[3]=band3[tick[4:0]];
        sc_delta=0;
        for (integer k=0;k<4;k=k+1) begin
            threshold[k]=17'd32768+($signed({weight[k+4][15],weight[k+4]}) <<< 1);
            // threshold[16] is set only at +16384 (full scale): the stream is all ones.
            chain[k][0]=1'b0;
            for (integer i=0;i<16;i=i+1)
                chain[k][i+1]=slow_lfsr[k][i] ? threshold[k][i] : chain[k][i];
            code[k]=threshold[k][16] ? 16'hffff : threshold[k][15:0];
            pipe_next[k][0]=slow_lfsr[k][15] & code[k][0];
            for (integer i=1;i<16;i=i+1)
                pipe_next[k][i]=slow_lfsr[k][15-i] ? code[k][i] : pipe[k][i-1];
            case (generator)
                2'd1: coefficient_bit[k]=threshold[k][16] | chain[k][16];
                2'd2: coefficient_bit[k]=pipe_next[k][15];
                default: coefficient_bit[k]=({1'b0,slow_lfsr[k]}<threshold[k]);
            endcase
            product_bit[k]=~(coefficient_bit[k]^replay[k]);
            sc_delta=sc_delta+(product_bit[k]?32'sd1:-32'sd1);
        end
        slow_step_en=slow_engine && !quiet_i;
        slow_last=slow_step_en && ((mode==2) ? (lane==2'd3) :
                                   (fill==0 && tick==window_length-1'b1));
        timing_step=timing_engine;
        timing_last=timing_step && ((mode==2) ? (timing_lane==2'd3) :
                                    (timing_fill==0 && timing_tick==window_length-1'b1));
        // Stage 2 slow operands: mode 3 scales the stochastic count as revision
        // 10's ((acc << 14) >>> W) = acc << (14-W) (exact, W = 5..12); mode 2
        // adds the pending lane product.
        if (mode==3) begin slow_a=slow_acc <<< (4'd14-window_log2); slow_b=0; end
        else begin slow_a=slow_acc; slow_b=addend; end
        // Stage 3: round to nearest, ties away from zero (floor((c+128-[c<0])/256)
        // equals sign(c)*floor((|c|+128)/256)), saturate, probe offset, clamp.
        for (integer c=0;c<2;c=c+1) begin
            rounded=(combined_pipe[c]+(combined_pipe[c][21] ? 22'sd127 : 22'sd128)) >>> 8;
            over_next[c]=(rounded>200 || rounded< -200);
            code_base=over_next[c] ? ((rounded>0) ? 11'sd200 : -11'sd200) : rounded[10:0];
            code_next[c]=code_base;
            if (probe_now) code_next[c]=probe_sign_now ? code_base+$signed({5'b0,probe_delta})
                                                      : code_base-$signed({5'b0,probe_delta});
            if (code_next[c]>11'sd200) code_next[c]=11'sd200;
            if (code_next[c]< -11'sd200) code_next[c]=-11'sd200;
        end
        for (integer k=0;k<8;k=k+1) begin
            learned[k]=extend(weight[k]);
            if (k<4) begin
                if (raw_i==fast_features[k]) learned[k]=learned[k]+{24'b0,fast_step};
                else learned[k]=learned[k]-{24'b0,fast_step};
            end else begin
                // Binary feature used for adaptation even in stochastic mode.
                // Multiplication by raw polarity is an exact sign selection.
                learned[k]=learned[k]+(raw_i ? extend(lms_step[k-4]) : -extend(lms_step[k-4]));
            end
        end
    end
    task automatic finish_code(input select);
        begin
            pending_o<=1;
            if (over_pipe[select] && !hold_on_saturation) begin
                trim_o<=0; fault_o<=1; saturation_o<=1; pending_o<=0;
            end else begin
                trim_o<=code_pipe[select][9:0];
                if (over_pipe[select]) saturation_o<=1;
            end
        end
    endtask
    task automatic restart_slow(input reload_seeds);
        begin
            slow_engine<=1; slow_acc<=0; addend<=0; addend_valid<=0; partial_valid<=0; tick<=0; lane<=0;
            fill<=(mode==3 && generator==2) ? 5'd16 : 5'd0;
            for (j=0;j<4;j=j+1) slow_lfsr[j]<=reload_seeds ? config_i[(5+j)*24 +: 16] : lfsr[j];
        end
    endtask
    // Finish pipeline: free-running, with a valid flag per stage.
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            stage1_valid<=0; stage2_valid<=0; code_valid<=0; over_pipe<=0;
            for (j=0;j<2;j=j+1) begin
                fast_pipe[j]<=0; combined_pipe[j]<=0; code_pipe[j]<=0;
            end
            for (j=0;j<4;j=j+1) lms_step[j]<=0;
        end else begin
            if (state_update) begin
                stage1_valid<=0; stage2_valid<=0; code_valid<=0;
            end else if (!quiet_i) begin
                stage1_valid<=1;
                stage2_valid<=stage1_valid && slow_ready;
                code_valid<=stage2_valid;
            end
            if (!quiet_i) begin   // nothing switches in the quiet apertures
                for (j=0;j<2;j=j+1) begin
                    fast_pipe[j]<=fast_next[j];
                    combined_pipe[j]<=(mode==0) ? 22'sd0 : (mode==1) ? 22'(fast_pipe[j]) :
                                      22'(fast_pipe[j])+slow_a+slow_b;
                    code_pipe[j]<=code_next[j];
                end
                over_pipe<=over_next;
            end
            // Slow LMS step magnitudes (16 bits hold any 8-bit x 7-bit product).
            for (j=0;j<4;j=j+1) lms_step[j]<=16'(round_shift($signed({1'b0,slow_step})*$signed(sums[j]),j+2));
        end
    end
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            slow_engine<=0; timing_engine<=0; fast_wait<=0; coarse_saved<=0;
            pending_o<=0; fault_o<=0; saturation_o<=0;
            trim_o<=0; raw_o<=0; coarse_o<=0; monitor_valid_o<=0; eligible_o<=0; trained_o<=0;
            probe_valid_o<=0; probe_sign_o<=0; probe_bit_o<=0; probe<=0; probe_sign<=0;
            acquisitions<=0; accepted<=0;
            history<={62{1'b1}}; samples_o<=0; fast_features<=0;
            slow_acc<=0; addend<=0; addend_valid<=0; partial_valid<=0; partial_lane<=0;
            partial_low<=0; partial_high<=0; tick<=0; lane<=0; fill<=0;
            timing_tick<=0; timing_lane<=0; timing_fill<=0;
            for (j=0;j<8;j=j+1) weight[j]<=0;
            for (j=0;j<4;j=j+1) begin
                lfsr[j]<=16'h1; slow_lfsr[j]<=16'h1; sums[j]<=(7'sd4 <<< j); pipe[j]<=0;
            end
        end else begin
            monitor_valid_o<=0; eligible_o<=0; probe_valid_o<=0;
            if (reload_i) begin
                slow_engine<=0; timing_engine<=0; fast_wait<=0;
                pending_o<=0; fault_o<=0; saturation_o<=0; trim_o<=0;
                probe<=0; probe_sign<=0; acquisitions<=0; accepted<=0;
                history<={62{1'b1}}; samples_o<=0; tick<=0; lane<=0; slow_acc<=0;
                addend<=0; addend_valid<=0; partial_valid<=0;
                timing_tick<=0; timing_lane<=0;
                for (j=0;j<8;j=j+1) weight[j]<=config_i[(16+j)*24 +: 16];
                for (j=0;j<4;j=j+1) begin
                    lfsr[j]<=config_i[(5+j)*24 +: 16]; sums[j]<=(7'sd4 <<< j);
                end
                if (mode>=2) restart_slow(1'b1);   // first slow term from the reload state
            end else if (!fault_o) begin
                if ((start_i && (fast_wait || pending_o || capture_i || (!overlap && timing_engine))) ||
                    (capture_i && (!pending_o || fast_wait || (!overlap && timing_engine)))) fault_o<=1;
                else begin
                    // Background engine datapath: partial products -> addend ->
                    // accumulator, advancing on every clock with quiet_i low.
                    if (!quiet_i) begin
                        slow_acc<=slow_acc+addend;
                        addend_valid<=0; addend<=0;
                        if (partial_valid) begin
                            addend<=lane_product; addend_valid<=1;
                        end
                        partial_valid<=0;
                    end
                    // Background engine steps: one lane (mode 2) or one stochastic clock (mode 3).
                    if (slow_step_en) begin
                        if (mode==2) begin
                            partial_low<=partial_low_next; partial_high<=partial_high_next;
                            partial_lane<=lane; partial_valid<=1;
                            if (lane!=2'd3) lane<=lane+1'b1;
                        end else begin
                            for (j=0;j<4;j=j+1) begin
                                slow_lfsr[j]<=advance(slow_lfsr[j]);
                                if (generator==2) pipe[j]<=pipe_next[j];
                            end
                            if (fill!=0) fill<=fill-1'b1;  // pipelined chain filling
                            else begin
                                addend<=22'(sc_delta); addend_valid<=1;
                                if (!slow_last) tick<=tick+1'b1;
                            end
                        end
                        if (slow_last) slow_engine<=0;
                    end
                    // Readable LFSRs advance on the revision-10 engine clocks.
                    if (mode==3 && (overlap ? slow_step_en : timing_step))
                        for (j=0;j<4;j=j+1) lfsr[j]<=advance(lfsr[j]);
                    // Timing engine (no overlap): revision-10 engine clocks.
                    if (timing_step) begin
                        if (mode==2) begin
                            if (timing_lane!=2'd3) timing_lane<=timing_lane+1'b1;
                        end else if (timing_fill!=0) timing_fill<=timing_fill-1'b1;
                        else if (!timing_last) timing_tick<=timing_tick+1'b1;
                        if (timing_last) begin
                            timing_engine<=0;
                            if (code_valid) finish_code(coarse_saved);
                            else fast_wait<=1;
                        end
                    end
                    if (fast_wait && code_valid) begin
                        finish_code(coarse_saved); fast_wait<=0;
                    end
                    if (start_i) begin
                        fast_features<={coarse_i,history[1:0],1'b1};
                        coarse_saved<=coarse_i; probe<=probe_now; probe_sign<=probe_sign_now;
                        if (mode>=2 && !overlap) begin
                            timing_engine<=1; timing_tick<=0; timing_lane<=0;
                            timing_fill<=(mode==3 && generator==2) ? 5'd16 : 5'd0;
                        end else if (code_valid) finish_code(coarse_i);
                        else fast_wait<=1;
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
                        if (mode>=2) restart_slow(1'b0);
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
