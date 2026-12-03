`timescale 1ns/1ps
module tb_digital_top;
    reg clk=0,rst_n=0,sclk=0,cs=1,mosi=0,lp=0,ln=0;
    always #1 clk=~clk;
    wire miso,oe,raw,monitor,valid,cf,hf,cfgfault;
    wire [106:0] gates;
    wire [4:0] phase;
    wire [1:0] mode;
    wire signed [9:0] trim;
    wire [15:0] samples;
    integer monitors=0,production=0,commits=0,updates=0;
    reg invalid_rails=0,constant_raw=0;
    reg [15:0] source_state=16'h1234;
    chaotic_rng_digital_top dut(.clk(clk),.rst_n(rst_n),.spi_sclk_i(sclk),
        .spi_cs_n_i(cs),.spi_mosi_i(mosi),.spi_miso_o(miso),.spi_miso_oe_o(oe),
        .latch_p_i(lp),.latch_n_i(ln),.analog_ctrl_o(gates),.raw_bit_o(raw),
        .raw_monitor_valid_o(monitor),.raw_valid_o(valid),.control_fault_o(cf),
        .health_fault_o(hf),.config_fault_o(cfgfault),.phase_o(phase),.mode_o(mode),
        .trim_code_o(trim),.sample_count_o(samples));
    task automatic transaction(input bit wr,input [6:0] addr,input [23:0] data,output [31:0] reply);
        reg [63:0] frame;
        begin
            frame={wr,addr,data,32'b0}; reply=0;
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
    task automatic wr(input [6:0] addr,input [23:0] data);
        begin transaction(1,addr,data,reply); end
    endtask
    task automatic apply;
        reg [7:0] generation;
        integer timeout;
        begin
            generation=dut.generation;
            wr(7'h02,1); timeout=0;
            while (dut.generation==generation && timeout<100000) begin
                @(negedge clk); timeout=timeout+1;
            end
            if (dut.generation==generation) $fatal(1,"commit timed out");
            repeat(4) @(negedge clk);
        end
    endtask
    task automatic wait_samples(input integer n);
        integer timeout;
        begin
            timeout=0;
            while (samples<n && !cf && timeout<200000) begin
                @(negedge clk); timeout=timeout+1;
            end
            if (samples<n || cf) $fatal(1,"sample timeout/fault phase=%d count=%d mode=%d",phase,samples,mode);
        end
    endtask
    // Digital protocol fixture only; transistor decisions checked separately.
    always @(negedge clk) begin
        if (invalid_rails) begin lp=0;ln=0; end
        else if (phase==4 || phase==5) begin lp=1;ln=0; end
        else if (phase==11 || phase==12) begin lp=constant_raw?1:source_state[0];ln=~lp;end
        else begin lp=0;ln=0;end
        if (monitor) source_state={source_state[14:0],source_state[15]^source_state[13]^source_state[12]^source_state[10]};
    end
    reg [106:0] previous_gates=0;
    reg signed [9:0] previous_trim=0;
    // Independent model of the segmented DAC coding: {SN4..SN0, SNT14..SNT0}.
    function automatic [19:0] dac_sn(input signed [9:0] code);
        reg [8:0] offset;
        begin
            offset=9'd256+code[8:0];
            dac_sn={offset[4:0],15'h7fff>>(4'd15-offset[8:5])};
        end
    endfunction
    reg previous_safe=1;
    integer eval_run=0,eval_max=0,eval_seen=0;
    reg track_eval=0;
    reg [7:0] previous_generation=0;
    reg [63:0] previous_seeds=0;
    reg previous_busy=0,previous_reload=0;
    always @(posedge clk) begin
        #0.1;
        if (rst_n) begin
            if ((gates[1]&&gates[21]) || (gates[11]&&gates[17]) ||
                (gates[13]&&gates[19]) || (gates[11]&&gates[13]) ||
                (gates[17]&&gates[19]) || (gates[9]&&gates[11]) ||
                (gates[15]&&gates[17])) $fatal(1,"route overlap phase %0d",phase);
            if ((gates[5:3] & (gates[5:3]-1'b1))!=0 ||
                (gates[8:6] & (gates[8:6]-1'b1))!=0) $fatal(1,"tail overlap");
            if (gates[2]!==!gates[1] || gates[10]!==!gates[9] || gates[12]!==!gates[11] ||
                gates[14]!==!gates[13] || gates[16]!==!gates[15] || gates[18]!==!gates[17] ||
                gates[20]!==!gates[19] || gates[22]!==!gates[21] || gates[24]!==!gates[23] ||
                gates[66]!==!gates[65]) $fatal(1,"bad complement");
            // DAC: SN = offset coding, SP its complement while enabled, all off otherwise.
            if (gates[65] && ({gates[49:45],gates[64:50]}!=dac_sn(trim) ||
                              {gates[29:25],gates[44:30]}!=~dac_sn(trim))) $fatal(1,"DAC coding");
            if (!gates[65] && (gates[64:25]!=0)) $fatal(1,"DAC switch on while disabled");
            // Revision 13: the peak trim only from U_ROUTE to UPDATE (ROUTE_U), never on both sides.
            if (!gates[21] && gates[106:93]!=0) $fatal(1,"peak trim outside U_ROUTE..UPDATE");
            if (gates[99:93]!=0 && gates[106:100]!=0) $fatal(1,"peak trim on both sides");
            if (gates[65] && (phase<9 || phase>12)) $fatal(1,"trim outside entropy");
            if (gates[65] && previous_gates[65] && trim!==previous_trim) $fatal(1,"DAC changed during comparison");
            if (dut.generation!=previous_generation) begin
                if (!previous_safe) $fatal(1,"configuration changed during iteration");
                commits=commits+1;
            end
            if (monitor) monitors=monitors+1;
            if (valid) begin
                production=production+1;
                if (hf || cf || cfgfault || dut.commit_pending || !dut.eligible) $fatal(1,"invalid production output");
            end
            if (gates[23]) updates=updates+1;
            if (phase==4 || phase==11) eval_run=eval_run+1;
            else if (eval_run!=0) begin
                if (track_eval) begin eval_seen=eval_seen+1; if (eval_run>eval_max) eval_max=eval_run; end
                eval_run=0;
            end
            if (!dut.busy && !previous_busy && !dut.reload && !previous_reload && dut.generation==previous_generation &&
                dut.seeds!==previous_seeds) $fatal(1,"stochastic generator changed outside calculation");
        end
        previous_gates=gates; previous_trim=trim; previous_safe=dut.safe;
        previous_generation=dut.generation; previous_seeds=dut.seeds; previous_busy=dut.busy;
        previous_reload=dut.reload;
    end
    integer old_production;
    reg [7:0] old_generation;
    reg [63:0] aborted_frame;
    initial begin
        repeat(5) @(negedge clk); rst_n=1;
        repeat(10) @(negedge clk);
        if (phase!=0 || gates[65] || gates[1] || gates[21]) $fatal(1,"reset is not stopped");
        transaction(0,0,0,reply);
        if (reply!=32'h0043520d) $fatal(1,"SPI ID got %h",reply);
        wr('h19,12); wr('h1a,8); wr('h1b,1); wr('h1c,8);
        wr('h14,4); wr('h20,768); wr('h10,'h2f); apply();
        wait_samples(10);
        if (production==0) $fatal(1,"fast path never produced");
        wr('h10,'h47); // fixed point slow mode staged only
        if (mode!=1) $fatal(1,"shadow write affected active mode");
        wr('h24,2048); wr('h25,768); wr('h26,65024); wr('h27,256); apply();
        old_production=production; wait_samples(66);
        if (mode!=2 || production==old_production) $fatal(1,"binary slow mode/warmup failed");
        wr('h13,5); wr('h10,'h67); apply();
        old_production=production; wait_samples(66);
        if (mode!=3 || production==old_production) $fatal(1,"SC mode/warmup failed");
        // Self-timed evaluation (CONTROL bit 9): EVAL (12 clocks here) ends when the
        // synchronised rails are stable: 4 clocks with rails valid in the first.
        wr('h10,'h267); apply(); track_eval=1;
        old_production=production; wait_samples(66); track_eval=0;
        if (mode!=3 || production==old_production) $fatal(1,"self-timed mode produced nothing");
        if (eval_seen<100 || eval_max!=4) $fatal(1,"self-timed EVAL lasted %0d clocks (%0d phases)",eval_max,eval_seen);
        // Invalid settings must leave the active configuration untouched.
        old_generation=dut.generation; wr('h13,4); wr('h02,1);
        if (!cfgfault || dut.generation!=old_generation || mode!=3) $fatal(1,"bad configuration accepted");
        wr('h13,5); wr('h10,'h66); apply();
        repeat(20) @(negedge clk);
        if (phase!=0 || gates[65] || gates[21]) $fatal(1,"stop failed");
        // Overflow halts before applying an out-of-range DAC code.
        wr('h10,'h27); wr('h20,25600); wr('h21,39936); wr('h22,39936); wr('h23,0); apply();
        wait(cf); repeat(3) @(negedge clk);
        if (phase!=20 || gates[65] || gates[1] || gates[21]) $fatal(1,"overflow did not isolate");
        wr('h20,0); wr('h21,0); wr('h22,0); invalid_rails=1; apply();
        wait(cf); repeat(3) @(negedge clk);
        if (phase!=20) $fatal(1,"unresolved rails not rejected");
        invalid_rails=0; constant_raw=1; apply();
        wait_samples(65); repeat(3) @(negedge clk);
        if (!hf || valid) $fatal(1,"raw run alarm did not block output");
        // Aborted frame must not write even if its 32-bit command was received.
        aborted_frame={1'b1,7'h20,24'h001234,32'b0};
        @(negedge clk); cs=0; #12;
        for (integer n=63;n>=24;n=n-1) begin mosi=aborted_frame[n];#8;sclk=1;#8;sclk=0;end
        #12;cs=1;#12;
        if (!cfgfault || dut.registers.shadow[16]!=0) $fatal(1,"truncated frame wrote a coefficient");
        @(negedge clk);cs=0;#12;
        for (integer n=63;n>=0;n=n-1) begin mosi=aborted_frame[n];#8;sclk=1;#8;sclk=0;end
        #8;sclk=1;#8;sclk=0;#12;cs=1;#12;
        if (dut.registers.shadow[16]!=0) $fatal(1,"overlong frame wrote a coefficient");
        $display("PASS top: SPI modes/atomic commits/faults, %0d captures, %0d commits, %0d updates",monitors,commits,updates);
        $finish;
    end
    initial begin #2000000; $fatal(1,"top watchdog"); end
endmodule
