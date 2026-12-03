// Gate-timeline generator for open-loop GF180 characterization decks.
// The RTL top is configured through SPI exactly as in operation; the analogue
// decisions it sees are supplied from a file, one {coarse,raw} pair per
// iteration. Every clock records the registered 107-bit gate bus (revision 13).
//
// Plusargs: +decisions=FILE +trace=FILE +mode=N +iterations=K
//           +w0..+w7=<signed Q8> +update=N +eval=N +settle=N +preset=N
//           +train=N +adapt=<CONTROL bits 3/4> +fast_step=N +slow_step=N
//           +timer=<word 25 hex> +tails=<word 13 hex> +mu=<word 27 hex> +ctrim=<word 28 hex> (revision 12)
//           +peak=<word 29 hex> +pcal=<word 30 hex> +peak1=<word 31 hex> (revision 13)
//           +from_start: record from the first clock after start (calibration phases included),
//           not from the first INIT
//           +caldec=FILE: the decisions of the revision-13 fold calibration's comparisons, one per
//           line, in order (closed-loop RTL-SPICE calibration, scripts/study_rev13.py);
//           +calstop=N: finish after the N-th calibration comparison (its C_CAPTURE recorded).
//           With +caldec the run ends when the calibration completes ("CALDONE" and the codes).
`timescale 1ns/1ps
module tb_timeline;
    reg clk=0,rst_n=0,sclk=0,cs=1,mosi=0,lp=0,ln=0;
    // +half=<ns>: clock half-period (default 1 ns = the 2 ns fixture clock). SPI
    // waveform delays scale with it, so every SCLK half-period stays 4 clocks.
    real half=1.0;
    initial begin
        if (!$value$plusargs("half=%f",half)) half=1.0;
        forever #(half) clk=~clk;
    end
    wire [106:0] gates;
    wire [4:0] phase;
    wire [1:0] mode;
    wire signed [9:0] trim;
    wire [15:0] samples;
    wire cf,hf,cfgfault,miso,oe,raw,monitor,valid;
    reg [1:0] decisions [0:4095];
    reg caldec [0:4095];
    integer calidx=0, calstop=-1;
    reg use_caldec=0, cal_was=0;
    reg [8*512-1:0] input_file,output_file;  // paths up to 512 characters
    integer fd,selected_mode=1,iterations=1,index=0,k,value,cycle=0;
    integer update=1,eval=256,settle=64,preset=100,train=0,adapt=0,fast_step=13,slow_step=1;
    reg recording=0;
    chaotic_rng_digital_top dut(.clk(clk),.rst_n(rst_n),.spi_sclk_i(sclk),
        .spi_cs_n_i(cs),.spi_mosi_i(mosi),.spi_miso_o(miso),.spi_miso_oe_o(oe),
        .latch_p_i(lp),.latch_n_i(ln),.analog_ctrl_o(gates),.raw_bit_o(raw),
        .raw_monitor_valid_o(monitor),.raw_valid_o(valid),.control_fault_o(cf),
        .health_fault_o(hf),.config_fault_o(cfgfault),.phase_o(phase),.mode_o(mode),
        .trim_code_o(trim),.sample_count_o(samples));
    task automatic write_reg(input [6:0] addr,input [23:0] data);
        reg [63:0] frame;
        begin
            frame={1'b1,addr,data,32'b0};
            @(negedge clk);cs=0;#(12*half);
            for (integer b=63;b>=0;b=b-1) begin
                mosi=frame[b];#(8*half);sclk=1;#(8*half);sclk=0;
            end
            #(12*half);cs=1;#(12*half);
        end
    endtask
    always @(negedge clk) begin
        if (use_caldec && dut.sequencer.fcal && (phase==4 || phase==5)) begin lp=caldec[calidx];ln=~lp;end
        else if (phase==4 || phase==5 || phase==22 || phase==23) begin lp=decisions[index][1];ln=~lp;end
        else if (phase==11 || phase==12) begin lp=decisions[index][0];ln=~lp;end
        else begin lp=0;ln=0;end
    end
    reg [4:0] previous_phase=0;
    always @(posedge clk) begin
        #0.1;
        if (recording) begin
            $fdisplay(fd,"%0d %017h %0d %0d %0d",cycle,gates,phase,trim,index);
            cycle=cycle+1;
            if (cf || hf || cfgfault) $fatal(1,"timeline controller fault");
            if (use_caldec) begin
                if (dut.sequencer.fcal && phase==5 && previous_phase!=5 && calidx+1==calstop) begin
                    $fclose(fd);$display("PASS timeline calibration comparison %0d",calidx);$finish;
                end
                if (dut.sequencer.fcal && phase==6 && previous_phase!=6) calidx=calidx+1;
                if (cal_was && !dut.sequencer.fcal) begin
                    $fclose(fd);
                    $display("CALDONE ptrim %h mucal %h comparisons %0d ptrim1 %h",dut.sequencer.ptrim_o,dut.sequencer.mucal_o,calidx,dut.sequencer.ptrim1_o);
                    $display("PASS timeline calibration done");$finish;
                end
                cal_was=dut.sequencer.fcal;
            end
            if (phase==19 && previous_phase!=19) begin
                if (index==iterations-1) begin
                    $fclose(fd);$display("PASS timeline mode %0d",selected_mode);$finish;
                end
                index=index+1;
            end
        end
        previous_phase=phase;
    end
    initial begin
        if (!$value$plusargs("decisions=%s",input_file) ||
            !$value$plusargs("trace=%s",output_file))
            $fatal(1,"missing arguments");
        void'($value$plusargs("mode=%d",selected_mode));
        void'($value$plusargs("iterations=%d",iterations));
        void'($value$plusargs("update=%d",update));
        void'($value$plusargs("eval=%d",eval));
        void'($value$plusargs("settle=%d",settle));
        void'($value$plusargs("preset=%d",preset));
        void'($value$plusargs("train=%d",train));
        void'($value$plusargs("adapt=%d",adapt));
        void'($value$plusargs("fast_step=%d",fast_step));
        void'($value$plusargs("slow_step=%d",slow_step));
        $readmemh(input_file,decisions);
        if ($value$plusargs("caldec=%s",input_file)) begin use_caldec=1; $readmemh(input_file,caldec); end
        void'($value$plusargs("calstop=%d",calstop));
        fd=$fopen(output_file,"w");
        repeat(5) @(negedge clk);rst_n=1;
        write_reg('h11,fast_step); write_reg('h12,slow_step);
        write_reg('h13,5); write_reg('h14,train);
        write_reg('h19,eval); write_reg('h1a,settle);
        write_reg('h1b,update); write_reg('h1c,preset);
        for (k=0;k<8;k=k+1) begin
            value=0;
            case (k)
                0: void'($value$plusargs("w0=%d",value));
                1: void'($value$plusargs("w1=%d",value));
                2: void'($value$plusargs("w2=%d",value));
                3: void'($value$plusargs("w3=%d",value));
                4: void'($value$plusargs("w4=%d",value));
                5: void'($value$plusargs("w5=%d",value));
                6: void'($value$plusargs("w6=%d",value));
                default: void'($value$plusargs("w7=%d",value));
            endcase
            write_reg(7'h20+k[6:0],{8'b0,value[15:0]});
        end
        if ($value$plusargs("timer=%h",value)) write_reg('h29,value[23:0]);   // word 25
        if ($value$plusargs("tails=%h",value)) write_reg('h1d,value[23:0]);
        if ($value$plusargs("mu=%h",value)) write_reg('h2b,value[23:0]);     // word 27 (rev 12)
        if ($value$plusargs("ctrim=%h",value)) write_reg('h2c,value[23:0]);  // word 28 (rev 12)
        if ($value$plusargs("peak=%h",value)) write_reg('h2d,value[23:0]);   // word 29 (rev 13)
        if ($value$plusargs("pcal=%h",value)) write_reg('h2e,value[23:0]);   // word 30 (rev 13)
        if ($value$plusargs("peak1=%h",value)) write_reg('h2f,value[23:0]);  // word 31 (rev 13)
        write_reg('h10,24'd3|adapt|(selected_mode<<5));
        write_reg('h02,1);
    end
    // Cycle 0 is the first INIT clock, so INIT and every later phase are included.
    reg from_start=0;
    initial from_start=$test$plusargs("from_start");
    always @(phase) begin
        if ((phase==1 || (from_start && phase!=0)) && !recording) recording=1;
    end
    initial begin #(20000000.0*half);$fatal(1,"timeline watchdog");end
endmodule
