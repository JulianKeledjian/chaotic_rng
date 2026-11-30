`timescale 1ns/1ps
module tb_config;
    reg clk=0,rst_n=0,wr=0,safe=0;
    always #1 clk=~clk;
    reg [6:0] addr=0;
    reg [23:0] data=0;
    wire [23:0] readback;
    wire [767:0] cfg;
    wire pending,reload,fault;
    wire [7:0] generation;
    rng_config dut(.clk(clk),.rst_n(rst_n),.write_i(wr),.address_i(addr),
        .data_i(data),.readback_o(readback),.safe_i(safe),.status_i(24'b0),
        .samples_i(24'b0),.monitor_i(24'b0),.weights_i(128'b0),.seeds_i(64'b0),.trim_i(10'sd0),
        .config_o(cfg),.pending_o(pending),.reload_o(reload),.config_fault_o(fault),
        .generation_o(generation));
    task automatic write_word(input [6:0] address,input [23:0] value);
        begin
            @(negedge clk);addr=address;data=value;wr=1;
            @(negedge clk);wr=0;
        end
    endtask
    task automatic reject(input [6:0] address,input [23:0] bad,input [23:0] good);
        reg [7:0] before_generation;
        begin
            before_generation=generation;
            write_word(address,bad);write_word(2,1);
            if (!fault || pending || generation!=before_generation) $fatal(1,"bad config accepted at %h",address);
            write_word(address,good);
        end
    endtask
    initial begin
        repeat(4) @(negedge clk);rst_n=1;
        write_word('h20,256);write_word(2,1);
        if (!pending || generation!=0 || cfg!=0) $fatal(1,"commit did not wait");
        write_word('h20,512);
        if (!fault || dut.shadow[16]!=256) $fatal(1,"pending shadow write was not frozen");
        repeat(10) @(negedge clk);
        if (!pending || cfg!=0) $fatal(1,"unsafe commit");
        safe=1;@(negedge clk);
        if (pending || !reload || generation!=1 || cfg[16*24 +: 16]!=256) $fatal(1,"atomic apply failed");
        @(negedge clk);
        if (reload) $fatal(1,"reload pulse extended");
        reject('h10,'h1a2,'h22);
        reject('h13,4,8);reject('h13,13,8);
        reject('h15,0,'h1ace);reject('h15,65536,'h1ace);
        reject('h19,7,8);reject('h1b,0,1);
        reject('h20,32513,0);reject('h20,-32513 & 'hffff,0);reject('h21,25601,0);reject('h24,16385,0);
        reject('h24,'hff0000,0);
        // Revision 8 fields and combinations.
        reject('h10,'h800022,'h22);                 // CONTROL bit 23
        reject('h10,'h22|(3<<10),'h22);             // output select 3
        reject('h10,'h22|(1<<12)|(1<<10),'h22);     // no-map with the coarse bit
        reject('h11,256,13);                        // undefined bit of an 8-bit field
        reject('h1d,'h4a1480,'h4a14a1);             // coarse tail code all off
        reject('h1d,'h0214a1,'h4a14a1);             // first-fold tail code all off
        reject('h1e,1<<16,0);                       // coarse run limit 1
        reject('h1f,'h018001,'h018040);             // RCT cutoff 1
        reject('h1f,64|(512<<7),'h018040);          // APT maximum 512
        reject('h28,'h3d1891,'h3d1898);             // probe period 2^1
        reject('h28,'h3d1808,'h3d1898);             // probe delta 0
        reject('h28,'h3d2c98,'h3d1898);             // 2^11 pairs
        reject('h28,'h0f1898|(8<<14)|(4<<18),'h3d1898); // lo > hi
        reject('h29,'h29,'h9);                      // fold one-shot word: bit 5 undefined
        reject('h2a,'h200|512,'h280);               // agreement test: max below 513
        reject('h2a,'h800|640,'h280);               // agreement word: bit 11 undefined
        reject('h2b,'h2010,'h10);                   // rev 12 mu word: bit 13 undefined
        reject('h2c,'h9000,'h0);                    // rev 12 word 28: 2^9 decisions per step
        reject('h2c,'h2ff,'h0);                     // rev 12 word 28: code -257
        reject('h2c,'h10000,'h0);                   // rev 12 word 28: bit 16 undefined
        // Field-width storage: undefined bits are not kept, but are remembered.
        write_word('h11,'h1ff);
        if (dut.shadow[1]!='hff || !dut.wide[1]) $fatal(1,"narrowed field storage");
        write_word('h11,13);
        if (dut.wide[1]) $fatal(1,"wide flag not cleared by a valid write");
        // Reserved words 29..31 reject the write itself (revision 12: words 27, 28 are used).
        write_word('h2d,1);
        if (!fault) $fatal(1,"reserved word write accepted");
        write_word(2,1);repeat(3) @(negedge clk);
        if (fault || generation!=2) $fatal(1,"valid reconfiguration did not recover");
        if (cfg[13*24 +: 24]!='h4a14a1 || cfg[11*24 +: 24]!=1 || cfg[9*24 +: 24]!=8 || cfg[15*24 +: 24]!='h018040 || cfg[24*24 +: 24]!='h3d1898 || cfg[25*24 +: 24]!='h9 || cfg[26*24 +: 24]!='h280 || cfg[27*24 +: 24]!='h10)
            $fatal(1,"revision-12 reset words not applied");
        $display("PASS config: frozen pending bank, safe commit, field storage and 33 invalid configurations");
        $finish;
    end
endmodule
