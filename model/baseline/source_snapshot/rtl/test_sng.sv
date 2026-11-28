`timescale 1ns/1ps
module test_sng;
 reg clk=0,rst=1,in_valid=1;always #1 clk=~clk;
 reg [3:0] code=0,selector=0;reg [31:0] tag=0;
 wire bit_out,valid_out;wire [31:0] tag_out;
 mux_sng #(.N(4)) m(clk,rst,in_valid,code,selector,tag,bit_out,valid_out,tag_out);
 wire [15:0] state;wire fault;reg [15:0] seed=1,polynomial=16'hb400;
 lfsr16 l(clk,rst,seed,polynomial,state,fault);
 reg signed [15:0] coefficient=0,step=1;reg raw=1,feature=1;
 wire signed [15:0] updated;wire saturated;
 saturated_update u(coefficient,step,raw,feature,updated,saturated);
 reg [3:0] trace[0:63];reg [15:0] golden_state;
 integer i,j,c,expected;reg y;integer checks=0;
 initial begin
   @(negedge clk);rst=0;golden_state=1;
   for(i=0;i<65535;i=i+1)begin
     @(posedge clk);#0.1;golden_state=(golden_state>>1)^(golden_state[0]?16'hb400:16'b0);
     if(state!==golden_state||fault)$fatal(1,"LFSR golden mismatch");
     if(i!=65534&&state==1)$fatal(1,"short LFSR period");
     @(negedge clk);
   end
   if(state!=1)$fatal(1,"maximal-period LFSR did not repeat");
   for(c=0;c<16;c=c+1)begin
     rst=1;code=c;@(negedge clk);rst=0;
     for(i=0;i<64;i=i+1)begin
       selector=(i*7)^((i*11)>>2);trace[i]=selector;tag=i;
       @(posedge clk);#0.1;
       if(valid_out!==(i>=3))$fatal(1,"MUX valid misalignment");
       if(i>=3)begin
         y=0;for(j=0;j<4;j=j+1)y=trace[i-3+j][j]?code[j]:y;
         if(tag_out!==i-3||bit_out!==y)$fatal(1,"MUX tag/bit golden mismatch");
       end
       @(negedge clk);checks=checks+1;
     end
   end
   for(c=-32768;c<=32767;c=c+1)for(j=0;j<2;j=j+1)begin
     coefficient=c;raw=j;feature=1;step=32767;#0.1;
     expected=c+(j?32767:-32767);
     if(saturated!==(expected>32767||expected< -32768))$fatal(1,"saturation flag mismatch");
     if(expected>32767)expected=32767;if(expected< -32768)expected=-32768;
     if(updated!==expected)$fatal(1,"saturation boundary golden mismatch");
   end
   seed=0;rst=1;@(posedge clk);#0.1;if(!fault||state==0)$fatal(1,"zero-seed prevention failed");
   $display("RTL: LFSR maximal period, %0d MUX pipeline traces and 131072 saturation cases passed",checks);$finish;
 end
endmodule
