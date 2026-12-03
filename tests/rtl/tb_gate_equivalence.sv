// Cycle-by-cycle zero-delay comparison of RTL and GF180 mapped netlist.
`timescale 1ns/1ps
module tb_gate_equivalence;
    reg clk=0,rst_n=0,sclk=0,cs=1,mosi=0,lp=0,ln=0;
    always #1 clk=~clk;
    wire [106:0] gates[0:1];
    wire [4:0] phase[0:1];
    wire [1:0] mode[0:1];
    wire signed [9:0] trim[0:1];
    wire [15:0] samples[0:1];
    wire miso[0:1],oe[0:1],raw[0:1],monitor[0:1],valid[0:1],coarse[0:1],cf[0:1],hf[0:1],cfgfault[0:1];
    `define PORTS(n) .clk(clk),.rst_n(rst_n),.spi_sclk_i(sclk),.spi_cs_n_i(cs),.spi_mosi_i(mosi), \
        .spi_miso_o(miso[n]),.spi_miso_oe_o(oe[n]),.latch_p_i(lp),.latch_n_i(ln), \
        .analog_ctrl_o(gates[n]),.raw_bit_o(raw[n]),.raw_monitor_valid_o(monitor[n]), \
        .raw_valid_o(valid[n]),.coarse_bit_o(coarse[n]),.control_fault_o(cf[n]),.health_fault_o(hf[n]), \
        .config_fault_o(cfgfault[n]),.phase_o(phase[n]),.mode_o(mode[n]), \
        .trim_code_o(trim[n]),.sample_count_o(samples[n])
    chaotic_rng_digital_top reference_dut(`PORTS(0));
    chaotic_rng_mapped mapped_dut(`PORTS(1));
    `undef PORTS
    integer cycles=0,captures=0;
    integer mode_captures[0:3];
    integer mux_start;
    reg allow_faults=0;
    reg [23:0] monitor_word[0:1];
    reg [15:0] source=16'h9371;
    always @(negedge clk) begin
        if (phase[0]==4 || phase[0]==5 || phase[0]==22 || phase[0]==23) begin lp=source[7];ln=~lp;end
        else if (phase[0]==11 || phase[0]==12) begin lp=source[0];ln=~lp;end
        else begin lp=0;ln=0;end
        if (monitor[0]) source={source[14:0],source[15]^source[13]^source[12]^source[10]};
    end
    always @(posedge clk) begin
        #0.1;
        if (rst_n) begin
            cycles=cycles+1;
            if ({gates[0],phase[0],mode[0],trim[0],samples[0],miso[0],oe[0],raw[0],monitor[0],valid[0],coarse[0],cf[0],hf[0],cfgfault[0]}
                !== {gates[1],phase[1],mode[1],trim[1],samples[1],miso[1],oe[1],raw[1],monitor[1],valid[1],coarse[1],cf[1],hf[1],cfgfault[1]})
                $fatal(1,"mapped mismatch cycle %0d phase RTL=%0d gates=%0d trim RTL=%0d gates=%0d",cycles,phase[0],phase[1],trim[0],trim[1]);
            if ((cf[0] || hf[0] || cfgfault[0]) && !allow_faults) $fatal(1,"unexpected comparison fault");
            if (monitor[0]) begin captures=captures+1;mode_captures[mode[0]]=mode_captures[mode[0]]+1;end
        end
    end
    task automatic wr(input [6:0] addr,input [23:0] data);
        reg [63:0] frame;
        begin
            frame={1'b1,addr,data,32'b0};
            @(negedge clk);cs=0;#12;
            for (integer k=63;k>=0;k=k-1) begin mosi=frame[k];#8;sclk=1;#8;sclk=0;end
            #12;cs=1;#12;
        end
    endtask
    initial begin
        for (integer m=0;m<4;m=m+1) mode_captures[m]=0;
        repeat(5) @(negedge clk);rst_n=1;
        wr('h19,12);wr('h1a,8);wr('h1c,8);wr('h14,8);wr('h13,5);
        wr('h20,512);wr('h21,65408);wr('h24,2048);wr('h25,768);
        for (integer m=1;m<=3;m=m+1) begin
            wr('h10,24'h1f|(m<<5));wr('h02,1);
            wait(mode[0]==m);
            repeat(5) @(negedge clk); // commit reloads history one clock after mode
            wait(samples[0]>=70);
            repeat(2) @(negedge clk); // let the post-NBA coverage monitor count capture
        end
        // Mode 3 again with CONTROL bits 8:7 = 1 (MUX chain) and 2 (pipelined MUX chain).
        // Mode 2 with self-timed evaluation (CONTROL bit 9).
        mux_start=captures;
        wr('h10,24'h21f|(2<<5));wr('h02,1);
        wait(samples[0]<70);
        wait(samples[0]>=70);
        repeat(2) @(negedge clk);
        if (captures-mux_start<70) $fatal(1,"self-timed insufficient gate coverage: %0d",captures-mux_start);
        for (integer g=1;g<=2;g=g+1) begin
            mux_start=captures;
            wr('h10,24'h1f|(3<<5)|(g<<7));wr('h02,1);
            wait(samples[0]<70);
            wait(samples[0]>=70);
            repeat(2) @(negedge clk);
            if (captures-mux_start<70) $fatal(1,"generator %0d insufficient gate coverage: %0d",g,captures-mux_start);
        end
        for (integer m=1;m<=3;m=m+1)
            if (mode_captures[m]<70) $fatal(1,"mode %0d insufficient gate coverage: %0d",m,mode_captures[m]);
        // Revision-8 options (docs/AUDIT_2026-11.md), each for >= 70 captures.
        wr('h1d,24'h4a14a1);             // balanced first fold
        wr('h2b,24'h1ec3);               // rev 12 word 27: steering 22, fine 3, reference bias, VREF_EXT
        wr('h2c,24'h2800);               // rev 12 word 28: auto coarse-offset calibration, 4 decisions per bit
        wr('h2d,24'h061c1c);             // rev 13 word 29: auto peak and mu calibration
        wr('h2e,24'hb0e61f);             // rev 13 word 30: targets 31 / -26, 1 decision per step, branch skew -5
        wr('h1e,24'h40028);              // CALC_CYCLES 40, coarse run limit 4
        wr('h1f,24'h01a010);             // RCT 16, APT max 832
        wr('h28,24'h3d1922);             // probes every 4th, delta 18, 2^6 pairs
        allow_faults=1;                  // coarse-limit and health alarms are part of the comparison
        for (integer g=0;g<3;g=g+1) begin
            mux_start=captures;
            wr('h10,24'h1f|(3<<5)|(g<<7)|(1<<13)|(2<<10)|(1<<14)|(3<<19)|(1<<17)|(1<<18));wr('h02,1);
            wait(samples[0]<70);
            wait(samples[0]>=70);
            repeat(2) @(negedge clk);
            if (captures-mux_start<70) $fatal(1,"rev8 overlap gen %0d coverage: %0d",g,captures-mux_start);
        end
        mux_start=captures;
        wr('h2d,24'h011c1c);             // rev 13: calibration off (rejected with the no-map baseline)
        wr('h10,24'h1f|(2<<5)|(1<<12)|(1<<16)|(1<<15));wr('h02,1);   // no-map, hold, interlock off
        wait(samples[0]<70);
        wait(samples[0]>=70);
        repeat(2) @(negedge clk);
        if (captures-mux_start<70) $fatal(1,"rev8 no-map coverage: %0d",captures-mux_start);
        $display("PASS mapped GF180 equivalence: %0d cycles, %0d captures",cycles,captures);
        $finish;
    end
    initial begin #6000000;$fatal(1,"equivalence watchdog");end   // rev 13: longer start-ups
endmodule
