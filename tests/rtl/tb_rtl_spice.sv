// Decision-coupled offline replay fixture. No force of DUT internal state.
`timescale 1ns/1ps
module tb_rtl_spice;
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
    reg [1:0] decisions [0:63];
    reg [8*512-1:0] input_file,output_file;  // paths up to 512 characters
    integer fd,selected_mode=1,index=0,self_timed=0,cdelay=0,edelay=0,in_phase=0,iterations=3,update=0,tails=0,value=0;
    reg [4:0] rail_phase=0;
    reg recording=0;
    real origin;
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
            for (integer k=63;k>=0;k=k-1) begin
                mosi=frame[k];#(8*half);sclk=1;#(8*half);sclk=0;
            end
            #(12*half);cs=1;#(12*half);
        end
    endtask
    // Rails appear cdelay/edelay clocks into C_EVAL/E_EVAL (measured latch delay;
    // +cdelay/+edelay, default 0), so self-timed capture keeps the physical timing.
    always @(negedge clk) begin
        in_phase=(phase==rail_phase) ? in_phase+1 : 0; rail_phase=phase;
        if ((phase==4 && in_phase>=cdelay) || phase==5) begin lp=decisions[index][1];ln=~lp;end
        else if ((phase==11 && in_phase>=edelay) || phase==12) begin lp=decisions[index][0];ln=~lp;end
        else begin lp=0;ln=0;end
    end
    reg [4:0] previous_phase=0;
    always @(posedge clk) begin
        #0.1;
        if (recording) begin
            $fdisplay(fd,"%0.3f %017h %0d %0d %0d",$realtime-origin,gates,phase,trim,index);
            if (cf || hf || cfgfault) $fatal(1,"replay controller fault");
            if (phase==19 && previous_phase!=19) begin
                if (index==iterations-1) begin
                    $fclose(fd);$display("PASS replay trace mode %0d",selected_mode);$finish;
                end
                index=index+1;
            end
        end
        previous_phase=phase;
    end
    initial begin
        if (!$value$plusargs("decisions=%s",input_file) ||
            !$value$plusargs("trace=%s",output_file) || !$value$plusargs("mode=%d",selected_mode))
            $fatal(1,"missing arguments");
        $readmemh(input_file,decisions);
        fd=$fopen(output_file,"w");
        repeat(5) @(negedge clk);rst_n=1;
        // 2 ns clock; long resolve/settling intervals and the reset UPDATE (3 clocks).
        write_reg('h13,5); write_reg('h14,0);
        write_reg('h20,16'd5120); // +20 code fast bias, below DAC limit
        write_reg('h24,16'd1024); // slow term exercises history feedback
        if (!$value$plusargs("selftimed=%d",self_timed)) self_timed=0;
        // Optional (studies): iteration count, UPDATE clocks, tail-code word 13.
        if (!$value$plusargs("iterations=%d",iterations)) iterations=3;
        if ($value$plusargs("update=%d",update)) write_reg('h1b,update[23:0]);
        if ($value$plusargs("tails=%h",tails)) write_reg('h1d,tails[23:0]);
        if ($value$plusargs("timer=%h",value)) write_reg('h29,value[23:0]);   // word 25
        if ($value$plusargs("eval=%d",value)) write_reg('h19,value[23:0]);
        if ($value$plusargs("settle=%d",value)) write_reg('h1a,value[23:0]);
        if ($value$plusargs("preset=%d",value)) write_reg('h1c,value[23:0]);
        if (!$value$plusargs("cdelay=%d",cdelay)) cdelay=0;
        if (!$value$plusargs("edelay=%d",edelay)) edelay=0;
        write_reg('h10,24'd3|(selected_mode<<5)|(self_timed ? 24'h200 : 24'h0));
        write_reg('h02,1);
    end
    // Start analogue time at the first preset, including its complete duration.
    always @(phase) begin
        if (phase==1 && !recording) begin
            origin=$realtime; recording=1;
        end
    end
    initial begin #(2000000.0*half);$fatal(1,"replay watchdog");end
endmodule
