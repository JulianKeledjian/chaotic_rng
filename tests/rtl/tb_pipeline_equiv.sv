`timescale 1ns/1ps
// Revision 11 pipelining vs the frozen revision-10 RTL (tests/rtl/ref_rev10).
// Revision 12: word 27 is left at reset (never written), so revision 12 must match on
// gates 0..71 and every other output; gates 72..90 must hold the revision-11 levels
// (fine trim 0 before the first commit, 16 after; no steering; resistor bias).
// Revision 13: words 29/30 are left at reset too: gates 93..106 must carry the reset peak
// trim (word 29 = 0x011c1c: +28 on both branches, so PTP = 28 from U_ROUTE to UPDATE, else 0;
// PTN always 0); no calibration runs (word 30's branch skew acts on calibration targets only).
// Both digital tops get the same SPI traffic and each gets a deterministic
// latch model (decisions and resolve times depend only on the evaluation
// count and the DAC code). Random valid configurations, mid-run commits,
// SPI readback and fault injection (unresolved rails, both rails high, rails
// during the interlock window).
//   lockstep (no overlap): every output and the internal correction state
//     must match on every clock;
//   overlap: the per-acquisition records (code, bit, q, weights, seeds,
//     samples) must match in order, and revision 11 may only be later.
//   iverilog -g2012 -s tb_pipeline_equiv -c rtl/digital/files.f -c tests/rtl/ref_rev10/files.f \
//            tests/rtl/tb_pipeline_equiv.sv && vvp a.out [+configs=N] [+seed=S]
module equiv_latch_stub (
    input wire clk, rst_n,
    input wire [4:0] phase,
    input wire signed [9:0] trim,
    input wire force_low, force_high, route_rails, short_delays,
    output reg lp, ln
);
    reg [31:0] state;
    reg [4:0] previous_phase;
    integer age, delay;
    reg value;
    always @(negedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state<=32'h9e3779b9; previous_phase<=0; age<=0; delay<=1; value<=0; lp<=0; ln<=0;
        end else begin
            previous_phase<=phase;
            if ((phase==4 || phase==11) && previous_phase!=phase) begin
                state=state^(state<<13); state=state^(state>>17); state=state^(state<<5);
                delay=(state[10:5]==0 && !short_delays) ? 5+state[12:11] : 1+state[2:0]%4;
                // entropy decision depends on the DAC code (a crude map of the loop)
                value=(phase==4) ? state[11] : state[12]^($signed(trim)>$signed({{2{state[20]}},state[20:13]}));
                age=0;
            end else if (phase==4 || phase==5 || phase==11 || phase==12) age=age+1;
            if (force_low) begin lp<=0; ln<=0; end
            else if (force_high) begin lp<=1; ln<=1; end
            else if (route_rails && phase==3) begin lp<=1; ln<=0; end
            else if ((phase==4 || phase==5 || phase==11 || phase==12) && age>=delay) begin
                lp<=value; ln<=!value;
            end else begin lp<=0; ln<=0; end
        end
    end
endmodule

module tb_pipeline_equiv;
    reg clk=0,rst_n=0,sclk=0,cs=1,mosi=0;
    always #1 clk=~clk;
    reg force_low=0,force_high=0,route_rails=0,short_delays=0;
    wire lp_a,ln_a,lp_b,ln_b;
    wire miso_a,oe_a,raw_a,mon_a,valid_a,q_a,cf_a,hf_a,cfg_a;
    wire miso_b,oe_b,raw_b,mon_b,valid_b,q_b,cf_b,hf_b,cfg_b;
    wire [106:0] gates_a;
    wire [71:0] gates_b;
    wire [4:0] phase_a,phase_b;
    wire [1:0] mode_a,mode_b;
    wire signed [9:0] trim_a,trim_b;
    wire [15:0] samples_a,samples_b;
    chaotic_rng_digital_top a(.clk(clk),.rst_n(rst_n),.spi_sclk_i(sclk),.spi_cs_n_i(cs),.spi_mosi_i(mosi),
        .spi_miso_o(miso_a),.spi_miso_oe_o(oe_a),.latch_p_i(lp_a),.latch_n_i(ln_a),.analog_ctrl_o(gates_a),
        .raw_bit_o(raw_a),.raw_monitor_valid_o(mon_a),.raw_valid_o(valid_a),.coarse_bit_o(q_a),
        .control_fault_o(cf_a),.health_fault_o(hf_a),.config_fault_o(cfg_a),.phase_o(phase_a),
        .mode_o(mode_a),.trim_code_o(trim_a),.sample_count_o(samples_a));
    chaotic_rng_digital_top_r10 b(.clk(clk),.rst_n(rst_n),.spi_sclk_i(sclk),.spi_cs_n_i(cs),.spi_mosi_i(mosi),
        .spi_miso_o(miso_b),.spi_miso_oe_o(oe_b),.latch_p_i(lp_b),.latch_n_i(ln_b),.analog_ctrl_o(gates_b),
        .raw_bit_o(raw_b),.raw_monitor_valid_o(mon_b),.raw_valid_o(valid_b),.coarse_bit_o(q_b),
        .control_fault_o(cf_b),.health_fault_o(hf_b),.config_fault_o(cfg_b),.phase_o(phase_b),
        .mode_o(mode_b),.trim_code_o(trim_b),.sample_count_o(samples_b));
    equiv_latch_stub stub_a(.clk(clk),.rst_n(rst_n),.phase(phase_a),.trim(trim_a),.force_low(force_low),
        .force_high(force_high),.route_rails(route_rails),.short_delays(short_delays),.lp(lp_a),.ln(ln_a));
    equiv_latch_stub stub_b(.clk(clk),.rst_n(rst_n),.phase(phase_b),.trim(trim_b),.force_low(force_low),
        .force_high(force_high),.route_rails(route_rails),.short_delays(short_delays),.lp(lp_b),.ln(ln_b));

    // ---- SPI (shared pins), as tb_digital_top.
    reg [31:0] reply;
    task automatic transaction(input bit wr,input [6:0] addr,input [23:0] data);
        reg [63:0] frame;
        begin
            frame={wr,addr,data,32'b0}; reply=0;
            @(negedge clk); cs=0; #12;
            for (integer k=63;k>=0;k=k-1) begin
                mosi=frame[k]; #8; sclk=1;
                if (k<32) reply={reply[30:0],miso_a};
                #8; sclk=0;
            end
            #12; cs=1; #12;
        end
    endtask
    task automatic wr(input [6:0] addr,input [23:0] data); transaction(1,addr,data); endtask
    task automatic rd(input [6:0] addr); transaction(0,addr,0); endtask

    // ---- Every output and the correction state, both designs.
    wire [255:0] obs_a={miso_a,oe_a,raw_a,mon_a,valid_a,q_a,cf_a,hf_a,cfg_a,gates_a[71:0],phase_a,mode_a,trim_a,samples_a};
    wire rev12_static=(gates_a[92:77]==={2'b10,4'b1010,10'b0}) && (gates_a[76:72]===5'd0 || gates_a[76:72]===5'd16) &&
        (gates_a[106:100]===7'd0) &&
        (gates_a[99:93]===((gates_a[21] && a.cfg[29*24+16]) ? (a.sequencer.coarse_o ? a.cfg[29*24+8 +: 7] : a.cfg[29*24 +: 7]) : 7'd0));
    wire [255:0] obs_b={miso_b,oe_b,raw_b,mon_b,valid_b,q_b,cf_b,hf_b,cfg_b,gates_b,phase_b,mode_b,trim_b,samples_b};
    wire [511:0] state_a={a.busy,a.pending,a.arithmetic_fault,a.saturation,a.eligible,a.trained,a.coarse,
        a.probe_valid,a.probe_sign,a.probe_bit,a.generation,a.weights,a.seeds,a.correction.history,a.status,a.monitor};
    wire [511:0] state_b={b.busy,b.pending,b.arithmetic_fault,b.saturation,b.eligible,b.trained,b.coarse,
        b.probe_valid,b.probe_sign,b.probe_bit,b.generation,b.weights,b.seeds,b.correction.history,b.status,b.monitor};
    reg lockstep=1;
    integer cycles=0, mismatches=0;
    reg [18:0] trace [0:63];
    integer trace_cycle [0:63];
    integer tp=0;
    always @(posedge clk) begin
        #0.05;
        trace[tp%64]={phase_a,a.correction.quiet_i,a.capture,a.start,a.correction.slow_engine,
                      a.correction.slow_step_en,a.correction.partial_valid,a.correction.addend_valid,a.correction.slow_ready,
                      a.correction.stage1_valid,a.correction.slow_ready,a.correction.stage2_valid,a.correction.code_valid,
                      a.correction.timing_engine,a.correction.fast_wait};
        trace_cycle[tp%64]=cycles;
        tp=tp+1;
    end
    always @(posedge clk) begin
        #0.1;
        cycles=cycles+1;
        if (rst_n && lockstep) begin
            if (obs_a!==obs_b || state_a!==state_b || !rev12_static) begin
                mismatches=mismatches+1;
                $display("MISMATCH t=%0t phase %0d/%0d trim %0d/%0d pending %b/%b busy %b/%b fault %b/%b seeds %h/%h",
                    $time,phase_a,phase_b,trim_a,trim_b,a.pending,b.pending,a.busy,b.busy,
                    a.arithmetic_fault,b.arithmetic_fault,a.seeds,b.seeds);
                $display("  obs  %h\n       %h\n  state %h\n        %h",obs_a,obs_b,state_a,state_b);
                $display("  cfg mode %0d gen %0d W %0d overlap %b nomap %b selftimed %b eval %0d settle %0d update %0d preset %0d calc %0d valid %b%b%b%b idle %b slow_engine %b timing_engine %b fast_wait %b",
                    a.correction.mode,a.correction.generator,a.correction.window_log2,a.correction.overlap,a.cfg[12],a.cfg[9],
                    a.cfg[9*24 +: 16],a.cfg[10*24 +: 16],a.cfg[11*24 +: 16],a.cfg[12*24 +: 16],a.cfg[14*24 +: 16],
                    a.correction.stage1_valid,a.correction.slow_ready,a.correction.stage2_valid,a.correction.code_valid,
                    a.correction.slow_ready,a.correction.slow_engine,a.correction.timing_engine,a.correction.fast_wait);
                if (mismatches==1) for (integer k=tp-64;k<tp;k=k+1)
                    $display("  trace cyc %0d phase %0d quiet %b cap %b start %b eng %b step %b pv %b av %b idle %b v %b%b%b%b teng %b fw %b",
                        trace_cycle[k%64],trace[k%64][18:14],trace[k%64][13],trace[k%64][12],trace[k%64][11],trace[k%64][10],
                        trace[k%64][9],trace[k%64][8],trace[k%64][7],trace[k%64][6],trace[k%64][5],trace[k%64][4],
                        trace[k%64][3],trace[k%64][2],trace[k%64][1],trace[k%64][0]);
                if (mismatches>4) $fatal(1,"revision 11 differs from revision 10");
            end
        end
    end

    // ---- Per-acquisition records (overlap mode).
    localparam integer LOG=4096;
    reg [255:0] log_a [0:LOG-1];
    reg [255:0] log_b [0:LOG-1];
    integer n_a=0,n_b=0;
    integer finish_a [0:LOG-1];
    integer finish_b [0:LOG-1];
    integer fin_a=0,fin_b=0;
    integer start_a [0:LOG-1];
    integer start_b [0:LOG-1];
    integer st_a=0,st_b=0;
    reg pending_a_prev=0,pending_b_prev=0;
    always @(posedge clk) begin
        #0.2;
        if (rst_n) begin
            if (a.capture && n_a<LOG) begin
                log_a[n_a]={a.weights,a.seeds,trim_a,a.correction.raw_i,a.coarse,samples_a,a.correction.probe}; n_a=n_a+1;
            end
            if (b.capture && n_b<LOG) begin
                log_b[n_b]={b.weights,b.seeds,trim_b,b.correction.raw_i,b.coarse,samples_b,b.correction.probe}; n_b=n_b+1;
            end
            if (a.start && st_a<LOG) begin start_a[st_a]=cycles; st_a=st_a+1; end
            if (b.start && st_b<LOG) begin start_b[st_b]=cycles; st_b=st_b+1; end
            if (a.pending && !pending_a_prev && fin_a<LOG) begin finish_a[fin_a]=cycles; fin_a=fin_a+1; end
            if (b.pending && !pending_b_prev && fin_b<LOG) begin finish_b[fin_b]=cycles; fin_b=fin_b+1; end
            pending_a_prev=a.pending; pending_b_prev=b.pending;
        end
    end

    // ---- Coverage.
    integer finishes [0:3];
    integer gen_finishes [0:2];
    integer saturations=0, faults=0, halts=0, probes=0, captures=0, commits_seen=0, overlap_runs=0;
    reg [7:0] gen_prev=0;
    reg sat_prev=0, cf_prev=0, halt_prev=0, pend_prev=0;
    initial for (integer k=0;k<4;k=k+1) finishes[k]=0;
    initial for (integer k=0;k<3;k=k+1) gen_finishes[k]=0;
    always @(posedge clk) begin
        #0.3;
        if (rst_n) begin
            if (a.pending && !pend_prev) begin
                finishes[a.cfg[1] ? a.cfg[6:5] : 0]=finishes[a.cfg[1] ? a.cfg[6:5] : 0]+1;
                if (a.cfg[6:5]==3 && a.cfg[1]) gen_finishes[a.cfg[8:7]]=gen_finishes[a.cfg[8:7]]+1;
            end
            if (a.saturation && !sat_prev) saturations=saturations+1;
            if (cf_a && !cf_prev) faults=faults+1;
            if (phase_a==20 && !halt_prev) halts=halts+1;
            if (a.probe_valid) probes=probes+1;
            if (a.capture) captures=captures+1;
            if (a.generation!=gen_prev) commits_seen=commits_seen+1;
            pend_prev=a.pending; sat_prev=a.saturation; cf_prev=cf_a; halt_prev=(phase_a==20); gen_prev=a.generation;
        end
    end

    // ---- Random valid configuration.
    integer seed=1;
    function automatic integer urand(input integer lo, input integer hi);
        urand=lo+($urandom(seed)%(hi-lo+1));
    endfunction
    reg [23:0] word [0:26];
    task automatic random_config(input bit overlap);
        integer m,g,os,nomap;
        begin
            m=overlap ? urand(2,3) : urand(0,3);
            g=urand(0,2);
            nomap=(urand(0,5)==0);
            os=nomap ? 0 : urand(0,2);
            word[0]=0;
            word[0][0]=1;                        // run
            word[0][1]=(urand(0,7)!=0);          // feedback
            word[0][2]=urand(0,1);
            word[0][3]=urand(0,1);               // fast learning
            word[0][4]=urand(0,1);               // slow learning
            word[0][6:5]=m;
            word[0][8:7]=g;
            word[0][9]=urand(0,1);               // self-timed
            word[0][11:10]=os;
            word[0][12]=nomap;
            word[0][13]=overlap;
            word[0][14]=urand(0,1);
            word[0][15]=(urand(0,3)==0);         // interlock off
            word[0][16]=(urand(0,2)!=0);         // hold on saturation
            word[0][17]=urand(0,1);
            word[0][18]=urand(0,1);              // noise probes
            word[0][22:19]=(urand(0,2)==0) ? urand(1,15) : 0;
            word[1]=urand(0,255); word[2]=urand(0,255);
            if (urand(0,3)==0) begin word[1]=urand(200,255); word[2]=urand(200,255); end  // drive saturation
            word[3]=(m==3 && urand(0,9)!=0) ? urand(5,7) : urand(5,12);
            word[4]=(urand(0,1)) ? urand(0,40) : urand(0,65535);
            for (integer k=5;k<=8;k=k+1) word[k]=urand(1,65535);
            word[9]=urand(8,12); word[10]=urand(1,3); word[11]=urand(1,2); word[12]=urand(1,4);
            word[13]={6'(urand(1,63)),6'(urand(1,63)),6'(urand(1,63)),6'(urand(1,63))};
            word[14]={1'b0,(urand(0,2)==0) ? 7'(urand(2,127)) : 7'd0,(urand(0,2)==0) ? 16'(urand(1,300)) : 16'd0};
            word[15]={7'b0,10'(urand(513,1023)),7'(urand(2,127))};
            word[16]=24'(urand(-32512,32512)) & 24'hffff;
            for (integer k=17;k<20;k=k+1) word[k]=24'(urand(-25600,25600)) & 24'hffff;
            for (integer k=20;k<24;k=k+1) word[k]=24'(urand(-16384,16384)) & 24'hffff;
            if (urand(0,4)==0) word[20]=24'(16384);
            if (urand(0,4)==0) word[21]=24'(-16384) & 24'hffff;
            begin
                integer lo,hi;
                lo=urand(0,15); hi=urand(lo,15);
                word[24]={2'b0,4'(hi),4'(lo),4'(urand(1,10)),6'(urand(1,63)),4'((urand(0,3)==0) ? urand(6,15) : urand(2,4))};
            end
            word[25]=urand(0,31);
            word[26]={13'b0,1'(urand(0,1)),10'(urand(513,1023))};
            for (integer k=0;k<27;k=k+1) wr(7'h10+k,word[k]);
        end
    endtask
    task automatic commit_and_wait;
        reg [7:0] ga,gb;
        integer timeout;
        begin
            ga=a.generation; gb=b.generation;
            wr(7'h02,1); timeout=0;
            while ((a.generation==ga || b.generation==gb) && timeout<200000) begin
                @(negedge clk); timeout=timeout+1;
            end
            if (a.generation==ga || b.generation==gb) $fatal(1,"commit timed out");
        end
    endtask
    task automatic run_for(input integer n_captures, input integer max_cycles);
        integer start_caps, t;
        begin
            start_caps=captures; t=0;
            while (captures-start_caps<n_captures && t<max_cycles && !(phase_a==20 && phase_b==20)) begin
                @(negedge clk); t=t+1;
                if (urand(0,4000)==0) begin  // SPI readback while running
                    integer r;
                    r=urand(0,5);
                    if (r==0) rd(7'h01); else if (r==1) rd(7'h03); else if (r==2) rd(7'h04);
                    else if (r==3) rd(7'h05); else if (r==4) rd(7'h50+urand(0,11)); else rd(7'h30+urand(0,26));
                end
            end
        end
    endtask

    integer configs=60, overlap_configs=24, total=0;
    initial begin
        if ($value$plusargs("seed=%d",seed)) ;
        if ($value$plusargs("configs=%d",configs)) ;
        if ($value$plusargs("overlap=%d",overlap_configs)) ;
        repeat(3) @(negedge clk); rst_n=1;
        // Reset defaults first (revision-10 reset bank, run).
        wr(7'h10,24'h43); commit_and_wait(); run_for(150,400000);
        for (integer c=0;c<configs;c=c+1) begin
            random_config(0);
            commit_and_wait();
            run_for(urand(20,90),300000);
            case (urand(0,9))
                0: begin force_low=1; repeat(urand(20,60)) @(negedge clk); force_low=0; end
                1: begin force_high=1; repeat(urand(20,60)) @(negedge clk); force_high=0; end
                2: begin route_rails=1; repeat(urand(30,90)) @(negedge clk); route_rails=0; end
                3: begin random_config(0); commit_and_wait(); run_for(urand(5,30),100000); end  // commit mid-run
                4: begin
                    wr(7'h10,word[0] & ~24'h1); commit_and_wait();               // stop
                    repeat(urand(1,20)) @(negedge clk);
                end
                5: begin rst_n=0; repeat(2) @(negedge clk); rst_n=1; end
                default: ;
            endcase
            total=total+1;
        end
        $display("lockstep: %0d configurations, %0d clocks, %0d captures, finishes by mode %0d/%0d/%0d/%0d, mode-3 generators %0d/%0d/%0d, %0d saturations, %0d control faults, %0d halts, %0d probes, %0d commits",
            total,cycles,captures,finishes[0],finishes[1],finishes[2],finishes[3],
            gen_finishes[0],gen_finishes[1],gen_finishes[2],saturations,faults,halts,probes,commits_seen);
        if (mismatches) $fatal(1,"lockstep mismatches");
        // ---- Overlap: same records in the same order; revision 11 never earlier.
        lockstep=0; short_delays=1;
        for (integer c=0;c<overlap_configs;c=c+1) begin
            rst_n=0; repeat(2) @(negedge clk); rst_n=1;
            n_a=0; n_b=0; fin_a=0; fin_b=0; st_a=0; st_b=0;
            random_config(1);
            commit_and_wait();
            run_for(urand(30,80),400000);
            repeat(6000) @(negedge clk);
            begin
                integer n, nf, late, step, maxstep;
                n=(n_a<n_b) ? n_a : n_b; nf=(fin_a<fin_b) ? fin_a : fin_b; maxstep=0;
                if (phase_a==20 && phase_b==20) begin
                    if (n_a!=n_b) $fatal(1,"overlap halted after %0d vs %0d captures",n_a,n_b);
                end else if (n<3) $fatal(1,"overlap config %0d made only %0d/%0d captures",c,n_a,n_b);
                for (integer k=0;k<n;k=k+1)
                    if (log_a[k]!==log_b[k]) $fatal(1,"overlap record %0d differs (config %0d):\n %h\n %h",k,c,log_a[k],log_b[k]);
                // Each acquisition's finish, counted from its CALC_START, may be
                // 0..4 clocks later than revision 10's.
                if (st_a<nf || st_b<nf) nf=(st_a<st_b) ? st_a : st_b;
                for (integer k=0;k<nf;k=k+1) begin
                    late=0;
                    step=(finish_a[k]-start_a[k])-(finish_b[k]-start_b[k]);
                    if (step<0 || step>4) begin
                        for (integer q=0;q<nf && q<8;q=q+1) $display("  start/finish %0d: rev11 %0d %0d rev10 %0d %0d",q,start_a[q],finish_a[q],start_b[q],finish_b[q]);
                        $display("  cfg mode %0d gen %0d W %0d nomap %b selftimed %b eval %0d settle %0d update %0d preset %0d calc %0d",
                            word[0][6:5],word[0][8:7],word[3],word[0][12],word[0][9],word[9],word[10],word[11],word[12],word[14][15:0]);
                        $fatal(1,"overlap finish %0d: %0d clocks later than revision 10 after CALC_START",k,step);
                    end
                    if (step>maxstep) maxstep=step;
                end
                $display("overlap config %0d: mode %0d gen %0d W %0d, %0d records match, CALC up to %0d clocks longer",
                    c,word[0][6:5],word[0][8:7],word[3],n,maxstep);
            end
            overlap_runs=overlap_runs+1;
        end
        $display("PASS pipeline equivalence: %0d lockstep configurations (%0d clocks, %0d captures) and %0d overlap configurations",
            total,cycles,captures,overlap_runs);
        $finish;
    end
endmodule
