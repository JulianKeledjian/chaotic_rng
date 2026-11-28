`timescale 1ns/1ps
module tb_correction;
    reg clk=0,rst_n=0,reload=0,start=0,capture=0,coarse=0,raw=0,quiet=0;
    always #1 clk=~clk;
    reg [767:0] cfg=0;
    wire busy,pending,fault,sat,bit_out,coarse_out,monitor,eligible,trained,probe_valid,probe_sign,probe_bit;
    wire signed [9:0] trim;
    wire [127:0] weights;
    wire [63:0] seeds;
    wire [61:0] history;
    wire [27:0] sums;
    wire [15:0] samples;
    digital_correction dut(.clk(clk),.rst_n(rst_n),.reload_i(reload),.start_i(start),
        .capture_i(capture),.coarse_i(coarse),.raw_i(raw),.quiet_i(quiet),.config_i(cfg),
        .busy_o(busy),.pending_o(pending),.fault_o(fault),.saturation_o(sat),
        .trim_o(trim),.raw_o(bit_out),.coarse_o(coarse_out),.monitor_valid_o(monitor),
        .eligible_o(eligible),.trained_o(trained),.probe_valid_o(probe_valid),
        .probe_sign_o(probe_sign),.probe_bit_o(probe_bit),
        .weights_o(weights),.seeds_o(seeds),.samples_o(samples),.history_o(history),.sums_o(sums));
    integer fd,rc,op,expected_code,expected_fault,expected_capture_fault,expected_eligible;
    integer count=0,probes=0,cycles,raw_value,coarse_value,expected_samples,expected_out,expected_probe,expected_sat;
    reg [127:0] expected_weights;
    reg [63:0] expected_seeds;
    reg [61:0] expected_history;
    reg [27:0] expected_sums;
    reg [1023:0] vector_file;
    initial begin
        if (!$value$plusargs("vectors=%s",vector_file)) $fatal(1,"missing vectors");
        fd=$fopen(vector_file,"r");
        if (!fd) $fatal(1,"cannot open vectors");
        repeat(3) @(negedge clk); rst_n=1;
        while (!$feof(fd)) begin
            rc=$fscanf(fd,"%d",op);
            if (rc==1) begin
                if (op==0) begin
                    @(negedge clk); rc=$fscanf(fd,"%h",cfg); reload=1;
                    @(negedge clk); reload=0;
                    // busy may already be set: the overlapped slow engine starts at reload.
                    if (fault || pending || (busy && !cfg[13])) $fatal(1,"reload failed");
                end else if (op==1) begin
                    rc=$fscanf(fd,"%d %d %d %d %d %d %h %h %h %h %d %d %d %d",
                        coarse_value,raw_value,expected_code,expected_fault,
                        expected_capture_fault,expected_eligible,expected_weights,
                        expected_seeds,expected_history,expected_sums,expected_samples,
                        expected_out,expected_probe,expected_sat);
                    if (rc!=14) $fatal(1,"malformed vector");
                    @(negedge clk); coarse=coarse_value[0]; start=1;
                    @(negedge clk); start=0; cycles=0;
                    while (!pending && !fault && cycles<5000) begin
                        @(negedge clk); cycles=cycles+1;
                    end
                    if (fault!==expected_fault[0]) $fatal(1,"prepare fault vector %0d",count);
                    if (seeds!==expected_seeds) $fatal(1,"LFSR mismatch vector %0d",count);
                    if (!expected_fault) begin
                        if (!pending || trim!==expected_code) $fatal(1,"code vector %0d got %0d expected %0d",count,trim,expected_code);
                        repeat(3) @(negedge clk);
                        if (trim!==expected_code || seeds!==expected_seeds) $fatal(1,"hold changed");
                        raw=raw_value[0]; capture=1;
                        @(negedge clk); capture=0;
                        if (expected_probe) begin
                            probes=probes+1;
                            if (monitor || !probe_valid || probe_bit!==raw) $fatal(1,"probe flags vector %0d",count);
                        end else if (!monitor || probe_valid || bit_out!==expected_out[0] ||
                                     coarse_out!==coarse || eligible!==expected_eligible[0])
                            $fatal(1,"capture flags vector %0d",count);
                        if (fault!==expected_capture_fault[0] || sat!==expected_sat[0]) $fatal(1,"learning fault/saturation vector %0d",count);
                        if (weights!==expected_weights) $fatal(1,"weights vector %0d got %h expected %h",count,weights,expected_weights);
                        if (history!==expected_history || sums!==expected_sums || samples!==expected_samples)
                            $fatal(1,"history/window/sample vector %0d got %h expected %h",count,sums,expected_sums);
                    end
                    count=count+1;
                end else if (op==2) begin
                    @(negedge clk); capture=1;
                    @(negedge clk); capture=0;
                    if (!fault) $fatal(1,"orphan capture accepted");
                end else if (op==3) begin
                    @(negedge clk); start=1;
                    repeat(2) @(negedge clk); start=0;
                    if (!fault) $fatal(1,"overlapping start accepted");
                end else $fatal(1,"unknown vector opcode");
            end
        end
        $display("PASS correction: %0d independently checked samples (%0d noise probes)",count,probes);
        $finish;
    end
    initial begin #10000000; $fatal(1,"watchdog"); end
endmodule
