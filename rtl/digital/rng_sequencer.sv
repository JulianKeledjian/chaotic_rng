// Registered transistor gate controls for the GF180 analogue macro.
// Trim DAC (SEGMENTED_TRIM_DAC): offset = 256 + trim; bits 4:0 drive the
// binary slices (SP = ~offset, SN = offset) and offset[8:5] is thermometer-
// coded onto 15 equal 32-unit segments (SNTj = offset[8:5] > j, SPTj = ~SNTj).
// CONTROL bit 9 (self-timed evaluation): C_EVAL/E_EVAL end as soon as the
// synchronised rails are complementary and stable (`good`, >= 4 clocks after
// the tails enable); EVAL cycles remain the timeout, after which an unresolved
// latch halts exactly as in fixed-time mode.
// Clock period and programmable durations must be qualified against SPICE.
// The conservative example uses 2 ns clocks, 512 ns evaluate, 6 ns update.
//
// Revision 8 (all reset values reproduce revision 7; docs/AUDIT_2026-11.md):
//   word 13   tail codes {ta,tb}, each {H,M,L}: [5:0] coarse, [11:6] entropy,
//             [17:12] fold for q=1 (q=0 mirrored), [23:18] first fold after
//             INIT. A balanced first fold (6'o22, M/M) starts the map at its
//             peak, inside the attractor, instead of at the INIT preset.
//   word 14   [15:0] CALC_CYCLES: CALC_WAIT lasts at least this many clocks,
//             so every mode can share one analogue timeline (0 = off);
//             [22:16] coarse run limit: that many equal coarse decisions in a
//             row count an escape and raise the chaos fault (0 = off).
//   CONTROL 12  no-map baseline: skip the coarse comparison and the fold; the
//             banks still ping-pong through PRESET, so each acquisition reads
//             a freshly preset state (x = VRP-VRN). q is held.
//   CONTROL 15  disables the precharge interlock: by default the synchronised
//             rails must read both low at the end of C_ROUTE and E_SETTLE
//             (latch precharged), else HALT. A stuck or stale latch can then
//             never be captured, also in self-timed evaluation.
//   CONTROL 17  after an escape, restart at INIT at the next COMMIT boundary.
//   quiet_o   high during the coarse aperture and the fold integration; the
//             overlapped slow-path engine pauses then.
// Revision 9: gates 67..70 = TMR_EN, TMR_T0..2 from word 25 (static levels).
// Revision 10: gate 71 = TMR_PG (word 25 bit 4): the FOLD_TIMER comparator is
//   biased only while PHI_U is high (U_ROUTE..UPDATE); 0 = always biased.
//   With TMR_EN high the macro's FOLD_TIMER ends the fold (ACT_U/PHI_U gated)
//   about 20 ns after ACT_U rises; UPDATE is then only the window and must
//   exceed the trimmed pulse (UPDATE 1 at 10 MHz = 100 ns).
// Revision 11 (timing only, same clocks): the phase-duration comparison
// (ticks >= duration-1), the CALC_CYCLES comparison and the coarse-run trip
// compare are registered one clock ahead, from the next phase and tick count,
// so the next-state and gate logic starts from flip-flops.
// Revision 12 (word 27, docs/AUDIT_2026-11.md §19): gates 72..76 = TMR_F0..4 (fine
//   fold-time trim, static); 77..81 / 82..86 = STR_A0..4 / STR_B0..4 (fold-current
//   steering): during UPDATE with steering enabled, except the first fold after INIT,
//   group i goes to pair A when code bit i equals q, else to pair B, so code 31 puts
//   all 31 units on the pair that has the fold's larger tail for q in the reset fold code
//   (A for q = 1), code 0 all on the other; both off otherwise. 87..90 = BIAS_SEL,
//   BIAS_SEL_B, REF_SEL, REF_SEL_B (static). Word 27 = 0x000010 is revision 11.
//   Timing only: the phase-duration comparison no longer passes through the tick
//   incrementer. With d = duration (16-bit wrap as before), ticks_inc >= d-1 equals
//   (ticks == 16'hffff) || (d == 1) || (ticks >= d-2); d-2 and (d == 1) for the
//   current phase are registered a clock early from duration_of(next_phase). They are
//   stale only in the clock after a COMMIT (config changes with reload_i, which forces
//   a phase change and so the direct duration_of(next_phase) path). The routed
//   revision-12 macro failed setup at ss by 3.6 ns on this path.
// Revision 12, word 28: coarse-comparison offset trim (docs/AUDIT_2026-11.md §20).
//   [9:0] signed manual code, [10] enable, [11] auto-calibrate, [15:12] log2 decisions
//   per step. Enabled, the trim DAC also runs during C_ROUTE..C_CAPTURE with the coarse
//   code (the entropy comparison keeps the correction's code). Auto-calibration: at each
//   start from IDLE, before INIT, phases CAL_ROUTE/CAL_EVAL/CAL_CAPTURE/CAL_RELEASE repeat
//   the coarse comparison with CAL_Z high (gates 91/92: both bank read nodes on VCM, no
//   bank routed, so the input is a true zero) and a successive-approximation search over
//   the 9-bit DAC offset code, 2^n decisions per bit (majority): the result is the
//   largest code whose majority decision is 1, minus 256. ctrim_o reads it back. Word 28
//   = 0 (reset): the calibration phases are unreachable and the DAC stays off outside
//   the entropy comparison, as revision 11.
// Revision 13 (docs/PROPOSAL_FOLD_OFFSET.md, AUDIT §23): per-branch peak trim and the
//   automatic peak / mu calibration.
//   Per fold direction (option 2, AUDIT §23): the layout couples the two banks' nodes unequally to
//   the bank-switch lines, so the fold's branch offset depends on which bank is read (post-layout:
//   about -12 mV of apex jump reading B0, about 0 reading B1). Four codes: word 29 for folds that
//   read bank 0, word 31 ([7:0] q = 0, [15:8] q = 1) for folds that read bank 1; the trim drive
//   picks the code by q and the source bank (bank_o). The calibration points every fold from zero
//   at the source bank being calibrated (next_bank set at C_RELEASE), searches each peak code per
//   direction, and inside the mu steps re-trims both q = 1 codes (a mu decision folds once each way).
//   Gates 93..99 / 100..106 = PTP0..6 / PTN0..6: from U_ROUTE to the end of UPDATE (the
//   analogue group switches settle before ACT_UG opens the fold), the signed code of the
//   fold's branch q (word 29 [7:0] for q = 0, [15:8] for q = 1, or the calibrated codes)
//   drives |code| on PTP for a positive code and on PTN for a negative one (a positive code
//   sinks from W_P and lowers the peak); all low otherwise. Word 29 [16] enables the manual
//   codes, [17] auto-calibrates the peak codes, [18] auto-calibrates mu (the coarse and fine
//   fold-timer trims). Word 30: [7:0] peak target, [15:8] signed second-fold target, both in
//   trim-DAC codes at the coarse comparison, [19:16] log2 decisions per step (majority),
//   [23:20] signed branch skew s: the peak calibration aims the q = 0 folds at the target
//   - ceil(s/2) and the q = 1 folds at the target + floor(s/2), so in operation the apex jump
//   moves by about s codes and the mean peak stays. It removes the layout's systematic
//   difference between the calibration's fold from the CAL_Z zero and the operating fold
//   (post-layout SPICE: the preset of the destination bank couples into the floating source,
//   and CAL_Z's release injects; about -9 mV at every corner, results/rev13). As a target it
//   is measured through the real fold, so the trim's step at code 0 does not matter
//   (an offset added to the codes did: +12 mV at ff/ff).
//   Calibration runs at each start from IDLE, after the word-28 calibration, before INIT,
//   reusing the fold and coarse-comparison phases with flag `fcal`:
//     fold from zero: PRESET..U_RELEASE with the source bank routed as in operation; during
//       PRESET CAL_Z is high as well, so the bank is zeroed through the buffer-input nodes,
//       then it floats through the fold exactly as a bank holding x = 0 (a CAL_Z-clamped
//       input missed the layout's branch-dependent coupling into the floating bank: closed-
//       loop post-layout SPICE, results/rev13); the branch forced (fq), that branch's trial code;
//     (mu steps only) a second fold from that bank with q = 1;
//     comparison: C_ROUTE..C_RELEASE on the bank just written, the trim DAC at the word-28
//       zero code plus the target; decision 1 = the result is above the target.
//   Steps (each a successive approximation, 2^n decisions per bit, a bit kept on a majority
//   of 1): 0/1 peak code for q = 0/1 (8 bits, offset binary, 1 = peak too high = larger
//   code); 2 mu coarse (word 25 trim, fine 0); 3 mu fine (word 27 trim); 4/5 the peak codes
//   again at the final timer trims. Within steps 2/3, every trial timer value first
//   re-trims the q = 1 peak code (a nested 8-bit search, `psub`), so the second fold starts
//   from the target peak: the peak moves with the fold time (the trim current integrates
//   over it), and against a fixed target the second fold was not monotonic in the trim
//   (SPICE, results/rev13: three of 30 dies ran to mu 2.36). [17] alone runs steps 0, 1;
//   [18] (with or without [17]) runs all of them. The fold-timer gates then follow the calibrated trims.
//   coarse_o, the coarse-run monitor and the correction see none of it. A COMMIT
//   (reload) clears the results and the next start recalibrates.
`default_nettype none
module rng_sequencer (
    input wire clk, rst_n, reload_i, commit_pending_i,
    input wire [767:0] config_i,
    input wire latch_p_i, latch_n_i, correction_pending_i, correction_fault_i,
    input wire signed [9:0] trim_i,
    output logic [106:0] gates_o,
    output wire safe_o, start_o, capture_o,
    output wire raw_o, quiet_o,
    output logic coarse_o, bank_o,
    output wire fault_o,
    output logic [4:0] phase_o,
    output logic [7:0] escapes_o,
    output logic chaos_fault_o, interlock_fault_o,
    output wire [11:0] ctrim_o,     // revision 12: {active, calibrated, coarse trim code}
    output wire [17:0] ptrim_o,     // revision 13: {active, calibrated, code q=1, code q=0}, folds reading bank 0
    output wire [15:0] ptrim1_o,    // revision 13: {code q=1, code q=0}, folds reading bank 1
    output wire [9:0] mucal_o       // revision 13: {active, calibrated, coarse[2:0], fine[4:0]}
);
    localparam [4:0] IDLE=0, INIT=1, GUARD=2, C_ROUTE=3, C_EVAL=4,
        C_CAPTURE=5, C_RELEASE=6, CALC_START=7, CALC_WAIT=8,
        E_ROUTE=9, E_SETTLE=10, E_EVAL=11, E_CAPTURE=12, E_RELEASE=13,
        PRESET=14, U_ROUTE=15, U_GUARD=16, UPDATE=17,
        U_RELEASE=18, COMMIT=19, HALT=20,
        CAL_ROUTE=21, CAL_EVAL=22, CAL_CAPTURE=23, CAL_RELEASE=24;   // revision 12
    (* ASYNC_REG="TRUE" *) logic [1:0] p_sync,n_sync;
    logic p_prev,n_prev;
    wire good=(p_sync[1]^n_sync[1]) && p_sync[1]==p_prev && n_sync[1]==n_prev;
    wire rails_seen=p_sync[1] | n_sync[1] | p_prev | n_prev;
    wire run=config_i[0];
    wire self_timed=config_i[9];
    wire no_map=config_i[12];
    wire interlock=!config_i[15];
    wire auto_reinit=config_i[17];
    wire correction_enable=config_i[1] && (config_i[6:5]!=0);
    wire [15:0] eval_cycles=config_i[9*24 +: 16];
    wire [15:0] settle_cycles=config_i[10*24 +: 16];
    wire [15:0] update_cycles=config_i[11*24 +: 16];
    wire [15:0] preset_cycles=config_i[12*24 +: 16];
    wire [23:0] tails=config_i[13*24 +: 24];
    wire [15:0] calc_cycles=config_i[14*24 +: 16];
    wire [6:0] coarse_limit=config_i[14*24+16 +: 7];
    wire timer_en=config_i[25*24];                // word 25: fold one-shot
    wire [2:0] timer_trim=config_i[25*24+1 +: 3];
    wire timer_pg=config_i[25*24+4];              // rev 10: comparator bias only while PHI_U
    wire [4:0] fold_fine=config_i[27*24 +: 5];    // word 27 (rev 12): mu control
    wire [4:0] steer_code=config_i[27*24+5 +: 5];
    wire steer_en=config_i[27*24+10];
    wire bias_sel=config_i[27*24+11];
    wire ref_sel=config_i[27*24+12];
    wire signed [9:0] ctrim_word=config_i[28*24 +: 10];  // word 28 (rev 12): coarse offset trim
    wire ctrim_en=config_i[28*24+10];
    wire ccal_en=config_i[28*24+11];
    wire [3:0] ccal_log2=config_i[28*24+12 +: 4];
    wire [7:0] pk_word0=config_i[29*24 +: 8];        // word 29 (rev 13): peak trim
    wire [7:0] pk_word1=config_i[29*24+8 +: 8];
    wire [7:0] pk_word2=config_i[31*24 +: 8];        // word 31 (rev 13): folds reading bank 1
    wire [7:0] pk_word3=config_i[31*24+8 +: 8];
    wire ptrim_en=config_i[29*24+16];
    wire pcal_en=config_i[29*24+17];
    wire mcal_en=config_i[29*24+18];
    wire [7:0] pk_target=config_i[30*24 +: 8];       // word 30 (rev 13): calibration targets
    wire signed [7:0] mu_target=config_i[30*24+8 +: 8];
    wire [3:0] fcal_log2=config_i[30*24+16 +: 4];
    wire signed [3:0] pk_skew=config_i[30*24+20 +: 4];     // word 30 [23:20]: branch skew
    wire fcal_any=pcal_en || mcal_en;
    logic [15:0] ticks, duration;
    logic [4:0] next_phase;
    logic next_bank;
    logic [106:0] next_gates;
    logic [14:0] segments;
    logic read_en, preset0, preset1, route_l,route_u,act_u,trim_en,eval_en;
    logic [2:0] ta,tb;
    logic [5:0] fold;
    logic steer;
    // coarse-offset trim and calibration (revision 12, word 28)
    logic [8:0] cal_b;            // SAR result so far (offset-binary DAC code)
    logic [3:0] cal_bit;          // bit under test, 8..0
    logic [8:0] cal_count, cal_ones;
    logic cal_done, cal_valid;
    logic signed [9:0] ctrim_cal; // calibrated code
    logic coarse_dac, cal_phase, cal_z;
    logic signed [9:0] dac_trim;
    wire [8:0] cal_trial=cal_b | (9'd1<<cal_bit);
    wire [8:0] cal_n=9'd1<<ccal_log2;
    wire ctrim_active=ccal_en ? cal_valid : ctrim_en;
    wire signed [9:0] ctrim_code=ccal_en ? ctrim_cal : ctrim_word;
    assign ctrim_o={ctrim_active,cal_valid,ctrim_code};
    logic signed [10:0] offset_code;
    // peak trim and fold calibration (revision 13, words 29/30)
    logic fcal, ffold, fdone;     // calibrating; second fold of a mu decision; last decision made
    logic psub;                   // mu steps: re-trimming the q = 1 peak at the trial timer value
    logic [7:0] sb;               // ... its SAR result so far
    logic [2:0] sbit;             // ... and the bit under test
    logic [2:0] fstep;            // 0/1 peak q=0/1, 2 mu coarse, 3 mu fine, 4/5 peak again
    logic [7:0] fb;               // SAR result so far
    logic [2:0] fbit;             // bit under test
    logic [7:0] pk0, pk1;         // calibrated peak codes (two's complement), folds reading bank 0
    logic [7:0] pk2, pk3;         // ... and folds reading bank 1
    logic fdir, sdir;             // source bank of the peak search / of the nested search
    logic pk_valid, mu_c_ok, mu_valid;
    logic [2:0] mu_c;
    logic [4:0] mu_f;
    logic fcal_n, ffold_n, enter_fcal, zero_in, fcmp, qf, qt, pstep, trim_on, fneg;
    logic [7:0] fcode;
    logic [6:0] fmag;
    logic [2:0] tmr_c;
    logic [4:0] tmr_f;
    logic signed [11:0] fdac;
    wire [7:0] ftrial=fb | (8'd1<<fbit);
    wire [7:0] strial=sb | (8'd1<<sbit);
    wire [8:0] fcal_n_dec=9'd1<<fcal_log2;
    wire [8:0] maj_n=fcal ? fcal_n_dec : cal_n;
    wire fq=(fstep==3'd0 || fstep==3'd4) ? 1'b0 : 1'b1;   // forced branch of the step
    wire peak_step=(fstep!=3'd2 && fstep!=3'd3);
    wire mu_step=!peak_step;
    wire pdec=peak_step || psub;                  // this decision compares a fold from zero with the peak target
    wire pcal_x=pcal_en || mcal_en;               // the mu calibration includes the peak calibration
    wire pk_on=pcal_x ? pk_valid : ptrim_en;
    wire [7:0] pk_eff0=pcal_x ? pk0 : pk_word0;
    wire [7:0] pk_eff1=pcal_x ? pk1 : pk_word1;
    wire [7:0] pk_eff2=pcal_x ? pk2 : pk_word2;
    wire [7:0] pk_eff3=pcal_x ? pk3 : pk_word3;
    // source bank of the next calibration decision's fold from zero
    wire want_dir=psub ? sdir : (mu_step ? 1'b0 : fdir);
    // first step, and the step after s (3'd7 = done)
    wire [2:0] first_step=3'd0;
    function automatic [2:0] after_step(input [2:0] s);
        case (s)
            3'd0: after_step=3'd1;
            3'd1: after_step=mcal_en ? 3'd2 : 3'd7;
            3'd2: after_step=3'd3;
            3'd3: after_step=3'd4;
            3'd4: after_step=3'd5;
            default: after_step=3'd7;
        endcase
    endfunction
    function automatic [2:0] top_bit(input [2:0] s);
        top_bit=(s==3'd2) ? 3'd2 : (s==3'd3) ? 3'd4 : 3'd7;
    endfunction
    // branch skew halves: the q = 0 target is lowered by ceil(s/2), the q = 1 target raised by floor(s/2)
    wire signed [11:0] skew_lo=$signed({{8{pk_skew[3]}},pk_skew})>>>1;
    wire signed [11:0] skew_hi=skew_lo+$signed({11'd0,pk_skew[0]});
    // offset-binary SAR word -> two's-complement code, -128 limited to -127
    function automatic [7:0] to_code(input [7:0] b);
        to_code=(b==8'd0) ? 8'h81 : {~b[7],b[6:0]};
    endfunction
    assign ptrim_o={pk_on,pk_valid,pk_eff1,pk_eff0};
    assign ptrim1_o={pk_eff3,pk_eff2};
    assign mucal_o={mcal_en && mu_valid,mu_valid,tmr_c,tmr_f};
    logic first_fold, reinit, coarse_seen;
    logic [6:0] coarse_run;
    // Registered comparisons (revision 11): expired = ticks >= duration-1,
    // calc_done = CALC_CYCLES met, run_trip = coarse_run+1 reaches the limit.
    logic expired, calc_done, run_trip, expired_next, calc_done_next, phase_change;
    logic [15:0] ticks_inc;
    logic [15:0] dur_m2;          // revision 12: duration-2 of the current phase (registered)
    logic dur_one;                // revision 12: duration == 1 for the current phase (registered)
    wire [7:0] coarse_run_next=(coarse_seen && p_sync[1]==coarse_o) ? {1'b0,coarse_run}+8'd1 : 8'd1;
    wire one_trip=(coarse_limit!=0) && coarse_limit<=7'd1;   // a fresh run of 1 trips
    wire coarse_trip=(coarse_seen && p_sync[1]==coarse_o) ? run_trip : one_trip;
    wire code_bad=(trim_i>10'sd200 || trim_i< -10'sd200);
    wire interlock_trip=interlock && (phase_o==C_ROUTE || phase_o==E_SETTLE || phase_o==CAL_ROUTE) &&
                        expired && rails_seen;
    function automatic [15:0] duration_of(input [4:0] phase);
        case (phase)
            INIT,PRESET:duration_of=preset_cycles;
            C_ROUTE,E_SETTLE,CAL_ROUTE:duration_of=settle_cycles;
            C_EVAL,E_EVAL,CAL_EVAL:duration_of=eval_cycles;
            UPDATE:duration_of=update_cycles;
            default:duration_of=16'd1;
        endcase
    endfunction
    assign safe_o=(phase_o==IDLE || phase_o==COMMIT || phase_o==HALT);
    assign start_o=(phase_o==CALC_START && !correction_fault_i && !reload_i);
    assign capture_o=(phase_o==E_CAPTURE && good && correction_pending_i && !correction_fault_i);
    assign raw_o=p_sync[1];
    assign quiet_o=(phase_o==C_EVAL || phase_o==C_CAPTURE || phase_o==UPDATE ||
                    phase_o==CAL_EVAL || phase_o==CAL_CAPTURE);
    assign fault_o=(phase_o==HALT) || correction_fault_i;
    always_comb begin
        case (phase_o)
            INIT,PRESET:duration=preset_cycles;
            C_ROUTE,E_SETTLE,CAL_ROUTE:duration=settle_cycles;
            C_EVAL,E_EVAL,CAL_EVAL:duration=eval_cycles;
            UPDATE:duration=update_cycles;
            default:duration=16'd1;
        endcase
    end
    always_comb begin
        next_phase=phase_o; next_bank=bank_o;
        if (phase_o==IDLE) begin
            if (run && !commit_pending_i && !reload_i)
                next_phase=ccal_en ? CAL_ROUTE : fcal_any ? PRESET : INIT;
        end else if (phase_o==HALT) next_phase=HALT;
        else if (correction_fault_i || code_bad) next_phase=HALT;
        else if (phase_o==CALC_WAIT) begin
            if (correction_pending_i && calc_done)
                next_phase=E_ROUTE;
        end else if ((phase_o==C_CAPTURE || phase_o==CAL_CAPTURE) && !good) next_phase=HALT;
        else if (phase_o==E_CAPTURE && (!good || !correction_pending_i)) next_phase=HALT;
        else if (phase_o==COMMIT) begin
            if (run && !commit_pending_i && !reload_i) next_phase=reinit ? INIT : GUARD;
            else next_phase=IDLE;
        end else if (interlock_trip) next_phase=HALT;
        else if (self_timed && (phase_o==C_EVAL || phase_o==E_EVAL || phase_o==CAL_EVAL) && good) begin
            next_phase=phase_o+1'b1;   // resolved: capture now
        end else if (expired) begin
            next_phase=phase_o+1'b1;
            if (phase_o==U_RELEASE) next_bank=~bank_o;
            if (no_map && phase_o==GUARD) next_phase=CALC_START;
            if (no_map && phase_o==PRESET && !fcal) next_phase=U_RELEASE;
            if (phase_o==CAL_RELEASE) next_phase=cal_done ? (fcal_any ? PRESET : INIT) : CAL_ROUTE;
            if (fcal && phase_o==U_RELEASE) next_phase=(mu_step && !psub && !ffold) ? PRESET : C_ROUTE;
            if (fcal && phase_o==C_RELEASE) begin
                next_phase=fdone ? INIT : PRESET;
                if (!fdone) next_bank=want_dir;   // the next fold from zero reads this bank
            end
        end
        if (reload_i) begin next_phase=IDLE; next_bank=0; end
        // Next clock's comparisons. A new phase (or reload) starts at tick 0:
        // 0 >= d-1 only for d == 1, and CALC_CYCLES 0 or 1 is met at once.
        phase_change=(next_phase!=phase_o) || reload_i;
        ticks_inc=(ticks!=16'hffff) ? ticks+1'b1 : ticks;
        if (phase_change) begin
            expired_next=(duration_of(next_phase)==16'd1);
            calc_done_next=(calc_cycles<=16'd1);
        end else begin
            expired_next=(ticks==16'hffff) || dur_one || (ticks>=dur_m2);   // = ticks_inc>=duration-1
            calc_done_next=(calc_cycles==0 || ticks_inc>=calc_cycles-1'b1);
        end
        // Revision 13: next-state of the fold calibration, for the gates below.
        enter_fcal=(next_phase==PRESET) && (phase_o==IDLE || phase_o==CAL_RELEASE) && !reload_i;
        fcal_n=enter_fcal || (fcal && !reload_i && next_phase!=INIT && next_phase!=IDLE && next_phase!=HALT);
        ffold_n=enter_fcal ? 1'b0 :
                (fcal && phase_o==U_RELEASE && next_phase==PRESET) ? 1'b1 :
                (fcal && phase_o==C_RELEASE && next_phase==PRESET) ? 1'b0 : ffold;
        zero_in=fcal_n && !ffold_n && next_phase==PRESET;     // zero the routed source bank
        // fcal && !reload_i equals fcal_n wherever next_phase is past PRESET and not INIT/IDLE/HALT
        // (timing: the next-state fcal_n was the critical path into the DAC and trim gates)
        fcmp=fcal && !reload_i && next_phase>=C_ROUTE && next_phase<=C_CAPTURE;
        // All outputs derived from the next state and captured together.
        next_gates=0;
        cal_phase=(next_phase>=CAL_ROUTE && next_phase<=CAL_CAPTURE);
        cal_z=(next_phase>=CAL_ROUTE && next_phase<=CAL_RELEASE) || zero_in;
        route_l=(next_phase>=C_ROUTE && next_phase<=C_CAPTURE) ||
                (next_phase>=E_ROUTE && next_phase<=E_CAPTURE) || cal_phase;
        route_u=(next_phase>=U_ROUTE && next_phase<=UPDATE);
        eval_en=(next_phase==C_EVAL || next_phase==C_CAPTURE ||
                 next_phase==E_EVAL || next_phase==E_CAPTURE ||
                 next_phase==CAL_EVAL || next_phase==CAL_CAPTURE);
        act_u=(next_phase==UPDATE);
        read_en=(next_phase>=C_ROUTE && next_phase<=U_RELEASE);
        preset0=(next_phase==INIT) || ((next_phase==PRESET || next_phase==U_ROUTE) && next_bank);
        preset1=(next_phase==INIT) || ((next_phase==PRESET || next_phase==U_ROUTE) && !next_bank);
        // the DAC: correction code in the entropy comparison; coarse code (revision 12) in the
        // coarse comparison when enabled, and the SAR trial code during calibration
        coarse_dac=cal_phase || fcmp || (ctrim_active && next_phase>=C_ROUTE && next_phase<=C_CAPTURE);
        trim_en=(correction_enable && next_phase>=E_ROUTE && next_phase<=E_CAPTURE) || coarse_dac;
        // revision 13: calibration comparisons at the word-28 zero code plus the target
        fdac=(ctrim_active ? {{2{ctrim_code[9]}},ctrim_code} : 12'sd0) +
             (pdec ? $signed({4'd0,pk_target}) + (fq ? skew_lo : -skew_hi) :   // branch skew
                     $signed({{4{mu_target[7]}},mu_target}));
        dac_trim=cal_phase ? $signed({1'b0,cal_trial})-10'sd256 :
                 fcmp ? ((fdac>12'sd255) ? 10'sd255 : (fdac< -12'sd256) ? -10'sd256 : fdac[9:0]) :
                 coarse_dac ? ctrim_code : trim_i;
        ta=0; tb=0;
        fold=(first_fold && !fcal_n) ? tails[23:18] : tails[17:12];
        qf=fcal_n ? fq : coarse_o;      // revision 13: the fold's branch (forced while calibrating)
        if (next_phase==C_EVAL || next_phase==C_CAPTURE || next_phase==CAL_EVAL || next_phase==CAL_CAPTURE) begin
            ta=tails[5:3]; tb=tails[2:0];
        end
        if (next_phase==E_EVAL || next_phase==E_CAPTURE) begin ta=tails[11:9]; tb=tails[8:6]; end
        if (act_u) begin
            ta=qf ? fold[5:3] : fold[2:0];
            tb=qf ? fold[2:0] : fold[5:3];
        end
        offset_code=11'sd256+$signed({dac_trim[9],dac_trim});
        for (integer j=0;j<15;j=j+1) segments[j]=({28'b0,offset_code[8:5]}>j);
        next_gates[0]=eval_en; // PC_B: low means precharge
        next_gates[1]=route_l; next_gates[2]=!route_l;
        next_gates[5:3]=ta; next_gates[8:6]=tb;
        next_gates[9]=preset0; next_gates[10]=!preset0;
        next_gates[11]=read_en && !next_bank; next_gates[12]=!next_gates[11];
        next_gates[13]=route_u && next_bank; next_gates[14]=!next_gates[13];
        next_gates[15]=preset1; next_gates[16]=!preset1;
        next_gates[17]=read_en && next_bank; next_gates[18]=!next_gates[17];
        next_gates[19]=route_u && !next_bank; next_gates[20]=!next_gates[19];
        next_gates[21]=route_u; next_gates[22]=!route_u;
        next_gates[23]=act_u; next_gates[24]=!act_u;
        next_gates[29:25]={5{trim_en}} & ~offset_code[4:0];   // SP0..SP4
        next_gates[44:30]={15{trim_en}} & ~segments;          // SPT0..SPT14
        next_gates[49:45]={5{trim_en}} & offset_code[4:0];    // SN0..SN4
        next_gates[64:50]={15{trim_en}} & segments;           // SNT0..SNT14
        next_gates[65]=trim_en; next_gates[66]=!trim_en;      // ET, ET_B
        // revision 13: the timer trims follow the mu calibration (trial values while it runs)
        tmr_c=(fcal_n && fstep==3'd2) ? ftrial[2:0] : (mcal_en && mu_c_ok) ? mu_c : timer_trim;
        tmr_f=(fcal_n && fstep==3'd2) ? 5'd0 : (fcal_n && fstep==3'd3) ? ftrial[4:0] :
              (mcal_en && mu_valid) ? mu_f : fold_fine;
        next_gates[67]=timer_en; next_gates[70:68]=tmr_c;     // TMR_EN, TMR_T0..2 (static)
        next_gates[71]=timer_pg;                              // TMR_PG (static)
        // revision 12: fine trim, fold-current steering (UPDATE only), bias/reference select
        steer=act_u && steer_en && ((fcal && !reload_i) || !first_fold);
        next_gates[76:72]=tmr_f;                              // TMR_F0..4 (static)
        next_gates[81:77]={5{steer}} & ~(steer_code ^ {5{qf}});   // STR_A0..4
        next_gates[86:82]={5{steer}} & (steer_code ^ {5{qf}});    // STR_B0..4
        next_gates[87]=bias_sel; next_gates[88]=!bias_sel;   // BIAS_SEL, BIAS_SEL_B (static)
        next_gates[89]=ref_sel; next_gates[90]=!ref_sel;     // REF_SEL, REF_SEL_B (static)
        next_gates[91]=cal_z; next_gates[92]=!cal_z;         // CAL_Z, CAL_Z_B (calibration only)
        // revision 13: peak trim of the fold's branch, UPDATE only
        // From registered state only (timing: next-state fcal_n was the critical path). Within the
        // trim window U_ROUTE..UPDATE fcal equals fcal_n: calibration starts at PRESET and ends at INIT/IDLE.
        qt=fcal ? fq : coarse_o;
        pstep=fcal && pdec;
        fcode=pstep ? to_code(psub ? strial : ftrial) :
              bank_o ? (qt ? pk_eff3 : pk_eff2) : (qt ? pk_eff1 : pk_eff0);   // by q and source bank
        trim_on=route_u && (pstep || pk_on);   // U_ROUTE..UPDATE: settled before the fold
        fneg=fcode[7];
        fmag=fneg ? (~fcode[6:0])+7'd1 : fcode[6:0];
        next_gates[99:93]={7{trim_on && !fneg}} & fmag;      // PTP0..6
        next_gates[106:100]={7{trim_on && fneg}} & fmag;     // PTN0..6
    end
    // All inactive true controls low; complement controls high.
    localparam [106:0] SAFE_GATES=(107'd1<<2)|(107'd1<<10)|(107'd1<<12)|
        (107'd1<<14)|(107'd1<<16)|(107'd1<<18)|(107'd1<<20)|
        (107'd1<<22)|(107'd1<<24)|(107'd1<<66)|(107'd1<<88)|(107'd1<<90)|(107'd1<<92);
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            phase_o<=IDLE; bank_o<=0; coarse_o<=0; ticks<=0;
            expired<=1; calc_done<=1; run_trip<=0;
            dur_m2<=16'hffff; dur_one<=1;   // IDLE: duration 1
            p_sync<=0; n_sync<=0; p_prev<=0; n_prev<=0; gates_o<=SAFE_GATES;
            first_fold<=0; reinit<=0; coarse_seen<=0; coarse_run<=0;
            escapes_o<=0; chaos_fault_o<=0; interlock_fault_o<=0;
            cal_b<=0; cal_bit<=4'd8; cal_count<=0; cal_ones<=0; cal_done<=0; cal_valid<=0; ctrim_cal<=0;
            fcal<=0; ffold<=0; fdone<=0; fstep<=0; fb<=0; fbit<=0; psub<=0; sb<=0; sbit<=0;
            fdir<=0; sdir<=0; pk2<=0; pk3<=0;
            pk0<=0; pk1<=0; pk_valid<=0; mu_c_ok<=0; mu_valid<=0; mu_c<=0; mu_f<=0;
        end else begin
            p_sync<={p_sync[0],latch_p_i}; n_sync<={n_sync[0],latch_n_i};
            // revision 12: coarse-offset calibration (successive approximation, majority vote)
            if (phase_o==IDLE && next_phase==CAL_ROUTE) begin
                cal_b<=0; cal_bit<=4'd8; cal_count<=0; cal_ones<=0; cal_done<=0; cal_valid<=0;
            end else if (phase_o==CAL_CAPTURE && good) begin
                if (cal_count+9'd1==maj_n) begin       // step complete: keep the bit on a majority of 1
                    if ({cal_ones+{8'd0,p_sync[1]},1'b0}>{1'b0,maj_n}) cal_b<=cal_trial;
                    cal_count<=0; cal_ones<=0;
                    if (cal_bit==0) cal_done<=1; else cal_bit<=cal_bit-1'b1;
                end else begin
                    cal_count<=cal_count+1'b1; cal_ones<=cal_ones+{8'd0,p_sync[1]};
                end
            end
            if (phase_o==CAL_RELEASE && cal_done) begin
                ctrim_cal<=$signed({1'b0,cal_b})-10'sd256; cal_valid<=1;
            end
            if (reload_i) cal_valid<=0;
            // revision 13: fold calibration (peak codes, then mu, then the peak codes again)
            fcal<=fcal_n; ffold<=ffold_n;
            if (enter_fcal) begin
                fstep<=first_step; fb<=0; fbit<=top_bit(first_step); fdone<=0; psub<=0; sb<=0; sbit<=3'd7;
                fdir<=0; sdir<=0;
                cal_count<=0; cal_ones<=0; pk_valid<=0; mu_c_ok<=0; mu_valid<=0;
            end else if (fcal && phase_o==C_CAPTURE && good) begin
                if (cal_count+9'd1==maj_n && psub) begin   // nested q = 1 peak search (mu steps)
                    cal_count<=0; cal_ones<=0;
                    if (sbit==0) begin                     // both q = 1 codes, bank 0 then bank 1
                        if (!sdir) begin
                            pk1<=to_code(({cal_ones+{8'd0,p_sync[1]},1'b0}>{1'b0,maj_n}) ? strial : sb);
                            sdir<=1; sb<=0; sbit<=3'd7;
                        end else begin
                            pk3<=to_code(({cal_ones+{8'd0,p_sync[1]},1'b0}>{1'b0,maj_n}) ? strial : sb);
                            sdir<=0; psub<=0;              // now the mu decision at this trial
                        end
                    end else begin
                        if ({cal_ones+{8'd0,p_sync[1]},1'b0}>{1'b0,maj_n}) sb<=strial;
                        sbit<=sbit-1'b1;
                    end
                end else if (cal_count+9'd1==maj_n) begin
                    cal_count<=0; cal_ones<=0;
                    if (fbit==0 && peak_step && !fdir) begin   // bank 0 done: the same code for bank 1
                        if (fq) pk1<=to_code(({cal_ones+{8'd0,p_sync[1]},1'b0}>{1'b0,maj_n}) ? ftrial : fb);
                        else    pk0<=to_code(({cal_ones+{8'd0,p_sync[1]},1'b0}>{1'b0,maj_n}) ? ftrial : fb);
                        fdir<=1; fb<=0; fbit<=3'd7;
                    end else if (fbit==0) begin            // step done: store, next step
                        fdir<=0;
                        case (fstep)
                            3'd0,3'd4: pk2<=to_code(({cal_ones+{8'd0,p_sync[1]},1'b0}>{1'b0,maj_n}) ? ftrial : fb);
                            3'd1,3'd5: begin
                                pk3<=to_code(({cal_ones+{8'd0,p_sync[1]},1'b0}>{1'b0,maj_n}) ? ftrial : fb);
                                pk_valid<=1;
                            end
                            3'd2: begin
                                mu_c<=(({cal_ones+{8'd0,p_sync[1]},1'b0}>{1'b0,maj_n}) ? ftrial[2:0] : fb[2:0]);
                                mu_c_ok<=1;
                            end
                            default: begin
                                mu_f<=(({cal_ones+{8'd0,p_sync[1]},1'b0}>{1'b0,maj_n}) ? ftrial[4:0] : fb[4:0]);
                                mu_valid<=1;
                            end
                        endcase
                        fb<=0;
                        if (after_step(fstep)==3'd7) fdone<=1;
                        else begin
                            fstep<=after_step(fstep); fbit<=top_bit(after_step(fstep));
                            if (after_step(fstep)==3'd2 || after_step(fstep)==3'd3) begin
                                psub<=1; sb<=0; sbit<=3'd7; sdir<=0;   // next mu trial: re-trim the peaks first
                            end
                        end
                    end else begin
                        if ({cal_ones+{8'd0,p_sync[1]},1'b0}>{1'b0,maj_n}) fb<=ftrial;
                        fbit<=fbit-1'b1;
                        if (mu_step) begin psub<=1; sb<=0; sbit<=3'd7; sdir<=0; end
                    end
                end else begin
                    cal_count<=cal_count+1'b1; cal_ones<=cal_ones+{8'd0,p_sync[1]};
                end
            end
            if (reload_i) begin pk_valid<=0; mu_c_ok<=0; mu_valid<=0; end
            p_prev<=p_sync[1]; n_prev<=n_sync[1];
            phase_o<=next_phase; bank_o<=next_bank; gates_o<=next_gates;
            expired<=expired_next; calc_done<=calc_done_next;
            dur_m2<=duration_of(next_phase)-16'd2; dur_one<=(duration_of(next_phase)==16'd1);
            // coarse_run changes only at C_CAPTURE and INIT, far from the next use.
            run_trip<=(coarse_limit!=0) && ({1'b0,coarse_run}+8'd1>={1'b0,coarse_limit});
            if (next_phase!=phase_o || reload_i) ticks<=0;
            else if (ticks!=16'hffff) ticks<=ticks+1'b1;
            if (next_phase==INIT) first_fold<=1;
            else if (phase_o==U_RELEASE) first_fold<=0;
            if (reload_i) begin
                coarse_o<=0; reinit<=0; coarse_seen<=0; coarse_run<=0;
                escapes_o<=0; chaos_fault_o<=0; interlock_fault_o<=0;
            end else begin
                if (interlock_trip && next_phase==HALT) interlock_fault_o<=1;
                if (next_phase==INIT) begin reinit<=0; coarse_seen<=0; coarse_run<=0; end
                else if (phase_o==C_CAPTURE && good && !fcal) begin
                    coarse_o<=p_sync[1];
                    if (coarse_trip) begin
                        chaos_fault_o<=1; coarse_seen<=0; coarse_run<=0;
                        if (escapes_o!=8'hff) escapes_o<=escapes_o+1'b1;
                        if (auto_reinit) reinit<=1;
                    end else begin
                        coarse_seen<=1; coarse_run<=coarse_run_next[6:0];
                    end
                end
            end
        end
    end
endmodule
`default_nettype wire
