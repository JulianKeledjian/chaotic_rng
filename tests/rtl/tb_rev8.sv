// Revision-8 features of chaotic_rng_digital_top, driven over SPI against
// behavioural latch models (docs/AUDIT_2026-11.md). Reset-default behaviour is
// covered by tb_digital_top / tb_gate_equivalence; this bench exercises:
// output select, no-map baseline, first-fold tail code, CALC_CYCLES, slow-path
// overlap (bit-identical, quiet apertures), health arming and cutoffs, noise-
// alive monitor, coarse run monitor with auto re-INIT, precharge interlock,
// hold on saturation and the frame-fault clear; revision 12: word 27 (fine trim,
// fold-current steering mirrored by q and gated to UPDATE, bias/reference select);
// revision 13: words 29/30 (per-branch peak trim by q in UPDATE only, the automatic
// peak / mu calibration against a behavioural bank, recalibration on COMMIT, rejections).
`timescale 1ns/1ps
module tb_rev8;
    reg clk=0,rst_n=0,sclk=0,cs=1,mosi=0,lp=0,ln=0;
    always #1 clk=~clk;
    wire miso,oe,raw,monitor,valid,coarse_bit,cf,hf,cfgfault;
    wire [106:0] gates;
    wire [4:0] phase;
    wire [1:0] mode;
    wire signed [9:0] trim;
    wire [15:0] samples;
    chaotic_rng_digital_top dut(.clk(clk),.rst_n(rst_n),.spi_sclk_i(sclk),
        .spi_cs_n_i(cs),.spi_mosi_i(mosi),.spi_miso_o(miso),.spi_miso_oe_o(oe),
        .latch_p_i(lp),.latch_n_i(ln),.analog_ctrl_o(gates),.raw_bit_o(raw),
        .raw_monitor_valid_o(monitor),.raw_valid_o(valid),.coarse_bit_o(coarse_bit),
        .control_fault_o(cf),.health_fault_o(hf),.config_fault_o(cfgfault),.phase_o(phase),
        .mode_o(mode),.trim_code_o(trim),.sample_count_o(samples));
    localparam [4:0] P_INIT=1,P_C_ROUTE=3,P_C_EVAL=4,P_C_CAPTURE=5,P_C_RELEASE=6,P_CALC_WAIT=8,
        P_E_EVAL=11,P_E_CAPTURE=12,P_E_RELEASE=13,P_U_ROUTE=15,P_UPDATE=17,P_HALT=20;
    // Latch models. 0 random, 1 rails stuck complementary, 2 noiseless comparator
    // (decides by the DAC sign), 3 random and blind to the DAC, 4 noisy comparator
    // (uniform noise -31..32 codes), 5 random with a constant coarse decision,
    // 6 constant entropy decision 1, 7 alternating entropy decisions (rev 10).
    integer model=0;
    integer cal_off=0;
    reg cal_noise=0;
    reg [15:0] source=16'h1234;
    reg alternate=0;
    integer noise_value;
    always @(negedge clk) begin
        noise_value=$signed({1'b0,source[5:0]})-31;
        if (model==1) begin lp=1; ln=0; end
        else if (phase==5'd22 || phase==5'd23) begin   // rev 12 calibration: zero input with offset cal_off codes
            lp=($signed({1'b0,dut.sequencer.cal_trial})-256<cal_off) ^ (cal_noise && source[3:0]==0 &&
               ($signed({1'b0,dut.sequencer.cal_trial})-256-cal_off)<4 && ($signed({1'b0,dut.sequencer.cal_trial})-256-cal_off)>-4);
            ln=~lp;
        end
        else if (dut.sequencer.fcal && (phase==P_C_EVAL || phase==P_C_CAPTURE)) begin
            // rev 13 calibration comparison: the behavioural bank against the DAC code applied
            lp=(xbank+cal_off)>dac_applied(gates); ln=~lp;
        end
        else if (phase==P_C_EVAL || phase==P_C_CAPTURE) begin lp=(model==5) ? 1'b1 : source[7]; ln=~lp; end
        else if (phase==P_E_EVAL || phase==P_E_CAPTURE) begin
            case (model)
                2: lp=(trim<0) ? 1'b1 : (trim>0) ? 1'b0 : source[0];
                4: lp=(noise_value-trim)>0;
                6: lp=1'b1;
                7: lp=alternate;
                default: lp=source[0];
            endcase
            ln=~lp;
        end else begin lp=0; ln=0; end
        if (phase==P_E_RELEASE || phase==5'd23) source={source[14:0],source[15]^source[13]^source[12]^source[10]};
        if (phase==P_E_RELEASE) alternate=~alternate;
    end
    // ---- Revision 13: behavioural bank for the fold calibration, in trim-DAC codes.
    // Fold from zero: P_q(timer) - KCODE*code; second fold: P_1 - mu(timer)*x1.
    real pk0_m=150.0, pk1_m=130.0, xbank=0.0;
    localparam real KCODE=2.35;          // DAC codes per peak-trim code (1.48 / 0.63 mV)
    integer fold_code=0, fold_q=0, fold_dir=0;
    localparam real DIRJ=9.0;            // folds reading bank 0: branch offset +/-DIRJ (the layout's, AUDIT §23)
    function automatic integer dac_applied(input [106:0] g);
        integer n;
        begin
            n=0; for (integer j=0;j<15;j=j+1) n=n+g[50+j];
            dac_applied=n*32+g[49:45]-256;
        end
    endfunction
    // Both the fold's offset and the trim current integrate over the fold time T (the timer trims),
    // plus a fixed part: the peak moves strongly with the timer, as in SPICE (results/rev13), which
    // made a fixed-target mu search non-monotonic before the nested peak re-trim.
    function automatic real pk_model(input integer q,input integer code,input integer c,input integer f,
                                     input integer dir=1);
        real T;
        begin
            T=1.0+0.12*(c-4)+0.006*(f-16);
            pk_model=40.0+((q ? pk1_m : pk0_m)-40.0)*T-KCODE*code*T+(dir==0 ? (q ? -DIRJ : DIRJ) : 0.0);
        end
    endfunction
    function automatic real mu_model(input integer c,input integer f);
        mu_model=1.0+0.12*c+0.006*f;
    endfunction
    reg [4:0] fphase_prev=0;
    integer fcal_bad=0,fcal_folds=0,fcal_zero=0;
    always @(posedge clk) begin
        #0.05;
        if (dut.sequencer.fcal) begin
            if (phase==P_UPDATE) begin
                fold_code=gates[99:93]-gates[106:100]; fold_q=dut.sequencer.fq; fold_dir=dut.sequencer.bank_o;
            end
            if (phase==5'd18 && fphase_prev!=5'd18) begin   // U_RELEASE: the fold has been written
                fcal_folds=fcal_folds+1;
                if (!dut.sequencer.ffold) begin
                    fcal_zero=fcal_zero+1;
                    xbank=pk_model(fold_q,fold_code,gates[70:68],gates[76:72],fold_dir);
                end else
                    xbank=pk_model(fold_q,fold_code,gates[70:68],gates[76:72],fold_dir)-mu_model(gates[70:68],gates[76:72])*xbank;
            end
            // a fold from zero: the source bank routed; CAL_Z on during PRESET only (zeroing it)
            if (phase==5'd14 && !dut.sequencer.ffold && (gates[92:91]!==2'b01 || !(gates[11] || gates[17])))
                fcal_bad=fcal_bad+1;
            if (phase>=5'd15 && phase<=5'd18 && gates[92:91]!==2'b10) fcal_bad=fcal_bad+1;
            if ((phase<P_U_ROUTE || phase>P_UPDATE) && gates[106:93]!=0) fcal_bad=fcal_bad+1;
        end
        fphase_prev=phase;
    end
    // manual per-branch codes: PTP/PTN by the fold's q, U_ROUTE..UPDATE only
    reg check_ptrim=0;
    integer ptrim_bad=0,ptrim_q0=0,ptrim_q1=0;
    always @(posedge clk) begin
        #0.1;
        // word 29 (folds reading bank 0): q=0 -5, q=1 +9; word 31 (bank 1): q=0 -6, q=1 +7
        // (word 30's branch skew acts on the calibration targets only, not on these codes)
        if (check_ptrim && gates[23]) begin
            if (dut.sequencer.coarse_o) begin
                ptrim_q1=ptrim_q1+1;
                if (gates[99:93]!==(dut.sequencer.bank_o ? 7'd7 : 7'd9) || gates[106:100]!==7'd0) ptrim_bad=ptrim_bad+1;
            end else begin
                ptrim_q0=ptrim_q0+1;
                if (gates[99:93]!==7'd0 || gates[106:100]!==(dut.sequencer.bank_o ? 7'd6 : 7'd5)) ptrim_bad=ptrim_bad+1;
            end
        end
        if (check_ptrim && !gates[21] && gates[106:93]!=0) ptrim_bad=ptrim_bad+1;
    end
    // SPI
    task automatic transaction(input bit write,input [6:0] addr,input [23:0] data,output [31:0] reply);
        reg [63:0] frame;
        begin
            frame={write,addr,data,32'b0}; reply=0;
            @(negedge clk); cs=0; #12;
            for (integer k=63;k>=0;k=k-1) begin
                mosi=frame[k]; #8; sclk=1;
                if (k<32) reply={reply[30:0],miso};
                #8; sclk=0;
            end
            #12; cs=1; #12;
        end
    endtask
    reg [31:0] reply;
    task automatic wr(input [6:0] addr,input [23:0] data); begin transaction(1,addr,data,reply); end endtask
    task automatic rd(input [6:0] addr,output [23:0] data);
        begin transaction(0,addr,0,reply); data=reply[23:0]; end
    endtask
    task automatic apply;
        reg [7:0] generation;
        integer timeout;
        begin
            generation=dut.generation;
            wr(7'h02,1); timeout=0;
            while (dut.generation==generation && timeout<200000) begin @(negedge clk); timeout=timeout+1; end
            if (dut.generation==generation) $fatal(1,"commit timed out");
            repeat(4) @(negedge clk);
        end
    endtask
    integer captures=0;
    always @(posedge clk) if (monitor) captures=captures+1;
    task automatic wait_captures(input integer n);
        integer target,timeout;
        begin
            target=captures+n; timeout=0;
            while (captures<target && !cf && timeout<400000) begin @(negedge clk); timeout=timeout+1; end
            if (captures<target) $fatal(1,"capture timeout (phase %0d, cf %0d)",phase,cf);
        end
    endtask
    // Per-acquisition observation.
    reg c_bit=0,e_bit=0,check_select=0;
    integer select=0,select_checked=0;
    integer acq_period=0,last_monitor_time=0,period_seen=0;
    integer quiet_lfsr_changes=0;
    reg [63:0] last_seeds=0;
    reg [4:0] last_phase=0;
    reg check_nomap=0,check_firstfold=0,saw_first=0;
    reg check_steer=0;
    integer cal_seen=0,cal_bad=0,coarse_dac_seen=0,coarse_dac_bad=0;
    always @(posedge clk) begin
        #0.1;
        if (phase>=5'd21 && phase<=5'd24) begin   // calibration: CAL_Z on, no bank routed, no fold
            cal_seen=cal_seen+1;
            if (gates[92:91]!==2'b01 || gates[11] || gates[17] || gates[13] || gates[19] || gates[23]) cal_bad=cal_bad+1;
            if (phase!=5'd24 && !gates[65]) cal_bad=cal_bad+1;   // DAC on with the trial code
        end else if (gates[92:91]!==2'b10 && !dut.sequencer.fcal) cal_bad=cal_bad+1;
        if ((phase==P_C_EVAL || phase==P_C_CAPTURE) && dut.sequencer.ctrim_o[11] && !dut.sequencer.fcal) begin
            coarse_dac_seen=coarse_dac_seen+1;
            if (!gates[65] || gates[49:45]!==(9'(256+dut.sequencer.ctrim_o[9:0]) & 9'h1f)) coarse_dac_bad=coarse_dac_bad+1;
        end
    end
    reg [4:0] steer_code=0;
    integer steer_bad=0,steered_q0=0,steered_q1=0,steer_first=0;
    integer nomap_bad=0,first_fold_seen=0,first_fold_bad=0,inits=0,probe_acqs=0,entropy_acqs=0;
    integer trims[0:255];
    integer trim_count=0;
    reg record_trims=0;
    always @(posedge clk) begin
        #0.1;
        if (phase==P_C_CAPTURE) c_bit=lp;
        if (phase==P_E_CAPTURE) e_bit=lp;
        if (monitor && check_select) begin
            if (coarse_bit!==c_bit) $fatal(1,"coarse_bit_o %0d != coarse decision %0d",coarse_bit,c_bit);
            if (raw!==((select==1) ? c_bit : (select==2) ? (e_bit^c_bit) : e_bit))
                $fatal(1,"output select %0d: raw %0d coarse %0d entropy %0d",select,raw,c_bit,e_bit);
            select_checked=select_checked+1;
        end
        if (monitor) begin
            acq_period=$rtoi($realtime)-last_monitor_time; last_monitor_time=$rtoi($realtime); period_seen=period_seen+1;
        end
        if (phase!=last_phase && phase==P_INIT) inits=inits+1;
        if (phase!=last_phase && phase==P_E_EVAL) begin
            entropy_acqs=entropy_acqs+1;
            if (record_trims && trim_count<256) begin trims[trim_count]=trim; trim_count=trim_count+1; end
        end
        if (check_nomap && ((phase>=P_C_ROUTE && phase<=P_C_RELEASE) || (phase>=P_U_ROUTE && phase<=P_UPDATE) ||
                            gates[23] || (monitor && coarse_bit))) nomap_bad=nomap_bad+1;
        if (check_firstfold && gates[23]) begin
            if (dut.sequencer.first_fold) begin
                if (gates[5:3]!==3'b010 || gates[8:6]!==3'b010) first_fold_bad=first_fold_bad+1;
                first_fold_seen=first_fold_seen+1;
            end else if (!((gates[5:3]==3'b100 && gates[8:6]==3'b001) || (gates[5:3]==3'b001 && gates[8:6]==3'b100)))
                first_fold_bad=first_fold_bad+1;
        end
        // revision 12: steering only during UPDATE outside the first fold, mirrored by q; bias static
        if (check_steer) begin
            if (gates[23] && !dut.sequencer.first_fold) begin
                if (gates[81:77]!==~(steer_code^{5{dut.sequencer.coarse_o}}) ||
                    gates[86:82]!==(steer_code^{5{dut.sequencer.coarse_o}})) steer_bad=steer_bad+1;
                if (dut.sequencer.coarse_o) steered_q1=steered_q1+1; else steered_q0=steered_q0+1;
            end else begin
                if (gates[86:77]!==0) steer_bad=steer_bad+1;
                if (gates[23]) steer_first=steer_first+1;
            end
            if (gates[76:72]!==5'd3 || gates[90:87]!==4'b0101) steer_bad=steer_bad+1;
        end
        if ((phase==P_C_EVAL || phase==P_C_CAPTURE || phase==P_UPDATE) && last_phase==phase && dut.seeds!==last_seeds)
            quiet_lfsr_changes=quiet_lfsr_changes+1;
        last_seeds=dut.seeds; last_phase=phase;
    end
    task automatic base_timing;
        begin
            wr('h19,12); wr('h1a,8); wr('h1b,1); wr('h1c,8); wr('h13,5); wr('h14,0);
            wr('h11,1); wr('h12,1);
            for (integer k=0;k<8;k=k+1) wr(7'h20+k,0);
        end
    endtask
    integer period_a,period_b,period_c,captures_before,probes_seen;
    reg [23:0] word;
    initial begin
        repeat(5) @(negedge clk); rst_n=1;
        repeat(10) @(negedge clk);
        rd(0,word); if (word!==24'h43520d) $fatal(1,"ID %h",word);
        // ---- Revision 9: word 25 drives TMR_EN / TMR_T0..2 (gates 67..70) as static levels.
        apply();   // the active copy is loaded by the first commit
        if (gates[71:67]!==5'b01001) $fatal(1,"fold one-shot reset gates %b",gates[71:67]);
        // ---- Revision 12: word 27 reset = fine trim 16, no steering, resistor bias, bandgap select.
        if (gates[90:72]!=={4'b1010,10'b0,5'd16}) $fatal(1,"word 27 reset gates %b",gates[90:72]);
        rd('h2b,word); if (word!==24'h10) $fatal(1,"word 27 reset %h",word);
        wr('h29,24'h16); apply();   // rev 10: power gate on, trim 3, one-shot off
        if (gates[71:67]!==5'b10110) $fatal(1,"fold one-shot gates after commit %b",gates[71:67]);
        wr('h29,24'h9); apply();
        base_timing();
        // ---- Revision 12: word 27 = {REF_SEL, BIAS_SEL, steering enable, code 22, fine 3}.
        steer_code=5'd22; wr('h2b,{11'b0,1'b1,1'b1,1'b1,5'd22,5'd3}); wr('h10,24'h27); apply();
        check_steer=1; wait_captures(60); check_steer=0;
        if (steer_bad!=0 || steered_q0<5 || steered_q1<5 || steer_first<1)
            $fatal(1,"steering: %0d bad, %0d/%0d steered folds q=0/1, %0d first folds",steer_bad,steered_q0,steered_q1,steer_first);
        wr('h10,24'h26); apply();
        wr('h2b,24'h2010); wr('h02,1);
        if (!cfgfault) $fatal(1,"word 27 bit 13 accepted");
        wr('h2b,24'h10); apply();
        if (gates[90:72]!=={4'b1010,10'b0,5'd16}) $fatal(1,"word 27 restore %b",gates[90:72]);
        // ---- Revision 12: word 28 coarse-offset trim and auto-calibration.
        if (gates[92:91]!==2'b10) $fatal(1,"CAL_Z idle %b",gates[92:91]);
        cal_off=-37; wr('h2c,24'h2800); wr('h10,24'h27); apply();     // auto, 4 decisions per bit
        wait_captures(5);
        rd('h06,word); if (word[11:10]!==2'b11 || $signed(word[9:0])!==cal_off-1) $fatal(1,"calibration %h (want %0d)",word,cal_off-1);
        if (cal_seen==0 || cal_bad!=0) $fatal(1,"calibration phases: %0d seen, %0d bad gate patterns",cal_seen,cal_bad);
        if (coarse_dac_bad!=0 || coarse_dac_seen==0) $fatal(1,"coarse trim not applied: %0d/%0d",coarse_dac_bad,coarse_dac_seen);
        cal_off=55; cal_noise=1; wr('h2c,24'h4800); wr('h10,24'h26); apply(); wr('h10,24'h27); apply();  // 16 decisions, noisy
        wait_captures(5);
        rd('h06,word); if ($signed(word[9:0])<cal_off-4 || $signed(word[9:0])>cal_off+2) $fatal(1,"noisy calibration %0d (offset %0d)",$signed(word[9:0]),cal_off);
        cal_noise=0;
        wr('h10,24'h26); apply(); wr('h2c,24'h0400|10'h3d3); apply();  // manual code -45, enabled
        rd('h06,word); if (word[11:10]!==2'b10 || $signed(word[9:0])!==-45) $fatal(1,"manual coarse trim %h",word);
        wr('h2c,24'h0); apply();
        rd('h06,word); if (word[11]!==1'b0) $fatal(1,"coarse trim not off %h",word);
        // ---- Revision 13: word 29 manual codes (q=0: -5, q=1: +9), word 29/30 reset values.
        rd('h2d,word); if (word!==24'h011c1c) $fatal(1,"word 29 reset %h",word);
        rd('h2e,word); if (word!==24'h54ec1f) $fatal(1,"word 30 reset %h",word);
        rd('h2f,word); if (word!==24'h001c1c) $fatal(1,"word 31 reset %h",word);
        wr('h2d,24'h0109fb); wr('h2f,24'h0007fa); wr('h10,24'h27); apply();
        check_ptrim=1; wait_captures(40); check_ptrim=0;
        if (ptrim_bad!=0 || ptrim_q0<3 || ptrim_q1<3) $fatal(1,"peak trim: %0d bad, %0d/%0d folds q=0/1",ptrim_bad,ptrim_q0,ptrim_q1);
        rd('h07,word); if (word!==24'h0209fb) $fatal(1,"live peak trim %h",word);
        rd('h09,word); if (word!==24'h0007fa) $fatal(1,"live peak trim, bank 1 %h",word);
        // ---- Revision 13: automatic peak and mu calibration (after the word-28 calibration).
        cal_off=-37; wr('h10,24'h26); apply();
        wr('h2c,24'h2800); wr('h2d,24'h060000); wr('h2e,24'h52d04f); wr('h10,24'h27); apply();   // skew 5: q=0 76, q=1 81
        wait_captures(5);
        rd('h07,word);
        if (word[17:16]!==2'b11) $fatal(1,"peak calibration flags %h",word);
        rd('h08,word);
        if (word[9:8]!==2'b11) $fatal(1,"mu calibration flags %h",word);
        begin : check_fcal
            integer c0,c1,c2,c3,cc,ff;
            real p0,p1,p2,p3,mu,mu_want;
            rd('h07,word); c0=$signed(word[7:0]); c1=$signed(word[15:8]);
            rd('h09,word); c2=$signed(word[7:0]); c3=$signed(word[15:8]);
            rd('h08,word); cc=word[7:5]; ff=word[4:0];
            p0=pk_model(0,c0,cc,ff,0); p1=pk_model(1,c1,cc,ff,0); p2=pk_model(0,c2,cc,ff,1); p3=pk_model(1,c3,cc,ff,1);
            mu=mu_model(cc,ff);
            mu_want=1.0+48.0/p3;              // x2 = P (1 - mu) = -48 codes (the second fold reads bank 1)
            $display("rev13 calibration: codes bank0 %0d/%0d bank1 %0d/%0d -> peaks %f/%f %f/%f (targets 76/81, skew 5), timer %0d/%0d -> mu %f (want %f), %0d folds (%0d from zero)",
                     c0,c1,c2,c3,p0,p1,p2,p3,cc,ff,mu,mu_want,fcal_folds,fcal_zero);
            if (c0==c2 && c1==c3) $fatal(1,"per-direction codes identical despite the direction offset");
            for (integer k=0;k<4;k=k+1) begin
                real pk;
                real tg;
                pk=(k==0) ? p0 : (k==1) ? p1 : (k==2) ? p2 : p3;
                tg=(k==0 || k==2) ? 76.0 : 81.0;    // word 30 target 79 with branch skew 5: q=0 -3, q=1 +2
                // one trim step at the calibrated fold time (KCODE x T, T up to 1.2) either side
                if (pk<tg-1.2*KCODE-1.0 || pk>tg+1.5) $fatal(1,"peak calibration off target (code %0d)",k);
            end
            // a peak one trim step low (about 3 %) moves the mu comparison by (mu - 1) x 3 %
            if (mu<mu_want-0.035 || mu>mu_want+0.035) $fatal(1,"mu calibration off target");
            if (gates[70:68]!==cc[2:0] || gates[76:72]!==ff[4:0]) $fatal(1,"timer gates do not follow the calibration");
        end
        if (fcal_bad!=0) $fatal(1,"fold calibration gate patterns: %0d bad",fcal_bad);
        // a COMMIT recalibrates: a different peak on branch 0 gives a different code
        pk0_m=170.0; begin : recal
            integer c0_before;
            rd('h07,word); c0_before=$signed(word[7:0]);
            apply(); wait_captures(5);
            rd('h07,word);
            if ($signed(word[7:0])<c0_before+7 || word[17:16]!==2'b11) $fatal(1,"recalibration %h (before %0d)",word,c0_before);
        end
        pk0_m=150.0;
        // rejections: code -128; calibration with the no-map baseline
        wr('h10,24'h26); apply();
        wr('h2d,24'h010080); wr('h02,1);
        if (!cfgfault) $fatal(1,"peak code -128 accepted");
        wr('h2d,24'h020000); wr('h10,24'h46|(1<<12)); wr('h02,1);
        if (!cfgfault) $fatal(1,"calibration with no-map accepted");
        wr('h10,24'h26); wr('h2c,24'h0); wr('h2d,24'h011c1c); wr('h2e,24'h54ec1f); apply();
        wr('h2f,24'h001c1c); apply();
        rd('h07,word); if (word!==24'h021c1c) $fatal(1,"peak trim restore %h",word);
        // ---- Output select 0/1/2 (mode 1).
        for (integer s=0;s<3;s=s+1) begin
            select=s; wr('h10,24'h27|(s<<10)); apply(); check_select=1;
            wait_captures(40); check_select=0;
        end
        wr('h10,24'h27|(3<<10)); wr('h02,1);
        if (!cfgfault) $fatal(1,"output select 3 accepted");
        // ---- No-map baseline (mode 2).
        wr('h10,24'h47|(1<<12)); apply(); check_nomap=1;
        captures_before=valid; wait_captures(80); check_nomap=0;
        if (nomap_bad) $fatal(1,"no-map visited coarse/fold phases or drove q (%0d)",nomap_bad);
        // ---- First fold: balanced (M/M) on the first UPDATE after INIT only.
        wr('h1d,24'h4a14a1); wr('h10,24'h27); apply(); check_firstfold=1;
        wait_captures(20); check_firstfold=0;
        if (first_fold_bad || first_fold_seen==0) $fatal(1,"first-fold tail code (%0d bad, %0d seen)",first_fold_bad,first_fold_seen);
        wr('h1d,24'h8614a1);
        // ---- CALC_CYCLES: one analogue timeline for modes 1..3.
        wr('h1e,40);
        wr('h10,24'h27); apply(); wait_captures(10); period_a=acq_period;
        wr('h10,24'h47); apply(); wait_captures(70); period_b=acq_period;
        wr('h10,24'h67); apply(); wait_captures(70); period_c=acq_period;
        if (period_a!=period_b || period_b!=period_c) $fatal(1,"CALC_CYCLES periods %0d %0d %0d",period_a,period_b,period_c);
        wr('h1e,0);
        wr('h10,24'h27); apply(); wait_captures(10); period_b=acq_period;
        if (period_b>=period_a) $fatal(1,"CALC_CYCLES did not lengthen mode 1");
        // ---- Slow-path overlap: identical arithmetic, shorter CALC, quiet apertures.
        for (integer g=0;g<3;g=g+1) begin
            wr('h24,2048); wr('h25,-768 & 'hffff); wr('h26,512); wr('h27,-256 & 'hffff);
            wr('h20,256); wr('h21,-128 & 'hffff);
            wr('h10,24'h7f|(g<<7)); apply(); source=16'h4321; trim_count=0; record_trims=1;
            wait_captures(70); record_trims=0; period_a=acq_period;
            period_b=trim_count;
            for (integer k=0;k<64;k=k+1) trims[128+k]=trims[k];
            wr('h10,24'h7f|(g<<7)|(1<<13)); apply(); source=16'h4321; trim_count=0; record_trims=1;
            quiet_lfsr_changes=0; wait_captures(70); record_trims=0; period_c=acq_period;
            for (integer k=0;k<64;k=k+1)
                if (trims[k]!==trims[128+k]) $fatal(1,"overlap changed trim %0d (gen %0d): %0d vs %0d",k,g,trims[k],trims[128+k]);
            if (quiet_lfsr_changes) $fatal(1,"overlap engine ran in a quiet aperture (%0d)",quiet_lfsr_changes);
            // 2 ns clock: A = PRESET 8 + SETTLE 8 + 7 = 23 engine steps hidden before CALC_START;
            // revision 11: the code is ready 4 non-quiet clocks after the engine's last step.
            if (period_c+2*(23-4)+2!=period_a) $fatal(1,"overlap period gen %0d: %0d vs %0d ns",g,period_c,period_a);
        end
        for (integer k=0;k<8;k=k+1) wr(7'h20+k,0);
        // ---- Health: training bits excluded with CONTROL 14; programmable RCT.
        wr('h14,100); model=6;
        wr('h10,24'h2f); apply(); wait_captures(80);
        if (!hf) $fatal(1,"constant training stream did not trip RCT 64");
        wr('h10,24'h2f|(1<<14)); apply(); wait_captures(99); model=0; wait_captures(60);
        if (hf) $fatal(1,"health counted training bits despite CONTROL 14");
        wr('h14,0); wr('h1f,8|(768<<7)); model=6; wr('h10,24'h27); apply();
        wait(hf); if (samples>12) $fatal(1,"RCT cutoff 8 tripped late (%0d)",samples);
        wr('h1f,24'h018040); model=0;
        // ---- Rev 10 adjacent-agreement test: an alternating stream passes RCT
        // (runs of 1) and APT (512 ones per window); only this test sees it.
        model=7; wr('h2a,24'h280); wr('h10,24'h27); apply(); wait_captures(1100);
        if (hf) $fatal(1,"alternating stream tripped health with the agreement test off");
        wr('h2a,24'h680); apply(); wait_captures(1100); rd('h05,word);
        if (!hf || !word[23]) $fatal(1,"agreement test missed an alternating stream (hf %0d, monitor %h)",hf,word);
        wr('h2a,24'h280); model=0;
        // ---- Noise-alive monitor: every 4th acquisition, +/-18 codes.
        // (a) noiseless comparator: diff = all pairs > hi.
        model=2; wr('h28,2|(18<<4)|(4<<10)|(4<<14)|(15<<18)); wr('h10,24'h27|(1<<18)); apply();
        wait_captures(110); rd('h05,word);
        if (!word[21] || valid) $fatal(1,"noiseless comparator not flagged (monitor %h)",word);
        if ($signed(word[11:0])!=16) $fatal(1,"noiseless difference %0d",$signed(word[11:0]));
        // (b) comparator blind to the DAC: diff ~ 0 < lo.
        model=3; wr('h28,2|(18<<4)|(6<<10)|(4<<14)|(15<<18)); apply();
        wait_captures(420); rd('h05,word);
        if (!word[21]) $fatal(1,"DAC-blind comparator not flagged (difference %0d)",$signed(word[11:0]));
        // (c) noisy comparator passes; probes are not output and do not count as samples.
        model=4; apply(); captures_before=captures; entropy_acqs=0;
        wait_captures(400); rd('h05,word);
        if (word[21]) $fatal(1,"noisy comparator flagged (difference %0d)",$signed(word[11:0]));
        if ($signed(word[11:0])<20 || $signed(word[11:0])>55) $fatal(1,"noisy difference %0d",$signed(word[11:0]));
        probes_seen=entropy_acqs-(captures-captures_before);
        if (probes_seen<90 || samples!=captures-captures_before) $fatal(1,"probe accounting: %0d probes, %0d samples",probes_seen,samples);
        if (!valid && !hf) begin wait(valid); end
        model=0;
        // ---- Coarse run monitor with auto re-INIT; the chaos fault gates a q output only.
        model=5; inits=0; wr('h1e,4<<16); wr('h10,24'h27|(1<<17)); apply();
        wait_captures(30); rd('h05,word);
        if (word[19:12]<5 || !word[20] || inits<5) $fatal(1,"escapes %0d, chaos %0d, re-INITs %0d",word[19:12],word[20],inits);
        wait(valid);   // raw output still valid
        wr('h10,24'h27|(1<<17)|(1<<10)); apply(); wait_captures(10);
        repeat(200) @(negedge clk); if (valid) $fatal(1,"chaos fault did not gate the coarse output");
        wr('h1e,0); model=0;
        // ---- Hold on saturation: overflowing code clamps to +200 instead of halting.
        // First acquisition: all-ones history, fast sum 300 codes -> held at +200.
        wr('h20,25600); wr('h21,25600); wr('h22,25600); wr('h10,24'h27|(1<<16)); apply();
        wait(phase==P_E_EVAL); if (trim!=200) $fatal(1,"held code %0d",trim);
        wait_captures(5); rd('h01,word);
        if (cf || !word[4]) $fatal(1,"hold on saturation (cf %0d, status %h)",cf,word);
        for (integer k=0;k<8;k=k+1) wr(7'h20+k,0);
        // ---- Precharge interlock: stuck rails halt before the first capture.
        model=1; wr('h10,24'h27); apply();
        wait(cf); repeat(3) @(negedge clk); rd('h05,word);
        if (phase!=P_HALT || !word[22] || samples!=0) $fatal(1,"interlock: phase %0d monitor %h samples %0d",phase,word,samples);
        wr('h10,24'h27|(1<<15)); apply(); wait_captures(10);   // interlock disabled: stale rails are captured
        model=0;
        // ---- A malformed frame is cleared by the next applied COMMIT.
        @(negedge clk); cs=0; #12;
        for (integer n=0;n<40;n=n+1) begin mosi=0;#8;sclk=1;#8;sclk=0;end
        #12; cs=1; #12; repeat(4) @(negedge clk);
        if (!cfgfault) $fatal(1,"truncated frame not flagged");
        wr('h10,24'h27); apply();
        if (cfgfault) $fatal(1,"frame fault not cleared by COMMIT");
        $display("PASS rev8: words 29/30 peak trim and peak/mu calibration (%0d folds), word 28 coarse-offset calibration (%0d calibration clocks), word 27 mu control (steering %0d/%0d folds), fold one-shot and power-gate controls, agreement test, output select (%0d checked), no-map, first fold, CALC_CYCLES, overlap x3, health arming/cutoff, noise monitor x3, escapes, hold, interlock, frame clear",
                 fcal_folds,cal_seen,steered_q0,steered_q1,select_checked);
        $finish;
    end
    initial begin #40000000; $fatal(1,"rev8 watchdog"); end
endmodule
